"""Server-Sent Events stream for document/stage progress (Redis pub/sub)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis as AsyncRedis

from ...config import get_settings
from ...events import EVENT_CHANNEL

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["events"])
_EVENT_TYPE_RE = re.compile(r"[^A-Za-z0-9_.-]")


async def _event_generator(
    request: Request, document_id: uuid.UUID | None, heartbeat_s: float
) -> AsyncIterator[str]:
    wanted = str(document_id) if document_id is not None else None
    client = AsyncRedis.from_url(
        get_settings().redis_url,
        decode_responses=True,
        socket_connect_timeout=1,
        socket_timeout=None,
    )
    pubsub = client.pubsub()
    try:
        await pubsub.subscribe(EVENT_CHANNEL)
        connected = json.dumps(
            {"channel": EVENT_CHANNEL, "document_id": wanted}, separators=(",", ":")
        )
        yield f"event: connected\ndata: {connected}\n\n"
        last_heartbeat = time.monotonic()
        while True:
            if await request.is_disconnected():
                break
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            now = time.monotonic()
            if message is not None:
                raw = message.get("data")
                if isinstance(raw, (bytes, bytearray)):
                    raw = raw.decode("utf-8", "replace")
                try:
                    payload = json.loads(raw) if isinstance(raw, str) else {"raw": str(raw)}
                except json.JSONDecodeError:
                    payload = {"raw": str(raw)}
                if wanted is not None and str(payload.get("document_id")) != wanted:
                    continue
                event_type = (
                    _EVENT_TYPE_RE.sub("_", str(payload.get("type") or "message"))[:64]
                    or "message"
                )
                data = json.dumps(payload, separators=(",", ":"))
                yield f"event: {event_type}\ndata: {data}\n\n"
                last_heartbeat = now
            elif heartbeat_s > 0 and now - last_heartbeat >= heartbeat_s:
                yield ": keepalive\n\n"
                last_heartbeat = now
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - stream boundary: send an error event, never crash API
        logger.exception("SSE stream unavailable")
        yield 'event: error\ndata: {"error":"stream_unavailable"}\n\n'
    finally:
        with contextlib.suppress(Exception):
            await pubsub.unsubscribe(EVENT_CHANNEL)
        with contextlib.suppress(Exception):
            await pubsub.aclose()
        with contextlib.suppress(Exception):
            await client.aclose()


@router.get(
    "/events/stream",
    summary="SSE stream of document progress events",
    response_class=StreamingResponse,
)
async def events_stream(
    request: Request,
    document_id: Annotated[uuid.UUID | None, Query()] = None,
) -> StreamingResponse:
    settings = get_settings()
    return StreamingResponse(
        _event_generator(request, document_id, settings.sse_heartbeat_s),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


__all__ = ["router"]
