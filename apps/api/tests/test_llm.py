from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from ledgerlens.ai.llm import (
    OpenAICompatibleProvider,
    build_provider,
    parse_llm_json,
)
from ledgerlens.ai.schema import (
    INVOICE_JSON_SCHEMA,
    INVOICE_JSON_SCHEMA_RESPONSES,
    canonicalize_llm_output,
    field_paths,
    responses_strict_schema,
    strict_object_violations,
)
from ledgerlens.config import (
    Settings,
    normalize_llm_api_style,
    parse_llm_extra_headers,
)

_MESSAGES: list[dict[str, Any]] = []


def _ok_body(content: str, model: str = "stub-model") -> dict[str, Any]:
    return {
        "model": model,
        "choices": [{"message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }


def _provider(handler: Any, **kwargs: Any) -> OpenAICompatibleProvider:
    transport = httpx.MockTransport(handler)
    return OpenAICompatibleProvider(
        "http://llm.test/v1", "stub-model", transport=transport, **kwargs
    )


def test_extract_json_sends_schema_and_parses_response() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        payload = {"data": {"invoice_number": "INV-1"}, "field_refs": {}, "warnings": []}
        return httpx.Response(200, json=_ok_body(json.dumps(payload)))

    provider = _provider(handler)
    result = provider.extract_json(
        system="sys", user="usr", schema=INVOICE_JSON_SCHEMA, timeout_s=5, max_tokens=256
    )
    assert result.ok and result.data == {
        "data": {"invoice_number": "INV-1"},
        "field_refs": {},
        "warnings": [],
    }
    assert captured["url"].endswith("/v1/chat/completions")
    body = captured["body"]
    assert body["temperature"] == 0
    assert body["messages"][0] == {"role": "system", "content": "sys"}
    assert body["response_format"]["type"] == "json_schema"
    schema = body["response_format"]["json_schema"]
    assert schema["strict"] is True and schema["name"] == "invoice_extraction"
    assert schema["schema"] == INVOICE_JSON_SCHEMA
    assert schema["schema"]["properties"]["field_refs"] == {
        "type": "object",
        "additionalProperties": {"type": "array", "items": {"type": "string"}},
    }
    assert result.model == "stub-model"
    assert result.attempts == 1


def test_retries_transient_then_succeeds() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, json={"error": "busy"})
        return httpx.Response(200, json=_ok_body('{"data": {}, "field_refs": {}, "warnings": []}'))

    provider = _provider(handler, max_retries=1)
    result = provider.extract_json(system="s", user="u", schema={}, timeout_s=5, max_tokens=10)
    assert result.ok and calls["n"] == 2 and result.attempts == 2


def test_attempt_timeout_clamped_to_deadline_and_retry_suppressed() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ReadTimeout("slow", request=request)

    provider = _provider(handler, max_retries=3)
    started = time.perf_counter()
    result = provider.extract_json(
        system="s", user="u", schema={}, timeout_s=30, max_tokens=10,
        deadline=started + 0.4,
    )
    elapsed = time.perf_counter() - started
    assert not result.ok and result.error == "llm_timeout"
    assert calls["n"] == 1  # deadline exhausted -> no further attempts
    assert elapsed < 1.5


def test_expired_deadline_skips_request() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json=_ok_body("{}"))

    provider = _provider(handler)
    result = provider.extract_json(
        system="s", user="u", schema={}, timeout_s=30, max_tokens=10,
        deadline=time.perf_counter() - 1,
    )
    assert not result.ok and result.error == "llm_timeout"
    assert calls["n"] == 0


def test_retries_on_timeout_then_fails_cleanly() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ReadTimeout("slow", request=request)

    provider = _provider(handler, max_retries=1)
    result = provider.extract_json(system="s", user="u", schema={}, timeout_s=1, max_tokens=10)
    assert not result.ok and result.error == "llm_timeout"
    assert calls["n"] == 2


def test_non_retryable_400_stops_immediately() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(400, json={"error": "bad schema"})

    provider = _provider(handler, max_retries=2)
    result = provider.extract_json(system="s", user="u", schema={}, timeout_s=5, max_tokens=10)
    assert not result.ok and result.error == "llm_http_400"
    assert calls["n"] == 1


def test_prose_or_markdown_is_rejected() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json=_ok_body('```json\n{"data": {}, "field_refs": {}, "warnings": []}\n```')
        )

    provider = _provider(handler)
    result = provider.extract_json(system="s", user="u", schema={}, timeout_s=5, max_tokens=10)
    assert not result.ok and result.error == "llm_invalid_json"
    assert result.raw_text and "```json" in result.raw_text


def test_malformed_response_shape() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": []})

    provider = _provider(handler)
    result = provider.extract_json(system="s", user="u", schema={}, timeout_s=5, max_tokens=10)
    assert (
        not result.ok and result.error is not None and result.error.startswith("llm_bad_response")
    )


def test_parse_llm_json_strictness() -> None:
    assert parse_llm_json('{"a": 1}') == {"a": 1}
    assert parse_llm_json(' here you go: {"a": 1}') is None
    assert parse_llm_json("[1, 2]") is None
    assert parse_llm_json('{"a": NaN}') is None
    assert parse_llm_json('{"a": Infinity}') is None
    assert parse_llm_json("not json") is None


def test_health_probe_uses_root_health_then_models() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path == "/health":
            return httpx.Response(200, text="ok")
        return httpx.Response(404)

    provider = _provider(handler)
    assert provider.health() is True
    assert seen == ["http://llm.test/health"]


def test_health_probe_false_when_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    assert _provider(handler).health() is False


def test_connection_error_is_returned_not_raised() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    provider = _provider(handler, max_retries=0)
    result = provider.extract_json(system="s", user="u", schema={}, timeout_s=1, max_tokens=10)
    assert not result.ok and result.error == "llm_transport_error:ConnectError"


def test_build_provider_respects_mode() -> None:
    assert build_provider(Settings(extraction_mode="never")) is None
    assert build_provider(Settings(extraction_mode="auto", llm_base_url="")) is None
    provider = build_provider(
        Settings(extraction_mode="always", llm_base_url="http://127.0.0.1:8081/v1")
    )
    assert provider is not None
    assert provider.model == "qwen3-4b-instruct-2507"


# ---------------------------------------------------------------------------
# generic provider configuration: headers, session id, responses API style
# ---------------------------------------------------------------------------


def test_chat_sends_default_headers_and_stable_session_id() -> None:
    seen: list[httpx.Headers] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers)
        return httpx.Response(200, json=_ok_body('{"data": {}, "field_refs": {}, "warnings": []}'))

    provider = _provider(handler)
    assert provider.api_style == "chat_completions"
    assert provider.session_id
    for _ in range(2):
        result = provider.extract_json(system="s", user="u", schema={}, timeout_s=5, max_tokens=10)
        assert result.ok
    assert len(seen) == 2
    assert seen[0]["user-agent"] == "ledgerlens"
    assert seen[0]["x-session-id"] == provider.session_id
    assert seen[1]["x-session-id"] == provider.session_id


def test_extra_headers_are_sent_and_override_defaults() -> None:
    captured: dict[str, httpx.Headers] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = request.headers
        return httpx.Response(200, json=_ok_body('{"data": {}, "field_refs": {}, "warnings": []}'))

    provider = _provider(
        handler,
        api_key="sk-test",
        extra_headers={
            "X-Custom": "custom-value",
            "User-Agent": "custom-agent",
            "x-session-id": "fixed-session",
            "authorization": "Bearer extra-token",
        },
    )
    result = provider.extract_json(system="s", user="u", schema={}, timeout_s=5, max_tokens=10)
    assert result.ok
    headers = captured["headers"]
    assert headers["x-custom"] == "custom-value"
    assert headers["user-agent"] == "custom-agent"
    assert headers["x-session-id"] == "fixed-session"
    assert headers["authorization"] == "Bearer extra-token"
    assert headers.get_list("user-agent") == ["custom-agent"]
    assert headers.get_list("x-session-id") == ["fixed-session"]
    assert headers.get_list("authorization") == ["Bearer extra-token"]


def test_explicit_session_id_is_used() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    provider = _provider(handler, session_id="configured-session")
    assert provider.session_id == "configured-session"
    assert provider._client.headers["x-session-id"] == "configured-session"


def test_responses_style_request_and_output_array_parsing() -> None:
    captured: dict[str, Any] = {}
    payload = {"data": {"invoice_number": "INV-9"}, "field_refs": {}, "warnings": []}
    content_json = json.dumps(payload)

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        assert request.headers["x-session-id"]
        assert request.headers["user-agent"] == "ledgerlens"
        return httpx.Response(
            200,
            json={
                "model": "resp-model",
                "output": [
                    {
                        "type": "reasoning",
                        "content": [{"type": "reasoning_text", "text": "ignored"}],
                    },
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": content_json}],
                    },
                ],
                "usage": {"input_tokens": 12, "output_tokens": 4},
            },
        )

    provider = _provider(handler, api_style="responses")
    result = provider.extract_json(
        system="sys", user="usr", schema=INVOICE_JSON_SCHEMA, timeout_s=5, max_tokens=256
    )
    assert result.ok and result.data == payload
    assert result.model == "resp-model"
    assert result.usage == {"input_tokens": 12, "output_tokens": 4}
    assert captured["url"].endswith("/v1/responses")
    body = captured["body"]
    assert body["model"] == "stub-model"
    assert body["instructions"] == "sys"
    assert body["input"] == "usr"
    assert body["temperature"] == 0
    assert body["max_output_tokens"] == 256
    assert "messages" not in body and "response_format" not in body
    fmt = body["text"]["format"]
    assert fmt["type"] == "json_schema"
    assert fmt["name"] == "invoice_extraction"
    assert fmt["strict"] is True
    assert fmt["schema"] == INVOICE_JSON_SCHEMA_RESPONSES
    assert fmt["schema"] != INVOICE_JSON_SCHEMA
    assert "properties" in fmt["schema"]["properties"]["field_refs"]
    # The caller's original schema is never mutated.
    assert "properties" not in INVOICE_JSON_SCHEMA["properties"]["field_refs"]


def test_responses_style_output_text_fallback_and_retry() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, json={"error": "busy"})
        return httpx.Response(
            200,
            json={
                "model": "resp-model",
                "output": [],
                "output_text": '{"data": {}, "field_refs": {}, "warnings": []}',
            },
        )

    provider = _provider(handler, api_style="responses", max_retries=1)
    result = provider.extract_json(system="s", user="u", schema={}, timeout_s=5, max_tokens=10)
    assert result.ok and result.data == {"data": {}, "field_refs": {}, "warnings": []}
    assert calls["n"] == 2
    assert result.attempts == 2


def test_responses_style_errors_returned_not_raised() -> None:
    bad_status = _provider(
        lambda request: httpx.Response(400, json={"error": "bad"}),
        api_style="responses",
        max_retries=2,
    )
    result = bad_status.extract_json(system="s", user="u", schema={}, timeout_s=5, max_tokens=10)
    assert not result.ok and result.error == "llm_http_400" and result.attempts == 1

    invalid_json = _provider(
        lambda request: httpx.Response(
            200,
            json={
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": "not json"}],
                    }
                ]
            },
        ),
        api_style="responses",
    )
    result = invalid_json.extract_json(
        system="s", user="u", schema={}, timeout_s=5, max_tokens=10
    )
    assert not result.ok and result.error == "llm_invalid_json"

    bad_shape = _provider(
        lambda request: httpx.Response(200, json=["not", "an", "object"]),
        api_style="responses",
    )
    result = bad_shape.extract_json(system="s", user="u", schema={}, timeout_s=5, max_tokens=10)
    assert not result.ok and result.error is not None
    assert result.error.startswith("llm_bad_response")


def test_responses_prefers_content_parts_over_duplicate_top_level_text() -> None:
    payload = {"data": {"invoice_number": "INV-9"}, "field_refs": {}, "warnings": []}
    content_json = json.dumps(payload)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "resp-model",
                "output": [
                    {
                        "type": "message",
                        "text": content_json,
                        "content": [{"type": "output_text", "text": content_json}],
                    }
                ],
            },
        )

    provider = _provider(handler, api_style="responses")
    result = provider.extract_json(system="s", user="u", schema={}, timeout_s=5, max_tokens=10)
    assert result.ok and result.data == payload


def test_responses_reasoning_only_output_is_invalid_json() -> None:
    payload = {"data": {"invoice_number": "INV-REASON"}, "field_refs": {}, "warnings": []}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "resp-model",
                "output": [
                    {
                        "type": "reasoning",
                        "content": [{"type": "reasoning_text", "text": json.dumps(payload)}],
                    }
                ],
            },
        )

    provider = _provider(handler, api_style="responses")
    result = provider.extract_json(system="s", user="u", schema={}, timeout_s=5, max_tokens=10)
    assert not result.ok
    assert result.error == "llm_invalid_json"
    assert result.attempts == 1
    assert result.raw_text == ""


def test_chat_completions_accepts_list_form_content_parts() -> None:
    payload = {"data": {"invoice_number": "INV-LIST"}, "field_refs": {}, "warnings": []}
    content_json = json.dumps(payload)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "stub-model",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": [
                                {"type": "text", "text": content_json[:12]},
                                {"type": "output_text", "text": content_json[12:]},
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    provider = _provider(handler)
    result = provider.extract_json(system="s", user="u", schema={}, timeout_s=5, max_tokens=10)
    assert result.ok and result.data == payload


def test_health_probe_works_for_responses_style() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path == "/health":
            return httpx.Response(200, text="ok")
        return httpx.Response(404)

    provider = _provider(handler, api_style="responses")
    assert provider.health() is True
    assert seen == ["http://llm.test/health"]


def test_extra_headers_json_parsing_is_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    assert parse_llm_extra_headers('{"X-Test":"v","n":1}') == {"X-Test": "v", "n": "1"}
    assert parse_llm_extra_headers("not-json") == {}
    assert parse_llm_extra_headers('["X-Test"]') == {}
    assert parse_llm_extra_headers("") == {}
    assert parse_llm_extra_headers(None) == {}
    assert parse_llm_extra_headers('{"Bad\\nName":"v","X-Ok":"ok"}') == {"X-Ok": "ok"}

    monkeypatch.setenv("LL_LLM_EXTRA_HEADERS", "{broken")
    settings = Settings(_env_file=None)
    assert parse_llm_extra_headers(settings.llm_extra_headers) == {}

    monkeypatch.setenv("LL_LLM_EXTRA_HEADERS", json.dumps({"X-Env": "1"}))
    settings = Settings(_env_file=None)
    assert parse_llm_extra_headers(settings.llm_extra_headers) == {"X-Env": "1"}

    assert normalize_llm_api_style("responses") == "responses"
    assert normalize_llm_api_style("chat_completions") == "chat_completions"
    assert normalize_llm_api_style("unknown") == "chat_completions"
    assert normalize_llm_api_style(None) == "chat_completions"


def test_local_default_config_unchanged_and_build_provider_wires_new_fields() -> None:
    fields = Settings.model_fields
    assert fields["llm_base_url"].default == "http://127.0.0.1:8081/v1"
    assert fields["llm_model"].default == "qwen3-4b-instruct-2507"
    assert fields["llm_api_style"].default == "chat_completions"
    assert fields["llm_extra_headers"].default == "{}"
    assert fields["llm_session_id"].default is None

    provider = build_provider(
        Settings(
            _env_file=None,
            extraction_mode="always",
            llm_base_url="https://gateway.example.com/v1",
            llm_model="vendor/model-x",
            llm_api_key="sk-wire",
            llm_api_style="responses",
            llm_extra_headers='{"X-Route":"team-a"}',
            llm_session_id="stable-session",
        )
    )
    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider.api_style == "responses"
    assert provider.session_id == "stable-session"
    assert provider._client.headers["x-route"] == "team-a"
    assert provider._client.headers["authorization"] == "Bearer sk-wire"
    assert provider._client.headers["user-agent"] == "ledgerlens"
    provider.close()


def test_env_example_documents_llm_cloud_vars() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    text = (repo_root / "deploy" / ".env.example").read_text(encoding="utf-8")
    for var in (
        "LL_LLM_BASE_URL",
        "LL_LLM_MODEL",
        "LL_LLM_API_KEY",
        "LL_LLM_API_STYLE",
        "LL_LLM_EXTRA_HEADERS",
        "LL_LLM_SESSION_ID",
    ):
        assert var in text, f"{var} missing from deploy/.env.example"


# ---------------------------------------------------------------------------
# INVOICE_JSON_SCHEMA_RESPONSES (strict Responses-API variant)
# ---------------------------------------------------------------------------


def test_responses_schema_variant_is_strict_and_enumerates_field_refs() -> None:
    schema = INVOICE_JSON_SCHEMA_RESPONSES
    assert strict_object_violations(schema) == []
    paths = field_paths()
    assert len(paths) == 13
    field_refs = schema["properties"]["field_refs"]
    assert field_refs["type"] == "object"
    assert field_refs["additionalProperties"] is False
    assert list(field_refs["properties"].keys()) == paths
    assert field_refs["required"] == paths
    for name in paths:
        assert field_refs["properties"][name] == {
            "type": "array",
            "items": {"type": "string"},
        }


def test_responses_schema_variant_differs_from_original_only_in_field_refs() -> None:
    derived = INVOICE_JSON_SCHEMA_RESPONSES
    assert derived["properties"]["field_refs"] != INVOICE_JSON_SCHEMA["properties"]["field_refs"]
    expected = json.loads(json.dumps(INVOICE_JSON_SCHEMA))
    expected["properties"]["field_refs"] = derived["properties"]["field_refs"]
    assert derived == expected
    # Original stays in open-map form and is rejected by the strict invariant.
    original_field_refs = INVOICE_JSON_SCHEMA["properties"]["field_refs"]
    assert original_field_refs == {
        "type": "object",
        "additionalProperties": {"type": "array", "items": {"type": "string"}},
    }
    assert "properties" not in original_field_refs
    assert "required" not in original_field_refs
    violations = strict_object_violations(INVOICE_JSON_SCHEMA)
    assert any("field_refs" in violation for violation in violations)
    assert strict_object_violations(responses_strict_schema()) == []


def test_responses_strict_schema_selector_copies_and_is_idempotent() -> None:
    source = {"type": "object", "properties": {"x": {"type": "string"}}, "required": ["x"]}
    derived = responses_strict_schema(source)
    assert derived == source and derived is not source
    assert responses_strict_schema(INVOICE_JSON_SCHEMA) == INVOICE_JSON_SCHEMA_RESPONSES
    assert responses_strict_schema(INVOICE_JSON_SCHEMA_RESPONSES) == INVOICE_JSON_SCHEMA_RESPONSES
    assert responses_strict_schema() == INVOICE_JSON_SCHEMA_RESPONSES


def test_strict_object_violations_reports_missing_flags_and_required() -> None:
    bad = {
        "type": "object",
        "properties": {
            "a": {"type": "string"},
            "b": {
                "type": "object",
                "properties": {"c": {"type": "string"}},
                "additionalProperties": False,
            },
        },
        "required": ["a"],
        "additionalProperties": True,
    }
    violations = strict_object_violations(bad)
    assert any("root: additionalProperties" in item for item in violations)
    assert any("root: properties not required: ['b']" in item for item in violations)
    assert any("root.properties.b: properties not required: ['c']" in item for item in violations)


# ---------------------------------------------------------------------------
# canonicalize_llm_output (defensive post-validation)
# ---------------------------------------------------------------------------


def _valid_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "data": {
            "document_type": "invoice",
            "invoice_number": "INV-1",
            "invoice_date": "2026-01-15",
            "due_date": None,
            "supplier_name": "Acme Ltd",
            "supplier_address": None,
            "supplier_tax_id": None,
            "customer_name": None,
            "customer_address": None,
            "currency": "USD",
            "subtotal": 100.0,
            "tax": 10.0,
            "total": 110.0,
            "line_items": [
                {
                    "description": "Widget",
                    "quantity": 2,
                    "unit_price": 50,
                    "tax_rate": None,
                    "amount": 100.0,
                }
            ],
        },
        "field_refs": {"invoice_number": ["p1:L2"], "total": ["p1:L9"]},
        "warnings": [],
    }
    for key, value in overrides.items():
        if key in payload["data"]:
            payload["data"][key] = value
        else:
            payload[key] = value
    return payload


def test_canonicalize_valid_payload() -> None:
    canon = canonicalize_llm_output(_valid_payload())
    assert canon is not None
    assert canon.data["invoice_number"] == "INV-1"
    assert canon.data["invoice_date"] == "2026-01-15"
    assert canon.data["currency"] == "USD"
    assert canon.data["line_items"][0]["line_no"] == 1
    assert canon.rejected_values == 0
    assert canon.field_refs["invoice_number"] == ["p1:L2"]


def test_canonicalize_accepts_enumerated_field_refs_shape() -> None:
    refs: dict[str, list[str]] = {name: [] for name in field_paths()}
    refs["invoice_number"] = ["p1:L2"]
    refs["total"] = ["p1:L9"]
    canon = canonicalize_llm_output(_valid_payload(field_refs=refs))
    assert canon is not None
    assert canon.rejected_values == 0
    assert canon.field_refs == {"invoice_number": ["p1:L2"], "total": ["p1:L9"]}
    assert canon.data["invoice_number"] == "INV-1"


@pytest.mark.parametrize(
    "overrides,field",
    [
        ({"invoice_date": "31/02/2026"}, "invoice_date"),
        ({"invoice_date": "not a date"}, "invoice_date"),
        ({"currency": "XYZ"}, "currency"),
        ({"currency": "US"}, "currency"),
        ({"subtotal": "abc"}, "subtotal"),
        ({"total": None}, None),
    ],
)
def test_canonicalize_drops_invalid_values(overrides: dict[str, Any], field: str | None) -> None:
    canon = canonicalize_llm_output(_valid_payload(**overrides))
    assert canon is not None
    if field is not None:
        assert canon.data[field] is None
        assert any(field in warning for warning in canon.warnings)
    else:
        assert canon.data["total"] is None
        assert canon.rejected_values == 0  # explicit null is fine


def test_canonicalize_normalizes_lenient_date_and_currency() -> None:
    canon = canonicalize_llm_output(_valid_payload(invoice_date="15/01/2026", currency="usd"))
    assert canon is not None
    assert canon.data["invoice_date"] == "2026-01-15"
    assert canon.data["currency"] == "USD"
    assert canon.rejected_values == 0


def test_canonicalize_negative_amount_preserved_for_validation() -> None:
    canon = canonicalize_llm_output(_valid_payload(total=-5.0))
    assert canon is not None and canon.data["total"] == -5.0


def test_canonicalize_huge_numbers_do_not_crash() -> None:
    canon = canonicalize_llm_output(
        _valid_payload(total=1e30, subtotal="9" * 50, tax=2e12)
    )
    assert canon is not None
    assert canon.data["total"] is None
    assert canon.data["subtotal"] is None
    assert canon.data["tax"] is None  # strictly out of range (> 1e12)
    assert canon.rejected_values >= 3


def test_normalizers_bound_magnitude_before_quantize() -> None:
    from ledgerlens.pipeline.normalize import to_money, to_quantity

    assert to_money(1e30) is None
    assert to_money("9" * 50) is None
    assert to_money("1320.005") == 1320.0
    assert to_quantity(1e30) is None
    assert to_quantity("9" * 50) is None
    assert to_quantity(1.23456) == 1.2346


def test_canonicalize_rounds_money_and_quantities() -> None:
    canon = canonicalize_llm_output(
        _valid_payload(
            total=110.126,
            line_items=[
                {
                    "description": "X",
                    "quantity": 1.23456,
                    "unit_price": 0.005,
                    "tax_rate": 10.12345,
                    "amount": 10.005,
                }
            ],
        )
    )
    assert canon is not None
    assert canon.data["total"] == 110.13
    item = canon.data["line_items"][0]
    assert item["quantity"] == 1.2346
    assert item["tax_rate"] == 10.1234
    assert item["amount"] == 10.0


def test_canonicalize_drops_empty_line_items_and_caps() -> None:
    canon = canonicalize_llm_output(
        _valid_payload(
            line_items=[
                {
                    "description": None,
                    "quantity": 1,
                    "unit_price": None,
                    "tax_rate": None,
                    "amount": None,
                },
                {"description": "A", "quantity": 1, "unit_price": 1, "tax_rate": None, "amount": 1},
                "not a dict",
            ]
        ),
        max_line_items=1,
    )
    assert canon is not None
    assert len(canon.data["line_items"]) == 1
    assert canon.data["line_items"][0]["description"] == "A"
    assert canon.rejected_values >= 2


def test_canonicalize_invalid_document_type_and_shape() -> None:
    canon = canonicalize_llm_output(_valid_payload(document_type="receipt_ish"))
    assert canon is not None and canon.data["document_type"] == "unknown"
    assert canonicalize_llm_output({"data": "nope"}) is None
    assert canonicalize_llm_output(["list"]) is None
    assert canonicalize_llm_output(None) is None


def test_canonicalize_refs_sanitized() -> None:
    canon = canonicalize_llm_output(
        _valid_payload(
            field_refs={
                "total": ["p1:L9", "bad-ref", "p1:L9", "javascript:alert(1)"],
                "invoice_number": "not-a-list",
            }
        )
    )
    assert canon is not None
    assert canon.field_refs["total"] == ["p1:L9"]
    assert "invoice_number" not in canon.field_refs


def test_canonicalize_warnings_capped() -> None:
    payload = _valid_payload(warnings=[f"w{i}" for i in range(50)])
    canon = canonicalize_llm_output(payload)
    assert canon is not None
    assert len(canon.warnings) == 10
