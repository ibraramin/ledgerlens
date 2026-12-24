"""Tests for vision-model OCR engines (GLM-OCR, PaddleOCR-VL), fallback and cache seams.

No live model calls: every HTTP interaction uses ``httpx.MockTransport`` and fallback tests
use the same fake-RapidOCR monkeypatch seam as ``test_ocr.py``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import time
from datetime import date
from typing import Any

import cv2
import httpx
import pytest
from conftest import FIXTURE_SCANNED_JPG, FIXTURE_SCANNED_PNG

from ledgerlens.ai import ocr, ocr_vlm
from ledgerlens.ai.ocr import (
    ENGINE_VERSION,
    OCR_PIPELINE_VERSION,
    OcrPageInput,
    make_cache_key,
    run_ocr_pages,
)
from ledgerlens.ai.ocr_vlm import (
    GlmOcrEngine,
    OcrEngineError,
    PaddleOcrVlEngine,
    engine_cache_identity,
    markdown_to_lines,
    parse_ocr_blocks,
)
from ledgerlens.config import Settings, get_settings
from ledgerlens.pipeline.deterministic import extract_invoice_deterministic
from ledgerlens.pipeline.errors import PipelineError
from ledgerlens.pipeline.text import Block, DocumentContent, PageContent
from ledgerlens.pipeline.validate import ValidationContext, validate_invoice


def _png_bytes() -> bytes:
    image = cv2.imread(str(FIXTURE_SCANNED_JPG), cv2.IMREAD_COLOR)
    assert image is not None
    return bytes(cv2.imencode(".png", image)[1].tobytes())


def _glm_ollama_body(content: str) -> dict[str, Any]:
    return {"model": "glm-ocr", "message": {"role": "assistant", "content": content}, "done": True}


def _openai_body(content: str) -> dict[str, Any]:
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


class _MemoryCache:
    def __init__(self) -> None:
        self.store: dict[str, dict[str, Any]] = {}
        self.gets = 0
        self.puts = 0

    def get(self, key: str) -> dict[str, Any] | None:
        self.gets += 1
        return self.store.get(key)

    def put(self, key: str, value: dict[str, Any]) -> None:
        self.puts += 1
        self.store[key] = value


class _FakeRapidEngine:
    name = "rapidocr"

    def __init__(self) -> None:
        self.calls = 0

    def recognize(self, image_bgr: Any) -> list[dict[str, Any]]:
        self.calls += 1
        height, width = image_bgr.shape[:2]
        return [
            {
                "text": "Invoice No: FALLBACK-1",
                "x0": width * 0.1,
                "y0": height * 0.1,
                "x1": width * 0.7,
                "y1": height * 0.14,
                "conf": 0.95,
            }
        ]


# --------------------------------------------------------------------------- adapters


def test_glm_ollama_native_request_and_markdown_parsing() -> None:
    captured: dict[str, Any] = {}
    markdown = (
        "# INVOICE\n"
        "\n"
        "**Invoice No:** GLM-1\n"
        "| Item | Qty | Amount |\n"
        "| --- | :---: | ---: |\n"
        "| `Widget A` | 2 | $10.00 |\n"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["host"] = request.url.host
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=_glm_ollama_body(markdown))

    png = b"fake-page-png"
    engine = GlmOcrEngine(
        base_url="http://ollama.test:11434",
        model="glm-ocr",
        transport=httpx.MockTransport(handler),
    )
    blocks = engine.recognize_page(png, timeout_s=5)

    assert captured["path"] == "/api/chat"
    assert captured["host"] == "ollama.test"
    body = captured["body"]
    assert body["model"] == "glm-ocr"
    assert body["stream"] is False
    message = body["messages"][0]
    assert message["role"] == "user"
    assert message["content"] == "Text Recognition:"
    assert message["images"] == [base64.b64encode(png).decode("ascii")]
    assert "data:" not in message["images"][0]

    assert [block["text"] for block in blocks] == [
        "INVOICE",
        "Invoice No: GLM-1",
        "Item   Qty   Amount",
        "Widget A   2   $10.00",
    ]
    for block in blocks:
        assert block["bbox"] == [0.0, 0.0, 1.0, 1.0]
        assert block["conf"] is None
    assert engine.cache_identity() == "glm_ocr:glm-ocr:vlm-direct-v1:ollama_chat"


def test_glm_v1_uses_openai_chat_completions_shape() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["authorization"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json=_openai_body("**Invoice No:** GLM-OPENAI-1\nTotal 12.00"),
        )

    png = b"fake-page-png"
    engine = GlmOcrEngine(
        base_url="http://glm.test/v1",
        model="glm-ocr",
        api_key="sekret",
        transport=httpx.MockTransport(handler),
    )
    blocks = engine.recognize_page(png, timeout_s=5)

    assert captured["path"] == "/v1/chat/completions"
    assert captured["authorization"] == "Bearer sekret"
    body = captured["body"]
    assert body["model"] == "glm-ocr"
    assert body["temperature"] == 0
    assert body["max_tokens"] == 2048
    assert body["stream"] is False
    content = body["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "Text Recognition:"}
    assert content[1] == {
        "type": "image_url",
        "image_url": {"url": f"data:image/png;base64,{base64.b64encode(png).decode('ascii')}"},
    }
    assert [block["text"] for block in blocks] == ["Invoice No: GLM-OPENAI-1", "Total 12.00"]
    assert engine.cache_identity() == "glm_ocr:glm-ocr:vlm-direct-v1:openai_chat"


def test_paddle_uses_openai_shape_and_json_blocks() -> None:
    captured: dict[str, Any] = {}
    raw_blocks = [
        {
            "label": "table",
            "content": "| Item | Qty |\n| --- | --- |\n| Widget | 2 |",
            "bbox": [0.1, 0.2, 0.9, 0.4],
        },
        {"content": "Total 20.00", "bbox": [0.2, 0.8, 0.7, 0.9]},
    ]
    fenced = "```json\n" + json.dumps(raw_blocks) + "\n```"

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=_openai_body(fenced))

    png = b"fake-page-png"
    engine = PaddleOcrVlEngine(
        base_url="http://paddle.test:8085/v1",
        model="paddle-vl",
        transport=httpx.MockTransport(handler),
    )
    blocks = engine.recognize_page(png, timeout_s=5)

    assert captured["path"] == "/v1/chat/completions"
    body = captured["body"]
    assert body["temperature"] == 0
    content = body["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "OCR:"}
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert [block["text"] for block in blocks] == [
        "Item   Qty",
        "Widget   2",
        "Total 20.00",
    ]
    assert blocks[0]["bbox"] == [0.1, 0.2, 0.9, 0.4]
    assert blocks[1]["bbox"] == [0.1, 0.2, 0.9, 0.4]
    assert blocks[2]["bbox"] == [0.2, 0.8, 0.7, 0.9]
    assert all(block["conf"] is None for block in blocks)
    assert engine.cache_identity() == "paddleocr_vl:paddle-vl:vlm-direct-v1:openai_chat"


def test_markdown_to_lines_strips_markers_and_preserves_columns() -> None:
    content = (
        "```markdown\n"
        "## Header **Bold** `code`\n"
        "| A | B |\n"
        "|:---|---:|\n"
        "| 1 | 2 |\n"
        "\n"
        "Plain __strong__ line\n"
        "```"
    )
    lines = markdown_to_lines(content)
    assert lines == ["Header Bold code", "A   B", "1   2", "Plain strong line"]

    blocks = parse_ocr_blocks("[not valid json")
    assert [block["text"] for block in blocks] == ["[not valid json"]
    assert blocks[0]["bbox"] == [0.0, 0.0, 1.0, 1.0]
    assert blocks[0]["conf"] is None


def test_markdown_to_lines_converts_html_table_rows() -> None:
    content = (
        '\n<table class="table table-bordered"><thead><tr>'
        "<th>Description</th><th>Qty</th><th>Unit Price</th><th>Amount</th><th>Tax %</th>"
        "</tr></thead><tbody>"
        "<tr><td>Office chairs</td><td>2</td><td>95.50</td><td>191.00</td><td>10%</td></tr>"
        "<tr><td>Courier service</td><td>3</td><td>106.50</td><td>319.50</td><td>10%</td></tr>"
        "<tr><td></td><td></td><td></td><td></td><td></td></tr>"
        "</tbody></table>"
    )
    lines = markdown_to_lines(content)
    assert lines == [
        "Description   Qty   Unit Price   Amount   Tax %",
        "Office chairs   2   95.50   191.00   10%",
        "Courier service   3   106.50   319.50   10%",
    ]

    blocks = parse_ocr_blocks(content)
    page = PageContent(
        page_no=1,
        width=1.0,
        height=1.0,
        text="\n".join(block["text"] for block in blocks),
        blocks=[
            Block(text=block["text"], bbox=block["bbox"], conf=block["conf"])
            for block in blocks
        ],
        source="ocr",
    )
    data = extract_invoice_deterministic(
        DocumentContent(page_count=1, pages=[page])
    )["data"]
    assert [
        (
            item["description"],
            item["quantity"],
            item["unit_price"],
            item["amount"],
            item["tax_rate"],
        )
        for item in data["line_items"]
    ] == [
        ("Office chairs", 2.0, 95.5, 191.0, 10.0),
        ("Courier service", 3.0, 106.5, 319.5, 10.0),
    ]


def test_markdown_to_lines_decodes_html_entities_after_stripping() -> None:
    content = (
        "<table><tr><td>AT&amp;T</td><td>1&nbsp;000</td><td>&lt;tag&gt;</td></tr></table>"
    )
    assert markdown_to_lines(content) == ["AT&T   1 000   <tag>"]
    assert parse_ocr_blocks(content)[0]["text"] == "AT&T   1 000   <tag>"


def test_markdown_to_lines_handles_omitted_html_cell_and_row_closes() -> None:
    content = "<table><tr><td>Alpha<td>Beta<tr><td>Gamma<td>Delta</table>"
    assert markdown_to_lines(content) == ["Alpha   Beta", "Gamma   Delta"]


def test_padded_pipe_table_rows_still_become_column_lines() -> None:
    content = (
        "| Description        | Qty | Unit Price | Amount | Tax % |\n"
        "| ------------------ | --- | ---------- | ------ | ----- |\n"
        "| Printer paper      | 1   | 72.50      | 72.50  | 10%   |\n"
        "| Annual maintenance | 2   | 83.50      | 167.00 | 10%   |\n"
    )
    assert markdown_to_lines(content) == [
        "Description   Qty   Unit Price   Amount   Tax %",
        "Printer paper   1   72.50   72.50   10%",
        "Annual maintenance   2   83.50   167.00   10%",
    ]


def test_remote_engine_retries_transient_status_only() -> None:
    calls = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, json={"error": "busy"})
        return httpx.Response(200, json=_openai_body("Invoice No: RETRY-OK"))

    engine = GlmOcrEngine(
        base_url="http://glm.test/v1",
        model="glm-ocr",
        max_retries=1,
        transport=httpx.MockTransport(flaky),
    )
    blocks = engine.recognize_page(b"png", timeout_s=5)
    assert calls["n"] == 2
    assert blocks[0]["text"] == "Invoice No: RETRY-OK"

    bad_calls = {"n": 0}

    def bad_request(request: httpx.Request) -> httpx.Response:
        bad_calls["n"] += 1
        return httpx.Response(400, json={"error": "bad request"})

    bad_engine = GlmOcrEngine(
        base_url="http://glm.test/v1",
        model="glm-ocr",
        max_retries=2,
        transport=httpx.MockTransport(bad_request),
    )
    with pytest.raises(OcrEngineError) as excinfo:
        bad_engine.recognize_page(b"png", timeout_s=5)
    assert excinfo.value.reason == "http_400"
    assert bad_calls["n"] == 1

    timeout_calls = {"n": 0}

    def slow(request: httpx.Request) -> httpx.Response:
        timeout_calls["n"] += 1
        raise httpx.ReadTimeout("timed out", request=request)

    slow_engine = GlmOcrEngine(
        base_url="http://glm.test/v1",
        model="glm-ocr",
        max_retries=1,
        transport=httpx.MockTransport(slow),
    )
    with pytest.raises(OcrEngineError) as timeout_exc:
        slow_engine.recognize_page(b"png", timeout_s=5)
    assert timeout_exc.value.reason == "timeout"
    assert timeout_calls["n"] == 1


# --------------------------------------------------------------------------- runner + cache


def _vlm_settings(**updates: Any) -> Settings:
    base = get_settings().model_copy(
        update={
            "ocr_engine": "glm_ocr",
            "ocr_engine_fallback": "rapidocr",
            "ocr_vlm_base_url": "http://glm.test/v1",
            "ocr_vlm_model": "glm-ocr",
            "ocr_vlm_max_retries": 0,
            "ocr_vlm_timeout_s": 5.0,
            "ocr_workers": 1,
        }
    )
    return base.model_copy(update=updates)


def _patch_remote_engine(monkeypatch: pytest.MonkeyPatch, handler: Any) -> list[Any]:
    engines: list[Any] = []

    def factory(name: str, settings: Settings, **_kwargs: Any) -> Any:
        assert name == "glm_ocr"
        engine = GlmOcrEngine(
            base_url=settings.ocr_vlm_base_url,
            model=settings.ocr_vlm_model,
            prompt_version=settings.ocr_vlm_prompt_version,
            max_retries=settings.ocr_vlm_max_retries,
            timeout_s=settings.ocr_vlm_timeout_s,
            transport=httpx.MockTransport(handler),
        )
        engines.append(engine)
        return engine

    monkeypatch.setattr(ocr_vlm, "get_page_ocr_engine", factory)
    return engines


def test_run_ocr_pages_remote_result_has_no_confidence_and_does_not_trigger_low_quality(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json=_openai_body("Invoice No: VLM-1\nTotal 10.00"))

    _patch_remote_engine(monkeypatch, handler)
    settings = _vlm_settings()
    png = b"fake-page-png"
    cache = _MemoryCache()
    page = OcrPageInput(page_no=1, png_bytes=png, width=100, height=100, dpi=150)

    first = run_ocr_pages([page], settings=settings, cache=cache)
    result = first[1]
    assert calls["n"] == 1
    key = make_cache_key(png, settings, 150.0)
    assert key in cache.store

    second = run_ocr_pages([page], settings=settings, cache=cache)
    assert calls["n"] == 1  # primary success cached under the primary identity
    assert second[1] == result

    assert result["source"] == "glm_ocr"
    assert result["text"] == "Invoice No: VLM-1\nTotal 10.00"
    assert result["mean_conf"] is None
    assert result["quality_score"] is None
    assert result["quality"]["score"] is None
    assert result["quality"]["mean_conf"] is None
    assert result["quality"]["engine_requested"] == "glm_ocr"
    assert result["quality"]["engine_used"] == "glm_ocr"
    assert result["quality"]["fallback"] is False
    assert result["quality"]["fallback_reason"] is None
    assert result["blocks"]
    for block in result["blocks"]:
        assert block["conf"] is None
        assert block["bbox"] == [0.0, 0.0, 1.0, 1.0]

    data = {
        "invoice_number": "VLM-1",
        "invoice_date": "2026-01-15",
        "supplier_name": "Acme",
        "currency": "USD",
        "subtotal": 10.0,
        "tax": 0.0,
        "total": 10.0,
    }
    ctx = ValidationContext(
        pages=[
            {
                "page_no": 1,
                "source": "ocr",
                "char_count": len(result["text"]),
                "quality": result["quality"],
                "mean_conf": result["mean_conf"],
            }
        ]
    )
    findings = validate_invoice(data, context=ctx, today=date(2026, 1, 20))
    assert "LOW_OCR_QUALITY" not in {finding.rule_code for finding in findings}
    assert "UNREADABLE_PAGES" not in {finding.rule_code for finding in findings}


def test_parse_image_document_with_remote_engine_keeps_none_quality(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ledgerlens.pipeline.ingest import parse_document

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_openai_body("Invoice No: VLM-IMG-1\nTotal 42.00"))

    _patch_remote_engine(monkeypatch, handler)
    settings = _vlm_settings(ocr_engine_fallback="")
    content = parse_document(FIXTURE_SCANNED_PNG, ".png", settings)
    assert content.ocr_used is True
    assert content.quality_score is None
    page = content.pages[0]
    assert page.source == "ocr"
    assert page.mean_conf is None
    assert page.quality["score"] is None
    assert page.blocks and all(block.conf is None for block in page.blocks)


@pytest.mark.parametrize(
    ("mode", "expected_reason"),
    [("http_500", "http_500"), ("empty", "empty")],
)
def test_run_ocr_pages_falls_back_per_page_and_caches_under_fallback_identity(
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    expected_reason: str,
) -> None:
    primary_calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        primary_calls["n"] += 1
        if mode == "http_500":
            return httpx.Response(500, json={"error": "boom"})
        return httpx.Response(200, json=_openai_body(""))

    _patch_remote_engine(monkeypatch, handler)
    rapid = _FakeRapidEngine()
    monkeypatch.setattr(ocr, "get_ocr_engine", lambda settings=None: rapid)

    settings = _vlm_settings()
    png = _png_bytes()
    cache = _MemoryCache()
    page = OcrPageInput(page_no=1, png_bytes=png, width=100, height=100, dpi=150)

    result = run_ocr_pages([page], settings=settings, cache=cache)[1]
    assert rapid.calls == 1
    assert "FALLBACK-1" in result["text"]
    assert result["source"] == "ocr"
    quality = result["quality"]
    assert quality["engine_requested"] == "glm_ocr"
    assert quality["engine_used"] == "rapidocr"
    assert quality["fallback"] is True
    assert quality["fallback_reason"] == expected_reason
    assert result["mean_conf"] is not None

    primary_key = make_cache_key(png, settings, 150.0)
    fallback_key = make_cache_key(
        png, settings.model_copy(update={"ocr_engine": "rapidocr"}), 150.0
    )
    assert primary_key != fallback_key
    assert primary_key not in cache.store
    assert fallback_key in cache.store
    assert cache.puts == 1

    # A second run retries the primary (miss), then reuses the cached fallback result.
    second = run_ocr_pages([page], settings=settings, cache=cache)[1]
    assert primary_calls["n"] == 2
    assert rapid.calls == 1
    assert second["quality"]["engine_used"] == "rapidocr"
    assert second["quality"]["fallback"] is True
    assert second["quality"]["fallback_reason"] == expected_reason


def test_fallback_disabled_raises_without_rapid_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    _patch_remote_engine(monkeypatch, handler)

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("RapidOCR fallback must not run when disabled")

    monkeypatch.setattr(ocr, "get_ocr_engine", boom)
    settings = _vlm_settings(ocr_engine_fallback="")
    png = _png_bytes()
    page = OcrPageInput(page_no=1, png_bytes=png, width=100, height=100, dpi=150)
    with pytest.raises(PipelineError) as excinfo:
        run_ocr_pages([page], settings=settings)
    assert excinfo.value.code == "OCR_ENGINE_ERROR"


class _RaisingRapidEngine:
    name = "rapidocr"

    def __init__(self) -> None:
        self.calls = 0

    def recognize(self, image_bgr: Any) -> list[dict[str, Any]]:
        self.calls += 1
        raise RuntimeError("rapidocr crashed")


class _SlowRapidEngine:
    name = "rapidocr"

    def __init__(self, delay: float) -> None:
        self.delay = delay
        self.calls = 0

    def recognize(self, image_bgr: Any) -> list[dict[str, Any]]:
        self.calls += 1
        time.sleep(self.delay)
        return []


def _dual_remote_factory(
    monkeypatch: pytest.MonkeyPatch,
    handlers: dict[str, Any],
) -> None:
    def factory(name: str, settings: Settings, **_kwargs: Any) -> Any:
        if name == "glm_ocr":
            return GlmOcrEngine(
                base_url=settings.ocr_vlm_base_url,
                model=settings.ocr_vlm_model,
                max_retries=0,
                transport=httpx.MockTransport(handlers["glm_ocr"]),
            )
        if name == "paddleocr_vl":
            return PaddleOcrVlEngine(
                base_url=settings.ocr_vlm_base_url,
                model=settings.ocr_vlm_model,
                max_retries=0,
                transport=httpx.MockTransport(handlers["paddleocr_vl"]),
            )
        raise AssertionError(f"unexpected engine {name}")

    monkeypatch.setattr(ocr_vlm, "get_page_ocr_engine", factory)


def test_fallback_chain_exhausted_remote_to_remote_raises_pipeline_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    _dual_remote_factory(monkeypatch, {"glm_ocr": fail, "paddleocr_vl": fail})
    settings = _vlm_settings(ocr_engine="glm_ocr", ocr_engine_fallback="paddleocr_vl")
    page = OcrPageInput(page_no=1, png_bytes=b"fake-page-png", width=100, height=100, dpi=150)
    with pytest.raises(PipelineError) as excinfo:
        run_ocr_pages([page], settings=settings)
    assert excinfo.value.code == "OCR_ENGINE_ERROR"


def test_rapidocr_runtime_error_is_caught_as_fallback_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_openai_body("Invoice No: FALLBACK-OK"))

    _patch_remote_engine(monkeypatch, ok)
    rapid = _RaisingRapidEngine()
    monkeypatch.setattr(ocr, "get_ocr_engine", lambda settings=None: rapid)
    settings = _vlm_settings(ocr_engine="rapidocr", ocr_engine_fallback="glm_ocr")
    page = OcrPageInput(page_no=1, png_bytes=_png_bytes(), width=100, height=100, dpi=150)

    result = run_ocr_pages([page], settings=settings)[1]
    assert rapid.calls == 1
    assert result["text"] == "Invoice No: FALLBACK-OK"
    assert result["quality"]["engine_requested"] == "rapidocr"
    assert result["quality"]["engine_used"] == "glm_ocr"
    assert result["quality"]["fallback"] is True
    assert result["quality"]["fallback_reason"] == "engine_error"


def test_fallback_chain_exhausted_rapidocr_to_remote_raises_pipeline_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fallback_calls = {"n": 0}

    def fail(request: httpx.Request) -> httpx.Response:
        fallback_calls["n"] += 1
        return httpx.Response(500, json={"error": "boom"})

    _patch_remote_engine(monkeypatch, fail)
    rapid = _RaisingRapidEngine()
    monkeypatch.setattr(ocr, "get_ocr_engine", lambda settings=None: rapid)
    settings = _vlm_settings(ocr_engine="rapidocr", ocr_engine_fallback="glm_ocr")
    page = OcrPageInput(page_no=1, png_bytes=_png_bytes(), width=100, height=100, dpi=150)
    with pytest.raises(PipelineError) as excinfo:
        run_ocr_pages([page], settings=settings)
    assert excinfo.value.code == "OCR_ENGINE_ERROR"
    assert rapid.calls == 1
    assert fallback_calls["n"] == 1


def test_per_page_deadline_bounds_slow_primary_and_slow_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        time.sleep(0.5)
        return httpx.Response(500, json={"error": "late"})

    _patch_remote_engine(monkeypatch, slow)
    rapid = _SlowRapidEngine(delay=0.5)
    monkeypatch.setattr(ocr, "get_ocr_engine", lambda settings=None: rapid)
    settings = _vlm_settings(ocr_page_timeout_s=0.4)
    page = OcrPageInput(page_no=1, png_bytes=_png_bytes(), width=100, height=100, dpi=150)
    start = time.perf_counter()
    with pytest.raises(PipelineError) as excinfo:
        run_ocr_pages([page], settings=settings)
    elapsed = time.perf_counter() - start
    assert excinfo.value.code == "TIMEOUT"
    assert elapsed < 0.4 + 0.25


def test_per_page_deadline_reserves_time_for_fallback_after_slow_rapidocr_primary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_openai_body("Invoice No: AFTER-TIMEOUT"))

    _patch_remote_engine(monkeypatch, ok)
    rapid = _SlowRapidEngine(delay=0.5)
    monkeypatch.setattr(ocr, "get_ocr_engine", lambda settings=None: rapid)
    settings = _vlm_settings(
        ocr_engine="rapidocr", ocr_engine_fallback="glm_ocr", ocr_page_timeout_s=0.4
    )
    page = OcrPageInput(page_no=1, png_bytes=_png_bytes(), width=100, height=100, dpi=150)
    start = time.perf_counter()
    result = run_ocr_pages([page], settings=settings)[1]
    elapsed = time.perf_counter() - start
    assert elapsed < 0.4 + 0.25
    assert result["text"] == "Invoice No: AFTER-TIMEOUT"
    assert result["quality"]["fallback"] is True
    assert result["quality"]["fallback_reason"] == "timeout"
    assert result["quality"]["engine_used"] == "glm_ocr"


def test_cache_identity_differs_per_engine_model_protocol_and_keeps_rapidocr_key() -> None:
    png = b"fake-page-png"
    glm_openai = _vlm_settings(ocr_vlm_model="model-a", ocr_vlm_base_url="http://glm.test/v1")
    glm_ollama = _vlm_settings(ocr_vlm_model="model-a", ocr_vlm_base_url="http://ollama.test:11434")
    glm_other_model = _vlm_settings(
        ocr_vlm_model="model-b", ocr_vlm_base_url="http://glm.test/v1"
    )
    glm_other_prompt = _vlm_settings(
        ocr_vlm_model="model-a",
        ocr_vlm_base_url="http://glm.test/v1",
        ocr_vlm_prompt_version="vlm-direct-v2",
    )
    paddle = _vlm_settings(ocr_engine="paddleocr_vl", ocr_vlm_model="model-a")
    rapid = _vlm_settings(ocr_engine="rapidocr")

    keys = {
        "glm_openai": make_cache_key(png, glm_openai, 150.0),
        "glm_ollama": make_cache_key(png, glm_ollama, 150.0),
        "glm_model_b": make_cache_key(png, glm_other_model, 150.0),
        "glm_prompt_v2": make_cache_key(png, glm_other_prompt, 150.0),
        "paddle": make_cache_key(png, paddle, 150.0),
        "rapid": make_cache_key(png, rapid, 150.0),
    }
    assert len(set(keys.values())) == len(keys)

    assert engine_cache_identity("glm_ocr", glm_openai) == (
        "glm_ocr:model-a:vlm-direct-v1:openai_chat"
    )
    assert engine_cache_identity("glm_ocr", glm_ollama) == (
        "glm_ocr:model-a:vlm-direct-v1:ollama_chat"
    )
    assert engine_cache_identity("paddleocr_vl", paddle) == (
        "paddleocr_vl:model-a:vlm-direct-v1:openai_chat"
    )

    default_settings = get_settings().model_copy(
        update={"ocr_engine": "rapidocr", "ocr_preprocess": True, "ocr_min_width_px": 1000}
    )
    digest = hashlib.sha256()
    digest.update(OCR_PIPELINE_VERSION.encode())
    digest.update(b"|")
    digest.update(f"rapidocr:{ENGINE_VERSION}".encode())
    digest.update(b"|")
    digest.update(b"preprocess=1")
    digest.update(b"|")
    digest.update(b"w=1000")
    digest.update(b"|")
    digest.update(b"dpi_bucket=6")
    digest.update(b"|")
    digest.update(png)
    assert make_cache_key(png, default_settings, 150.0) == "ocr:" + digest.hexdigest()


def test_unknown_engine_config_normalizes_to_rapidocr(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None, ocr_engine="mystery", ocr_engine_fallback="other")
    assert settings.ocr_engine == "rapidocr"
    assert settings.ocr_engine_fallback == "rapidocr"
    assert Settings(_env_file=None, ocr_engine="GLM_OCR").ocr_engine == "glm_ocr"
    assert Settings(_env_file=None, ocr_engine_fallback="").ocr_engine_fallback == ""
    defaults = Settings(_env_file=None)
    assert defaults.ocr_engine_fallback == "rapidocr"
    assert defaults.ocr_vlm_timeout_s == 90.0
    assert defaults.ocr_vlm_max_retries == 1
    assert defaults.ocr_vlm_prompt_version == "vlm-direct-v1"

    rapid = _FakeRapidEngine()
    monkeypatch.setattr(ocr, "get_ocr_engine", lambda settings=None: rapid)
    run_settings = get_settings().model_copy(update={"ocr_engine": "mystery", "ocr_workers": 1})
    page = OcrPageInput(
        page_no=1, png_bytes=_png_bytes(), width=100, height=100, dpi=150
    )
    result = run_ocr_pages([page], settings=run_settings)[1]
    assert rapid.calls == 1
    assert "FALLBACK-1" in result["text"]
    assert result["source"] == "ocr"
    assert result["quality"]["engine_requested"] == "rapidocr"
    assert result["quality"]["engine_used"] == "rapidocr"
    assert result["quality"]["fallback"] is False
