"""JWT auth endpoints: login, refresh rotation, logout revocation, me (spec §10 / FR-4.6)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...db import get_db
from ...errors import ApiError
from ...models import User
from ...schemas import (
    AuthUserOut,
    LoginIn,
    LogoutIn,
    MeOut,
    RefreshIn,
    TokenPairOut,
)
from ...security.auth import Principal, require_auth
from ...security.passwords import hash_password, verify_password
from ...security.tokens import (
    ACCESS,
    REFRESH,
    claim_refresh_jti,
    create_access_token,
    create_refresh_token,
    decode_token,
    revoke_jti,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

_INVALID_CREDENTIALS = "Invalid email or password"
_UNAUTH = {"WWW-Authenticate": "Bearer"}
# Valid hash used to equalise work for unknown emails (never matches a real password).
_DUMMY_HASH = hash_password("ledgerlens-unknown-user-timing-pad")


def _now() -> datetime:
    return datetime.now(UTC)


def _expiry(payload: dict[str, Any]) -> datetime:
    return datetime.fromtimestamp(int(payload["exp"]), tz=UTC)


def _issue_pair(user: User) -> TokenPairOut:
    settings = get_settings()
    access, _ = create_access_token(str(user.id), user.email, user.role)
    refresh, _, _ = create_refresh_token(str(user.id))
    return TokenPairOut(
        access_token=access,
        refresh_token=refresh,
        expires_in=settings.access_token_ttl_s,
        refresh_expires_in=settings.refresh_token_ttl_s,
        user=AuthUserOut.model_validate(user),
    )


@router.post(
    "/login",
    response_model=TokenPairOut,
    summary="Exchange email + password for a JWT access/refresh pair",
)
def login(payload: LoginIn, db: Session = Depends(get_db)) -> TokenPairOut:
    email = payload.email.strip().lower()
    user = db.scalars(select(User).where(User.email == email)).first()
    # Verify even for unknown users to keep timing roughly uniform.
    stored_hash = user.password_hash if user is not None else _DUMMY_HASH
    valid = verify_password(stored_hash, payload.password)
    if user is None or not valid or not user.is_active:
        raise ApiError(401, "INVALID_CREDENTIALS", _INVALID_CREDENTIALS, headers=_UNAUTH)
    user.last_login_at = _now()
    db.commit()
    db.refresh(user)
    return _issue_pair(user)


@router.post(
    "/refresh",
    response_model=TokenPairOut,
    summary="Rotate a refresh token into a fresh access/refresh pair",
)
def refresh(payload: RefreshIn, db: Session = Depends(get_db)) -> TokenPairOut:
    decoded = decode_token(payload.refresh_token, expected_type=REFRESH)
    if decoded is None:
        raise ApiError(401, "INVALID_TOKEN", "Invalid or expired refresh token", headers=_UNAUTH)
    # One-time use enforced atomically (SET NX): concurrent replays cannot both succeed.
    if not claim_refresh_jti(str(decoded["jti"]), _expiry(decoded)):
        raise ApiError(401, "INVALID_TOKEN", "Invalid or expired refresh token", headers=_UNAUTH)
    try:
        user_id = uuid.UUID(str(decoded["sub"]))
    except ValueError as exc:
        raise ApiError(
            401, "INVALID_TOKEN", "Invalid refresh token subject", headers=_UNAUTH
        ) from exc
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise ApiError(401, "INVALID_TOKEN", "Account is unavailable", headers=_UNAUTH)
    return _issue_pair(user)


@router.post(
    "/logout",
    status_code=204,
    response_class=Response,
    summary="Revoke the presented refresh token (and Bearer access token jti)",
)
def logout(
    request: Request,
    payload: LogoutIn | None = None,
    principal: Principal = Depends(require_auth),
) -> Response:
    if payload is not None and payload.refresh_token:
        decoded = decode_token(payload.refresh_token, expected_type=REFRESH)
        if decoded is not None:
            revoke_jti(str(decoded["jti"]), _expiry(decoded))
    auth_header = request.headers.get("authorization", "")
    scheme, _, raw = auth_header.partition(" ")
    if scheme.lower() == "bearer" and raw:
        decoded_access = decode_token(raw, expected_type=ACCESS)
        if decoded_access is not None:
            revoke_jti(str(decoded_access["jti"]), _expiry(decoded_access))
    return Response(status_code=204)


@router.get("/me", response_model=MeOut, summary="Current authenticated principal")
def me(principal: Principal = Depends(require_auth)) -> MeOut:
    if principal.kind == "anonymous":
        return MeOut(
            id=uuid.UUID(int=0),
            email="anonymous@ledgerlens.local",
            display_name="Local development (auth disabled)",
            role="admin",
        )
    return MeOut(
        id=uuid.UUID(principal.user_id) if principal.user_id else uuid.UUID(int=0),
        email=principal.email or "",
        display_name=principal.display_name,
        role=principal.role,
    )
