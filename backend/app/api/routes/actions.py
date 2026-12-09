"""Actions: trigger the local pipeline, sync GitHub now, and receive webhooks."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.config import Settings, get_settings
from app.db import session_scope
from app.events import record_error
from app.models import WebhookDelivery
from app.schemas import Accepted, LocalPipelineRequest, WebhookResult
from app.security import bearer_matches, require_admin, verify_github_signature
from app.services import cluster
from app.services.github import GitHubClient, GitHubError, handle_workflow_webhook, sync_github
from app.services.local_pipeline import PipelineBusyError

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1")

MAX_WEBHOOK_BYTES = 5 * 1024 * 1024


@router.post(
    "/pipelines/local",
    response_model=Accepted,
    status_code=202,
    tags=["pipelines"],
    dependencies=[Depends(require_admin)],
    summary="Run the local demonstration pipeline (real lint, tests and Docker build)",
    responses={
        409: {"description": "A local run is already in progress"},
        503: {"description": "Local pipeline disabled in this environment"},
    },
)
def trigger_local_pipeline(
    body: LocalPipelineRequest, request: Request, settings: Settings = Depends(get_settings)
) -> Accepted:
    runner = getattr(request.app.state, "local_runner", None)
    if not settings.local_pipeline_enabled or runner is None:
        raise HTTPException(503, "The local demonstration pipeline is disabled here (LOCAL_PIPELINE_ENABLED=false).")
    try:
        run = runner.start(
            include_docker=body.include_docker, include_frontend=body.include_frontend, actor="dashboard"
        )
    except PipelineBusyError as exc:
        raise HTTPException(409, str(exc)) from exc
    return Accepted(detail=f"Local pipeline run #{run.id} started.", run_id=run.id)


def _sync_now(settings: Settings) -> None:
    client = GitHubClient(settings)
    try:
        with session_scope() as db:
            try:
                sync_github(db, client, settings)
            except GitHubError as exc:
                record_error(db, source="system", title="GitHub sync failed", message=str(exc), key="github-sync")
    finally:
        client.close()


@router.post(
    "/github/sync",
    response_model=Accepted,
    status_code=202,
    tags=["pipelines"],
    dependencies=[Depends(require_admin)],
    summary="Fetch the latest GitHub Actions runs now",
)
def github_sync(background: BackgroundTasks, settings: Settings = Depends(get_settings)) -> Accepted:
    if not settings.github_api_enabled:
        raise HTTPException(503, "GitHub API access is not configured: set GITHUB_OWNER, GITHUB_REPO and GITHUB_TOKEN.")
    background.add_task(_sync_now, settings)
    return Accepted(detail="GitHub sync started.")


async def _read_body(request: Request) -> bytes:
    if int(request.headers.get("content-length") or 0) > MAX_WEBHOOK_BYTES:
        raise HTTPException(413, "Webhook body exceeds 5 MiB.")
    body = await request.body()
    if len(body) > MAX_WEBHOOK_BYTES:
        raise HTTPException(413, "Webhook body exceeds 5 MiB.")
    return body


def _record_delivery(source: str, delivery_id: str, event: str, action: str | None) -> bool:
    """Store the delivery; False if it was already processed (GitHub retries)."""
    with session_scope() as db:
        if db.scalar(
            select(WebhookDelivery).where(WebhookDelivery.source == source, WebhookDelivery.delivery_id == delivery_id)
        ):
            return False
        db.add(WebhookDelivery(source=source, delivery_id=delivery_id, event=event, action=action))
        try:
            db.flush()
        except IntegrityError:
            return False
    return True


def _finish_delivery(source: str, delivery_id: str, status: str, error: str | None = None) -> None:
    with session_scope() as db:
        row = db.scalar(
            select(WebhookDelivery).where(WebhookDelivery.source == source, WebhookDelivery.delivery_id == delivery_id)
        )
        if row:
            row.status, row.error = status, error


@router.post(
    "/webhooks/github",
    response_model=WebhookResult,
    tags=["webhooks"],
    summary="GitHub webhook receiver (workflow_run, workflow_job, ping)",
    responses={401: {"description": "Bad or missing signature"}, 503: {"description": "Secret not configured"}},
)
async def github_webhook(
    request: Request,
    x_github_event: str = Header(..., max_length=50),
    x_github_delivery: str = Header(..., max_length=100),
    x_hub_signature_256: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> WebhookResult:
    if not settings.github_webhook_secret:
        raise HTTPException(503, "GITHUB_WEBHOOK_SECRET is not set, so webhooks cannot be verified.")
    body = await _read_body(request)
    if not verify_github_signature(settings.github_webhook_secret, body, x_hub_signature_256):
        raise HTTPException(401, "Invalid webhook signature.")
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise HTTPException(400, "Webhook body is not JSON.") from exc
    if x_github_event == "ping":
        return WebhookResult(status="ok", detail="pong")
    if x_github_event not in {"workflow_run", "workflow_job"}:
        return WebhookResult(status="ignored", detail=f"event {x_github_event} is not used")
    if not _record_delivery("github", x_github_delivery, x_github_event, payload.get("action")):
        return WebhookResult(status="duplicate", detail="delivery already processed")

    def apply() -> str:
        client = GitHubClient(settings) if settings.github_api_enabled else None
        try:
            with session_scope() as db:
                return handle_workflow_webhook(db, x_github_event, payload, client, settings)
        finally:
            if client:
                client.close()

    try:
        outcome = await run_in_threadpool(apply)
    except (GitHubError, KeyError, ValueError) as exc:
        _finish_delivery("github", x_github_delivery, "error", str(exc))
        with session_scope() as db:
            record_error(
                db,
                source="webhook",
                title=f"GitHub {x_github_event} webhook failed",
                message=str(exc),
                key=f"webhook:{x_github_event}",
            )
        raise HTTPException(400, f"Webhook could not be applied: {exc}") from exc
    _finish_delivery("github", x_github_delivery, "processed" if outcome == "processed" else "ignored")
    return WebhookResult(status="ok", detail=outcome)


@router.post(
    "/webhooks/argocd",
    response_model=WebhookResult,
    tags=["webhooks"],
    summary="Argo CD Notifications receiver; triggers an immediate cluster refresh",
)
async def argocd_webhook(
    request: Request,
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> WebhookResult:
    if not settings.argocd_webhook_token:
        raise HTTPException(503, "ARGOCD_WEBHOOK_TOKEN is not set.")
    if not bearer_matches(settings.argocd_webhook_token, authorization):
        raise HTTPException(401, "Invalid Argo CD webhook token.")
    body = await _read_body(request)
    try:
        payload = json.loads(body or b"{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(400, "Webhook body is not JSON.") from exc

    def refresh() -> None:
        with session_scope() as db:
            cluster.collect(db, settings)

    await run_in_threadpool(refresh)
    return WebhookResult(status="ok", detail=f"refreshed after {payload.get('phase') or 'notification'}")
