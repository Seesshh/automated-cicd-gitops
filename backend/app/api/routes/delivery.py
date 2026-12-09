"""Deployments, cluster state, errors and the overview."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings, get_settings
from app.db import get_db, session_scope
from app.models import ClusterSnapshot, Deployment, ErrorEvent
from app.schemas import (
    ClusterOut,
    DeploymentDetail,
    DeploymentOut,
    ErrorOut,
    ErrorUpdate,
    Page,
    SnapshotOut,
)
from app.security import require_admin
from app.services import cluster
from app.services.metrics import overview

router = APIRouter(prefix="/api/v1")


@router.get("/overview", tags=["overview"], summary="Headline figures computed from stored records")
def get_overview(db: Session = Depends(get_db), days: int = Query(default=30, ge=1, le=365)) -> dict:
    return overview(db, days)


@router.get(
    "/deployments", response_model=Page[DeploymentOut], tags=["deployments"], summary="Deployment history, newest first"
)
def list_deployments(
    db: Session = Depends(get_db),
    target: Literal["simulated", "kubernetes"] | None = None,
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=25, ge=1, le=100),
) -> Page[DeploymentOut]:
    query = select(Deployment)
    if target:
        query = query.where(Deployment.target == target)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(Deployment.created_at.desc(), Deployment.id.desc()).offset((page - 1) * per_page).limit(per_page)
    ).all()
    return Page(items=[DeploymentOut.model_validate(r) for r in rows], page=page, per_page=per_page, total=total)


@router.get("/deployments/{deployment_id}", response_model=DeploymentDetail, tags=["deployments"])
def get_deployment(deployment_id: int, db: Session = Depends(get_db)) -> DeploymentDetail:
    dep = db.scalar(select(Deployment).options(selectinload(Deployment.events)).where(Deployment.id == deployment_id))
    if dep is None:
        raise HTTPException(404, f"Deployment {deployment_id} not found")
    return DeploymentDetail.model_validate(dep)


def _cluster_out(db: Session, settings: Settings) -> ClusterOut:
    snaps = {s.kind: s for s in db.scalars(select(ClusterSnapshot)).all()}
    return ClusterOut(
        kubernetes=SnapshotOut.model_validate(snaps["kubernetes"]) if "kubernetes" in snaps else None,
        argocd=SnapshotOut.model_validate(snaps["argocd"]) if "argocd" in snaps else None,
        namespace=settings.k8s_namespace,
        argocd_app=settings.argocd_app_name,
    )


@router.get(
    "/cluster",
    response_model=ClusterOut,
    tags=["cluster"],
    summary="Latest Kubernetes and Argo CD snapshots (null until the first poll)",
)
def get_cluster(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> ClusterOut:
    return _cluster_out(db, settings)


@router.post(
    "/cluster/refresh",
    response_model=ClusterOut,
    tags=["cluster"],
    dependencies=[Depends(require_admin)],
    summary="Poll the cluster now",
)
async def refresh_cluster(settings: Settings = Depends(get_settings)) -> ClusterOut:
    def work() -> ClusterOut:
        with session_scope() as db:
            cluster.collect(db, settings)
            db.flush()
            return _cluster_out(db, settings)

    return await run_in_threadpool(work)


@router.get(
    "/errors",
    response_model=Page[ErrorOut],
    tags=["errors"],
    summary="Errors from CI, local runs, Kubernetes and Argo CD",
)
def list_errors(
    db: Session = Depends(get_db),
    source: Literal["ci", "local", "kubernetes", "argocd", "webhook", "system"] | None = None,
    status: Literal["open", "resolved"] | None = None,
    severity: Literal["error", "warning"] | None = None,
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=25, ge=1, le=100),
) -> Page[ErrorOut]:
    query = select(ErrorEvent)
    if source:
        query = query.where(ErrorEvent.source == source)
    if status:
        query = query.where(ErrorEvent.status == status)
    if severity:
        query = query.where(ErrorEvent.severity == severity)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(ErrorEvent.last_seen.desc()).offset((page - 1) * per_page).limit(per_page)).all()
    return Page(items=[ErrorOut.model_validate(r) for r in rows], page=page, per_page=per_page, total=total)


@router.patch("/errors/{error_id}", response_model=ErrorOut, tags=["errors"], dependencies=[Depends(require_admin)])
def update_error(error_id: int, body: ErrorUpdate, db: Session = Depends(get_db)) -> ErrorOut:
    err = db.get(ErrorEvent, error_id)
    if err is None:
        raise HTTPException(404, f"Error {error_id} not found")
    err.status = body.status
    db.commit()
    return ErrorOut.model_validate(err)
