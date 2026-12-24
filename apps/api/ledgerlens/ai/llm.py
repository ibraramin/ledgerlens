"""Local LLM provider for Tier-B extraction (Plan 3).

OpenAI-compatible client for a llama.cpp ``llama-server`` (or any compatible endpoint —
the same provider covers an optional cloud adapter; it is never required). Guarantees:

- JSON-schema-constrained responses (``response_format`` json_schema, ``--jinja`` on server),
  temperature 0, deterministic output;
- bounded timeouts and retries (transient 5xx/timeouts only), never raises across the
  pipeline boundary — failures return ``LlmResult(ok=False)`` so the deterministic tier
  continues;
- in-process serialization (GPU concurrency 1).
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from ..config import (
    Settings,
    get_settings,
    normalize_llm_api_style,
)
from ..observability.metrics import observe_llm
from .llm_config import EffectiveLlmConfig, resolve_llm_config
from .schema import responses_strict_schema

# Serialize chat calls inside one worker process (llama-server itself is single-slot).
_CALL_LOCK = threading.Lock()

_RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


@dataclass(frozen=True)
class LlmResult:
    ok: bool
    model: str = ""
    data: dict[str, Any] | None = None
    raw_text: str | None = None
    latency_ms: int = 0
    error: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    attempts: int = 1


class LlmProvider(Protocol):
    """Interface implemented by local (llama.cpp) and optional cloud adapters."""

    model: str

    def health(self, timeout_s: float = 2.0) -> bool: ...

    def extract_json(
        self,
        *,
        system: str,
        user: str,
        schema: dict[str, Any],
        schema_name: str = "invoice_extraction",
        timeout_s: float = 60.0,
        max_tokens: int = 2048,
        deadline: float | None = None,
    ) -> LlmResult: ...


def _root_url(base_url: str) -> str:
    base = base_url.rstrip("/")
    if base.endswith("/v1"):
        return base[: -len("/v1")]
    return base


class OpenAICompatibleProvider:
    """OpenAI-compatible provider (chat completions or responses API) with JSON-schema output."""

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        api_key: str | None = None,
        max_retries: int = 1,
        transport: httpx.BaseTransport | None = None,
        api_style: str = "chat_completions",
        extra_headers: dict[str, str] | None = None,
        session_id: str | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.max_retries = max(0, int(max_retries))
        self.api_style = normalize_llm_api_style(api_style)
        self.session_id = (session_id or "").strip() or uuid.uuid4().hex
        headers = httpx.Headers(
            {
                "Content-Type": "application/json",
                "User-Agent": "ledgerlens",
                "x-session-id": self.session_id,
            }
        )
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        for name, value in (extra_headers or {}).items():
            if isinstance(name, str) and name and isinstance(value, str):
                headers[name] = value
        self._client = httpx.Client(
            base_url=self.base_url,
            headers=headers,
            timeout=httpx.Timeout(60.0, connect=5.0),
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def health(self, timeout_s: float = 2.0) -> bool:
        candidates = [f"{_root_url(self.base_url)}/health", f"{self.base_url}/models"]
        for url in candidates:
            try:
                response = self._client.get(url, timeout=timeout_s)
                if response.status_code == 200:
                    return True
            except httpx.HTTPError:
                continue
        return False

    def extract_json(
        self,
        *,
        system: str,
        user: str,
        schema: dict[str, Any],
        schema_name: str = "invoice_extraction",
        timeout_s: float = 60.0,
        max_tokens: int = 2048,
        deadline: float | None = None,
    ) -> LlmResult:
        """Complete a JSON-schema call, optionally routed through the dedicated ``llm`` queue."""
        if get_settings().llm_queue_enabled:
            return self._extract_json_via_queue(
                system=system,
                user=user,
                schema=schema,
                schema_name=schema_name,
                timeout_s=timeout_s,
                max_tokens=max_tokens,
                deadline=deadline,
            )
        result = self._extract_json_local(
            system=system,
            user=user,
            schema=schema,
            schema_name=schema_name,
            timeout_s=timeout_s,
            max_tokens=max_tokens,
            deadline=deadline,
        )
        observe_llm("ok" if result.ok else "error", result.latency_ms / 1000.0)
        return result

    def _extract_json_via_queue(
        self,
        *,
        system: str,
        user: str,
        schema: dict[str, Any],
        schema_name: str,
        timeout_s: float,
        max_tokens: int,
        deadline: float | None,
    ) -> LlmResult:
        """Dispatch to the single-concurrency ``llm`` worker; degrade gracefully when absent."""
        settings = get_settings()
        started = time.perf_counter()
        budget = float(timeout_s)
        if deadline is not None:
            budget = min(budget, max(0.1, deadline - time.perf_counter()))
        try:
            from celery.result import allow_join_result

            from .llm_tasks import llm_complete

            async_result = llm_complete.apply_async(
                kwargs={
                    "system": system,
                    "user": user,
                    "schema": schema,
                    "schema_name": schema_name,
                    "timeout_s": timeout_s,
                    "max_tokens": max_tokens,
                    "budget_s": budget,
                },
                queue=settings.llm_queue_name,
            )
            # The document worker is itself a Celery task; Celery blocks result.get()
            # inside tasks unless explicitly allowed. The dedicated llm queue worker is
            # a different process/pool, so waiting here cannot deadlock this worker.
            with allow_join_result():
                raw: Any = async_result.get(timeout=budget + 1.0)
        except Exception as exc:  # noqa: BLE001 - LLM tier must never fail the pipeline
            return LlmResult(
                ok=False,
                model=self.model,
                latency_ms=int((time.perf_counter() - started) * 1000),
                error=f"llm_queue_unavailable:{type(exc).__name__}",
            )
        if not isinstance(raw, dict):
            return LlmResult(
                ok=False,
                model=self.model,
                latency_ms=int((time.perf_counter() - started) * 1000),
                error="llm_queue_bad_result",
            )
        model = str(raw.get("model") or self.model)
        data = raw.get("data") if isinstance(raw.get("data"), dict) else None
        ok = bool(raw.get("ok")) and data is not None
        result = LlmResult(
            ok=ok,
            model=model,
            data=data if ok else None,
            raw_text=raw.get("raw_text") if isinstance(raw.get("raw_text"), str) else None,
            latency_ms=int(raw.get("latency_ms") or int((time.perf_counter() - started) * 1000)),
            error=None if ok else str(raw.get("error") or "llm_queue_error"),
            usage=dict(raw["usage"]) if isinstance(raw.get("usage"), dict) else {},
            attempts=int(raw.get("attempts") or 1),
        )
        return result

    def _extract_json_local(
        self,
        *,
        system: str,
        user: str,
        schema: dict[str, Any],
        schema_name: str = "invoice_extraction",
        timeout_s: float = 60.0,
        max_tokens: int = 2048,
        deadline: float | None = None,
    ) -> LlmResult:
        """POST a schema-constrained completion (chat completions or responses style).

        ``deadline`` is an absolute ``time.perf_counter()`` timestamp; every attempt's
        timeout is clamped to the remaining budget so retries can never exceed it.
        """
        if self.api_style == "responses":
            endpoint = "/responses"
            payload: dict[str, Any] = {
                "model": self.model,
                "instructions": system,
                "input": user,
                "temperature": 0,
                "max_output_tokens": max_tokens,
                "stream": False,
                "text": {
                    "format": {
                        "type": "json_schema",
                        "name": schema_name,
                        "schema": responses_strict_schema(schema),
                        "strict": True,
                    }
                },
            }
        else:
            endpoint = "/chat/completions"
            payload = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0,
                "max_tokens": max_tokens,
                "stream": False,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": schema_name, "schema": schema, "strict": True},
                },
            }
        started = time.perf_counter()
        last_error = "unknown error"
        attempts = 0
        for attempt in range(self.max_retries + 1):
            if deadline is not None and deadline - time.perf_counter() <= 0.2:
                last_error = "llm_timeout"
                break
            attempts = attempt + 1
            try:
                with _CALL_LOCK:
                    attempt_timeout = timeout_s
                    if deadline is not None:
                        remaining = deadline - time.perf_counter()
                        if remaining <= 0.2:
                            last_error = "llm_timeout"
                            break
                        attempt_timeout = min(timeout_s, max(0.1, remaining))
                    response = self._client.post(
                        endpoint, json=payload, timeout=attempt_timeout
                    )
            except httpx.TimeoutException:
                last_error = "llm_timeout"
                if attempt < self.max_retries and (
                    deadline is None or deadline - time.perf_counter() > 0.5
                ):
                    time.sleep(0.25 * (attempt + 1))
                    continue
                break
            except httpx.HTTPError as exc:
                last_error = f"llm_transport_error:{type(exc).__name__}"
                if attempt < self.max_retries and (
                    deadline is None or deadline - time.perf_counter() > 0.5
                ):
                    time.sleep(0.25 * (attempt + 1))
                    continue
                break

            latency_ms = int((time.perf_counter() - started) * 1000)
            if response.status_code in _RETRYABLE_STATUS:
                last_error = f"llm_http_{response.status_code}"
                if attempt < self.max_retries and (
                    deadline is None or deadline - time.perf_counter() > 0.5
                ):
                    time.sleep(0.25 * (attempt + 1))
                    continue
                break
            if response.status_code != 200:
                # Non-retryable client error (e.g. unsupported response_format).
                return LlmResult(
                    ok=False,
                    model=self.model,
                    latency_ms=latency_ms,
                    error=f"llm_http_{response.status_code}",
                    attempts=attempts,
                )
            try:
                body = response.json()
                if self.api_style == "responses":
                    content = _extract_responses_text(body)
                else:
                    content = _extract_chat_content(body)
                if not isinstance(content, str):
                    raise ValueError("content is not a string")
                data = parse_llm_json(content)
                if data is None:
                    return LlmResult(
                        ok=False,
                        model=self.model,
                        raw_text=content[:4000],
                        latency_ms=latency_ms,
                        error="llm_invalid_json",
                        attempts=attempts,
                    )
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                return LlmResult(
                    ok=False,
                    model=self.model,
                    latency_ms=latency_ms,
                    error=f"llm_bad_response:{type(exc).__name__}",
                    attempts=attempts,
                )
            usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
            return LlmResult(
                ok=True,
                model=str(body.get("model") or self.model),
                data=data,
                raw_text=content[:4000],
                latency_ms=latency_ms,
                usage=dict(usage),
                attempts=attempts,
            )

        latency_ms = int((time.perf_counter() - started) * 1000)
        return LlmResult(
            ok=False,
            model=self.model,
            latency_ms=latency_ms,
            error=last_error,
            attempts=attempts,
        )


def _extract_chat_content(body: Any) -> str:
    """Extract assistant text from a chat-completions body (string or content-part list)."""
    if not isinstance(body, dict):
        raise ValueError("response body is not an object")
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ValueError("response body missing choices")
    message = choices[0].get("message")
    if not isinstance(message, dict):
        raise ValueError("response body missing message")
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for entry in content:
            if isinstance(entry, str):
                parts.append(entry)
            elif isinstance(entry, dict):
                entry_type = entry.get("type")
                text = entry.get("text")
                if isinstance(text, str) and entry_type in (None, "text", "output_text"):
                    parts.append(text)
        return "".join(parts)
    raise ValueError("content is not a string")


def _extract_responses_text(body: Any) -> str:
    """Extract assistant text from a Responses-API body (``output[]`` or ``output_text``)."""
    if not isinstance(body, dict):
        raise ValueError("response body is not an object")
    parts: list[str] = []
    output = body.get("output")
    if isinstance(output, list):
        for item in output:
            if not isinstance(item, dict):
                continue
            item_type = item.get("type")
            if item_type in {"reasoning", "reasoning_text"}:
                continue
            item_parts: list[str] = []
            content = item.get("content")
            if isinstance(content, str):
                if content:
                    item_parts.append(content)
            elif isinstance(content, list):
                for entry in content:
                    if not isinstance(entry, dict):
                        continue
                    entry_type = entry.get("type")
                    if entry_type in {"reasoning_text", "summary_text", "refusal"}:
                        continue
                    text = entry.get("text")
                    if isinstance(text, str) and entry_type in (None, "output_text", "text"):
                        item_parts.append(text)
            if not item_parts:
                direct = item.get("text")
                if isinstance(direct, str):
                    item_parts.append(direct)
            parts.extend(item_parts)
    if not parts:
        fallback = body.get("output_text")
        if isinstance(fallback, str):
            parts.append(fallback)
    return "".join(parts)


def _reject_constant(token: str) -> Any:
    raise ValueError(f"invalid JSON constant {token}")


def parse_llm_json(content: str) -> dict[str, Any] | None:
    """Strictly parse an LLM JSON object; prose, fences or NaN/inf are rejected."""
    stripped = content.strip()
    if not stripped.startswith("{"):
        return None
    try:
        parsed = json.loads(stripped, parse_constant=_reject_constant)
    except (ValueError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def build_provider_from_config(
    cfg: EffectiveLlmConfig, *, max_retries: int = 1
) -> OpenAICompatibleProvider | None:
    """Construct a provider from an effective config; None when the URL is blank."""
    if not cfg.base_url.strip():
        return None
    return OpenAICompatibleProvider(
        cfg.base_url,
        cfg.model,
        api_key=cfg.api_key,
        max_retries=max_retries,
        api_style=cfg.api_style,
        extra_headers=dict(cfg.extra_headers),
        session_id=cfg.session_id,
    )


def build_provider(settings: Settings) -> LlmProvider | None:
    """Return a provider for the configured mode, or None when the LLM tier is disabled."""
    if settings.extraction_mode == "never":
        return None
    cfg = resolve_llm_config(settings)
    return build_provider_from_config(cfg, max_retries=settings.llm_max_retries)


__all__ = [
    "LlmProvider",
    "LlmResult",
    "OpenAICompatibleProvider",
    "build_provider",
    "build_provider_from_config",
    "parse_llm_json",
]
