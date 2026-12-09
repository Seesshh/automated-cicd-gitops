"""The local runner with a fake command runner: the real parsing, database and
stage logic run, but no subprocess is started."""

import shutil
from pathlib import Path

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.db import SessionLocal
from app.models import Deployment, ErrorEvent, Image, PipelineRun, QualityReport, TestReport
from app.services.local_pipeline import CommandResult, LocalPipelineRunner, PipelineBusyError


class FakeRunner:
    """Answers each command like the real tool would, writing report files."""

    def __init__(self, fixtures: Path, *, failing_tests=False):
        self.fixtures = fixtures
        self.failing_tests = failing_tests
        self.commands: list[list[str]] = []

    @staticmethod
    def _opt(args: list[str], prefix: str) -> str | None:
        for i, a in enumerate(args):
            if a.startswith(prefix + "="):
                return a.split("=", 1)[1]
            if a == prefix and i + 1 < len(args):
                return args[i + 1]
        return None

    def __call__(self, args, cwd, timeout, env=None):
        self.commands.append(args)
        joined = " ".join(args)
        if args[:2] == ["git", "rev-parse"] and args[-1] == "HEAD" and "--abbrev-ref" not in args:
            return CommandResult(0, "0123456789abcdef\n", 0.01)
        if "--abbrev-ref" in args:
            return CommandResult(0, "main\n", 0.01)
        if args[:2] == ["git", "log"]:
            return CommandResult(0, "Add dashboard\n", 0.01)
        if args[:2] == ["git", "status"]:
            return CommandResult(0, "", 0.01)
        if "pip" in args and "check" in args:
            return CommandResult(0, "No broken requirements found.", 0.1)
        if "ruff" in args and "check" in args:
            Path(self._opt(args, "--output-file")).write_text("[]")
            return CommandResult(0, "", 0.1)
        if "ruff" in args and "format" in args:
            return CommandResult(0, "12 files already formatted", 0.1)
        if "pytest" in args:
            junit = Path(self._opt(args, "--junitxml"))
            src = "pytest-junit.xml" if self.failing_tests else "vitest-junit.xml"
            shutil.copy(self.fixtures / src, junit)
            shutil.copy(self.fixtures / "coverage.json", Path(self._opt(args, "--cov-report").split(":", 1)[1]))
            return CommandResult(1 if self.failing_tests else 0, "pytest output", 1.0)
        if args[0].endswith("eslint"):
            shutil.copy(self.fixtures / "eslint.json", self._opt(args, "-o"))
            return CommandResult(1, "", 0.5)
        if args[0].endswith("vitest"):
            shutil.copy(self.fixtures / "vitest-junit.xml", self._opt(args, "--outputFile.junit"))
            return CommandResult(0, "", 0.5)
        if args[:2] == ["docker", "build"]:
            return CommandResult(0, "built", 2.0)
        if args[:3] == ["docker", "image", "inspect"]:
            return CommandResult(0, "sha256:deadbeef 123456789 linux/amd64", 0.1)
        raise AssertionError(f"unexpected command: {joined}")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "backend").mkdir()
    (tmp_path / "frontend" / "node_modules").mkdir(parents=True)
    return tmp_path


def make_runner(repo: Path, fake: FakeRunner, docker: bool = False) -> LocalPipelineRunner:
    settings = get_settings().model_copy(update={"repo_root": repo})
    return LocalPipelineRunner(settings, SessionLocal, runner=fake, docker_check=lambda: docker)


def test_successful_run_without_docker(repo, fixtures_dir, db, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    fake = FakeRunner(fixtures_dir)
    runner = make_runner(repo, fake, docker=False)
    run = runner.start(include_docker=True, include_frontend=True, actor="test")
    runner.wait(10)

    run = db.get(PipelineRun, run.id)
    stages = {s.key: s for s in run.stages}
    assert run.status == "completed"
    assert stages["checkout"].status == "success" and run.commit_sha == "0123456789abcdef"
    assert stages["backend-lint"].status == "success"
    assert stages["backend-test"].status == "success"
    # The ESLint fixture has one error, so the frontend lint gate fails ...
    assert stages["frontend-lint"].status == "failure"
    assert stages["frontend-test"].status == "success"
    # ... which skips the image build and deployment, exactly like CI.
    assert stages["docker-build"].status == "skipped"
    assert stages["deploy"].status == "skipped"
    assert run.conclusion == "failure"
    assert db.scalar(select(ErrorEvent).where(ErrorEvent.source == "local")) is not None
    assert {r.component for r in db.scalars(select(TestReport))} == {"backend", "frontend"}
    assert {q.tool for q in db.scalars(select(QualityReport))} == {"ruff", "eslint"}


def test_green_run_builds_images_and_records_simulated_deployment(repo, fixtures_dir, db, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    fake = FakeRunner(fixtures_dir)
    runner = make_runner(repo, fake, docker=True)
    run = runner.start(include_docker=True, include_frontend=False, actor="test")
    runner.wait(10)

    run = db.get(PipelineRun, run.id)
    stages = {s.key: s for s in run.stages}
    assert stages["frontend-lint"].status == "skipped"
    assert stages["docker-build"].status == "success"
    assert stages["publish"].status == "skipped"
    assert stages["deploy"].status == "simulated"
    assert run.conclusion == "success"
    image = db.scalar(select(Image))
    assert image.builder == "local" and image.pushed is False and image.tag == "local-0123456"
    dep = db.scalar(select(Deployment))
    assert dep.target == "simulated" and dep.status == "simulated"
    assert "nothing was deployed" in dep.message
    assert any(cmd[:2] == ["docker", "build"] for cmd in fake.commands)


def test_failed_docker_build_blocks_the_deployment(repo, fixtures_dir, db, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    fake = FakeRunner(fixtures_dir)
    original = fake.__call__

    def broken_build(args, cwd, timeout, env=None):
        if args[:2] == ["docker", "build"]:
            fake.commands.append(args)
            return CommandResult(1, "ERROR: failed to solve: base image not found", 1.0)
        return original(args, cwd, timeout, env)

    runner = make_runner(repo, fake, docker=True)
    runner.runner = broken_build
    run = runner.start(include_docker=True, include_frontend=False, actor="test")
    runner.wait(10)
    run = db.get(PipelineRun, run.id)
    stages = {s.key: s for s in run.stages}
    assert stages["docker-build"].status == "failure"
    assert "base image not found" in stages["docker-build"].log_excerpt
    assert stages["deploy"].status == "skipped"
    assert db.scalar(select(Deployment)) is None
    assert run.conclusion == "failure"


def test_failing_tests_fail_the_run(repo, fixtures_dir, db, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    runner = make_runner(repo, FakeRunner(fixtures_dir, failing_tests=True))
    run = runner.start(include_docker=False, include_frontend=False, actor="test")
    runner.wait(10)
    run = db.get(PipelineRun, run.id)
    stage = next(s for s in run.stages if s.key == "backend-test")
    assert stage.status == "failure" and "2/4 passed, 1 failed, 1 skipped" in stage.detail
    assert run.conclusion == "failure"


def test_missing_frontend_tooling_skips_frontend(repo, fixtures_dir, db, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None if name == "node" else f"/usr/bin/{name}")
    runner = make_runner(repo, FakeRunner(fixtures_dir))
    run = runner.start(include_docker=False, include_frontend=True, actor="test")
    runner.wait(10)
    run = db.get(PipelineRun, run.id)
    stages = {s.key: s for s in run.stages}
    assert "Node.js not found" in stages["dependencies"].detail
    assert stages["frontend-test"].status == "skipped"


def test_only_one_local_run_at_a_time(db):
    db.add(PipelineRun(source="local", workflow_name="x", event="manual", status="in_progress"))
    db.commit()
    runner = LocalPipelineRunner(get_settings(), SessionLocal, runner=lambda *a: None)
    with pytest.raises(PipelineBusyError):
        runner.start(include_docker=False, include_frontend=False, actor="t")


def test_trigger_endpoint_returns_409_when_busy(client, db):
    db.add(PipelineRun(source="local", workflow_name="x", event="manual", status="in_progress"))
    db.commit()
    resp = client.post("/api/v1/pipelines/local", json={"include_docker": False})
    assert resp.status_code == 409
