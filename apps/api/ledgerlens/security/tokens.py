"""JWT access/refresh tokens + hashed API tokens (spec §10).

Secrets come from the environment (``LL_JWT_SECRET``). When unset, an ephemeral
process-local secret is generated with a warning so no secret is ever committed.
"""

from __future__ import annotations

import contextlib
import hashlib
import secrets
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import redis

from ..config import get_settings

_EPHEMERAL_SECRET: str | None = None
_SECRET_LOCK = threading.Lock()
API_TOKEN_PREFIX = "ll_"
_REVOKE_PREFIX = "ll:revoked:jti:"

ACCESS = "access"
REFRESH = "refresh"


def jwt_secret() -> str:
    """Resolve the HMAC secret; generate an ephemeral one when unset (dev only)."""
    global _EPHEMERAL_SECRET
    configured = get_settings().jwt_secret
    if configured:
        return configured
    with _SECRET_LOCK:
        if _EPHEMERAL_SECRET is None:
            _EPHEMERAL_SECRET = secrets.token_urlsafe(48)
    return _EPHEMERAL_SECRET


def _now() -> datetime:
    return datetime.now(UTC)


def _encode(payload: dict[str, Any]) -> str:
    return jwt.encode(payload, jwt_secret(), algorithm=get_settings().jwt_algorithm)


def create_access_token(
    user_id: str, email: str, role: str, *, ttl_s: int | None = None
) -> tuple[str, datetime]:
    settings = get_settings()
    now = _now()
    expires = now + timedelta(seconds=ttl_s or settings.access_token_ttl_s)
    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "type": ACCESS,
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
    }
    return _encode(payload), expires


def create_refresh_token(
    user_id: str, *, ttl_s: int | None = None
) -> tuple[str, str, datetime]:
    settings = get_settings()
    now = _now()
    expires = now + timedelta(seconds=ttl_s or settings.refresh_token_ttl_s)
    jti = uuid.uuid4().hex
    payload = {
        "sub": user_id,
        "type": REFRESH,
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
    }
    return _encode(payload), jti, expires


def decode_token(token: str, *, expected_type: str | None = None) -> dict[str, Any] | None:
    """Decode + verify signature/expiry; returns None on any failure."""
    try:
        payload: dict[str, Any] = jwt.decode(
            token,
            jwt_secret(),
            algorithms=[get_settings().jwt_algorithm],
            options={"require": ["exp", "sub", "type", "jti"]},
        )
    except jwt.PyJWTError:
        return None
    if expected_type is not None and payload.get("type") != expected_type:
        return None
    if not isinstance(payload.get("sub"), str) or not isinstance(payload.get("jti"), str):
        return None
    return payload


def _redis() -> redis.Redis:
    return redis.Redis.from_url(
        get_settings().redis_url,
        socket_connect_timeout=0.2,
        socket_timeout=0.2,
        decode_responses=True,
    )


def revoke_jti(jti: str, expires_at: datetime) -> bool:
    """Blacklist a token id until its natural expiry (best-effort Redis)."""
    ttl = int((expires_at - _now()).total_seconds())
    if ttl <= 0:
        return True
    client: redis.Redis | None = None
    try:
        client = _redis()
        client.setex(f"{_REVOKE_PREFIX}{jti}", ttl, "1")
        return True
    except Exception:  # noqa: BLE001 - Redis outage degrades to stateless expiry
        return False
    finally:
        if client is not None:
            with contextlib.suppress(Exception):
                client.close()


def claim_refresh_jti(jti: str, expires_at: datetime) -> bool:
    """Atomically consume a refresh jti (SET NX). False when already used/revoked.

    Fails open (True) if Redis is unavailable so a cache outage does not lock users out;
    the stateless 7-day expiry still bounds the token.
    """
    ttl = int((expires_at - _now()).total_seconds())
    if ttl <= 0:
        return False
    client: redis.Redis | None = None
    try:
        client = _redis()
        return bool(client.set(f"{_REVOKE_PREFIX}{jti}", "1", nx=True, ex=ttl))
    except Exception:  # noqa: BLE001 - degrade to stateless expiry when Redis is down
        return True
    finally:
        if client is not None:
            import contextlib

            with contextlib.suppress(Exception):
                client.close()


def is_jti_revoked(jti: str) -> bool:
    """True when the token id is blacklisted. Fails open if Redis is unavailable."""
    client: redis.Redis | None = None
    try:
        client = _redis()
        return bool(client.exists(f"{_REVOKE_PREFIX}{jti}"))
    except Exception:  # noqa: BLE001 - degrade to stateless verification
        return False
    finally:
        if client is not None:
            with contextlib.suppress(Exception):
                client.close()


def generate_api_token() -> tuple[str, str, str]:
    """Return ``(plaintext, prefix, sha256_hex)``; plaintext is shown once."""
    prefix = secrets.token_hex(4)  # 8 hex chars
    secret = secrets.token_urlsafe(32)
    plaintext = f"{API_TOKEN_PREFIX}{prefix}_{secret}"
    stored_prefix = f"{API_TOKEN_PREFIX}{prefix}"
    return plaintext, stored_prefix, hash_api_token(plaintext)


def hash_api_token(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


def looks_like_api_token(value: str) -> bool:
    return value.startswith(API_TOKEN_PREFIX) and value.count("_") >= 2
