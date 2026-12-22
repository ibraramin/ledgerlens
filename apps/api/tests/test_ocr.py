from __future__ import annotations

import time
from typing import Any

import cv2
import numpy as np
import pytest
from conftest import FIXTURE_PDF, FIXTURE_SCANNED_JPG, FIXTURE_SCANNED_TIFF

from ledgerlens.ai import ocr
from ledgerlens.ai.ocr import OcrPageInput, make_cache_key, run_ocr_pages
from ledgerlens.config import Settings, get_settings
from ledgerlens.pipeline.errors import PipelineError


def _png_from_file(path: Any) -> bytes:
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    assert image is not None
    return bytes(cv2.imencode(".png", image)[1].tobytes())


def test_preprocess_upscales_small_pages_and_detects_skew() -> None:
    png = _png_from_file(FIXTURE_SCANNED_JPG)
    image = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    height, width = image.shape[:2]
    small = cv2.resize(image, (width // 2, height // 2), interpolation=cv2.INTER_AREA)
    processed, metrics = ocr.preprocess_for_ocr(small, enabled=True, min_width_px=1000)
    assert metrics["preprocessed"] is True
    assert 1.5 <= metrics["upscale"] <= 2.0
    assert processed.shape[1] >= 1000
    assert metrics["width"] == processed.shape[1]

    # Synthetic skew: rotate a clean render and confirm the deskew angle is recovered.
    import pymupdf

    with pymupdf.open(str(FIXTURE_PDF)) as doc:
        pixmap = doc[0].get_pixmap(dpi=150, alpha=False)
        clean = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
            pixmap.height, pixmap.width, 3
        )
        clean = clean[:, :, ::-1].copy()  # RGB -> BGR
    height, width = clean.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), 4.0, 1.0)
    skewed = cv2.warpAffine(clean, matrix, (width, height), borderValue=(255, 255, 255))
    angle = ocr.detect_skew_angle(cv2.cvtColor(skewed, cv2.COLOR_BGR2GRAY))
    assert -4.75 <= angle <= -3.25
    _, skew_metrics = ocr.preprocess_for_ocr(skewed, enabled=True, min_width_px=1000)
    assert skew_metrics["skew_angle"] != 0.0
    _, disabled = ocr.preprocess_for_ocr(small, enabled=False)
    assert disabled["preprocessed"] is False
    assert disabled["upscale"] == 1.0


def test_real_ocr_extracts_degraded_invoice_fields() -> None:
    settings = get_settings()
    start = time.perf_counter()
    result = ocr.recognize_page(_png_from_file(FIXTURE_SCANNED_JPG), settings=settings)
    elapsed = time.perf_counter() - start
    text = result["text"]
    assert "INV-2026-0042" in text
    assert "ACME SUPPLIES LTD" in text
    assert "$1,320.00" in text
    assert "Widget A" in text and "Widget B" in text
    assert result["source"] == "ocr"
    assert result["mean_conf"] is not None and result["mean_conf"] > 0.9
    assert result["blocks"]
    for block in result["blocks"]:
        bbox = block["bbox"]
        assert 0.0 <= bbox[0] < bbox[2] <= 1.0
        assert 0.0 <= bbox[1] < bbox[3] <= 1.0
    assert result["quality"]["score"] > 0.0
    assert result["quality"]["line_count"] == len(result["blocks"])
    # Reconstructed rows keep table columns parseable (2+ spaces between columns).
    widget_line = next(line for line in text.splitlines() if "Widget A" in line)
    assert "10" in widget_line and "$100.00" in widget_line
    assert elapsed < 20.0  # single page OCR on CPU; measured in evidence


class _FakeEngine:
    name = "rapidocr"

    def __init__(self, delay: float = 0.0) -> None:
        self.calls = 0
        self.delay = delay

    def recognize(self, image_bgr: np.ndarray) -> list[dict[str, Any]]:
        self.calls += 1
        if self.delay:
            time.sleep(self.delay)
        height, width = image_bgr.shape[:2]
        return [
            {
                "text": "Invoice No: FAKE-1",
                "x0": width * 0.1,
                "y0": height * 0.1,
                "x1": width * 0.5,
                "y1": height * 0.14,
                "conf": 0.99,
            }
        ]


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


def test_run_ocr_pages_uses_cache_and_fake_engine(monkeypatch: Any) -> None:
    engine = _FakeEngine()
    monkeypatch.setattr(ocr, "get_ocr_engine", lambda settings=None: engine)
    settings = get_settings().model_copy(update={"ocr_workers": 1})
    png = _png_from_file(FIXTURE_SCANNED_JPG)
    page = OcrPageInput(page_no=1, png_bytes=png, width=100, height=100, dpi=150)
    cache = _MemoryCache()

    first = run_ocr_pages([page], settings=settings, cache=cache)
    assert engine.calls == 1
    assert first[1]["text"] == "Invoice No: FAKE-1"
    assert cache.puts == 1
    key = make_cache_key(png, settings, 150.0)
    assert key.startswith("ocr:")
    assert key in cache.store

    second = run_ocr_pages([page], settings=settings, cache=cache)
    assert engine.calls == 1  # cache hit, no second OCR call
    assert second[1] == first[1]
    assert cache.gets == 2


def test_ocr_cache_key_changes_with_preprocess_flag() -> None:
    png = _png_from_file(FIXTURE_SCANNED_JPG)
    on = get_settings().model_copy(update={"ocr_preprocess": True})
    off = get_settings().model_copy(update={"ocr_preprocess": False})
    assert make_cache_key(png, on) != make_cache_key(png, off)


def test_ocr_pages_parallel_pool_runs_real_engine() -> None:
    settings = get_settings().model_copy(update={"ocr_workers": 2})
    jpg_png = _png_from_file(FIXTURE_SCANNED_JPG)
    tiff_image = cv2.imread(str(FIXTURE_SCANNED_TIFF))
    assert tiff_image is not None
    tiff_png = bytes(cv2.imencode(".png", tiff_image)[1].tobytes())
    pages = [
        OcrPageInput(page_no=1, png_bytes=jpg_png, width=100, height=100, dpi=150),
        OcrPageInput(page_no=2, png_bytes=tiff_png, width=100, height=100, dpi=150),
    ]
    results = run_ocr_pages(pages, settings=settings)
    assert set(results) == {1, 2}
    for page_no in (1, 2):
        assert "INV-2026-0042" in results[page_no]["text"]
        assert results[page_no]["source"] == "ocr"


def test_ocr_deadline_raises_timeout(monkeypatch: Any) -> None:
    engine = _FakeEngine(delay=0.05)
    monkeypatch.setattr(ocr, "get_ocr_engine", lambda settings=None: engine)
    settings = get_settings().model_copy(update={"ocr_workers": 1})
    png = _png_from_file(FIXTURE_SCANNED_JPG)
    pages = [
        OcrPageInput(page_no=1, png_bytes=png, width=100, height=100, dpi=150),
        OcrPageInput(
            page_no=2,
            png_bytes=png[: len(png) // 2] + b"\x00",
            width=100,
            height=100,
        ),
    ]
    with pytest.raises(PipelineError) as excinfo:
        run_ocr_pages(pages, settings=settings, deadline=time.perf_counter() + 0.01)
    assert excinfo.value.code == "TIMEOUT"


def test_single_page_in_process_ocr_enforces_page_timeout(monkeypatch: Any) -> None:
    # A hung engine on a single-page document must not block the worker forever: the
    # in-process path runs behind a watchdog and raises TIMEOUT after ocr_page_timeout_s.
    engine = _FakeEngine(delay=0.3)
    monkeypatch.setattr(ocr, "get_ocr_engine", lambda settings=None: engine)
    settings = get_settings().model_copy(
        update={"ocr_workers": 1, "ocr_page_timeout_s": 0.05}
    )
    png = _png_from_file(FIXTURE_SCANNED_JPG)
    page = OcrPageInput(page_no=1, png_bytes=png, width=100, height=100, dpi=150)
    start = time.perf_counter()
    with pytest.raises(PipelineError) as excinfo:
        run_ocr_pages([page], settings=settings)
    elapsed = time.perf_counter() - start
    assert excinfo.value.code == "TIMEOUT"
    assert elapsed < 0.25


def test_cache_key_depends_on_dpi_bucket() -> None:
    png = _png_from_file(FIXTURE_SCANNED_JPG)
    settings = get_settings()
    assert make_cache_key(png, settings, 150.0) != make_cache_key(png, settings, 72.0)
    assert make_cache_key(png, settings, 150.0) == make_cache_key(png, settings, 148.0)


def test_pdf_ocr_empty_result_keeps_short_text_layer(tmp_path: Any, monkeypatch: Any) -> None:
    from reportlab.pdfgen import canvas as rl_canvas

    from ledgerlens.pipeline.ingest import parse_document

    class _EmptyEngine:
        name = "rapidocr"

        def recognize(self, image_bgr: np.ndarray) -> list[dict[str, Any]]:
            return []

    pdf_path = tmp_path / "short_text.pdf"
    c = rl_canvas.Canvas(str(pdf_path))
    c.drawString(72, 720, "XY")
    c.showPage()
    c.save()

    monkeypatch.setattr(ocr, "get_ocr_engine", lambda settings=None: _EmptyEngine())
    settings = get_settings().model_copy(update={"ocr_workers": 1})
    content = parse_document(pdf_path, ".pdf", settings)
    assert content.page_count == 1
    page = content.pages[0]
    assert page.text.strip() == "XY"  # usable short text layer kept
    assert page.source == "text_layer"
    assert page.quality.get("ocr_empty") is True
    assert content.ocr_used is False


def test_parse_document_deadline_raises_timeout() -> None:
    from conftest import FIXTURE_SCANNED_PNG

    from ledgerlens.pipeline.ingest import parse_document

    settings: Settings = get_settings()
    with pytest.raises(PipelineError) as excinfo:
        parse_document(
            FIXTURE_SCANNED_PNG,
            ".png",
            settings,
            deadline=time.perf_counter() - 1.0,
        )
    assert excinfo.value.code == "TIMEOUT"
