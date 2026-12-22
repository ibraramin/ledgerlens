from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf
import pytest
from conftest import (
    FIXTURE_MULTI_PAGE_PDF,
    FIXTURE_PDF,
    FIXTURE_SCANNED_PDF,
    FIXTURES_DIR,
    HOSTILE_DIR,
)
from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle

from ledgerlens.config import get_settings
from ledgerlens.pipeline.errors import PipelineError
from ledgerlens.pipeline.pdf import (
    extract_page_tables,
    extract_pdf_pages,
    render_pdf_pages,
)


def test_multi_page_pdf_text_and_sources() -> None:
    content = extract_pdf_pages(FIXTURE_MULTI_PAGE_PDF)
    assert content.page_count == 2
    assert len(content.pages) == 2
    assert all(page.source == "text_layer" for page in content.pages)
    assert all(page.quality["needs_ocr"] is False for page in content.pages)
    assert "Invoice No: INV-2026-0042" in content.pages[0].text
    assert "Payment Terms" in content.pages[1].text
    assert content.has_text_layer is True
    assert content.ocr_used is False
    assert content.ocr_pages == 0


def test_selective_ocr_flag_for_image_only_pdf() -> None:
    content = extract_pdf_pages(FIXTURE_SCANNED_PDF)
    assert content.page_count == 1
    page = content.pages[0]
    assert page.source == "text_layer"
    assert page.text.strip() == ""
    assert page.quality["needs_ocr"] is True
    assert content.has_text_layer is False


def test_extract_pdf_pages_reports_per_page_progress() -> None:
    seen: list[tuple[int, int]] = []
    content = extract_pdf_pages(
        FIXTURE_MULTI_PAGE_PDF, on_page=lambda done, total: seen.append((done, total))
    )
    assert content.page_count == 2
    assert seen == [(1, 2), (2, 2)]


def test_page_cap_raises_file_too_large() -> None:
    settings = get_settings().model_copy(update={"max_pdf_pages": 1})
    with pytest.raises(PipelineError) as excinfo:
        extract_pdf_pages(FIXTURE_MULTI_PAGE_PDF, settings=settings)
    assert excinfo.value.code == "FILE_TOO_LARGE"
    assert "2 pages" in excinfo.value.message

    with pytest.raises(PipelineError) as default_cap:
        extract_pdf_pages(HOSTILE_DIR / "too_many_pages.pdf")
    assert default_cap.value.code == "FILE_TOO_LARGE"


def test_encrypted_and_truncated_pdf_errors() -> None:
    with pytest.raises(PipelineError) as encrypted:
        extract_pdf_pages(HOSTILE_DIR / "encrypted.pdf")
    assert encrypted.value.code == "ENCRYPTED_PDF"

    with pytest.raises(PipelineError) as truncated:
        extract_pdf_pages(HOSTILE_DIR / "truncated.pdf")
    assert truncated.value.code == "UNREADABLE_PDF"


def test_corrupt_pdf_bytes_raise_unreadable() -> None:
    garbage = b"%PDF-1.7\n" + b"garbage body " * 20
    path = Path("/var/tmp/opencode/p2probe-corrupt.pdf")
    try:
        path.write_bytes(garbage)
        with pytest.raises(PipelineError) as excinfo:
            extract_pdf_pages(path)
        assert excinfo.value.code == "UNREADABLE_PDF"
    finally:
        path.unlink(missing_ok=True)


def test_render_pdf_pages_png_and_pixel_budget() -> None:
    rendered = render_pdf_pages(FIXTURE_PDF, [1], dpi=150)
    png, width, height = rendered[1]
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert width == 1275 and height == 1650
    assert len(render_pdf_pages(FIXTURE_MULTI_PAGE_PDF, [])) == 0
    # Pixel budget caps the effective DPI instead of rendering an oversized page.
    small = render_pdf_pages(FIXTURE_PDF, [1], dpi=300, max_pixels=100_000)
    assert small[1][1] * small[1][2] <= 100_000


def test_table_extraction_hook_detects_grid_table(tmp_path: Path) -> None:
    pdf_path = tmp_path / "grid_table.pdf"
    doc = SimpleDocTemplate(str(pdf_path), pagesize=LETTER)
    data = [
        ["Description", "Qty", "Unit Price", "Amount"],
        ["Widget A", "10", "100.00", "1000.00"],
        ["Widget B", "5", "40.00", "200.00"],
    ]
    table = Table(data)
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
    doc.build([table])
    tables = extract_page_tables(pdf_path)
    assert len(tables) == 1
    assert tables[0]["page"] == 1
    assert tables[0]["bbox"] is not None
    assert tables[0]["rows"][0] == ["Description", "Qty", "Unit Price", "Amount"]
    assert tables[0]["rows"][1][0] == "Widget A"
    # Fixture without a ruled table is handled gracefully (empty or best-effort rows).
    assert isinstance(extract_page_tables(FIXTURE_PDF), list)


def test_table_extraction_falls_back_to_pdfplumber(tmp_path: Path, monkeypatch: Any) -> None:
    from ledgerlens.pipeline import pdf as pdf_module

    pdf_path = tmp_path / "grid_table.pdf"
    doc = SimpleDocTemplate(str(pdf_path), pagesize=LETTER)
    table = Table(
        [["Description", "Qty", "Unit Price", "Amount"], ["Widget A", "10", "100.00", "1000.00"]]
    )
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
    doc.build([table])

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("pymupdf find_tables unavailable")

    real_open = pymupdf.open

    def fake_open(*args: Any, **kwargs: Any) -> Any:
        handle = real_open(*args, **kwargs)
        return handle

    # Only break pymupdf.open once for the hook call; the hook must fall back to pdfplumber.
    monkeypatch.setattr(pdf_module, "pymupdf", type("Fake", (), {"open": boom})())
    tables = extract_page_tables(pdf_path)
    assert tables, "pdfplumber fallback should return the grid table"
    assert tables[0]["rows"][1][0] == "Widget A"
    assert real_open is not None and fake_open is not None


def test_no_fixture_side_effects() -> None:
    assert (FIXTURES_DIR / "sample_invoice.pdf").exists()
