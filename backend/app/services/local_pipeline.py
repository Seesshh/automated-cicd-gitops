"""Local demonstration pipeline.

Runs the same gates as CI on your machine: real Ruff, pytest, ESLint and
Vitest runs, plus a real Docker build when Docker is available. It never pushes
images and never touches a cluster; its deployment stage is recorded as
*simulated* so it cannot be mistaken for a Kubernetes deployment.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db import utcnow
from app.events import emit, record_error
from app.models import ClusterSnapshot, Deployment, DeploymentEvent, PipelineRun, PipelineStage
from app.services.parsers import ReportError, parse_coverage, parse_eslint, parse_junit, parse_ruff
from app.services.reports import record_image, store_quality_report, store_test_report

log = logging.getLogger(__name__)

STAGES: list[tuple[str, str]] = [
    ("checkout", "Source checkout"),
    ("dependencies", "Dependency check"),
    ("backend-lint", "Backend lint (Ruff)"),
    ("backend-test", "Backend tests (pytest)"),
    ("frontend-lint", "Frontend lint (ESLint)"),
    ("frontend-test", "Frontend tests (Vitest)"),
    ("docker-build", "Docker image build"),
    ("publish", "Publish to registry"),
    ("deploy", "Deployment"),
]
GATES = {"backend-lint", "backend-test", "frontend-lint", "frontend-test"}
LOG_TAIL_CHARS = 6000


def _test_summary(parsed, coverage: float | None) -> str:
    text = f"{parsed.passed}/{parsed.total} passed"
    if parsed.failed or parsed.errors:
        text += f", {parsed.failed + parsed.errors} failed"
    if parsed.skipped:
        text += f", {parsed.skipped} skipped"
    if coverage is not None:
        text += f", coverage {coverage}%"
    return text


class PipelineBusyError(RuntimeError):
    pass


@dataclass
class CommandResult:
    returncode: int
    output: str
    seconds: float


CommandRunner = Callable[[list[str], Path, int, dict[str, str] | None], CommandResult]


def run_command(args: list[str], cwd: Path, timeout: int, env: dict[str, str] | None = None) -> CommandResult:
    """Run a command, capturing combined output. Missing executables and
    timeouts become non-zero results instead of exceptions."""
    started = time.monotonic()
    merged_env = {**os.environ, **(env or {})}
    try:
        proc = subprocess.run(
            args,
            cwd=cwd,
            env=merged_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
            check=False,
        )
        return CommandResult(proc.returncode, proc.stdout or "", time.monotonic() - started)
    except FileNotFoundError as exc:
        return CommandResult(127, f"command not found: {exc.filename}", time.monotonic() - started)
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout if isinstance(exc.stdout, str) else ""
        return CommandResult(124, f"{out}\n[timed out after {timeout}s]", time.monotonic() - started)


@dataclass
class StageOutcome:
    status: str
    detail: str
    log: str = ""


@dataclass
class RunContext:
    run_id: int
    workdir: Path
    include_docker: bool
    include_frontend: bool
    sha: str = "working-tree"
    frontend_ready: bool = False
    gate_failed: bool = False
    any_failed: bool = False
    images: dict[str, str] = field(default_factory=dict)


def docker_available(runner: CommandRunner = run_command) -> bool:
    if shutil.which("docker") is None:
        return False
    return runner(["docker", "info", "--format", "{{.ServerVersion}}"], Path.cwd(), 15, None).returncode == 0


class LocalPipelineRunner:
    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker,
        runner: CommandRunner = run_command,
        docker_check: Callable[[], bool] | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.runner = runner
        self.docker_check = docker_check or (lambda: docker_available(runner))
        self.root = Path(settings.repo_root).resolve()
        self.backend_dir = self.root / "backend"
        self.frontend_dir = self.root / "frontend"
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ API
    def start(self, *, include_docker: bool, include_frontend: bool, actor: str | None) -> PipelineRun:
        """Create the run and its stages, then execute them on a background thread."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise PipelineBusyError("A local pipeline run is already in progress.")
            with self.session_factory() as db:
                active = db.scalar(
                    select(PipelineRun).where(PipelineRun.source == "local", PipelineRun.status != "completed")
                )
                if active is not None:
                    raise PipelineBusyError(f"Local run #{active.id} has not finished.")
                run = PipelineRun(
                    source="local",
                    workflow_name="Local demonstration pipeline",
                    event="manual",
                    actor=actor or "local-user",
                    status="queued",
                    report_status="none",
                    options={"include_docker": include_docker, "include_frontend": include_frontend},
                )
                run.stages = [
                    PipelineStage(position=i, key=key, name=name, status="pending")
                    for i, (key, name) in enumerate(STAGES)
                ]
                db.add(run)
                db.flush()
                emit(db, "run.updated", run.id)
                db.commit()
                db.refresh(run)
                run_id = run.id
            self._thread = threading.Thread(
                target=self.execute,
                args=(run_id, include_docker, include_frontend),
                name=f"local-pipeline-{run_id}",
                daemon=True,
            )
            self._thread.start()
            return run

    def wait(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    # ------------------------------------------------------------ execution
    def execute(self, run_id: int, include_docker: bool, include_frontend: bool) -> None:
        with tempfile.TemporaryDirectory(prefix=f"local-run-{run_id}-") as tmp:
            ctx = RunContext(run_id, Path(tmp), include_docker, include_frontend)
            self._update_run(run_id, status="in_progress", started_at=utcnow())
            handlers = {
                "checkout": self._checkout,
                "dependencies": self._dependencies,
                "backend-lint": self._backend_lint,
                "backend-test": self._backend_test,
                "frontend-lint": self._frontend_lint,
                "frontend-test": self._frontend_test,
                "docker-build": self._docker_build,
                "publish": self._publish,
                "deploy": self._deploy,
            }
            failed = False
            try:
                for key, _name in STAGES:
                    outcome = self._run_stage(run_id, key, handlers[key], ctx)
                    if outcome.status == "failure":
                        failed = True
                        ctx.any_failed = True
                        if key in GATES:
                            ctx.gate_failed = True
            except Exception as exc:  # pragma: no cover - defensive: never leave a run hanging
                log.exception("local pipeline crashed")
                failed = True
                with self.session_factory() as db:
                    record_error(db, source="local", title="Local pipeline crashed", message=repr(exc), run_id=run_id)
                    for stage in db.scalars(select(PipelineStage).where(PipelineStage.run_id == run_id)):
                        if stage.status in {"pending", "in_progress"}:
                            stage.status = "cancelled"
                    db.commit()
            self._update_run(
                run_id,
                status="completed",
                conclusion="failure" if failed else "success",
                completed_at=utcnow(),
            )

    def _update_run(self, run_id: int, **fields: Any) -> None:
        with self.session_factory() as db:
            run = db.get(PipelineRun, run_id)
            for k, v in fields.items():
                setattr(run, k, v)
            emit(db, "run.updated", run_id)
            db.commit()

    def _run_stage(self, run_id: int, key: str, handler, ctx: RunContext) -> StageOutcome:
        with self.session_factory() as db:
            stage = db.scalar(select(PipelineStage).where(PipelineStage.run_id == run_id, PipelineStage.key == key))
            stage.status, stage.started_at = "in_progress", utcnow()
            emit(db, "run.updated", run_id)
            db.commit()
        try:
            with self.session_factory() as db:
                outcome = handler(db, ctx)
                db.commit()
        except ReportError as exc:
            outcome = StageOutcome("failure", f"Report could not be parsed: {exc}")
        with self.session_factory() as db:
            stage = db.scalar(select(PipelineStage).where(PipelineStage.run_id == run_id, PipelineStage.key == key))
            stage.status = outcome.status
            stage.detail = outcome.detail[:2000]
            stage.log_excerpt = outcome.log[-LOG_TAIL_CHARS:] or None
            stage.completed_at = utcnow()
            if outcome.status == "failure":
                record_error(
                    db,
                    source="local",
                    title=f"Local pipeline: {stage.name} failed",
                    message=(outcome.detail + "\n\n" + outcome.log[-3000:]).strip(),
                    run_id=run_id,
                    key=f"local:{key}",
                )
            emit(db, "run.updated", run_id)
            db.commit()
        return outcome

    # --------------------------------------------------------------- stages
    def _checkout(self, db: Session, ctx: RunContext) -> StageOutcome:
        git = shutil.which("git")
        head = self.runner(["git", "rev-parse", "HEAD"], self.root, 15, None) if git else None
        run = db.get(PipelineRun, ctx.run_id)
        if head is None or head.returncode != 0:
            run.commit_message = "Working tree (not a Git repository)"
            run.commit_sha = None
            return StageOutcome(
                "success",
                f"{self.root} is not a Git repository (or Git is not installed); using the working tree as is.",
            )
        ctx.sha = head.output.strip()
        branch = self.runner(["git", "rev-parse", "--abbrev-ref", "HEAD"], self.root, 15, None).output.strip()
        subject = self.runner(["git", "log", "-1", "--pretty=%s"], self.root, 15, None).output.strip()
        dirty = self.runner(["git", "status", "--porcelain"], self.root, 15, None).output.strip()
        run.commit_sha, run.branch, run.commit_message = ctx.sha, branch, subject
        changes = len(dirty.splitlines()) if dirty else 0
        detail = f"{branch} @ {ctx.sha[:7]}" + (f", {changes} uncommitted change(s) included" if changes else "")
        return StageOutcome("success", detail)

    def _dependencies(self, db: Session, ctx: RunContext) -> StageOutcome:
        pip = self.runner([sys.executable, "-m", "pip", "check"], self.backend_dir, 120, None)
        notes = []
        if pip.returncode != 0:
            return StageOutcome("failure", "Backend dependencies are inconsistent (pip check).", pip.output)
        notes.append("Backend: pip check passed.")
        if not ctx.include_frontend:
            notes.append("Frontend: excluded from this run.")
        elif shutil.which("node") is None:
            notes.append("Frontend: Node.js not found, so frontend stages will be skipped.")
        elif not (self.frontend_dir / "node_modules").is_dir():
            notes.append("Frontend: node_modules missing (run ./frontend.sh once), so frontend stages will be skipped.")
        else:
            ctx.frontend_ready = True
            notes.append("Frontend: Node.js and node_modules present.")
        return StageOutcome("success", " ".join(notes), pip.output)

    def _backend_lint(self, db: Session, ctx: RunContext) -> StageOutcome:
        report = ctx.workdir / "ruff.json"
        check = self.runner(
            [
                sys.executable,
                "-m",
                "ruff",
                "check",
                "app",
                "tests",
                "--output-format",
                "json",
                "--output-file",
                str(report),
                "--exit-zero",
            ],
            self.backend_dir,
            300,
            None,
        )
        if check.returncode != 0 or not report.exists():
            return StageOutcome("failure", "Ruff did not run.", check.output)
        parsed = parse_ruff(report, self.backend_dir)
        store_quality_report(db, db.get(PipelineRun, ctx.run_id), component="backend", tool="ruff", parsed=parsed)
        fmt = self.runner(
            [sys.executable, "-m", "ruff", "format", "--check", "app", "tests"], self.backend_dir, 300, None
        )
        problems = []
        if parsed.error_count:
            problems.append(f"{parsed.error_count} lint finding(s)")
        if fmt.returncode != 0:
            problems.append("files need `ruff format`")
        if problems:
            return StageOutcome("failure", "Ruff: " + "; ".join(problems) + ".", fmt.output)
        return StageOutcome("success", "Ruff check and format check passed.", fmt.output)

    def _backend_test(self, db: Session, ctx: RunContext) -> StageOutcome:
        junit, cov = ctx.workdir / "backend-junit.xml", ctx.workdir / "backend-coverage.json"
        result = self.runner(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                f"--junitxml={junit}",
                "--cov=app",
                f"--cov-report=json:{cov}",
            ],
            self.backend_dir,
            900,
            {"PIPELINE_CHILD_PROCESS": "1"},
        )
        if not junit.exists():
            return StageOutcome("failure", "pytest produced no report.", result.output)
        parsed = parse_junit(junit)
        coverage = parse_coverage(cov) if cov.exists() else None
        store_test_report(
            db,
            db.get(PipelineRun, ctx.run_id),
            component="backend",
            framework="pytest",
            parsed=parsed,
            coverage_pct=coverage,
        )
        emit(db, "report.ingested", ctx.run_id)
        summary = _test_summary(parsed, coverage)
        if result.returncode != 0:
            return StageOutcome("failure", f"pytest failed: {summary}.", result.output)
        return StageOutcome("success", f"pytest: {summary}.", result.output)

    def _frontend_skip(self, ctx: RunContext) -> StageOutcome | None:
        if not ctx.include_frontend:
            return StageOutcome("skipped", "Frontend excluded from this run.")
        if not ctx.frontend_ready:
            return StageOutcome("skipped", "Frontend tooling not installed (see the dependency stage).")
        return None

    def _frontend_bin(self, name: str) -> str:
        return str(self.frontend_dir / "node_modules" / ".bin" / name)

    def _frontend_lint(self, db: Session, ctx: RunContext) -> StageOutcome:
        if skip := self._frontend_skip(ctx):
            return skip
        report = ctx.workdir / "eslint.json"
        result = self.runner(
            [self._frontend_bin("eslint"), ".", "-f", "json", "-o", str(report)], self.frontend_dir, 300, None
        )
        if not report.exists():
            return StageOutcome("failure", "ESLint did not run.", result.output)
        parsed = parse_eslint(report, self.frontend_dir)
        store_quality_report(db, db.get(PipelineRun, ctx.run_id), component="frontend", tool="eslint", parsed=parsed)
        if parsed.error_count:
            return StageOutcome(
                "failure", f"ESLint: {parsed.error_count} error(s), {parsed.warning_count} warning(s).", result.output
            )
        return StageOutcome("success", f"ESLint passed ({parsed.warning_count} warning(s)).", result.output)

    def _frontend_test(self, db: Session, ctx: RunContext) -> StageOutcome:
        if skip := self._frontend_skip(ctx):
            return skip
        junit, cov_dir = ctx.workdir / "frontend-junit.xml", ctx.workdir / "frontend-coverage"
        result = self.runner(
            [
                self._frontend_bin("vitest"),
                "run",
                "--reporter=default",
                "--reporter=junit",
                f"--outputFile.junit={junit}",
                "--coverage.enabled",
                "--coverage.reporter=json-summary",
                f"--coverage.reportsDirectory={cov_dir}",
            ],
            self.frontend_dir,
            900,
            {"CI": "true"},
        )
        if not junit.exists():
            return StageOutcome("failure", "Vitest produced no report.", result.output)
        parsed = parse_junit(junit)
        summary_file = cov_dir / "coverage-summary.json"
        coverage = parse_coverage(summary_file) if summary_file.exists() else None
        store_test_report(
            db,
            db.get(PipelineRun, ctx.run_id),
            component="frontend",
            framework="vitest",
            parsed=parsed,
            coverage_pct=coverage,
        )
        emit(db, "report.ingested", ctx.run_id)
        summary = _test_summary(parsed, coverage)
        if result.returncode != 0:
            return StageOutcome("failure", f"Vitest failed: {summary}.", result.output)
        return StageOutcome("success", f"Vitest: {summary}.", result.output)

    def _docker_build(self, db: Session, ctx: RunContext) -> StageOutcome:
        if ctx.gate_failed:
            return StageOutcome("skipped", "Skipped because a lint or test gate failed (same rule as CI).")
        if not ctx.include_docker:
            return StageOutcome("skipped", "Docker build disabled for this run.")
        mode = self.settings.local_pipeline_docker
        if mode == "false":
            return StageOutcome("skipped", "Docker builds disabled (LOCAL_PIPELINE_DOCKER=false).")
        if not self.docker_check():
            return StageOutcome("skipped", "Docker is not available (CLI missing or daemon not running).")
        run = db.get(PipelineRun, ctx.run_id)
        tag = f"local-{ctx.sha[:7]}" if ctx.sha != "working-tree" else f"local-run-{ctx.run_id}"
        logs, built = [], []
        components = ["backend"] + (["frontend"] if ctx.include_frontend else [])
        for component in components:
            repo = f"pipeline-dashboard-{component}"
            build = self.runner(
                [
                    "docker",
                    "build",
                    "-t",
                    f"{repo}:{tag}",
                    "--build-arg",
                    f"GIT_SHA={ctx.sha}",
                    str(self.root / component),
                ],
                self.root,
                1800,
                {"DOCKER_BUILDKIT": "1"},
            )
            logs.append(f"$ docker build {component}\n{build.output[-2500:]}")
            if build.returncode != 0:
                return StageOutcome("failure", f"docker build failed for {component}.", "\n".join(logs))
            inspect = self.runner(
                ["docker", "image", "inspect", "-f", "{{.Id}} {{.Size}} {{.Os}}/{{.Architecture}}", f"{repo}:{tag}"],
                self.root,
                30,
                None,
            )
            image_id, size, platform = ([*inspect.output.split(), "", "0", ""])[:3]
            record_image(
                db,
                run,
                component=component,
                repository=repo,
                tag=tag,
                digest=image_id or None,
                size_bytes=int(size) if size.isdigit() else None,
                platforms=[platform] if platform else [],
                pushed=False,
                builder="local",
            )
            ctx.images[component] = f"{repo}:{tag}"
            built.append(f"{repo}:{tag}")
        return StageOutcome("success", "Built " + ", ".join(built) + " (local only, not pushed).", "\n".join(logs))

    def _publish(self, db: Session, ctx: RunContext) -> StageOutcome:
        return StageOutcome(
            "skipped",
            "Local runs never push images. GitHub Actions publishes to GHCR or Docker Hub "
            "when registry credentials are configured.",
        )

    def _deploy(self, db: Session, ctx: RunContext) -> StageOutcome:
        if ctx.any_failed:
            return StageOutcome("skipped", "Nothing to deploy: an earlier stage failed.")
        cluster = db.scalar(select(ClusterSnapshot).where(ClusterSnapshot.kind == "kubernetes"))
        if cluster is not None and cluster.available:
            note = (
                "A Kubernetes cluster is reachable, but local runs never change it. "
                "Real deployments happen only through Argo CD syncing the GitOps manifests."
            )
        else:
            note = "No Kubernetes cluster is configured; nothing was deployed anywhere."
        dep = Deployment(
            run_id=ctx.run_id,
            environment="local-simulation",
            target="simulated",
            status="simulated",
            images=ctx.images,
            message=f"Simulated deployment. {note}",
            finished_at=utcnow(),
        )
        dep.events = [
            DeploymentEvent(
                source="local",
                type="simulation.recorded",
                message="Recorded what CI would hand to GitOps: "
                + (", ".join(f"{k}={v}" for k, v in ctx.images.items()) or "no images were built"),
            ),
            DeploymentEvent(source="local", type="simulation.no_cluster_change", message=note),
        ]
        db.add(dep)
        db.flush()
        emit(db, "deployment.updated", dep.id)
        return StageOutcome("simulated", f"Simulated deployment #{dep.id}. {note}")


def recover_interrupted_runs(db: Session) -> int:
    """Runs left in progress by a restart cannot finish; mark them cancelled."""
    count = 0
    for run in db.scalars(select(PipelineRun).where(PipelineRun.source == "local", PipelineRun.status != "completed")):
        run.status, run.conclusion, run.completed_at = "completed", "cancelled", utcnow()
        for stage in run.stages:
            if stage.status in {"pending", "in_progress"}:
                stage.status = "cancelled"
                stage.detail = "Backend restarted before this stage finished."
        count += 1
    return count
