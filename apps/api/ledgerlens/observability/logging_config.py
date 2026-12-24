"""structlog JSON logging with request_id context + secret redaction.

Every log line (stdlib ``logging`` and structlog) passes through :func:`redact_processor`:
bearer tokens, LedgerLens API tokens and secret-bearing keys are replaced before rendering.
Document text is never logged by application code.
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Mapping, MutableMapping
from typing import Any

import structlog

from ..config import get_settings

_REDACTED = "[REDACTED]"
_SENSITIVE_KEYS = frozenset(
    {
        "authorization",
        "password",
        "password_hash",
        "token",
        "token_hash",
        "access_token",
        "refresh_token",
        "api_token",
        "api_key",
        "secret",
        "jwt_secret",
        "metrics_token",
        "llm_api_key",
        "llm_api_key_encrypted",
        "api_key_encrypted",
        "llm_settings_enc_key",
        "ocr_vlm_api_key",
        "llm_extra_headers",
        "extra_headers",
        "llm_session_id",
        "admin_password",
        "cookie",
        "set-cookie",
    }
)
_BEARER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")
_API_TOKEN_RE = re.compile(r"\bll_[0-9a-fA-F]{8}_[A-Za-z0-9_-]+")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b")
_KV_RE = re.compile(
    r"(?i)\b(password|passwd|token|secret|api[_-]?key|authorization)\s*[:=]\s*"
    r"[\"']?([^\s,;\"'}]+)"
)

_configured = False


def _scrub_text(value: str) -> str:
    value = _BEARER_RE.sub(f"Bearer {_REDACTED}", value)
    value = _API_TOKEN_RE.sub(_REDACTED, value)
    value = _JWT_RE.sub(_REDACTED, value)
    value = _KV_RE.sub(lambda match: f"{match.group(1)}={_REDACTED}", value)
    return value


def _scrub_value(value: Any) -> Any:  # noqa: ANN401
    if isinstance(value, str):
        return _scrub_text(value)
    if isinstance(value, dict):
        return {
            key: (_REDACTED if str(key).lower() in _SENSITIVE_KEYS else _scrub_value(item))
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return type(value)(_scrub_value(item) for item in value)
    return value


def redact_processor(
    _logger: Any, _method_name: str, event_dict: MutableMapping[str, Any]
) -> Mapping[str, Any]:
    """structlog processor: redact sensitive keys + token patterns in every field."""
    return {
        key: (_REDACTED if str(key).lower() in _SENSITIVE_KEYS else _scrub_value(value))
        for key, value in event_dict.items()
    }


def configure_logging(*, force: bool = False) -> None:
    """Configure stdlib + structlog to emit redacted JSON (idempotent)."""
    global _configured
    if _configured and not force:
        return
    settings = get_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]
    renderer: Any = (
        structlog.processors.JSONRenderer()
        if settings.log_json
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.stdlib.ExtraAdder(),
            structlog.processors.TimeStamper(fmt="iso", utc=True),
        ],
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            redact_processor,
            renderer,
        ],
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    structlog.configure(
        processors=[
            *shared_processors,
            redact_processor,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        wrapper_class=structlog.stdlib.BoundLogger,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=False,
    )
    _configured = True


def is_configured() -> bool:
    return _configured
