from __future__ import annotations

from conftest import FIXTURE_KV_CSV, FIXTURE_PDF, FIXTURE_SLIP, FIXTURE_XLSX

from ledgerlens.config import get_settings
from ledgerlens.pipeline.classify import classify_document
from ledgerlens.pipeline.content import DocumentContent, PageContent, Sheet
from ledgerlens.pipeline.ingest import extract_document, parse_document


def _doc(text: str) -> DocumentContent:
    return DocumentContent(
        page_count=1,
        pages=[PageContent(page_no=1, width=612.0, height=792.0, text=text)],
    )


def test_invoice_and_other_signals() -> None:
    settings = get_settings()
    sample = parse_document(FIXTURE_PDF, ".pdf", settings)
    assert classify_document(sample) == "invoice"
    slip = parse_document(FIXTURE_SLIP, ".pdf", settings)
    assert classify_document(slip) == "other"


def test_unknown_and_receipt_text() -> None:
    assert classify_document(_doc("Just some notes and nothing else here.")) == "unknown"
    receipt_text = "RECEIPT thank you for shopping cash tendered change due"
    assert classify_document(_doc(receipt_text)) == "receipt"
    assert classify_document(_doc("Payment Terms only")) == "unknown"


def test_spreadsheet_classification() -> None:
    settings = get_settings()
    xlsx = parse_document(FIXTURE_XLSX, ".xlsx", settings)
    envelopes = extract_document(xlsx, settings)
    assert envelopes[0]["data"]["document_type"] == "spreadsheet_invoice"

    non_invoice = DocumentContent(
        page_count=0,
        pages=[],
        kind="spreadsheet",
        sheets=[Sheet(name="Sheet1", rows=[["Apple", "Banana"], ["Cherry", "Date"]])],
    )
    assert classify_document(non_invoice) == "other"

    csv_doc = parse_document(FIXTURE_KV_CSV, ".csv", settings)
    csv_envelopes = extract_document(csv_doc, settings)
    assert csv_envelopes[0]["data"]["document_type"] == "spreadsheet_invoice"
