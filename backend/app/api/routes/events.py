"""Server-Sent Events stream of UI events.

Each API replica reads the `ui_events` outbox table, so the stream behaves the
same with one process (local) or several replicas (Kubernetes), and on SQLite
or PostgreSQL. Reconnecting browsers send Last-Event-ID and get what they missed.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterable

from fastapi import APIRouter, Depends, Header, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy import func, select

from app.config import Settings, get_settings
from app.db import SessionLocal
from app.models import UIEvent

router = APIRouter(prefix="/api/v1", tags=["events"])
BATCH = 200


def _latest_id() -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.max(UIEvent.id))) or 0


def _events_after(last_id: int) -> list[tuple[int, str, int | None]]:
    with SessionLocal() as db:
        rows = db.execute(
            select(UIEvent.id, UIEvent.type, UIEvent.entity_id)
            .where(UIEvent.id > last_id)
            .order_by(UIEvent.id)
            .limit(BATCH)
        ).all()
        return [tuple(r) for r in rows]


@router.get(
    "/events/stream",
    response_class=EventSourceResponse,
    summary="Live updates (SSE): event name = type, data = {type, id}",
)
async def stream(
    request: Request,
    last_event_id: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> AsyncIterable[ServerSentEvent]:
    if last_event_id and last_event_id.isdigit():
        cursor = int(last_event_id)
    else:
        cursor = await run_in_threadpool(_latest_id)
    yield ServerSentEvent(event="ready", data={"cursor": cursor}, retry=3000)
    started = last_ping = time.monotonic()
    while True:
        if await request.is_disconnected():
            return
        rows = await run_in_threadpool(_events_after, cursor)
        seen: set[tuple[str, int | None]] = set()
        for event_id, event_type, entity_id in rows:
            cursor = event_id
            if (event_type, entity_id) in seen:  # collapse bursts from one transaction
                continue
            seen.add((event_type, entity_id))
            yield ServerSentEvent(id=str(event_id), event=event_type, data={"type": event_type, "id": entity_id})
        now = time.monotonic()
        if now - last_ping >= settings.sse_keepalive_seconds:
            last_ping = now
            yield ServerSentEvent(comment="keep-alive")
        if settings.sse_max_seconds and now - started >= settings.sse_max_seconds:
            return
        await asyncio.sleep(settings.sse_poll_seconds)
