"""Background jobs: GitHub polling, cluster polling and retention.

In local mode they run inside the API process. In Kubernetes they run in the
separate `backend-worker` Deployment (`python -m app.worker`) so that scaling
the API out never duplicates polling.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import delete

from app.config import Settings
from app.db import session_scope, utcnow
from app.models import UIEvent, WebhookDelivery
from app.services import cluster, collector_state
from app.services.github import GitHubClient, GitHubError, sync_github

log = logging.getLogger(__name__)


def github_job(settings: Settings) -> None:
    client = GitHubClient(settings)
    try:
        with session_scope() as db:
            try:
                sync_github(db, client, settings)
            except GitHubError as exc:
                log.warning("GitHub sync failed: %s", exc)
                collector_state.mark_error(db, "github", str(exc))
    finally:
        client.close()


def cluster_job(settings: Settings) -> None:
    with session_scope() as db:
        result = cluster.collect(db, settings)
        if result.get("available"):
            collector_state.mark_success(db, "cluster", argocd=result.get("argocd"))
        else:
            collector_state.mark_error(db, "cluster", str(result.get("error") or "unavailable"))


def retention_job(settings: Settings) -> None:
    with session_scope() as db:
        db.execute(
            delete(UIEvent).where(UIEvent.created_at < utcnow() - timedelta(hours=settings.retention_ui_events_hours))
        )
        db.execute(
            delete(WebhookDelivery).where(
                WebhookDelivery.received_at < utcnow() - timedelta(days=settings.retention_webhook_days)
            )
        )
        collector_state.mark_success(db, "retention")


class Scheduler:
    """Runs each job on its own daemon thread at a fixed interval."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.jobs: list[str] = []

    def add(self, name: str, interval: float, fn: Callable[[], None], initial_delay: float = 1.0) -> None:
        def loop() -> None:
            if self._stop.wait(initial_delay):
                return
            while not self._stop.is_set():
                try:
                    fn()
                except Exception:  # keep the loop alive; the error is logged and visible
                    log.exception("background job %s failed", name)
                if self._stop.wait(interval):
                    return

        thread = threading.Thread(target=loop, name=f"job-{name}", daemon=True)
        self._threads.append(thread)
        self.jobs.append(name)
        thread.start()

    def stop(self) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout=5)


def start_scheduler(settings: Settings) -> Scheduler:
    sched = Scheduler()
    if settings.github_api_enabled:
        sched.add("github", settings.github_poll_seconds, lambda: github_job(settings))
    else:
        log.info("GitHub polling off: set GITHUB_OWNER, GITHUB_REPO and GITHUB_TOKEN to enable it")
    if settings.kubernetes_enabled != "false":
        sched.add("cluster", settings.cluster_poll_seconds, lambda: cluster_job(settings))
    sched.add("retention", 3600, lambda: retention_job(settings), initial_delay=30)
    return sched
