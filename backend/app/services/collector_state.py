"""Bookkeeping for background collectors (shown on the System page)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.db import utcnow
from app.models import CollectorState


def get_state(db: Session, name: str) -> CollectorState:
    state = db.get(CollectorState, name)
    if state is None:
        state = CollectorState(name=name, details={})
        db.add(state)
        db.flush()
    return state


def mark_success(db: Session, name: str, **details: Any) -> None:
    state = get_state(db, name)
    state.last_success_at = utcnow()
    state.last_error = None
    if details:
        state.details = {**(state.details or {}), **details}


def mark_error(db: Session, name: str, error: str) -> None:
    state = get_state(db, name)
    state.last_error_at = utcnow()
    state.last_error = error[:2000]
