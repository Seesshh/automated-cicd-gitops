"""Pydantic models for requests and responses (they also drive the OpenAPI docs)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page[T](BaseModel):
    items: list[T]
    page: int
    per_page: int
    total: int


class StageOut(ORM):
    id: int
    position: int
    key: str
    name: str
    status: str
    detail: str | None
    log_excerpt: str | None
    html_url: str | None
    started_at: datetime | None
    completed_at: datetime | None
    duration_seconds: float | None


class RunSummary(ORM):
    id: int
    source: str
    external_id: str | None
    run_number: int | None
    run_attempt: int
    workflow_name: str
    event: str
    branch: str | None
    commit_sha: str | None
    commit_message: str | None
    actor: str | None
    status: str
    conclusion: str | None
    html_url: str | None
    report_status: str
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    duration_seconds: float | None


class RunDetail(RunSummary):
    options: dict[str, Any]
    stages: list[StageOut]


class TestCaseOut(ORM):
    id: int
    suite: str
    name: str
    status: str
    duration_ms: int
    message: str | None


class TestReportOut(ORM):
    id: int
    run_id: int
    component: str
    framework: str
    total: int
    passed: int
    failed: int
    skipped: int
    errors: int
    duration_ms: int
    coverage_pct: float | None
    created_at: datetime


class TestReportDetail(TestReportOut):
    cases: list[TestCaseOut]


class QualityOut(ORM):
    id: int
    run_id: int
    component: str
    tool: str
    error_count: int
    warning_count: int
    issues: list[dict[str, Any]]
    created_at: datetime


class ImageOut(ORM):
    id: int
    run_id: int | None
    component: str
    repository: str
    tag: str
    digest: str | None
    size_bytes: int | None
    platforms: list[str]
    pushed: bool
    builder: str
    vulnerabilities: dict[str, int]
    created_at: datetime


class DeploymentEventOut(ORM):
    id: int
    source: str
    type: str
    message: str
    occurred_at: datetime


class DeploymentOut(ORM):
    id: int
    run_id: int | None
    environment: str
    target: Literal["simulated", "kubernetes"]
    status: str
    images: dict[str, str]
    gitops_revision: str | None
    message: str | None
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


class DeploymentDetail(DeploymentOut):
    events: list[DeploymentEventOut]


class ErrorOut(ORM):
    id: int
    source: str
    severity: str
    title: str
    message: str
    context: dict[str, Any]
    run_id: int | None
    occurrences: int
    status: str
    first_seen: datetime
    last_seen: datetime


class ErrorUpdate(BaseModel):
    status: Literal["open", "resolved"]


class SnapshotOut(ORM):
    kind: str
    available: bool
    data: dict[str, Any]
    error: str | None
    observed_at: datetime


class ClusterOut(BaseModel):
    kubernetes: SnapshotOut | None
    argocd: SnapshotOut | None
    namespace: str
    argocd_app: str


class LocalPipelineRequest(BaseModel):
    include_docker: bool = Field(default=True, description="Build Docker images if Docker is available.")
    include_frontend: bool = Field(default=True, description="Run ESLint and Vitest for the frontend.")


class Accepted(BaseModel):
    status: Literal["accepted"] = "accepted"
    detail: str
    run_id: int | None = None


class CollectorOut(ORM):
    name: str
    last_success_at: datetime | None
    last_error_at: datetime | None
    last_error: str | None
    details: dict[str, Any]


class SystemStatus(BaseModel):
    version: str
    git_sha: str
    environment: str
    database: str
    background_jobs: bool
    admin_token_required: bool
    local_pipeline: dict[str, Any]
    github: dict[str, Any]
    kubernetes: dict[str, Any]
    collectors: list[CollectorOut]


class VersionOut(BaseModel):
    version: str
    git_sha: str
    build_time: str
    environment: str


class WebhookResult(BaseModel):
    status: str
    detail: str
