"""Health probes, version and system status."""

from __future__ import annotations

import shutil

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.models import CollectorState
from app.schemas import CollectorOut, SystemStatus, VersionOut

router = APIRouter()


@router.get("/healthz/live", tags=["health"], summary="Liveness: the process is up")
def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/healthz/ready", tags=["health"], summary="Readiness: database reachable and migrated")
def ready(db: Session = Depends(get_db)) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
        if not inspect(db.get_bind()).has_table("alembic_version"):
            raise HTTPException(503, "Database schema not migrated; run `alembic upgrade head`.")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, f"Database unavailable: {exc.__class__.__name__}") from exc
    return {"status": "ready"}


@router.get("/api/v1/version", response_model=VersionOut, tags=["system"])
def version(settings: Settings = Depends(get_settings)) -> VersionOut:
    return VersionOut(
        version=settings.app_version,
        git_sha=settings.app_git_sha,
        build_time=settings.app_build_time,
        environment=settings.app_env,
    )


@router.get(
    "/api/v1/system/status",
    response_model=SystemStatus,
    tags=["system"],
    summary="Which integrations are configured and how the collectors are doing",
)
def system_status(
    request: Request, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)
) -> SystemStatus:
    collectors = db.scalars(select(CollectorState).order_by(CollectorState.name)).all()
    scheduler = getattr(request.app.state, "scheduler", None)
    return SystemStatus(
        version=settings.app_version,
        git_sha=settings.app_git_sha,
        environment=settings.app_env,
        database="sqlite" if settings.is_sqlite else "postgresql",
        background_jobs=bool(scheduler and scheduler.jobs),
        admin_token_required=bool(settings.admin_token),
        local_pipeline={
            "enabled": settings.local_pipeline_enabled,
            "docker_cli_found": shutil.which("docker") is not None,
            "node_found": shutil.which("node") is not None,
            "frontend_dependencies_installed": (settings.repo_root / "frontend" / "node_modules").is_dir(),
        },
        github={
            "repository": f"{settings.github_owner}/{settings.github_repo}" if settings.github_configured else None,
            "workflow_file": settings.github_workflow_file,
            "token_configured": bool(settings.github_token),
            "webhook_secret_configured": bool(settings.github_webhook_secret),
            "polling": settings.github_api_enabled and settings.run_background_jobs,
        },
        kubernetes={
            "mode": settings.kubernetes_enabled,
            "namespace": settings.k8s_namespace,
            "argocd_namespace": settings.argocd_namespace,
            "argocd_app": settings.argocd_app_name,
            "argocd_webhook_configured": bool(settings.argocd_webhook_token),
        },
        collectors=[CollectorOut.model_validate(c) for c in collectors],
    )
