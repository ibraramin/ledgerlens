"""Dedicated single-concurrency LLM queue task (Plan 6, spec §11/§14).

The document worker never calls llama-server directly when ``LL_LLM_QUEUE_ENABLED=true``:
it dispatches here so GPU work is serialized by the ``llm`` queue worker (concurrency 1).
Failures are returned as data so the caller falls back to the deterministic tier.
"""

from __future__ import annotations

import time
from typing import Any

from ..celery_app import celery_app
from ..config import get_settings
from ..observability.metrics import observe_llm
from .llm import build_provider_from_config
from .llm_config import resolve_llm_config


@celery_app.task(
    name="ledgerlens.llm_complete",
    acks_late=True,
    reject_on_worker_lost=True,
)
def llm_complete(
    *,
    system: str,
    user: str,
    schema: dict[str, Any],
    schema_name: str = "invoice_extraction",
    timeout_s: float = 60.0,
    max_tokens: int = 2048,
    budget_s: float = 60.0,
) -> dict[str, Any]:
    settings = get_settings()
    if settings.extraction_mode == "never":
        return {
            "ok": False,
            "model": settings.llm_model,
            "data": None,
            "raw_text": None,
            "latency_ms": 0,
            "error": "llm_disabled",
            "usage": {},
            "attempts": 0,
        }
    provider = build_provider_from_config(
        resolve_llm_config(settings), max_retries=settings.llm_max_retries
    )
    if provider is None:
        return {
            "ok": False,
            "model": settings.llm_model,
            "data": None,
            "raw_text": None,
            "latency_ms": 0,
            "error": "llm_disabled",
            "usage": {},
            "attempts": 0,
        }
    started = time.perf_counter()
    try:
        result = provider._extract_json_local(
            system=system,
            user=user,
            schema=schema,
            schema_name=schema_name,
            timeout_s=min(float(timeout_s), max(0.1, float(budget_s))),
            max_tokens=max_tokens,
            deadline=started + max(0.1, float(budget_s)),
        )
    finally:
        provider.close()
    observe_llm("ok" if result.ok else "error", time.perf_counter() - started)
    return {
        "ok": result.ok,
        "model": result.model,
        "data": result.data,
        "raw_text": result.raw_text,
        "latency_ms": result.latency_ms,
        "error": result.error,
        "usage": result.usage,
        "attempts": result.attempts,
    }


__all__ = ["llm_complete"]
