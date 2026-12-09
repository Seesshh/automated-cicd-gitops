"""Test configuration.

Environment variables are set before the app is imported so the engine points
at a throwaway SQLite file and no integration reaches the outside world. They
also override anything in the developer's .env file.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="dashboard-tests-"))
os.environ.update(
    {
        "APP_ENV": "test",
        "DATABASE_URL": f"sqlite:///{_TMP / 'test.db'}",
        "RUN_BACKGROUND_JOBS": "false",
        "KUBERNETES_ENABLED": "false",
        "LOCAL_PIPELINE_ENABLED": "true",
        "LOCAL_PIPELINE_DOCKER": "auto",
        "GITHUB_WORKFLOW_FILE": "ci.yml",
        "K8S_NAMESPACE": "pipeline-dashboard",
        "ARGOCD_NAMESPACE": "argocd",
        "ARGOCD_APP_NAME": "pipeline-dashboard",
        "GITHUB_OWNER": "",
        "GITHUB_REPO": "",
        "GITHUB_TOKEN": "",
        "GITHUB_WEBHOOK_SECRET": "",
        "ARGOCD_WEBHOOK_TOKEN": "",
        "ADMIN_TOKEN": "",
        "SSE_MAX_SECONDS": "1.5",
        "SSE_POLL_SECONDS": "0.1",
        "SSE_KEEPALIVE_SECONDS": "0.5",
    }
)

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import BACKEND_DIR, get_settings  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    command.upgrade(cfg, "head")
    yield
    engine.dispose()


@pytest.fixture(autouse=True)
def clean_tables():
    yield
    with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def settings():
    return get_settings()


@pytest.fixture
def client():
    from app.main import app

    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES
