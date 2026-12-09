"""Helpers shared by every writer: UI events (the SSE outbox) and error events."""

from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.models import ErrorEvent, UIEvent

# Event types understood by the frontend (see frontend/src/hooks/useEventStream.ts).
EVENT_TYPES = {
    "run.updated",
    "report.ingested",
    "image.published",
    "deployment.updated",
    "cluster.updated",
    "error.created",
    "system.updated",
}


def emit(db: Session, event_type: str, entity_id: int | None = None) -> None:
    """Queue a UI event in the caller's transaction (transactional outbox)."""
    if event_type not in EVENT_TYPES:  # pragma: no cover - programming error guard
        raise ValueError(f"unknown UI event type {event_type!r}")
    db.add(UIEvent(type=event_type, entity_id=entity_id))


def fingerprint(*parts: Any) -> str:
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def record_error(
    db: Session,
    *,
    source: str,
    title: str,
    message: str,
    severity: str = "error",
    run_id: int | None = None,
    context: dict[str, Any] | None = None,
    key: str | None = None,
) -> ErrorEvent:
    """Create an error event, or bump the open one with the same fingerprint."""
    fp = fingerprint(source, key or title)
    existing = db.scalar(select(ErrorEvent).where(ErrorEvent.fingerprint == fp, ErrorEvent.status == "open"))
    now = utcnow()
    message = message[-8000:]  # keep the tail: that is where errors usually are
    if existing:
        existing.occurrences += 1
        existing.last_seen = now
        existing.message = message
        existing.run_id = run_id or existing.run_id
        if context:
            existing.context = context
        emit(db, "error.created", existing.id)
        return existing
    err = ErrorEvent(
        source=source,
        severity=severity,
        title=title[:300],
        message=message,
        context=context or {},
        run_id=run_id,
        fingerprint=fp,
        first_seen=now,
        last_seen=now,
    )
    db.add(err)
    db.flush()
    emit(db, "error.created", err.id)
    return err
