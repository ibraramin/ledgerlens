"""Effective LLM provider configuration: DB override with env fallback.

The admin UI stores a singleton ``llm_provider_settings`` row whose API key is
AES-GCM encrypted at rest under ``LL_SETTINGS_ENC_KEY``. Provider construction
(and ``/system/info``) resolves the effective config here: a valid DB row wins,
anything missing/unreadable falls back to the environment settings so existing
deployments behave exactly as before.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field

import structlog
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.orm import Session

from ..config import (
    Settings,
    normalize_llm_api_style,
    parse_llm_extra_headers,
)

logger = structlog.get_logger(__name__)

_NONCE_BYTES = 12
_KEY_BYTES = 32
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_MASK = "••••"


def _master_key(settings: Settings) -> bytes:
    """Decode ``LL_SETTINGS_ENC_KEY`` (urlsafe-base64 or 64-char hex → 32 bytes)."""
    raw = (settings.llm_settings_enc_key or "").strip()
    if not raw:
        raise ValueError("LL_SETTINGS_ENC_KEY is not configured")
    if _HEX64_RE.fullmatch(raw):
        return bytes.fromhex(raw)
    try:
        padded = raw + "=" * (-len(raw) % 4)
        key = base64.urlsafe_b64decode(padded.encode("ascii"))
    except (ValueError, binascii.Error) as exc:
        raise ValueError("LL_SETTINGS_ENC_KEY is not valid urlsafe-base64 or hex") from exc
    if len(key) != _KEY_BYTES:
        raise ValueError("LL_SETTINGS_ENC_KEY must decode to 32 bytes")
    return key


def encryption_configured(settings: Settings) -> bool:
    """True when ``LL_SETTINGS_ENC_KEY`` is present and valid."""
    try:
        _master_key(settings)
    except ValueError:
        return False
    return True


def encrypt_api_key(plain: str, settings: Settings) -> str:
    """Encrypt an API key with AES-GCM; returns base64(nonce || ciphertext)."""
    key = _master_key(settings)
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(key).encrypt(nonce, plain.encode("utf-8"), None)
    return base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def decrypt_api_key(stored: str, settings: Settings) -> str:
    """Decrypt a stored API key; raises ``ValueError`` on any failure."""
    key = _master_key(settings)
    try:
        raw = base64.urlsafe_b64decode(stored.encode("ascii"))
        if len(raw) <= _NONCE_BYTES:
            raise ValueError("ciphertext too short")
        nonce = raw[:_NONCE_BYTES]
        ciphertext = raw[_NONCE_BYTES:]
        return AESGCM(key).decrypt(nonce, ciphertext, None).decode("utf-8")
    except Exception as exc:  # noqa: BLE001 - any decode/decrypt/auth failure is invalid
        raise ValueError("failed to decrypt stored API key") from exc


def hint_for_key(plain: str) -> str:
    """Masked hint showing only the last 4 characters (all masked for short keys)."""
    if len(plain) <= 4:
        return _MASK
    return _MASK + plain[-4:]


@dataclass(frozen=True)
class EffectiveLlmConfig:
    base_url: str
    model: str
    api_key: str | None = None
    api_style: str = "chat_completions"
    extra_headers: dict[str, str] = field(default_factory=dict)
    session_id: str | None = None
    source: str = "env"


def config_from_settings(settings: Settings) -> EffectiveLlmConfig:
    """Effective config built purely from environment settings (today's behavior)."""
    return EffectiveLlmConfig(
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        api_key=settings.llm_api_key or None,
        api_style=normalize_llm_api_style(settings.llm_api_style),
        extra_headers=parse_llm_extra_headers(settings.llm_extra_headers),
        session_id=settings.llm_session_id,
        source="env",
    )


def _default_session_factory() -> Callable[[], Session]:
    from ..db import get_sessionmaker

    return get_sessionmaker()


def resolve_llm_config(
    settings: Settings,
    session_factory: Callable[[], Session] | None = None,
) -> EffectiveLlmConfig:
    """Resolve the effective LLM config: DB singleton row wins, env is fallback.

    Any lookup/decrypt failure degrades to the env config. Never logs secrets.
    """
    env_cfg = config_from_settings(settings)
    session: Session | None = None
    try:
        factory = session_factory if session_factory is not None else _default_session_factory()
        session = factory()
        from ..models import LlmProviderSettings

        row = session.get(LlmProviderSettings, 1)
        if row is None:
            return env_cfg
        api_key: str | None = None
        if row.api_key_encrypted:
            try:
                api_key = decrypt_api_key(row.api_key_encrypted, settings)
            except ValueError:
                logger.warning("llm_settings_decrypt_failed_fallback_to_env")
                return env_cfg
        return EffectiveLlmConfig(
            base_url=row.base_url,
            model=row.model,
            api_key=api_key,
            api_style=normalize_llm_api_style(row.api_style),
            extra_headers=parse_llm_extra_headers(row.extra_headers),
            session_id=row.session_id,
            source="ui",
        )
    except Exception:  # noqa: BLE001 - DB unavailable/pre-migration must fall back to env
        logger.warning("llm_settings_lookup_failed_fallback_to_env")
        return env_cfg
    finally:
        if session is not None:
            with contextlib.suppress(Exception):
                session.close()


__all__ = [
    "EffectiveLlmConfig",
    "config_from_settings",
    "decrypt_api_key",
    "encrypt_api_key",
    "encryption_configured",
    "hint_for_key",
    "resolve_llm_config",
]
