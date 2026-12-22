from __future__ import annotations

from conftest import FIXTURE_PDF

from ledgerlens.pipeline.deterministic import extract_invoice_v0, parse_date
from ledgerlens.pipeline.text import PageContent, PdfContent, extract_pdf_pages


def _content(text: str) -> PdfContent:
    return PdfContent(
        page_count=1,
        pages=[PageContent(page_no=1, width=612.0, height=792.0, text=text)],
    )


def test_parse_date_formats() -> None:
    assert parse_date("2026-01-15") == "2026-01-15"
    assert parse_date("01/15/2026") == "2026-01-15"
    assert parse_date("January 15, 2026") == "2026-01-15"
    assert parse_date("15 Jan 2026") == "2026-01-15"
    assert parse_date("15 January 2026") == "2026-01-15"
    assert parse_date("not a date") is None


def test_extract_invoice_from_fixture() -> None:
    content = extract_pdf_pages(FIXTURE_PDF)
    extracted = extract_invoice_v0(content)
    data = extracted["data"]
    assert data["invoice_number"] == "INV-2026-0042"
    assert data["invoice_date"] == "2026-01-15"
    assert data["supplier_name"] == "ACME SUPPLIES LTD"
    assert data["customer_name"] == "Globex Corporation"
    assert data["currency"] == "USD"
    assert data["subtotal"] == 1200.0
    assert data["tax"] == 120.0
    assert data["total"] == 1320.0
    assert data["due_date"] is None
    items = data["line_items"]
    assert len(items) == 2
    assert items[0] == {
        "line_no": 1,
        "description": "Widget A",
        "quantity": 10.0,
        "unit_price": 100.0,
        "tax_rate": None,
        "amount": 1000.0,
    }
    assert items[1]["description"] == "Widget B"
    assert items[1]["quantity"] == 5.0
    assert items[1]["unit_price"] == 40.0
    assert items[1]["amount"] == 200.0

    confidence = extracted["confidence"]
    assert confidence["invoice_number"] == 0.9
    assert confidence["supplier_name"] == 0.9
    assert 0 < confidence["overall"] <= 1

    evidence = extracted["evidence"]
    assert evidence["invoice_number"][0]["page"] == 1
    assert len(evidence["invoice_number"][0]["bbox"]) == 4
    assert "INV-2026-0042" in evidence["invoice_number"][0]["snippet"]
    assert evidence["currency"], "currency evidence must resolve from the text"
    assert "total" in evidence
    assert len(extracted["line_item_confidence"]) == 2


def test_labeled_day_first_date_and_underscore_invoice_number() -> None:
    text = (
        "INVOICE\n"
        "Invoice No: INV_2026_001\n"
        "Invoice Date: 15 January 2026\n"
        "Total Due: 10.00\n"
    )
    extracted = extract_invoice_v0(_content(text))
    data = extracted["data"]
    assert data["invoice_number"] == "INV_2026_001"
    assert data["invoice_date"] == "2026-01-15"
    assert data["total"] == 10.0
    # No supplier label in this document -> must stay null (never invented).
    assert data["supplier_name"] is None
    assert extracted["confidence"]["supplier_name"] == 0.0


def test_missing_fields_stay_null() -> None:
    extracted = extract_invoice_v0(_content("Delivery note\nnothing to see here\nDate: 2026-01-15"))
    data = extracted["data"]
    assert data["invoice_number"] is None
    assert data["invoice_date"] is None  # unlabeled dates are never guessed
    assert data["supplier_name"] is None  # unlabeled first lines are never guessed
    assert data["customer_name"] is None
    assert data["currency"] is None
    assert data["subtotal"] is None
    assert data["tax"] is None
    assert data["total"] is None
    assert data["line_items"] == []
    assert extracted["confidence"]["invoice_number"] == 0.0
    assert extracted["confidence"]["invoice_date"] == 0.0
    assert extracted["confidence"]["overall"] == 0.0
