"""Document audit events + best-effort Redis pub/sub for realtime progress."""

from __future__ import annotations

import json
import uuid
from typing import Any

import redis
from sqlalchemy.orm import Session

from .config import get_settings
from .models import DocumentEvent

EVENT_CHANNEL = "doc-events"


def record_event(
    session: Session,
    document_id: uuid.UUID,
    event_type: str,
    detail: dict[str, Any] | None = None,
    actor: str = "system",
) -> None:
    session.add(
        DocumentEvent(
            document_id=document_id,
            event_type=event_type,
            detail=detail or {},
            actor=actor,
        )
    )


def publish_event(document_id: str, event_type: str, payload: dict[str, Any] | None = None) -> None:
    """Publish a progress event; never raises (SSE consumers arrive in Plan 4)."""
    try:
        client = redis.Redis.from_url(
            get_settings().redis_url, socket_connect_timeout=1, socket_timeout=1
        )
        try:
            message = {"type": event_type, "document_id": document_id, **(payload or {})}
            client.publish(EVENT_CHANNEL, json.dumps(message))
        finally:
            client.close()
    except Exception:
        pass
