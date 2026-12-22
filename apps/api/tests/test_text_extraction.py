from __future__ import annotations

from conftest import FIXTURE_PDF

from ledgerlens.pipeline.text import extract_pdf_pages


def test_extract_pdf_pages_structure() -> None:
    content = extract_pdf_pages(FIXTURE_PDF)
    assert content.page_count == 1
    page = content.pages[0]
    assert page.page_no == 1
    assert "Invoice No: INV-2026-0042" in page.text
    assert "Widget A" in page.text
    assert "$1,000.00" in page.text
    # reconstructed line keeps the table row together with column gaps
    widget_line = next(line for line in page.text.splitlines() if "Widget A" in line)
    assert "10" in widget_line and "$100.00" in widget_line and "$1,000.00" in widget_line
    # blocks with normalized bboxes
    assert page.blocks
    for block in page.blocks:
        assert 0.0 <= block.bbox[0] < block.bbox[2] <= 1.0
        assert 0.0 <= block.bbox[1] < block.bbox[3] <= 1.0
