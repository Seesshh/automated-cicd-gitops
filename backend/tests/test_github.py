import hashlib
import hmac
import io
import json
import zipfile
from pathlib import Path

import httpx
from sqlalchemy import select

from app.config import get_settings
from app.models import Deployment, ErrorEvent, PipelineRun, TestReport
from app.services.github import GitHubClient, sync_github, upsert_run

OWNER, REPO = "example", "pipeline-dashboard"


def run_payload(run_id=101, status="completed", conclusion="success", attempt=1):
    return {
        "id": run_id,
        "name": "ci",
        "path": ".github/workflows/ci.yml",
        "run_number": 7,
        "run_attempt": attempt,
        "event": "push",
        "head_branch": "main",
        "head_sha": "abc1234def",
        "head_commit": {"message": "Add HPA"},
        "actor": {"login": "dev"},
        "status": status,
        "conclusion": conclusion if status == "completed" else None,
        "html_url": f"https://github.com/{OWNER}/{REPO}/actions/runs/{run_id}",
        "created_at": "2026-11-06T10:00:00Z",
        "run_started_at": "2026-11-06T10:00:05Z",
        "updated_at": "2026-11-06T10:06:00Z",
    }


def job_payload(job_id, name, conclusion="success", run_id=101):
    return {
        "id": job_id,
        "run_id": run_id,
        "name": name,
        "status": "completed",
        "conclusion": conclusion,
        "started_at": "2026-11-06T10:01:00Z",
        "completed_at": "2026-11-06T10:02:00Z",
        "html_url": f"https://github.com/x/job/{job_id}",
        "steps": [{"name": "Run tests", "conclusion": conclusion}],
    }


def report_zip(fixtures_dir: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for f in (fixtures_dir / "report").rglob("*"):
            if f.is_file():
                zf.write(f, f.relative_to(fixtures_dir / "report"))
    return buf.getvalue()


class FakeGitHub:
    """Minimal GitHub REST API served through httpx.MockTransport."""

    def __init__(self, fixtures_dir: Path, *, failing_job=False):
        self.calls: list[str] = []
        self.zip = report_zip(fixtures_dir)
        self.failing_job = failing_job

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(path)
        base = f"/repos/{OWNER}/{REPO}/actions"
        if path == f"{base}/workflows/ci.yml/runs":
            if request.headers.get("if-none-match") == '"v1"':
                return httpx.Response(304)
            conclusion = "failure" if self.failing_job else "success"
            return httpx.Response(
                200,
                json={"workflow_runs": [run_payload(conclusion=conclusion)]},
                headers={"etag": '"v1"', "x-ratelimit-remaining": "4999"},
            )
        if path == f"{base}/runs/101/jobs":
            jobs = [
                job_payload(1, "backend-test", "failure" if self.failing_job else "success"),
                job_payload(2, "frontend-test"),
            ]
            return httpx.Response(200, json={"jobs": jobs})
        if path == f"{base}/runs/101/artifacts":
            return httpx.Response(
                200,
                json={
                    "artifacts": [
                        {
                            "name": "pipeline-report",
                            "expired": False,
                            "archive_download_url": f"https://api.github.com{base}/artifacts/5/zip",
                        }
                    ]
                },
            )
        if path == f"{base}/artifacts/5/zip":
            # GitHub redirects downloads to blob storage; follow_redirects handles it.
            return httpx.Response(302, headers={"location": "https://blob.example/report.zip"})
        if request.url.host == "blob.example":
            assert "authorization" not in request.headers  # token must not leak to storage
            return httpx.Response(200, content=self.zip)
        if path == f"{base}/jobs/1/logs":
            return httpx.Response(
                200,
                text=(
                    "2026-11-06T10:01:00.0Z step 1\n"
                    "2026-11-06T10:01:01.0Z ##[error]Process completed with exit code 1.\n"
                ),
            )
        return httpx.Response(404, json={"message": "Not Found"})


def configured_settings():
    return get_settings().model_copy(update={"github_owner": OWNER, "github_repo": REPO, "github_token": "t0ken"})


def test_sync_ingests_runs_jobs_and_report(db, fixtures_dir):
    fake = FakeGitHub(fixtures_dir)
    settings = configured_settings()
    client = GitHubClient(settings, transport=httpx.MockTransport(fake.handler))
    result = sync_github(db, client, settings)
    db.commit()

    assert result == {"processed": 1, "not_modified": False}
    run = db.scalar(select(PipelineRun))
    assert run.conclusion == "success" and run.run_number == 7 and run.commit_message == "Add HPA"
    assert [s.key for s in run.stages] == ["backend-test", "frontend-test"]
    assert run.report_status == "ingested"
    assert db.scalar(select(TestReport).where(TestReport.component == "backend")).failed == 1
    assert db.scalar(select(Deployment)).gitops_revision == "feedc0ffee1234567890"

    # Second poll: GitHub answers 304 and nothing is fetched again.
    calls_before = len(fake.calls)
    assert sync_github(db, client, settings)["not_modified"] is True
    assert len(fake.calls) == calls_before + 1


def test_failed_job_logs_become_error_events(db, fixtures_dir):
    fake = FakeGitHub(fixtures_dir, failing_job=True)
    settings = configured_settings()
    client = GitHubClient(settings, transport=httpx.MockTransport(fake.handler))
    sync_github(db, client, settings)
    db.commit()
    run = db.scalar(select(PipelineRun))
    failed = next(s for s in run.stages if s.key == "backend-test")
    assert "##[error]Process completed" in failed.log_excerpt
    err = db.scalar(select(ErrorEvent))
    assert err.source == "ci" and "backend-test" in err.title


def test_upsert_is_idempotent_and_tracks_reruns(db):
    run, changed = upsert_run(db, run_payload(status="in_progress"))
    assert changed and run.status == "in_progress"
    _, changed = upsert_run(db, run_payload(status="in_progress"))
    assert not changed
    run, changed = upsert_run(db, run_payload(status="completed", conclusion="failure"))
    assert changed and run.report_status == "pending"
    run, _ = upsert_run(db, run_payload(status="in_progress", attempt=2))
    assert run.run_attempt == 2 and run.conclusion is None
    assert len(db.scalars(select(PipelineRun)).all()) == 1


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_webhook_requires_secret_and_valid_signature(client):
    from app.main import app

    body = json.dumps({"action": "completed", "workflow_run": run_payload()}).encode()
    headers = {"X-GitHub-Event": "workflow_run", "X-GitHub-Delivery": "d-1", "Content-Type": "application/json"}
    assert client.post("/api/v1/webhooks/github", content=body, headers=headers).status_code == 503

    settings = get_settings().model_copy(
        update={"github_webhook_secret": "whsec", "github_owner": OWNER, "github_repo": REPO}
    )
    app.dependency_overrides[get_settings] = lambda: settings
    bad = {**headers, "X-Hub-Signature-256": sign("wrong", body)}
    assert client.post("/api/v1/webhooks/github", content=body, headers=bad).status_code == 401

    good = {**headers, "X-Hub-Signature-256": sign("whsec", body)}
    resp = client.post("/api/v1/webhooks/github", content=body, headers=good)
    assert resp.status_code == 200 and resp.json()["detail"] == "processed"
    runs = client.get("/api/v1/runs").json()
    assert runs["total"] == 1 and runs["items"][0]["source"] == "github"

    # GitHub retries deliveries; the same delivery ID is applied only once.
    again = client.post("/api/v1/webhooks/github", content=body, headers=good)
    assert again.json()["status"] == "duplicate"

    ping = json.dumps({"zen": "hi"}).encode()
    ping_headers = {"X-GitHub-Event": "ping", "X-GitHub-Delivery": "d-2", "X-Hub-Signature-256": sign("whsec", ping)}
    assert client.post("/api/v1/webhooks/github", content=ping, headers=ping_headers).json()["detail"] == "pong"


def test_workflow_job_webhook_updates_stage(client):
    from app.main import app

    settings = get_settings().model_copy(
        update={"github_webhook_secret": "whsec", "github_owner": OWNER, "github_repo": REPO}
    )
    app.dependency_overrides[get_settings] = lambda: settings
    run_body = json.dumps({"workflow_run": run_payload(status="in_progress")}).encode()
    client.post(
        "/api/v1/webhooks/github",
        content=run_body,
        headers={
            "X-GitHub-Event": "workflow_run",
            "X-GitHub-Delivery": "r1",
            "X-Hub-Signature-256": sign("whsec", run_body),
        },
    )
    job_body = json.dumps({"workflow_job": job_payload(9, "backend-lint", "failure")}).encode()
    resp = client.post(
        "/api/v1/webhooks/github",
        content=job_body,
        headers={
            "X-GitHub-Event": "workflow_job",
            "X-GitHub-Delivery": "j1",
            "X-Hub-Signature-256": sign("whsec", job_body),
        },
    )
    assert resp.status_code == 200
    run_id = client.get("/api/v1/runs").json()["items"][0]["id"]
    stages = client.get(f"/api/v1/runs/{run_id}").json()["stages"]
    assert stages[0]["key"] == "backend-lint" and stages[0]["status"] == "failure"
