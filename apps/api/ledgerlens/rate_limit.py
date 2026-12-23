"""Redis sliding-window rate limiting (spec §10).

Buckets: login (10/min), upload (20/min), default (120/min). Keyed by bearer-token
digest or client IP. Fails open with a warning when Redis is unavailable.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

import redis

from .config import Settings, get_settings

logger = logging.getLogger(__name__)

_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local retry_ms = window
  if oldest[2] then
    retry_ms = window - (now - tonumber(oldest[2]))
  end
  if retry_ms < 1 then retry_ms = 1 end
  return {0, 0, retry_ms}
end
redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, window)
return {1, limit - count - 1, 0}
"""


@dataclass(frozen=True)
class RateVerdict:
    allowed: bool
    limit: int
    remaining: int
    retry_after_s: int


def _client(settings: Settings) -> redis.Redis:
    return redis.Redis.from_url(
        settings.redis_url,
        socket_connect_timeout=0.2,
        socket_timeout=0.2,
        decode_responses=True,
    )


def rate_bucket(method: str, path: str, settings: Settings) -> tuple[str, int]:
    """Return (bucket name, limit per window) for the request."""
    if method.upper() == "POST" and path == "/api/v1/auth/login":
        return "login", settings.rate_limit_login_per_min
    if method.upper() == "POST" and path == "/api/v1/documents":
        return "upload", settings.rate_limit_upload_per_min
    return "default", settings.rate_limit_default_per_min


def identity_key(authorization: str | None, client_ip: str) -> str:
    """Prefer a stable digest of the bearer credential; fall back to client IP."""
    if authorization:
        scheme, _, raw = authorization.partition(" ")
        if scheme.lower() == "bearer" and raw:
            return "tok:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
    return "ip:" + client_ip


class RateLimiter:
    def check(self, identity: str, bucket: str, limit: int, window_s: int) -> RateVerdict:
        if limit <= 0:
            return RateVerdict(True, limit, 0, 0)
        window_ms = max(1, window_s) * 1000
        now_ms = int(time.time() * 1000)
        key = f"ll:rl:{bucket}:{identity}"
        client: redis.Redis | None = None
        try:
            client = _client(get_settings())
            result: Any = client.eval(
                _SLIDING_WINDOW_LUA,
                1,
                key,
                str(now_ms),
                str(window_ms),
                str(limit),
                uuid.uuid4().hex,
            )
            allowed = bool(int(result[0]))
            remaining = max(0, int(result[1]))
            retry_ms = int(result[2])
            retry_after = (retry_ms + 999) // 1000 if not allowed else 0
            return RateVerdict(allowed, limit, remaining, max(retry_after, 1) if not allowed else 0)
        except Exception:  # noqa: BLE001 - fail open if Redis is unavailable
            logger.warning("Rate limiter unavailable; allowing request")
            return RateVerdict(True, limit, max(limit - 1, 0), 0)
        finally:
            if client is not None:
                with contextlib.suppress(Exception):
                    client.close()


limiter = RateLimiter()


def client_ip(headers: dict[str, str], peer: str | None, trust_proxy: bool) -> str:
    """Resolve the client address without trusting client-supplied left-most hops.

    nginx sets ``X-Real-IP`` to ``$remote_addr`` and appends the peer to
    ``X-Forwarded-For`` — so the trusted value is ``X-Real-IP`` or the RIGHT-most
    XFF entry, never the first (which an attacker can supply).
    """
    if trust_proxy:
        real = headers.get("x-real-ip")
        if real and real.strip():
            return real.strip()
        forwarded = headers.get("x-forwarded-for")
        if forwarded:
            hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
            if hops:
                return hops[-1]
    return peer or "unknown"
