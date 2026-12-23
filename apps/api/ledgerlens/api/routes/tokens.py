"""API token management: create (shown once), list, revoke (FR-4.6 / spec §10)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ...db import get_db
from ...errors import ApiError
from ...models import ApiToken
from ...schemas import TokenCreatedOut, TokenCreateIn, TokenListOut, TokenOut
from ...security.auth import Principal, require_auth
from ...security.tokens import generate_api_token

router = APIRouter(prefix="/api/v1/tokens", tags=["auth"])

_ALLOWED_SCOPES = {"read", "write"}
_MAX_TOKENS_PER_USER = 50


def _now() -> datetime:
    return datetime.now(UTC)


def _token_out(row: ApiToken) -> TokenOut:
    return TokenOut(
        id=row.id,
        name=row.name,
        prefix=row.prefix,
        scopes=list(row.scopes or []),
        created_at=row.created_at,
        last_used_at=row.last_used_at,
        expires_at=row.expires_at,
        revoked_at=row.revoked_at,
    )


def _require_user(principal: Principal) -> uuid.UUID:
    if principal.kind == "api_token":
        raise ApiError(
            403,
            "FORBIDDEN",
            "API tokens cannot manage API tokens; sign in with a user session",
        )
    if principal.user_id is None:
        raise ApiError(
            401,
            "UNAUTHENTICATED",
            "API tokens require an authenticated account",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return uuid.UUID(principal.user_id)


@router.get("", response_model=TokenListOut, summary="List your API tokens (metadata only)")
def list_tokens(
    principal: Principal = Depends(require_auth),
    db: Session = Depends(get_db),
) -> TokenListOut:
    if principal.kind == "api_token":
        raise ApiError(
            403,
            "FORBIDDEN",
            "API tokens cannot manage API tokens; sign in with a user session",
        )
    if principal.user_id is None:
        return TokenListOut(tokens=[])
    rows = db.scalars(
        select(ApiToken)
        .where(ApiToken.user_id == uuid.UUID(principal.user_id))
        .order_by(ApiToken.created_at.desc())
    ).all()
    return TokenListOut(tokens=[_token_out(row) for row in rows])


@router.post(
    "",
    response_model=TokenCreatedOut,
    status_code=201,
    summary="Create an API token; the plaintext secret is returned exactly once",
)
def create_token(
    payload: TokenCreateIn,
    principal: Principal = Depends(require_auth),
    db: Session = Depends(get_db),
) -> TokenCreatedOut:
    user_id = _require_user(principal)
    name = payload.name.strip()
    if not name:
        raise ApiError(422, "VALIDATION_ERROR", "Token name must not be blank")
    scopes = list(dict.fromkeys(scope.strip().lower() for scope in payload.scopes if scope.strip()))
    if not scopes:
        scopes = ["read", "write"]
    unknown = sorted(set(scopes) - _ALLOWED_SCOPES)
    if unknown:
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            "Unsupported token scope(s)",
            details=[{"field": "scopes", "message": f"allowed: {sorted(_ALLOWED_SCOPES)}"}],
        )
    expires_at = payload.expires_at
    if expires_at is not None:
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at <= _now():
            raise ApiError(
                422,
                "VALIDATION_ERROR",
                "expires_at must be in the future",
                details=[{"field": "expires_at", "message": "must be in the future"}],
            )
    now = _now()
    existing = db.scalars(
        select(ApiToken).where(
            ApiToken.user_id == user_id,
            ApiToken.revoked_at.is_(None),
            or_(ApiToken.expires_at.is_(None), ApiToken.expires_at > now),
        )
    ).all()
    if len(existing) >= _MAX_TOKENS_PER_USER:
        raise ApiError(409, "TOKEN_LIMIT", "Too many active tokens; revoke an unused token first")
    plaintext, prefix, digest = generate_api_token()
    row = ApiToken(
        user_id=user_id,
        name=name,
        prefix=prefix,
        token_hash=digest,
        scopes=scopes,
        expires_at=expires_at,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return TokenCreatedOut(
        id=row.id,
        name=row.name,
        prefix=row.prefix,
        token=plaintext,
        scopes=list(row.scopes or []),
        created_at=row.created_at,
        last_used_at=row.last_used_at,
        expires_at=row.expires_at,
    )


@router.delete(
    "/{token_id}",
    status_code=204,
    response_class=Response,
    summary="Revoke one of your API tokens (idempotent)",
)
def revoke_token(
    token_id: uuid.UUID,
    principal: Principal = Depends(require_auth),
    db: Session = Depends(get_db),
) -> Response:
    user_id = _require_user(principal)
    row = db.scalars(
        select(ApiToken).where(ApiToken.id == token_id, ApiToken.user_id == user_id)
    ).first()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Token not found")
    if row.revoked_at is None:
        row.revoked_at = _now()
        db.commit()
    return Response(status_code=204)
