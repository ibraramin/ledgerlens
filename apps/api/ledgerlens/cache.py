"""Small best-effort Redis JSON cache helpers (stats). Never raises to callers."""

from __future__ import annotations

import contextlib
import json
from typing import Any

import redis

from .config import get_settings


def _client() -> redis.Redis:
    return redis.Redis.from_url(
        get_settings().redis_url,
        socket_connect_timeout=0.2,
        socket_timeout=0.2,
        decode_responses=True,
    )


def cache_get_json(key: str) -> Any | None:
    client: redis.Redis | None = None
    try:
        client = _client()
        raw: Any = client.get(key)
        if raw is None:
            return None
        if isinstance(raw, (bytes, bytearray)):
            raw = raw.decode("utf-8")
        return json.loads(str(raw))
    except Exception:  # noqa: BLE001 - cache is best-effort
        return None
    finally:
        if client is not None:
            with contextlib.suppress(Exception):
                client.close()


def cache_set_json(key: str, value: Any, ttl_s: int) -> None:
    if ttl_s <= 0:
        return
    client: redis.Redis | None = None
    try:
        client = _client()
        client.setex(key, int(ttl_s), json.dumps(value, default=str))
    except Exception:  # noqa: BLE001 - cache is best-effort
        pass
    finally:
        if client is not None:
            with contextlib.suppress(Exception):
                client.close()


__all__ = ["cache_get_json", "cache_set_json"]
