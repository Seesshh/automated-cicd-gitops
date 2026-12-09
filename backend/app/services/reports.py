"""Turn parsed report files into database rows.

Used by the local demonstration pipeline and by the ingestion of the
`pipeline-report` artefact that GitHub Actions uploads (see
ci/build_report.py for the writer side of this contract).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.events import emit
from app.models import (
    Deployment,
    DeploymentEvent,
    Image,
    PipelineRun,
    QualityReport,
    TestCase,
    TestReport,
)
from app.services.parsers import (
    ParsedQuality,
    ParsedTests,
    ReportError,
    parse_coverage,
    parse_eslint,
    parse_junit,
    parse_ruff,
)

log = logging.getLogger(__name__)

REPORT_SCHEMA_VERSION = 1


def store_test_report(
    db: Session,
    run: PipelineRun,
    *,
    component: str,
    framework: str,
    parsed: ParsedTests,
    coverage_pct: float | None,
) -> TestReport:
    """Replace the run's report for this component (re-runs overwrite)."""
    db.execute(delete(TestReport).where(TestReport.run_id == run.id, TestReport.component == component))
    report = TestReport(
        run_id=run.id,
        component=component,
        framework=framework,
        total=parsed.total,
        passed=parsed.passed,
        failed=parsed.failed,
        skipped=parsed.skipped,
        errors=parsed.errors,
        duration_ms=parsed.duration_ms,
        coverage_pct=coverage_pct,
    )
    report.cases = [
        TestCase(
            suite=c.suite[:300],
            name=c.name[:500],
            status=c.status,
            duration_ms=c.duration_ms,
            message=c.message,
        )
        for c in parsed.cases
    ]
    db.add(report)
    db.flush()
    return report


def store_quality_report(
    db: Session, run: PipelineRun, *, component: str, tool: str, parsed: ParsedQuality
) -> QualityReport:
    db.execute(
        delete(QualityReport).where(
            QualityReport.run_id == run.id,
            QualityReport.component == component,
            QualityReport.tool == tool,
        )
    )
    report = QualityReport(
        run_id=run.id,
        component=component,
        tool=tool,
        error_count=parsed.error_count,
        warning_count=parsed.warning_count,
        issues=parsed.issues,
    )
    db.add(report)
    db.flush()
    return report


def _optional(root: Path, rel: str) -> Path | None:
    path = root / rel
    return path if path.is_file() else None


def _load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReportError(f"cannot read {path.name}: {exc}") from exc
    if not isinstance(data, dict):
        raise ReportError(f"{path.name} must contain a JSON object")
    return data


def ingest_report_dir(db: Session, run: PipelineRun, root: Path) -> dict[str, int]:
    """Ingest an extracted `pipeline-report` directory into `run`.

    Missing files are normal (a failed job uploads nothing), so each part is
    optional. Returns a count of what was stored.
    """
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        raise ReportError("manifest.json missing from pipeline-report")
    manifest = _load_json(manifest_path)
    if manifest.get("schema_version") != REPORT_SCHEMA_VERSION:
        raise ReportError(f"unsupported report schema_version {manifest.get('schema_version')!r}")

    stored = {"tests": 0, "quality": 0, "images": 0, "deployments": 0}

    for component, framework, junit, coverage in (
        ("backend", "pytest", "backend/junit.xml", "backend/coverage.json"),
        ("frontend", "vitest", "frontend/junit.xml", "frontend/coverage-summary.json"),
    ):
        junit_path = _optional(root, junit)
        if junit_path:
            cov_path = _optional(root, coverage)
            store_test_report(
                db,
                run,
                component=component,
                framework=framework,
                parsed=parse_junit(junit_path),
                coverage_pct=parse_coverage(cov_path) if cov_path else None,
            )
            stored["tests"] += 1

    for component, tool, rel, parser in (
        ("backend", "ruff", "backend/ruff.json", parse_ruff),
        ("frontend", "eslint", "frontend/eslint.json", parse_eslint),
    ):
        path = _optional(root, rel)
        if path:
            store_quality_report(db, run, component=component, tool=tool, parsed=parser(path))
            stored["quality"] += 1

    images_dir = root / "images"
    if images_dir.is_dir():
        for image_file in sorted(images_dir.glob("*.json")):
            data = _load_json(image_file)
            record_image(
                db,
                run,
                component=str(data.get("component") or image_file.stem),
                repository=str(data["repository"]),
                tag=str((data.get("tags") or ["unknown"])[0]),
                digest=data.get("digest"),
                size_bytes=data.get("size_bytes"),
                platforms=list(data.get("platforms") or []),
                pushed=bool(data.get("pushed")),
                builder="ci",
                vulnerabilities=dict(data.get("vulnerabilities") or {}),
            )
            stored["images"] += 1

    deploy_path = _optional(root, "deploy/deploy.json")
    if deploy_path:
        data = _load_json(deploy_path)
        revision = data.get("gitops_revision")
        if revision:
            existing = db.scalar(
                select(Deployment).where(Deployment.target == "kubernetes", Deployment.gitops_revision == revision)
            )
            if existing is None:
                dep = Deployment(
                    run_id=run.id,
                    environment=str(data.get("environment") or "minikube"),
                    target="kubernetes",
                    status="pending",
                    images=dict(data.get("images") or {}),
                    gitops_revision=revision,
                    message="Manifests updated by CI; waiting for Argo CD to sync.",
                )
                dep.events.append(
                    DeploymentEvent(
                        source="ci",
                        type="manifest.updated",
                        message=f"GitOps commit {revision[:7]} pins the new image digests.",
                    )
                )
                db.add(dep)
                db.flush()
                emit(db, "deployment.updated", dep.id)
                stored["deployments"] += 1

    run.report_status = "ingested"
    emit(db, "report.ingested", run.id)
    return stored


def record_image(
    db: Session,
    run: PipelineRun | None,
    *,
    component: str,
    repository: str,
    tag: str,
    digest: str | None,
    size_bytes: int | None,
    platforms: list[str],
    pushed: bool,
    builder: str,
    vulnerabilities: dict[str, int] | None = None,
) -> Image:
    image = Image(
        run_id=run.id if run else None,
        component=component,
        repository=repository,
        tag=tag,
        digest=digest,
        size_bytes=int(size_bytes) if size_bytes else None,
        platforms=platforms,
        pushed=pushed,
        builder=builder,
        vulnerabilities=vulnerabilities or {},
        created_at=utcnow(),
    )
    db.add(image)
    db.flush()
    emit(db, "image.published", image.id)
    return image
