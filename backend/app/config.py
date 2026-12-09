"""Application settings.

Every setting comes from an environment variable (or the project-root `.env`
file). Nothing secret has a default; features whose credentials are missing
switch themselves off and say so on the System page.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
DEFAULT_SQLITE_PATH = BACKEND_DIR / "data" / "dashboard.db"

TriState = Literal["auto", "true", "false"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # The root .env is shared with docker compose; backend/.env may override.
        env_file=(PROJECT_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- general -------------------------------------------------------
    app_env: Literal["local", "compose", "minikube", "production", "test"] = "local"
    log_level: str = "INFO"
    project_name: str = "pipeline-dashboard"
    app_version: str = "0.1.0"
    app_git_sha: str = "unknown"
    app_build_time: str = "unknown"

    # --- database ------------------------------------------------------
    # SQLite is the zero-configuration default for ./backend.sh. Docker Compose
    # and Kubernetes use PostgreSQL through the same variable.
    database_url: str = Field(default=f"sqlite:///{DEFAULT_SQLITE_PATH}")

    # --- HTTP ----------------------------------------------------------
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    admin_token: str = ""  # when set, every mutating endpoint requires it
    sse_poll_seconds: float = 1.5
    sse_keepalive_seconds: float = 15.0
    sse_max_seconds: float = 0.0  # 0 = stream forever (tests set a limit)

    # --- background jobs -----------------------------------------------
    run_background_jobs: bool = True
    retention_ui_events_hours: int = 24
    retention_webhook_days: int = 14

    # --- local demonstration pipeline ----------------------------------
    local_pipeline_enabled: bool = True
    local_pipeline_docker: TriState = "auto"
    repo_root: Path = PROJECT_ROOT

    # --- GitHub ----------------------------------------------------------
    github_api_url: str = "https://api.github.com"
    github_owner: str = ""
    github_repo: str = ""
    github_workflow_file: str = "ci.yml"
    github_token: str = ""
    github_webhook_secret: str = ""
    github_poll_seconds: int = 30
    github_report_artifact: str = "pipeline-report"

    # --- Kubernetes / Argo CD ------------------------------------------
    kubernetes_enabled: TriState = "auto"
    k8s_namespace: str = "pipeline-dashboard"
    argocd_namespace: str = "argocd"
    argocd_app_name: str = "pipeline-dashboard"
    argocd_webhook_token: str = ""
    cluster_poll_seconds: int = 15

    @field_validator("database_url")
    @classmethod
    def _normalise_db_url(cls, value: str) -> str:
        # Accept the URLs people usually paste and pick the psycopg 3 driver.
        if value.startswith("postgres://"):
            value = "postgresql://" + value[len("postgres://") :]
        if value.startswith("postgresql://"):
            value = "postgresql+psycopg://" + value[len("postgresql://") :]
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def github_configured(self) -> bool:
        return bool(self.github_owner and self.github_repo)

    @property
    def github_api_enabled(self) -> bool:
        return self.github_configured and bool(self.github_token)

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()
