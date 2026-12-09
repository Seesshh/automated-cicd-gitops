from pathlib import Path

import pytest
from sqlalchemy import select

from app.models import Deployment, Image, PipelineRun, QualityReport, TestReport
from app.services.parsers import (
    ReportError,
    parse_coverage,
    parse_eslint,
    parse_junit,
    parse_ruff,
)
from app.services.reports import ingest_report_dir


def test_parse_pytest_junit(fixtures_dir: Path):
    parsed = parse_junit(fixtures_dir / "pytest-junit.xml")
    assert (parsed.total, parsed.passed, parsed.failed, parsed.skipped) == (4, 2, 1, 1)
    failed = next(c for c in parsed.cases if c.status == "failed")
    assert failed.name == "test_broken"
    assert "assert 1 == 2" in failed.message
    assert parsed.duration_ms == 330


def test_parse_vitest_junit(fixtures_dir: Path):
    parsed = parse_junit(fixtures_dir / "vitest-junit.xml")
    assert parsed.total == 2 and parsed.passed == 2
    assert parsed.cases[0].name == "StatusBadge > renders success"


def test_junit_rejects_entity_expansion(fixtures_dir: Path):
    with pytest.raises(ReportError, match="unsafe"):
        parse_junit(fixtures_dir / "billion-laughs.xml")


def test_junit_missing_file(tmp_path: Path):
    with pytest.raises(ReportError, match="not found"):
        parse_junit(tmp_path / "nope.xml")


def test_parse_ruff_and_eslint(fixtures_dir: Path):
    ruff = parse_ruff(fixtures_dir / "ruff.json")
    assert ruff.error_count == 1 and ruff.issues[0]["rule"] == "F401"
    eslint = parse_eslint(fixtures_dir / "eslint.json")
    assert (eslint.error_count, eslint.warning_count) == (1, 1)
    assert {i["severity"] for i in eslint.issues} == {"error", "warning"}


def test_parse_coverage_both_formats(fixtures_dir: Path, tmp_path: Path):
    assert parse_coverage(fixtures_dir / "coverage.json") == 83.0
    assert parse_coverage(fixtures_dir / "coverage-summary.json") == 75.0
    other = tmp_path / "other.json"
    other.write_text('{"something": 1}')
    assert parse_coverage(other) is None


def test_ingest_report_dir_stores_everything(db, fixtures_dir: Path):
    run = PipelineRun(source="github", external_id="9001", workflow_name="ci", event="push", status="completed")
    db.add(run)
    db.flush()
    stored = ingest_report_dir(db, run, fixtures_dir / "report")
    db.commit()

    assert stored == {"tests": 2, "quality": 2, "images": 1, "deployments": 1}
    reports = {r.component: r for r in db.scalars(select(TestReport)).all()}
    assert reports["backend"].failed == 1 and reports["backend"].coverage_pct == 83.0
    assert reports["frontend"].passed == 2 and reports["frontend"].coverage_pct == 75.0
    assert {q.tool for q in db.scalars(select(QualityReport))} == {"ruff", "eslint"}
    image = db.scalar(select(Image))
    assert image.pushed and image.builder == "ci" and image.tag == "sha-abc1234"
    dep = db.scalar(select(Deployment))
    assert dep.target == "kubernetes" and dep.status == "pending"
    assert dep.gitops_revision == "feedc0ffee1234567890"
    assert run.report_status == "ingested"


def test_ingest_rejects_unknown_schema(db, tmp_path: Path):
    (tmp_path / "manifest.json").write_text('{"schema_version": 99}')
    run = PipelineRun(source="github", external_id="1", workflow_name="ci", event="push")
    db.add(run)
    db.flush()
    with pytest.raises(ReportError, match="schema_version"):
        ingest_report_dir(db, run, tmp_path)
