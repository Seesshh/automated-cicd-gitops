"""FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import OperationalError, ProgrammingError

from app.api.routes import actions, delivery, events, runs, system
from app.background import start_scheduler
from app.config import get_settings
from app.db import SessionLocal, session_scope
from app.errors import install_error_handlers
from app.logging_setup import configure_logging
from app.services.local_pipeline import LocalPipelineRunner, recover_interrupted_runs

log = logging.getLogger(__name__)

DESCRIPTION = """
API behind the CI/CD and GitOps dashboard.

* **Pipelines**: GitHub Actions runs (webhooks + polling) and local demonstration runs.
* **Tests, lint, images**: parsed from real JUnit, Ruff, ESLint and coverage reports.
* **Deployments**: Kubernetes deployments tracked through Argo CD, and clearly
  labelled *simulated* deployments from local runs.
* **Cluster**: read-only Kubernetes and Argo CD status.

Errors use `application/problem+json`. When `ADMIN_TOKEN` is set, mutating
endpoints require `Authorization: Bearer <token>`.
"""


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    try:
        with session_scope() as db:
            recovered = recover_interrupted_runs(db)
            if recovered:
                log.warning("marked %d interrupted local run(s) as cancelled", recovered)
    except (OperationalError, ProgrammingError):
        log.error("database schema missing: run `alembic upgrade head` (./backend.sh does this)")
    app.state.local_runner = LocalPipelineRunner(settings, SessionLocal) if settings.local_pipeline_enabled else None
    app.state.scheduler = start_scheduler(settings) if settings.run_background_jobs else None
    log.info(
        "backend ready: env=%s db=%s background_jobs=%s",
        settings.app_env,
        "sqlite" if settings.is_sqlite else "postgresql",
        bool(app.state.scheduler),
    )
    yield
    if app.state.scheduler:
        app.state.scheduler.stop()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="Pipeline Dashboard API",
        version=settings.app_version,
        description=DESCRIPTION,
        lifespan=lifespan,
    )
    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_methods=["GET", "POST", "PATCH"],
            allow_headers=["Authorization", "Content-Type", "Last-Event-ID"],
        )
    install_error_handlers(app)
    for module in (system, runs, delivery, actions, events):
        app.include_router(module.router)
    return app


app = create_app()
