"""Unit tests for the harness-only cloud vision probe (MockTransport, no network)."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import httpx
import pymupdf
import pytest
from eval.harness import vision_probe
from eval.harness.vision_probe import (
    ProbeConfig,
    build_request,
    load_probe_config,
    main,
    parse_response_body,
    prepare_page_one,
    probe_documents,
)

from ledgerlens.ai.schema import INVOICE_JSON_SCHEMA, INVOICE_JSON_SCHEMA_RESPONSES

_EXTRACTED = {
    "data": {
        "invoice_number": "INV-1",
        "invoice_date": None,
        "supplier_name": None,
        "customer_name": None,
        "currency": "USD",
        "subtotal": None,
        "tax": None,
        "total": 10.0,
        "line_items": [],
    },
    "field_refs": {},
    "warnings": [],
}


def _doc(tmp_path: Path, name: str = "receipt.jpg", **extra: Any) -> dict[str, Any]:
    path = tmp_path / name
    if not path.exists():
        path.write_bytes(b"\xff\xd8\xff-fake-jpeg-bytes")
    doc = {
        "id": "sroie-test-1",
        "subset": "sroie",
        "file": str(path),
        "filename": name,
        "kind": "image",
        "gt": {"invoice_number": "INV-1", "total": 10.0, "currency": "USD", "line_items": []},
        "present_fields": ["invoice_number", "total", "currency"],
        "known_null_fields": [],
    }
    doc.update(extra)
    return doc


def _config(api_style: str = "chat_completions", **extra: Any) -> ProbeConfig:
    values: dict[str, Any] = {
        "base_url": "https://cloud.example.test/v1",
        "model": "stub-vision-model",
        "api_key": "sk-test-key",
        "api_style": api_style,
        "extra_headers": {"X-Vendor": "probe"},
        "session_id": "sid-test",
        "timeout_s": 5.0,
        "dpi": 150,
    }
    values.update(extra)
    return ProbeConfig(**values)


def _chat_body(content: str, model: str = "vision-model-a") -> dict[str, Any]:
    return {
        "model": model,
        "choices": [{"message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }


def test_chat_completions_request_shape_and_scoring(tmp_path: Path) -> None:
    doc = _doc(tmp_path)
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=_chat_body(json.dumps(_EXTRACTED)))

    config = _config(extra_headers={"X-Vendor": "probe", "x-session-id": "sid-extra"})
    run = probe_documents([doc], config, transport=httpx.MockTransport(handler))

    assert captured["url"] == "https://cloud.example.test/v1/chat/completions"
    assert captured["headers"]["authorization"] == "Bearer sk-test-key"
    assert captured["headers"]["x-session-id"] == "sid-extra"
    assert captured["headers"]["x-vendor"] == "probe"
    body = captured["body"]
    assert body["model"] == "stub-vision-model"
    assert body["temperature"] == 0
    assert body["response_format"]["type"] == "json_schema"
    schema = body["response_format"]["json_schema"]
    assert schema["name"] == "invoice_extraction"
    assert schema["strict"] is True
    assert schema["schema"] == INVOICE_JSON_SCHEMA
    assert schema["schema"]["properties"]["field_refs"] == {
        "type": "object",
        "additionalProperties": {"type": "array", "items": {"type": "string"}},
    }
    assert schema["schema"]["properties"]["data"]["properties"]["invoice_number"]
    messages = body["messages"]
    assert messages[0]["role"] == "system"
    assert "invoice data extraction engine" in messages[0]["content"]
    assert messages[1]["role"] == "user"
    parts = messages[1]["content"]
    assert [part["type"] for part in parts] == ["text", "image_url"]
    data_uri = parts[1]["image_url"]["url"]
    assert data_uri.startswith("data:image/jpeg;base64,")
    decoded = base64.b64decode(data_uri.split(",", 1)[1])
    assert decoded == (tmp_path / "receipt.jpg").read_bytes()

    assert run["failures"] == []
    assert len(run["results"]) == 1
    result = run["results"][0]
    assert result["status"] == "completed"
    assert result["success"] is True
    assert result["http_status"] == 200
    assert result["parse_error"] is None
    assert result["api_style"] == "chat_completions"
    assert result["model"] == "vision-model-a"
    assert isinstance(result["latency_s"], float)
    assert result["fields"]["invoice_number"]["exact"] is True
    assert result["fields"]["total"]["exact"] is True
    assert run["timing"]["documents_completed"] == 1
    assert run["metrics"]["scalar"]["invoice_number"]["exact_correct"] == 1
    assert run["metrics"]["by_subset"]["sroie"]["documents_evaluated"] == 1


def test_responses_request_shape_and_output_text_parsing(tmp_path: Path) -> None:
    doc = _doc(tmp_path)
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "vision-model-b",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": json.dumps(_EXTRACTED)},
                        ],
                    }
                ],
            },
        )

    config = _config("responses")
    run = probe_documents([doc], config, transport=httpx.MockTransport(handler))

    assert captured["url"] == "https://cloud.example.test/v1/responses"
    body = captured["body"]
    assert body["model"] == "stub-vision-model"
    assert body["instructions"] == vision_probe.load_system_prompt()
    assert body["temperature"] == 0
    fmt = body["text"]["format"]
    assert fmt["type"] == "json_schema"
    assert fmt["name"] == "invoice_extraction"
    assert fmt["strict"] is True
    assert fmt["schema"] == INVOICE_JSON_SCHEMA_RESPONSES
    assert "properties" in fmt["schema"]["properties"]["field_refs"]
    assert "data" in fmt["schema"]["properties"]
    assert "messages" not in body and "response_format" not in body
    content = body["input"][0]["content"]
    assert [part["type"] for part in content] == ["input_text", "input_image"]
    assert content[1]["image_url"].startswith("data:image/jpeg;base64,")

    assert run["failures"] == []
    result = run["results"][0]
    assert result["success"] is True
    assert result["api_style"] == "responses"
    assert result["model"] == "vision-model-b"
    assert result["fields"]["invoice_number"]["exact"] is True


def test_responses_output_text_fallback_and_invalid_json() -> None:
    parsed, error = parse_response_body(
        "responses", {"output_text": json.dumps(_EXTRACTED), "model": "m"}
    )
    assert error is None and parsed == _EXTRACTED
    parsed, error = parse_response_body("responses", {"output_text": "not json"})
    assert parsed is None and error == "invalid_json"
    parsed, error = parse_response_body("chat_completions", {"choices": []})
    assert parsed is None and error is not None and error.startswith("bad_response:")


def test_missing_key_preflight_exits_2_names_only(tmp_path: Path, capsys: Any) -> None:
    env = {
        "LL_LLM_BASE_URL": "https://secret-host.example.test/v1",
        "LL_LLM_MODEL": "model-SENTINEL-value",
    }
    rc = main(["--out", str(tmp_path / "out.json")], environ=env)
    captured = capsys.readouterr()
    assert rc == 2
    assert "LL_LLM_API_KEY" in captured.err
    assert "sk-" not in captured.out + captured.err
    assert "secret-host.example.test" not in captured.out + captured.err
    assert "model-SENTINEL-value" not in captured.out + captured.err
    assert not (tmp_path / "out.json").exists()

    config, error = load_probe_config({}, api_style="chat_completions")
    assert config is None and error is not None
    for name in ("LL_LLM_BASE_URL", "LL_LLM_MODEL", "LL_LLM_API_KEY"):
        assert name in error

    config, error = load_probe_config(
        {
            "LL_LLM_BASE_URL": "https://host.example.test/v1",
            "LL_LLM_MODEL": "m",
            "LL_LLM_API_KEY": "k",
            "LL_LLM_EXTRA_HEADERS": '{"X-Api-Key": "BROKEN-SENTINEL"',
        }
    )
    assert config is None and error is not None
    assert "LL_LLM_EXTRA_HEADERS" in error
    assert "BROKEN-SENTINEL" not in error


def test_http_500_recorded_as_failure_not_raised(tmp_path: Path) -> None:
    doc = _doc(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    run = probe_documents([doc], _config(), transport=httpx.MockTransport(handler))
    assert run["results"] == []
    assert len(run["failures"]) == 1
    failure = run["failures"][0]
    assert failure["doc_id"] == "sroie-test-1"
    assert failure["success"] is False
    assert failure["http_status"] == 500
    assert failure["error_code"] == "HTTP_500"
    assert failure["phase"] == "request"
    assert isinstance(failure["latency_s"], float)
    assert run["timing"]["documents_failed"] == 1


def test_parse_failure_recorded_as_failure_not_raised(tmp_path: Path) -> None:
    doc = _doc(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_chat_body("not-json"))

    run = probe_documents([doc], _config(), transport=httpx.MockTransport(handler))
    assert run["results"] == []
    assert len(run["failures"]) == 1
    failure = run["failures"][0]
    assert failure["success"] is False
    assert failure["parse_error"] == "invalid_json"
    assert failure["error_code"] == "PARSE_ERROR"
    assert failure["http_status"] == 200


def test_pdf_rendered_via_pymupdf_page_one(tmp_path: Path) -> None:
    pdf_path = tmp_path / "invoice.pdf"
    source = pymupdf.open()
    page = source.new_page()
    page.insert_text((72, 72), "INVOICE INV-1 TOTAL 10.00 USD")
    source.new_page()
    source.save(str(pdf_path))
    source.close()

    data, media_type = prepare_page_one(pdf_path, 150)
    assert media_type == "image/png"
    assert data.startswith(b"\x89PNG\r\n\x1a\n")

    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=_chat_body(json.dumps(_EXTRACTED)))

    doc = _doc(tmp_path, name="invoice.pdf", kind="pdf")
    run = probe_documents([doc], _config(), transport=httpx.MockTransport(handler))
    assert run["failures"] == []
    assert len(run["results"]) == 1
    parts = captured["body"]["messages"][1]["content"]
    uri = parts[1]["image_url"]["url"]
    assert uri.startswith("data:image/png;base64,")
    assert base64.b64decode(uri.split(",", 1)[1]).startswith(b"\x89PNG\r\n\x1a\n")


def test_missing_document_file_recorded_as_failure(tmp_path: Path) -> None:
    doc = _doc(tmp_path, name="missing.jpg")
    doc["file"] = str(tmp_path / "does-not-exist.jpg")
    transport = httpx.MockTransport(lambda request: httpx.Response(500))
    run = probe_documents([doc], _config(), transport=transport)
    assert run["results"] == []
    assert len(run["failures"]) == 1
    assert run["failures"][0]["phase"] == "render"
    assert run["failures"][0]["error_code"] == "IMAGE_ERROR"


def test_score_exception_recorded_as_failure_and_other_docs_still_scored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    doc1 = _doc(tmp_path, name="score-junk.jpg", id="sroie-score-1")
    doc2 = _doc(tmp_path, name="score-valid.jpg", id="sroie-score-2")
    for doc in (doc1, doc2):
        doc["present_fields"] = [*doc["present_fields"], "line_items"]
    monkeypatch.setattr(vision_probe, "load_corpus", lambda repo_root, suite: [doc1, doc2])
    junk = json.loads(json.dumps(_EXTRACTED))
    junk["data"]["line_items"] = ["junk"]
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        content = junk if calls["n"] == 1 else _EXTRACTED
        return httpx.Response(200, json=_chat_body(json.dumps(content)))

    out = tmp_path / "vision-raw.json"
    env = {
        "LL_LLM_BASE_URL": "https://api.vendor.example/v1",
        "LL_LLM_MODEL": "vision-model-a",
        "LL_LLM_API_KEY": "sk-test-key",
    }
    rc = main(
        ["--suite", "smoke", "--out", str(out), "--repo-root", str(tmp_path)],
        transport=httpx.MockTransport(handler),
        environ=env,
    )
    captured = capsys.readouterr()
    assert rc == 1, captured.err
    assert out.exists()
    raw = json.loads(out.read_text(encoding="utf-8"))
    assert raw["counts"] == {"documents": 2, "completed": 1, "failed": 1}
    failure = raw["failures"][0]
    assert failure["doc_id"] == "sroie-score-1"
    assert failure["phase"] == "score"
    assert failure["error_code"] == "SCORE_ERROR"
    assert raw["results"][0]["doc_id"] == "sroie-score-2"
    assert raw["results"][0]["success"] is True


def test_secret_sentinel_never_in_output_or_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    key_sentinel = "sk-SENTINEL-KEY-12345"
    header_sentinel = "SENTINEL-HEADER-VALUE-67890"
    doc = _doc(tmp_path)
    monkeypatch.setattr(vision_probe, "load_corpus", lambda repo_root, suite: [doc])
    seen_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.update(dict(request.headers))
        return httpx.Response(200, json=_chat_body(json.dumps(_EXTRACTED)))

    out = tmp_path / "vision-raw.json"
    env = {
        "LL_LLM_BASE_URL": "https://api.vendor.example/v1",
        "LL_LLM_MODEL": "vision-model-a",
        "LL_LLM_API_KEY": key_sentinel,
        "LL_LLM_EXTRA_HEADERS": json.dumps({"X-Api-Key": header_sentinel}),
        "LL_LLM_SESSION_ID": "session-fixed-1",
    }
    rc = main(
        ["--suite", "smoke", "--out", str(out), "--repo-root", str(tmp_path)],
        transport=httpx.MockTransport(handler),
        environ=env,
    )
    captured = capsys.readouterr()
    assert rc == 0, captured.err
    assert seen_headers["authorization"] == f"Bearer {key_sentinel}"
    assert seen_headers["x-api-key"] == header_sentinel
    assert seen_headers["x-session-id"] == "session-fixed-1"

    text = out.read_text(encoding="utf-8")
    raw = json.loads(text)
    combined = text + captured.out + captured.err
    assert key_sentinel not in combined
    assert header_sentinel not in combined
    assert raw["mode"] == "vision_direct"
    assert raw["schema"] == "ledgerlens-eval-raw/1"
    assert raw["endpoint_host"] == "api.vendor.example"
    assert raw["api_style"] == "chat_completions"
    assert raw["model"] == "vision-model-a"
    assert raw["counts"] == {"documents": 1, "completed": 1, "failed": 0}
    assert raw["results"][0]["success"] is True
    assert raw["failures"] == []
    assert list(tmp_path.glob(".*.tmp")) == []


def test_build_request_defaults_session_header() -> None:
    config, error = load_probe_config(
        {
            "LL_LLM_BASE_URL": "https://host.example.test/v1",
            "LL_LLM_MODEL": "m",
            "LL_LLM_API_KEY": "k",
        }
    )
    assert error is None and config is not None
    headers = vision_probe.build_headers(config)
    assert headers["x-session-id"] == "ledgerlens-vision-probe"
    path, payload = build_request(
        config,
        image_bytes=b"\x89PNG",
        media_type="image/png",
        system_prompt="sys",
    )
    assert path == "/chat/completions"
    assert payload["messages"][0] == {"role": "system", "content": "sys"}
