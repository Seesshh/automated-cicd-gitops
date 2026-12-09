"""Pipeline runs, their stages, test results, lint results and images."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.models import Image, PipelineRun, QualityReport, TestReport
from app.schemas import ImageOut, Page, QualityOut, RunDetail, RunSummary, TestReportDetail
from app.services.metrics import test_trends

router = APIRouter(prefix="/api/v1", tags=["pipelines"])


def _get_run(db: Session, run_id: int) -> PipelineRun:
    run = db.get(PipelineRun, run_id)
    if run is None:
        raise HTTPException(404, f"Run {run_id} not found")
    return run


@router.get("/runs", response_model=Page[RunSummary], summary="Build history, newest first")
def list_runs(
    db: Session = Depends(get_db),
    source: Literal["local", "github"] | None = None,
    status: Literal["queued", "in_progress", "completed"] | None = None,
    conclusion: Literal["success", "failure", "cancelled", "skipped", "timed_out"] | None = None,
    branch: str | None = Query(default=None, max_length=255),
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=25, ge=1, le=100),
) -> Page[RunSummary]:
    query = select(PipelineRun)
    if source:
        query = query.where(PipelineRun.source == source)
    if status:
        query = query.where(PipelineRun.status == status)
    if conclusion:
        query = query.where(PipelineRun.conclusion == conclusion)
    if branch:
        query = query.where(PipelineRun.branch == branch)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(
        query.order_by(PipelineRun.created_at.desc(), PipelineRun.id.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
    ).all()
    return Page(items=[RunSummary.model_validate(r) for r in items], page=page, per_page=per_page, total=total)


@router.get("/runs/{run_id}", response_model=RunDetail, summary="One run with its stages")
def get_run(run_id: int, db: Session = Depends(get_db)) -> RunDetail:
    run = db.scalar(select(PipelineRun).options(selectinload(PipelineRun.stages)).where(PipelineRun.id == run_id))
    if run is None:
        raise HTTPException(404, f"Run {run_id} not found")
    return RunDetail.model_validate(run)


@router.get("/runs/{run_id}/tests", response_model=list[TestReportDetail], summary="Test reports with cases")
def run_tests(run_id: int, db: Session = Depends(get_db)) -> list[TestReportDetail]:
    _get_run(db, run_id)
    reports = db.scalars(
        select(TestReport).options(selectinload(TestReport.cases)).where(TestReport.run_id == run_id)
    ).all()
    return [TestReportDetail.model_validate(r) for r in reports]


@router.get("/runs/{run_id}/quality", response_model=list[QualityOut], summary="Lint results")
def run_quality(run_id: int, db: Session = Depends(get_db)) -> list[QualityOut]:
    _get_run(db, run_id)
    rows = db.scalars(select(QualityReport).where(QualityReport.run_id == run_id)).all()
    return [QualityOut.model_validate(r) for r in rows]


@router.get("/runs/{run_id}/images", response_model=list[ImageOut], summary="Images built by the run")
def run_images(run_id: int, db: Session = Depends(get_db)) -> list[ImageOut]:
    _get_run(db, run_id)
    rows = db.scalars(select(Image).where(Image.run_id == run_id)).all()
    return [ImageOut.model_validate(r) for r in rows]


@router.get("/tests/trends", summary="Per-run test totals, pass rate and coverage (oldest first)")
def trends(db: Session = Depends(get_db), limit: int = Query(default=30, ge=1, le=200)) -> list[dict]:
    return test_trends(db, limit)


@router.get("/images", response_model=Page[ImageOut], summary="All recorded images, newest first")
def list_images(
    db: Session = Depends(get_db),
    component: Literal["backend", "frontend"] | None = None,
    builder: Literal["local", "ci"] | None = None,
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=25, ge=1, le=100),
) -> Page[ImageOut]:
    query = select(Image)
    if component:
        query = query.where(Image.component == component)
    if builder:
        query = query.where(Image.builder == builder)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(Image.created_at.desc()).offset((page - 1) * per_page).limit(per_page)).all()
    return Page(items=[ImageOut.model_validate(r) for r in rows], page=page, per_page=per_page, total=total)
