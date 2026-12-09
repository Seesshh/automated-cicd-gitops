"""GitHub Actions integration: REST client, run/job sync, report ingestion and
webhook handling.

Polling and webhooks share the same upsert functions, so a webhook that arrives
twice, late or out of order cannot leave the data in a different state from a
poll.
"""

from __future__ import annotations

import io
import logging
import re
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import utcnow
from app.events import emit, record_error
from app.models import PipelineRun, PipelineStage
from app.services import collector_state
from app.services.parsers import ReportError
from app.services.reports import ingest_report_dir

log = logging.getLogger(__name__)

COLLECTOR = "github"
MAX_ARTIFACT_BYTES = 50 * 1024 * 1024
REPORT_MISSING_AFTER = timedelta(minutes=10)
LOG_TAIL_LINES = 60


class GitHubError(RuntimeError):
    pass


@dataclass
class ApiResponse:
    status: int
    data: Any
    etag: str | None


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class GitHubClient:
    """Thin GitHub REST client. `transport` lets tests inject httpx.MockTransport."""

    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        if not settings.github_configured:
            raise GitHubError("GITHUB_OWNER and GITHUB_REPO are not set")
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "pipeline-dashboard",
        }
        if settings.github_token:
            headers["Authorization"] = f"Bearer {settings.github_token}"
        self.repo_path = f"/repos/{settings.github_owner}/{settings.github_repo}"
        self.workflow_file = settings.github_workflow_file
        self.rate_limit_remaining: int | None = None
        # httpx drops the Authorization header on cross-host redirects, which is
        # exactly what artefact and log downloads (redirect to blob storage) need.
        self._http = httpx.Client(
            base_url=settings.github_api_url,
            headers=headers,
            timeout=httpx.Timeout(20.0),
            follow_redirects=True,
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def _get(self, path: str, *, params: dict | None = None, etag: str | None = None) -> httpx.Response:
        headers = {"If-None-Match": etag} if etag else None
        try:
            resp = self._http.get(path, params=params, headers=headers)
        except httpx.HTTPError as exc:
            raise GitHubError(f"GitHub request failed: {exc}") from exc
        remaining = resp.headers.get("x-ratelimit-remaining")
        if remaining is not None and remaining.isdigit():
            self.rate_limit_remaining = int(remaining)
        if resp.status_code == 304:
            return resp
        if resp.status_code == 401:
            raise GitHubError("GitHub rejected the token (401). Check GITHUB_TOKEN.")
        if resp.status_code == 403 and self.rate_limit_remaining == 0:
            raise GitHubError("GitHub rate limit exhausted; will retry later.")
        if resp.status_code == 404:
            raise GitHubError(f"GitHub returned 404 for {path}. Check owner, repo and workflow file.")
        if resp.status_code >= 400:
            raise GitHubError(f"GitHub returned {resp.status_code} for {path}")
        return resp

    def get_json(self, path: str, *, params: dict | None = None, etag: str | None = None) -> ApiResponse:
        resp = self._get(path, params=params, etag=etag)
        if resp.status_code == 304:
            return ApiResponse(304, None, etag)
        return ApiResponse(resp.status_code, resp.json(), resp.headers.get("etag"))

    def list_runs(self, etag: str | None, per_page: int = 20) -> ApiResponse:
        return self.get_json(
            f"{self.repo_path}/actions/workflows/{self.workflow_file}/runs",
            params={"per_page": per_page},
            etag=etag,
        )

    def get_run(self, run_id: str) -> dict[str, Any]:
        return self.get_json(f"{self.repo_path}/actions/runs/{run_id}").data

    def list_jobs(self, run_id: str) -> list[dict[str, Any]]:
        data = self.get_json(f"{self.repo_path}/actions/runs/{run_id}/jobs", params={"per_page": 100}).data
        return list(data.get("jobs", []))

    def list_artifacts(self, run_id: str) -> list[dict[str, Any]]:
        data = self.get_json(f"{self.repo_path}/actions/runs/{run_id}/artifacts", params={"per_page": 100}).data
        return list(data.get("artifacts", []))

    def download(self, url: str) -> bytes:
        resp = self._get(url)
        if len(resp.content) > MAX_ARTIFACT_BYTES:
            raise GitHubError("artefact larger than the 50 MiB limit")
        return resp.content

    def job_logs(self, job_id: str) -> str:
        resp = self._get(f"{self.repo_path}/actions/jobs/{job_id}/logs")
        return resp.text


# --------------------------------------------------------------------------
# Upserts shared by polling and webhooks
# --------------------------------------------------------------------------

JOB_STATUS = {"queued": "pending", "waiting": "pending", "pending": "pending", "requested": "pending"}
CONCLUSION_TO_STAGE = {
    "success": "success",
    "failure": "failure",
    "timed_out": "failure",
    "startup_failure": "failure",
    "cancelled": "cancelled",
    "skipped": "skipped",
    "neutral": "success",
    "action_required": "pending",
}


def upsert_run(db: Session, data: dict[str, Any]) -> tuple[PipelineRun, bool]:
    """Insert or update a run from a GitHub `workflow_run` object.

    Returns the run and whether anything visible changed.
    """
    external_id = str(data["id"])
    run = db.scalar(select(PipelineRun).where(PipelineRun.source == "github", PipelineRun.external_id == external_id))
    created = run is None
    if run is None:
        run = PipelineRun(source="github", external_id=external_id, options={})
        db.add(run)

    status = data.get("status") or "queued"
    status = (
        status
        if status in {"queued", "in_progress", "completed"}
        else ("queued" if status in {"requested", "waiting", "pending"} else status)
    )
    before = (run.status, run.conclusion, run.run_attempt)
    run.run_number = data.get("run_number")
    run.run_attempt = int(data.get("run_attempt") or 1)
    run.workflow_name = str(data.get("name") or data.get("display_title") or "CI")[:200]
    run.event = str(data.get("event") or "push")[:50]
    run.branch = data.get("head_branch")
    run.commit_sha = data.get("head_sha")
    head_commit = data.get("head_commit") or {}
    run.commit_message = (head_commit.get("message") or data.get("display_title") or "")[:2000]
    run.actor = ((data.get("triggering_actor") or data.get("actor")) or {}).get("login")
    run.status = status
    run.conclusion = data.get("conclusion") if status == "completed" else None
    run.html_url = data.get("html_url")
    run.created_at = parse_ts(data.get("created_at")) or run.created_at or utcnow()
    run.started_at = parse_ts(data.get("run_started_at")) or run.created_at
    run.completed_at = parse_ts(data.get("updated_at")) if status == "completed" else None
    if status == "completed" and run.report_status in (None, "none"):
        run.report_status = "pending"
    if before[2] != run.run_attempt and not created:
        run.report_status = "pending" if status == "completed" else "none"

    changed = created or before != (run.status, run.conclusion, run.run_attempt)
    db.flush()
    if changed:
        emit(db, "run.updated", run.id)
    return run, changed


def upsert_stage_from_job(db: Session, run: PipelineRun, job: dict[str, Any]) -> PipelineStage:
    external_id = str(job["id"])
    name = str(job.get("name") or "job")[:200]
    stage = db.scalar(select(PipelineStage).where(PipelineStage.run_id == run.id, PipelineStage.key == name))
    if stage is None:
        position = len(run.stages)
        stage = PipelineStage(run_id=run.id, key=name, name=name, position=position)
        db.add(stage)
        run.stages.append(stage)
    if stage.external_id != external_id:
        stage.log_excerpt = None  # a re-run job: forget the old log
    stage.external_id = external_id
    stage.html_url = job.get("html_url")
    raw_status = job.get("status") or "queued"
    if raw_status == "completed":
        stage.status = CONCLUSION_TO_STAGE.get(job.get("conclusion") or "", "failure")
    elif raw_status == "in_progress":
        stage.status = "in_progress"
    else:
        stage.status = JOB_STATUS.get(raw_status, "pending")
    stage.started_at = parse_ts(job.get("started_at"))
    stage.completed_at = parse_ts(job.get("completed_at"))
    steps = job.get("steps") or []
    failed_steps = [s.get("name") for s in steps if s.get("conclusion") == "failure"]
    stage.detail = f"Failed step: {', '.join(failed_steps)}" if failed_steps else f"{len(steps)} steps"
    db.flush()
    return stage


def _error_lines(log_text: str) -> str:
    lines = log_text.splitlines()
    marked = [ln for ln in lines if "##[error]" in ln]
    tail = lines[-LOG_TAIL_LINES:]
    timestamp = re.compile(r"^\d{4}-\d{2}-\d{2}T[\d:.]+Z ")
    parts = ([*marked[-20:], "…", *tail]) if marked else tail
    return "\n".join(timestamp.sub("", ln) for ln in parts)[-6000:]


def fetch_failed_logs(db: Session, client: GitHubClient, run: PipelineRun) -> int:
    fetched = 0
    for stage in run.stages:
        if stage.status != "failure" or stage.log_excerpt or not stage.external_id:
            continue
        try:
            excerpt = _error_lines(client.job_logs(stage.external_id))
        except GitHubError as exc:
            excerpt = f"(log unavailable: {exc})"
        stage.log_excerpt = excerpt
        record_error(
            db,
            source="ci",
            title=f"CI job failed: {stage.name}",
            message=excerpt,
            run_id=run.id,
            key=f"{run.external_id}:{stage.name}",
            context={"run": run.run_number, "job": stage.name, "url": stage.html_url},
        )
        fetched += 1
    return fetched


def _safe_extract(archive: bytes, dest: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        total = 0
        for member in zf.infolist():
            target = (dest / member.filename).resolve()
            if not str(target).startswith(str(dest.resolve())):
                raise ReportError(f"unsafe path in artefact: {member.filename}")
            total += member.file_size
            if total > MAX_ARTIFACT_BYTES:
                raise ReportError("artefact expands beyond the 50 MiB limit")
        zf.extractall(dest)


def ingest_run_report(db: Session, client: GitHubClient, run: PipelineRun, artifact_name: str) -> str:
    """Download and ingest the run's report artefact. Returns the new report_status."""
    artifacts = [a for a in client.list_artifacts(run.external_id) if a.get("name") == artifact_name]
    if not artifacts:
        finished = run.completed_at or utcnow()
        if utcnow() - finished > REPORT_MISSING_AFTER:
            run.report_status = "missing"
        return run.report_status
    artifact = artifacts[0]
    if artifact.get("expired"):
        run.report_status = "missing"
        return run.report_status
    archive = client.download(artifact["archive_download_url"])
    with tempfile.TemporaryDirectory(prefix="pipeline-report-") as tmp:
        root = Path(tmp)
        _safe_extract(archive, root)
        # upload-artifact stores the folder's contents at the archive root.
        if not (root / "manifest.json").exists() and (root / "pipeline-report").is_dir():
            root = root / "pipeline-report"
        try:
            ingest_report_dir(db, run, root)
        except ReportError as exc:
            run.report_status = "error"
            record_error(
                db,
                source="ci",
                title="Pipeline report could not be read",
                message=str(exc),
                run_id=run.id,
                key=f"report:{run.external_id}",
            )
    return run.report_status


def process_run(db: Session, client: GitHubClient | None, data: dict[str, Any], artifact_name: str) -> PipelineRun:
    """Upsert one run and, when the API is available, its jobs, logs and report."""
    run, changed = upsert_run(db, data)
    if client is None:
        return run
    if changed or run.status != "completed" or not run.stages:
        for job in client.list_jobs(run.external_id):
            upsert_stage_from_job(db, run, job)
        emit(db, "run.updated", run.id)
    if run.status == "completed":
        fetch_failed_logs(db, client, run)
        if run.report_status == "pending":
            ingest_run_report(db, client, run, artifact_name)
    return run


def sync_github(db: Session, client: GitHubClient, settings: Settings) -> dict[str, Any]:
    """One polling pass. Cheap when nothing changed: the run list returns 304."""
    state = collector_state.get_state(db, COLLECTOR)
    resp = client.list_runs(state.etag)
    processed = 0
    if resp.status != 304:
        state.etag = resp.etag
        for data in resp.data.get("workflow_runs", []):
            process_run(db, client, data, settings.github_report_artifact)
            processed += 1
    # Runs we still consider active, or whose report has not arrived yet.
    listed = set()
    if resp.status != 304:
        listed = {str(r["id"]) for r in resp.data.get("workflow_runs", [])}
    stale = db.scalars(
        select(PipelineRun).where(
            PipelineRun.source == "github",
            (PipelineRun.status != "completed") | (PipelineRun.report_status == "pending"),
        )
    ).all()
    for run in stale:
        if run.external_id in listed:
            continue
        process_run(db, client, client.get_run(run.external_id), settings.github_report_artifact)
        processed += 1
    collector_state.mark_success(
        db,
        COLLECTOR,
        rate_limit_remaining=client.rate_limit_remaining,
        last_status=resp.status,
    )
    if processed:
        emit(db, "system.updated")
    return {"processed": processed, "not_modified": resp.status == 304}


def handle_workflow_webhook(
    db: Session,
    event: str,
    payload: dict[str, Any],
    client: GitHubClient | None,
    settings: Settings,
) -> str:
    """Apply a `workflow_run` or `workflow_job` webhook. Returns a short outcome."""
    if event == "workflow_run":
        run_data = payload.get("workflow_run") or {}
        workflow_path = str(run_data.get("path") or "")
        if workflow_path and not workflow_path.endswith(settings.github_workflow_file):
            return "ignored: other workflow"
        process_run(db, client, run_data, settings.github_report_artifact)
        return "processed"
    if event == "workflow_job":
        job = payload.get("workflow_job") or {}
        run = db.scalar(
            select(PipelineRun).where(
                PipelineRun.source == "github",
                PipelineRun.external_id == str(job.get("run_id")),
            )
        )
        if run is None:
            if client is None:
                return "ignored: run not seen yet"
            run = process_run(db, client, client.get_run(str(job.get("run_id"))), settings.github_report_artifact)
        upsert_stage_from_job(db, run, job)
        emit(db, "run.updated", run.id)
        return "processed"
    return "ignored"
