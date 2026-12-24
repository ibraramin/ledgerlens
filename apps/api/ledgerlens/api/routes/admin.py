"""Admin-only operational counters and LLM provider settings (Plan 6/v1.1)."""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...ai.llm import build_provider_from_config
from ...ai.llm_config import (
    EffectiveLlmConfig,
    decrypt_api_key,
    encrypt_api_key,
    encryption_configured,
    hint_for_key,
    resolve_llm_config,
)
from ...config import (
    LLM_API_STYLES,
    Settings,
    get_settings,
    llm_endpoint_host,
    normalize_llm_api_style,
    parse_llm_extra_headers,
)
from ...db import get_db
from ...errors import ApiError
from ...models import ApiToken, Document, Job, LlmProviderSettings, User
from ...schemas import (
    AdminStatsOut,
    LlmProviderSettingsIn,
    LlmProviderSettingsOut,
    LlmProviderTestIn,
    LlmProviderTestOut,
)
from ...security.auth import Principal, require_admin

router = APIRouter(prefix="/api/v1/admin", tags=["system"])

_SETTINGS_ID = 1
_MASK = "••••"


@router.get(
    "/stats",
    response_model=AdminStatsOut,
    summary="Admin-only operational counters (documents, jobs, users, tokens)",
)
def admin_stats(
    _principal: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminStatsOut:
    documents = {
        str(status): int(count)
        for status, count in db.execute(
            select(Document.status, func.count()).group_by(Document.status)
        ).all()
    }
    jobs = {
        str(status): int(count)
        for status, count in db.execute(select(Job.status, func.count()).group_by(Job.status)).all()
    }
    return AdminStatsOut(
        generated_at=datetime.now(UTC),
        documents_by_status=documents,
        jobs_by_status=jobs,
        users=int(db.scalar(select(func.count()).select_from(User)) or 0),
        api_tokens=int(db.scalar(select(func.count()).select_from(ApiToken)) or 0),
    )


def _validate_base_url(base_url: str) -> str:
    url = base_url.strip()
    if not url or len(url) > 512:
        raise ApiError(422, "VALIDATION_ERROR", "base_url must be 1-512 characters")
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise ApiError(422, "VALIDATION_ERROR", "base_url is not a valid URL") from exc
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ApiError(422, "VALIDATION_ERROR", "base_url must be an http(s) URL with a host")
    if parts.username is not None or parts.password is not None:
        raise ApiError(422, "VALIDATION_ERROR", "base_url must not include credentials")
    return url


def _validate_model(model: str) -> str:
    stripped = model.strip()
    if not stripped or len(stripped) > 256:
        raise ApiError(422, "VALIDATION_ERROR", "model must be 1-256 characters")
    return stripped


def _validate_api_style(api_style: str) -> str:
    if api_style not in LLM_API_STYLES:
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            "api_style must be 'chat_completions' or 'responses'",
        )
    return api_style


def _stored_headers(raw: dict[str, object] | None) -> str:
    if not raw:
        return "{}"
    try:
        serialized = json.dumps(raw)
    except (TypeError, ValueError) as exc:
        raise ApiError(422, "VALIDATION_ERROR", "extra_headers must be a JSON object") from exc
    return json.dumps(parse_llm_extra_headers(serialized))


def _display_from_row(row: LlmProviderSettings, settings: Settings) -> LlmProviderSettingsOut:
    enc_ok = encryption_configured(settings)
    hint: str | None = None
    if row.api_key_encrypted:
        if enc_ok:
            try:
                hint = hint_for_key(decrypt_api_key(row.api_key_encrypted, settings))
            except ValueError:
                hint = _MASK
        else:
            hint = _MASK
    return LlmProviderSettingsOut(
        source="ui",
        base_url=row.base_url,
        model=row.model,
        api_style=normalize_llm_api_style(row.api_style),
        endpoint_host=llm_endpoint_host(row.base_url),
        api_key_set=bool(row.api_key_encrypted),
        api_key_hint=hint,
        extra_headers_keys=list(parse_llm_extra_headers(row.extra_headers).keys()),
        session_id_set=bool((row.session_id or "").strip()),
        encryption_configured=enc_ok,
    )


def _display_from_cfg(cfg: EffectiveLlmConfig, settings: Settings) -> LlmProviderSettingsOut:
    """Display the effective resolved config (DB override or env fallback)."""
    return LlmProviderSettingsOut(
        source="ui" if cfg.source == "ui" else "env",
        base_url=cfg.base_url,
        model=cfg.model,
        api_style=cfg.api_style,
        endpoint_host=llm_endpoint_host(cfg.base_url),
        api_key_set=bool(cfg.api_key),
        api_key_hint=hint_for_key(cfg.api_key) if cfg.api_key else None,
        extra_headers_keys=list(cfg.extra_headers.keys()),
        session_id_set=bool((cfg.session_id or "").strip()),
        encryption_configured=encryption_configured(settings),
    )


@router.get(
    "/llm-provider",
    response_model=LlmProviderSettingsOut,
    summary="Effective LLM provider settings (never returns the API key)",
)
def get_llm_provider(
    _principal: Principal = Depends(require_admin),
) -> LlmProviderSettingsOut:
    settings = get_settings()
    return _display_from_cfg(resolve_llm_config(settings), settings)


@router.put(
    "/llm-provider",
    response_model=LlmProviderSettingsOut,
    summary="Save in-app LLM provider settings (API key encrypted at rest)",
)
def put_llm_provider(
    payload: LlmProviderSettingsIn,
    principal: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
) -> LlmProviderSettingsOut:
    settings = get_settings()
    base_url = _validate_base_url(payload.base_url)
    model = _validate_model(payload.model)
    api_style = _validate_api_style(payload.api_style)
    if payload.clear_api_key and payload.api_key:
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            "api_key and clear_api_key are mutually exclusive",
        )
    row = db.get(LlmProviderSettings, _SETTINGS_ID)
    if row is None:
        row = LlmProviderSettings(
            id=_SETTINGS_ID,
            base_url=base_url,
            model=model,
            api_style=api_style,
        )
        db.add(row)
    else:
        row.base_url = base_url
        row.model = model
        row.api_style = api_style

    if payload.clear_api_key:
        row.api_key_encrypted = None
    elif payload.api_key:
        if not encryption_configured(settings):
            raise ApiError(
                503,
                "ENCRYPTION_UNAVAILABLE",
                "LL_SETTINGS_ENC_KEY is not configured; API key cannot be stored",
            )
        row.api_key_encrypted = encrypt_api_key(payload.api_key, settings)

    if payload.extra_headers is not None:
        row.extra_headers = _stored_headers(payload.extra_headers)
    if payload.session_id is not None:
        row.session_id = payload.session_id.strip() or None

    updated_by: uuid.UUID | None = None
    if principal.user_id:
        try:
            updated_by = uuid.UUID(principal.user_id)
        except ValueError:
            updated_by = None
    row.updated_by = updated_by
    db.commit()
    db.refresh(row)
    return _display_from_row(row, settings)


@router.delete(
    "/llm-provider",
    status_code=204,
    response_class=Response,
    summary="Remove the in-app LLM provider override (revert to environment settings)",
)
def delete_llm_provider(
    _principal: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Response:
    row = db.get(LlmProviderSettings, _SETTINGS_ID)
    if row is not None:
        db.delete(row)
        db.commit()
    return Response(status_code=204)


@router.post(
    "/llm-provider/test",
    response_model=LlmProviderTestOut,
    summary="Probe an LLM endpoint with saved settings plus optional unsaved overrides",
)
def test_llm_provider(
    payload: LlmProviderTestIn,
    _principal: Principal = Depends(require_admin),
) -> LlmProviderTestOut:
    settings = get_settings()
    temp: EffectiveLlmConfig = resolve_llm_config(settings)
    if payload.base_url is not None:
        temp = replace(temp, base_url=_validate_base_url(payload.base_url))
    if payload.model is not None:
        temp = replace(temp, model=_validate_model(payload.model))
    if payload.api_style is not None:
        temp = replace(temp, api_style=_validate_api_style(payload.api_style))
    if payload.api_key is not None:
        temp = replace(temp, api_key=payload.api_key or None)
    if payload.extra_headers is not None:
        temp = replace(
            temp,
            extra_headers=parse_llm_extra_headers(_stored_headers(payload.extra_headers)),
        )
    if payload.session_id is not None:
        temp = replace(temp, session_id=payload.session_id.strip() or None)

    provider = build_provider_from_config(temp, max_retries=settings.llm_max_retries)
    if provider is None:
        return LlmProviderTestOut(ok=False, error="llm_disabled", latency_ms=0)
    started = time.perf_counter()
    error: str | None = None
    try:
        ok = bool(provider.health())
        if not ok:
            error = "llm_unreachable"
    except Exception as exc:  # noqa: BLE001 - report class name only, never details/secrets
        ok = False
        error = type(exc).__name__
    finally:
        provider.close()
    return LlmProviderTestOut(
        ok=ok,
        error=error,
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
