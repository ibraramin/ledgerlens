"""FastAPI auth dependencies: Bearer JWT (access) or hashed API token.

``LL_AUTH_DISABLED=true`` is the explicit local/test bypass (never the default).
When enabled, every non-public router depends on :func:`require_auth`.
"""

from __future__ import annotations

import hmac
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..errors import ApiError
from ..models import ApiToken, User
from .tokens import (
    ACCESS,
    decode_token,
    hash_api_token,
    is_jti_revoked,
    looks_like_api_token,
)

logger = logging.getLogger(__name__)

bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="BearerAuth",
    description="JWT access token (`POST /api/v1/auth/login`) or a LedgerLens API token.",
)

_UNAUTHORIZED_HEADERS = {"WWW-Authenticate": "Bearer"}
_LAST_USED_THROTTLE = timedelta(seconds=60)


@dataclass(frozen=True)
class Principal:
    """Authenticated caller attached to ``request.state.principal``."""

    user_id: str | None
    email: str | None
    role: str
    kind: str  # "jwt" | "api_token" | "anonymous"
    scopes: tuple[str, ...] = ()
    token_id: str | None = None
    display_name: str | None = None


def _unauthorized(message: str = "Authentication required") -> ApiError:
    return ApiError(401, "UNAUTHENTICATED", message, headers=_UNAUTHORIZED_HEADERS)


def authenticate_token(db: Session, token: str) -> Principal:
    """Validate an opaque bearer credential: access JWT or stored API token."""
    payload = decode_token(token, expected_type=ACCESS)
    if payload is not None:
        jti = str(payload["jti"])
        if is_jti_revoked(jti):
            raise _unauthorized("Access token has been revoked")
        try:
            user_id = uuid.UUID(str(payload["sub"]))
        except ValueError as exc:
            raise _unauthorized("Invalid access token subject") from exc
        user = db.get(User, user_id)
        if user is None or not user.is_active:
            raise _unauthorized("Account is unavailable")
        return Principal(
            user_id=str(user.id),
            email=user.email,
            role=user.role,
            kind="jwt",
            scopes=("*",),
            token_id=jti,
            display_name=user.display_name,
        )

    if looks_like_api_token(token):
        digest = hash_api_token(token)
        row = db.scalars(
            select(ApiToken).where(ApiToken.token_hash == digest)
        ).first()
        if row is None:
            raise _unauthorized("Invalid API token")
        now = datetime.now(UTC)
        if row.revoked_at is not None:
            raise _unauthorized("API token has been revoked")
        if row.expires_at is not None:
            expires_at = row.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=UTC)
            if expires_at <= now:
                raise _unauthorized("API token has expired")
        user = db.get(User, row.user_id)
        if user is None or not user.is_active:
            raise _unauthorized("Account is unavailable")
        last_used = row.last_used_at
        if last_used is not None and last_used.tzinfo is None:
            last_used = last_used.replace(tzinfo=UTC)
        if last_used is None or now - last_used > _LAST_USED_THROTTLE:
            row.last_used_at = now
            db.commit()
        scopes = tuple(str(scope) for scope in (row.scopes or [])) or ("read", "write")
        return Principal(
            user_id=str(user.id),
            email=user.email,
            role=user.role,
            kind="api_token",
            scopes=scopes,
            token_id=str(row.id),
            display_name=user.display_name,
        )

    raise _unauthorized("Invalid credentials")


Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)]
DbSession = Annotated[Session, Depends(get_db)]


_READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _required_scope(method: str) -> str:
    return "read" if method.upper() in _READ_METHODS else "write"


def _enforce_scope(principal: Principal, method: str) -> None:
    """API tokens are limited by their stored scopes; JWT/anon principals are unrestricted."""
    if principal.kind != "api_token" or "*" in principal.scopes:
        return
    required = _required_scope(method)
    if required not in principal.scopes:
        raise ApiError(403, "FORBIDDEN", f"API token lacks the '{required}' scope")


def require_auth(
    credentials: Credentials, db: DbSession, request: Request
) -> Principal:
    """Dependency for every non-public endpoint."""
    settings = get_settings()
    if settings.auth_disabled:
        return Principal(
            user_id=None, email=None, role="admin", kind="anonymous", scopes=("*",)
        )
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise _unauthorized()
    principal = authenticate_token(db, credentials.credentials)
    _enforce_scope(principal, request.method)
    return principal


def require_admin(principal: Annotated[Principal, Depends(require_auth)]) -> Principal:
    settings = get_settings()
    if not settings.auth_disabled and principal.role != "admin":
        raise ApiError(403, "FORBIDDEN", "Administrator role required")
    return principal


def require_metrics_access(credentials: Credentials, db: DbSession) -> None:
    """``/metrics`` accepts ``LL_METRICS_TOKEN`` or any valid principal; open when auth disabled."""
    settings = get_settings()
    if not settings.auth_disabled:
        token = (
            credentials.credentials
            if credentials is not None and credentials.scheme.lower() == "bearer"
            else None
        )
        if settings.metrics_token and token is not None and hmac.compare_digest(
            token, settings.metrics_token
        ):
            return
        if token is None:
            raise _unauthorized("Metrics token required")
        principal = authenticate_token(db, token)
        if principal.kind == "api_token" and not (
            {"*", "read"} & set(principal.scopes)
        ):
            raise ApiError(403, "FORBIDDEN", "API token lacks the 'read' scope")
        return
    if settings.metrics_token:
        token = (
            credentials.credentials
            if credentials is not None and credentials.scheme.lower() == "bearer"
            else None
        )
        if token is None or not hmac.compare_digest(token, settings.metrics_token):
            raise _unauthorized("Metrics token required")
