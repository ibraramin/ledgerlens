from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from conftest import (
    FIXTURE_EXIF_JPG,
    FIXTURE_FLAT_CSV,
    FIXTURE_KV_CSV,
    FIXTURE_MULTI_PAGE_PDF,
    FIXTURE_PDF,
    FIXTURE_SCANNED_JPG,
    FIXTURE_SCANNED_PDF,
    FIXTURE_SCANNED_PNG,
    FIXTURE_SCANNED_TIFF,
    FIXTURE_XLS,
    FIXTURE_XLSX,
    HOSTILE_DIR,
)
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from ledgerlens.config import get_settings
from ledgerlens.db import get_sessionmaker
from ledgerlens.models import (
    Document,
    DocumentEvent,
    DocumentPage,
    ExtractionVersion,
    InvoiceRecord,
    Job,
    ProcessedCache,
    ValidationFinding,
)

INVOICE_EXPECTATIONS: dict[str, Any] = {
    "invoice_number": "INV-2026-0042",
    "invoice_date": "2026-01-15",
    "supplier_name": "ACME SUPPLIES LTD",
    "customer_name": "Globex Corporation",
    "currency": "USD",
    "subtotal": 1200.0,
    "tax": 120.0,
    "total": 1320.0,
}
MIME_BY_SUFFIX = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".csv": "text/csv",
}


def _post(
    client: TestClient,
    path: Path,
    name: str | None = None,
    content: bytes | None = None,
) -> Any:
    filename = name or path.name
    payload = content if content is not None else path.read_bytes()
    content_type = MIME_BY_SUFFIX.get(Path(filename).suffix.lower(), "application/octet-stream")
    return client.post(
        "/api/v1/documents",
        files=[("files", (filename, payload, content_type))],
    )


def _count(model: Any) -> int:
    session = get_sessionmaker()()
    try:
        return int(session.scalar(select(func.count()).select_from(model)) or 0)
    finally:
        session.close()


def _assert_invoice_fields(data: dict[str, Any]) -> None:
    for key, expected in INVOICE_EXPECTATIONS.items():
        assert data[key] == expected, key
    items = data["line_items"]
    assert [(i["description"], i["quantity"], i["unit_price"], i["amount"]) for i in items] == [
        ("Widget A", 10.0, 100.0, 1000.0),
        ("Widget B", 5.0, 40.0, 200.0),
    ]


def _upload_completed(client: TestClient, path: Path) -> tuple[str, dict[str, Any], dict[str, Any]]:
    response = _post(client, path)
    assert response.status_code == 202, response.text
    summary = response.json()["documents"][0]
    doc_id = summary["id"]
    detail = client.get(f"/api/v1/documents/{doc_id}").json()
    return doc_id, summary, detail


@pytest.mark.parametrize(
    "fixture",
    [FIXTURE_SCANNED_PDF, FIXTURE_SCANNED_PNG, FIXTURE_SCANNED_JPG, FIXTURE_EXIF_JPG],
    ids=["scanned-pdf", "scanned-png", "scanned-jpg", "exif-rotated-jpg"],
)
def test_scanned_documents_ocr_end_to_end(client: TestClient, fixture: Path) -> None:
    doc_id, summary, detail = _upload_completed(client, fixture)
    assert summary["status"] == "completed"
    assert summary["doc_type"] == "invoice"
    assert summary["needs_review"] is False
    assert summary["review_status"] == "auto_approved"
    assert summary["ocr_used"] is True
    assert summary["ocr_pages"] == 1
    assert summary["has_text_layer"] is False
    assert summary["page_count"] == 1
    assert summary["quality_score"] is not None and summary["quality_score"] > 0.8
    assert detail["findings"] == []
    extraction = detail["extraction"]
    assert extraction is not None
    assert summary["is_near_duplicate"] is False
    _assert_invoice_fields(extraction["data"])
    assert extraction["data"]["document_type"] == "invoice"
    evidence = extraction["evidence"]["invoice_number"]
    assert evidence and evidence[0]["page"] == 1
    assert evidence[0]["source"] == "ocr"
    assert evidence[0]["bbox"][0] < evidence[0]["bbox"][2]

    session = get_sessionmaker()()
    try:
        pages = session.scalars(
            select(DocumentPage).where(DocumentPage.document_id == doc_id)
        ).all()
        assert len(pages) == 1
        assert pages[0].source == "ocr"
        assert pages[0].mean_conf is not None and pages[0].mean_conf > 0.9
        assert "INV-2026-0042" in pages[0].text
        assert pages[0].blocks and "bbox" in pages[0].blocks[0]
        cache_rows = session.scalars(select(ProcessedCache)).all()
        assert cache_rows and cache_rows[0].cache_key.startswith("ocr:")
        assert "text" in cache_rows[0].result
    finally:
        session.close()


def test_multi_page_scanned_tiff_completes_with_two_ocr_pages(client: TestClient) -> None:
    doc_id, summary, detail = _upload_completed(client, FIXTURE_SCANNED_TIFF)
    assert summary["status"] == "completed"
    assert summary["page_count"] == 2
    assert summary["ocr_pages"] == 2
    assert summary["ocr_used"] is True
    _assert_invoice_fields(detail["extraction"]["data"])

    session = get_sessionmaker()()
    try:
        pages = session.scalars(
            select(DocumentPage)
            .where(DocumentPage.document_id == doc_id)
            .order_by(DocumentPage.page_no)
        ).all()
        assert [p.page_no for p in pages] == [1, 2]
        assert all(p.source == "ocr" for p in pages)
        assert "INV-2026-0042" in pages[0].text
        assert "PAYMENT TERMS" in pages[1].text.upper()
        events = session.scalars(
            select(DocumentEvent).where(DocumentEvent.document_id == doc_id)
        ).all()
        progress = [e.detail for e in events if e.event_type == "stage.extracting_text.progress"]
        assert any(d["phase"] == "ocr" and d["done"] == 1 and d["total"] == 2 for d in progress)
        assert any(d["phase"] == "ocr" and d["done"] == 2 and d["total"] == 2 for d in progress)
    finally:
        session.close()


def test_multi_page_digital_pdf_no_ocr(client: TestClient) -> None:
    doc_id, summary, detail = _upload_completed(client, FIXTURE_MULTI_PAGE_PDF)
    assert summary["status"] == "completed"
    assert summary["page_count"] == 2
    assert summary["ocr_used"] is False
    assert summary["ocr_pages"] == 0
    assert summary["has_text_layer"] is True
    _assert_invoice_fields(detail["extraction"]["data"])
    session = get_sessionmaker()()
    try:
        pages = session.scalars(
            select(DocumentPage)
            .where(DocumentPage.document_id == doc_id)
            .order_by(DocumentPage.page_no)
        ).all()
        assert [p.source for p in pages] == ["text_layer", "text_layer"]
        assert "Payment Terms" in pages[1].text
        events = session.scalars(
            select(DocumentEvent).where(DocumentEvent.document_id == doc_id)
        ).all()
        progress = [e.detail for e in events if e.event_type == "stage.extracting_text.progress"]
        assert any(d["phase"] == "text" and d["done"] == 1 and d["total"] == 2 for d in progress)
        assert any(d["phase"] == "text" and d["done"] == 2 and d["total"] == 2 for d in progress)
    finally:
        session.close()


def test_xlsx_two_sheet_end_to_end(client: TestClient) -> None:
    doc_id, summary, detail = _upload_completed(client, FIXTURE_XLSX)
    assert summary["status"] == "completed"
    assert summary["doc_type"] == "spreadsheet_invoice"
    assert summary["is_near_duplicate"] is False
    assert summary["sheet_count"] == 2
    assert summary["page_count"] is None
    assert summary["ocr_used"] is False
    assert summary["ocr_pages"] == 0
    data = detail["extraction"]["data"]
    assert data["invoice_number"] == "INV-XLSX-0001"
    assert data["invoice_date"] == "2026-02-03"
    assert data["supplier_name"] == "Northwind Traders Ltd"
    assert data["customer_name"] == "Contoso Corp"
    assert data["currency"] == "USD"
    assert data["subtotal"] == 1600.0
    assert data["tax"] == 160.0
    assert data["total"] == 1760.0
    assert len(data["line_items"]) == 2
    assert detail["findings"] == []

    session = get_sessionmaker()()
    try:
        pages = session.scalars(
            select(DocumentPage)
            .where(DocumentPage.document_id == doc_id)
            .order_by(DocumentPage.page_no)
        ).all()
        assert [p.source for p in pages] == ["sheet", "sheet"]
        assert pages[0].quality["sheet"] == "Invoice"
        assert pages[0].quality["row_count"] == 13
        assert pages[0].blocks[0][1] == "INV-XLSX-0001"
        assert "INV-XLSX-0001" in pages[0].text
        doc = session.get(Document, doc_id)
        assert doc is not None
        assert doc.doc_metadata is not None
        assert doc.doc_metadata["sheet_names"] == ["Invoice", "Notes"]
    finally:
        session.close()


def test_xls_end_to_end(client: TestClient) -> None:
    doc_id, summary, detail = _upload_completed(client, FIXTURE_XLS)
    assert summary["status"] == "completed"
    assert summary["sheet_count"] == 1
    assert summary["page_count"] is None
    data = detail["extraction"]["data"]
    assert data["invoice_number"] == "INV-XLS-0002"
    assert data["supplier_name"] == "Legacy Supplies Inc"
    assert data["total"] == 165.0
    assert len(data["line_items"]) == 2
    assert detail["findings"] == []
    session = get_sessionmaker()()
    try:
        pages = session.scalars(
            select(DocumentPage).where(DocumentPage.document_id == doc_id)
        ).all()
        assert len(pages) == 1 and pages[0].source == "sheet"
    finally:
        session.close()


def test_flat_csv_multi_record_persisted(client: TestClient) -> None:
    doc_id, summary, detail = _upload_completed(client, FIXTURE_FLAT_CSV)
    assert summary["status"] == "completed"
    assert summary["doc_type"] == "spreadsheet_invoice"
    assert summary["sheet_count"] == 1
    assert summary["needs_review"] is False
    records = detail["records"]
    assert len(records) == 3
    assert [r["record_index"] for r in records] == [0, 1, 2]
    assert [r["extraction"]["version"] for r in records] == [1, 2, 3]
    assert [r["extraction"]["data"]["invoice_number"] for r in records] == [
        "INV-CSV-1001",
        "INV-CSV-1002",
        "INV-CSV-1003",
    ]
    assert [r["extraction"]["data"]["total"] for r in records] == [110.0, 220.0, 330.0]
    assert detail["extraction"]["data"]["invoice_number"] == "INV-CSV-1001"
    assert detail["findings"] == []
    assert _count(ExtractionVersion) == 3
    assert _count(InvoiceRecord) == 3
    assert _count(ValidationFinding) == 0
    session = get_sessionmaker()()
    try:
        invoice_numbers = session.scalars(
            select(InvoiceRecord.invoice_number).order_by(InvoiceRecord.record_index)
        ).all()
        assert list(invoice_numbers) == ["INV-CSV-1001", "INV-CSV-1002", "INV-CSV-1003"]
        pages = session.scalars(
            select(DocumentPage).where(DocumentPage.document_id == doc_id)
        ).all()
        assert len(pages) == 1 and pages[0].source == "sheet"
        assert len(pages[0].blocks) == 4
    finally:
        session.close()


def test_kv_table_csv_end_to_end(client: TestClient) -> None:
    doc_id, summary, detail = _upload_completed(client, FIXTURE_KV_CSV)
    assert summary["status"] == "completed"
    assert summary["doc_type"] == "spreadsheet_invoice"
    data = detail["extraction"]["data"]
    assert data["invoice_number"] == "INV-CSV-2001"
    assert data["supplier_name"] == "Harbor Trading Co"
    assert data["total"] == 110.0
    assert len(data["line_items"]) == 2
    assert detail["findings"] == []
    session = get_sessionmaker()()
    try:
        page = session.scalars(
            select(DocumentPage).where(DocumentPage.document_id == doc_id)
        ).one()
        assert page.quality["delimiter"] == ";"
        assert page.source == "sheet"
    finally:
        session.close()


def test_multi_file_mixed_format_upload(client: TestClient) -> None:
    response = client.post(
        "/api/v1/documents",
        files=[
            ("files", (FIXTURE_PDF.name, FIXTURE_PDF.read_bytes(), "application/pdf")),
            ("files", (FIXTURE_FLAT_CSV.name, FIXTURE_FLAT_CSV.read_bytes(), "text/csv")),
        ],
    )
    assert response.status_code == 202
    docs = response.json()["documents"]
    assert len(docs) == 2
    assert {doc["status"] for doc in docs} == {"completed"}
    assert {doc["filename"] for doc in docs} == {"sample_invoice.pdf", "flat_invoices.csv"}
    assert _count(Job) == 2
    assert _count(Document) == 2


def test_duplicate_non_pdf_returns_existing_without_new_job(client: TestClient) -> None:
    first = _post(client, FIXTURE_FLAT_CSV)
    assert first.status_code == 202
    doc_id = first.json()["documents"][0]["id"]

    second = _post(client, FIXTURE_FLAT_CSV)
    assert second.status_code == 200
    body = second.json()
    assert body["documents"] == []
    assert body["duplicates"][0]["id"] == doc_id
    assert body["duplicates"][0]["duplicate_of"] == doc_id
    assert _count(Document) == 1
    assert _count(Job) == 1
    assert _count(ExtractionVersion) == 3


def test_upload_validation_for_new_formats(client: TestClient) -> None:
    unsupported = _post(client, FIXTURE_PDF, name="notes.txt", content=b"hello")
    assert unsupported.status_code == 415
    assert unsupported.json()["error"]["code"] == "UNSUPPORTED_TYPE"

    pdf_payload = FIXTURE_PDF.read_bytes()
    pdf_as_csv = _post(client, FIXTURE_FLAT_CSV, name="disguised.csv", content=pdf_payload)
    assert pdf_as_csv.status_code == 415
    assert pdf_as_csv.json()["error"]["code"] == "MAGIC_MISMATCH"

    png_as_jpg = _post(
        client, FIXTURE_SCANNED_JPG, name="disguised.jpg", content=FIXTURE_SCANNED_PNG.read_bytes()
    )
    assert png_as_jpg.status_code == 415
    assert png_as_jpg.json()["error"]["code"] == "MAGIC_MISMATCH"

    empty_csv = _post(client, FIXTURE_FLAT_CSV, name="empty.csv", content=b"")
    assert empty_csv.status_code == 422
    assert empty_csv.json()["error"]["code"] == "EMPTY_FILE"

    assert _count(Document) == 0


HOSTILE_EXPECTATIONS = {
    "truncated.pdf": "UNREADABLE_PDF",
    "encrypted.pdf": "ENCRYPTED_PDF",
    "corrupt.xlsx": "CORRUPT_FILE",
    "corrupt.xls": "CORRUPT_FILE",
    "corrupt.png": "CORRUPT_FILE",
    "image_bomb.png": "IMAGE_TOO_LARGE",
    "zip_bomb.xlsx": "SHEET_LIMIT",
    "too_many_pages.pdf": "FILE_TOO_LARGE",
    "blank.xlsx": "NO_TEXT_FOUND",
    "bad_encoding.csv": "UNSUPPORTED_ENCODING",
    "blank.png": "NO_TEXT_FOUND",
}


def test_hostile_corpus_fails_with_structured_codes(client: TestClient) -> None:
    for name, expected_code in HOSTILE_EXPECTATIONS.items():
        response = _post(client, HOSTILE_DIR / name)
        assert response.status_code == 202, name
        doc_id = response.json()["documents"][0]["id"]
        detail = client.get(f"/api/v1/documents/{doc_id}").json()
        assert detail["status"] == "failed", name
        assert detail["error_code"] == expected_code, name
        assert detail["error_message"], name
        assert detail["extraction"] is None, name
        assert detail["records"] == [], name
        status = client.get(f"/api/v1/documents/{doc_id}/status").json()
        assert status["status"] == "failed" and status["error_code"] == expected_code

    assert _count(ExtractionVersion) == 0
    assert _count(InvoiceRecord) == 0
    assert _count(DocumentPage) == 0
    assert _count(ValidationFinding) == 0
    assert _count(ProcessedCache) == 0  # failed documents never persist partial work
    session = get_sessionmaker()()
    try:
        jobs = session.scalars(select(Job)).all()
        assert len(jobs) == len(HOSTILE_EXPECTATIONS)
        assert {job.error_code for job in jobs} == set(HOSTILE_EXPECTATIONS.values())
        assert all(job.status == "failed" for job in jobs)
    finally:
        session.close()

    # Worker survives the whole hostile batch: a valid document still completes.
    healthy = _post(client, FIXTURE_PDF)
    assert healthy.status_code == 202
    assert healthy.json()["documents"][0]["status"] == "completed"


def test_document_timeout_marks_failed(client: TestClient, monkeypatch: Any) -> None:
    monkeypatch.setattr(get_settings(), "document_timeout_s", 0.0)
    response = _post(client, FIXTURE_PDF)
    assert response.status_code == 202
    doc_id = response.json()["documents"][0]["id"]
    detail = client.get(f"/api/v1/documents/{doc_id}").json()
    assert detail["status"] == "failed"
    assert detail["error_code"] == "TIMEOUT"
    assert _count(ExtractionVersion) == 0


def _upload_bytes(
    client: TestClient, name: str, content: bytes, content_type: str = "text/csv"
) -> Any:
    return client.post(
        "/api/v1/documents", files=[("files", (name, content, content_type))]
    )


def test_near_duplicate_image_is_flagged(client: TestClient) -> None:
    import io

    from PIL import Image

    first = _post(client, FIXTURE_SCANNED_PNG)
    assert first.status_code == 202
    first_doc = first.json()["documents"][0]
    assert first_doc["is_near_duplicate"] is False

    # Re-encode the same scan as JPEG: different sha256 (not an exact duplicate) but visually
    # identical -> perceptual-hash near-duplicate flag.
    buffer = io.BytesIO()
    with Image.open(FIXTURE_SCANNED_PNG) as image:
        image.convert("L").save(buffer, format="JPEG", quality=82)
    second = _upload_bytes(client, "rescan.jpg", buffer.getvalue(), "image/jpeg")
    assert second.status_code == 202
    second_doc = second.json()["documents"][0]
    assert second_doc["status"] == "completed"
    assert second_doc["is_near_duplicate"] is True
    assert _count(Document) == 2
    assert _count(Job) == 2


def test_near_duplicate_fuzzy_invoice_key_is_flagged(client: TestClient) -> None:
    header = "Invoice Number,Invoice Date,Supplier Name,Currency,Subtotal,Tax,Total\n"
    first_csv = header + "INV-ND-100,2026-06-01,Repeat Supplier Ltd,USD,100.00,10.00,110.00\n"
    second_csv = header + "INV-ND-999,2026-06-01,Repeat Supplier Ltd,USD,100.00,10.00,110.00\n"
    third_csv = header + "INV-ND-777,2026-06-01,Other Vendor Inc,USD,100.00,10.00,110.00\n"

    first = _upload_bytes(client, "first.csv", first_csv.encode())
    assert first.status_code == 202
    assert first.json()["documents"][0]["is_near_duplicate"] is False

    # Same supplier + same date + same total, different invoice number -> fuzzy near duplicate.
    second = _upload_bytes(client, "second.csv", second_csv.encode())
    assert second.status_code == 202
    assert second.json()["documents"][0]["is_near_duplicate"] is True

    # Different supplier -> not flagged.
    third = _upload_bytes(client, "third.csv", third_csv.encode())
    assert third.status_code == 202
    assert third.json()["documents"][0]["is_near_duplicate"] is False


def test_over_length_fields_are_truncated_not_crashing(client: TestClient) -> None:
    long_supplier = "S" * 300
    long_invoice = "N" * 180
    csv_text = (
        "Invoice Number,Invoice Date,Supplier Name,Currency,Subtotal,Tax,Total\n"
        f"{long_invoice},2026-07-01,{long_supplier},USD,10.00,1.00,11.00\n"
    )
    response = _upload_bytes(client, "long_fields.csv", csv_text.encode())
    assert response.status_code == 202
    summary = response.json()["documents"][0]
    assert summary["status"] == "completed"
    assert summary["error_code"] is None
    assert len(summary["invoice_number"]) == 128
    assert len(summary["supplier_name"]) == 255
    detail = client.get(f"/api/v1/documents/{summary['id']}").json()
    assert len(detail["extraction"]["data"]["invoice_number"]) == 128
    assert len(detail["extraction"]["data"]["supplier_name"]) == 255
    session = get_sessionmaker()()
    try:
        record = session.scalars(select(InvoiceRecord)).one()
        assert len(record.invoice_number or "") == 128
        assert len(record.supplier_name or "") == 255
    finally:
        session.close()


def test_long_filename_is_sanitized_and_accepted(client: TestClient) -> None:
    long_name = ("a" * 300) + ".pdf"
    response = _upload_bytes(client, long_name, FIXTURE_PDF.read_bytes(), "application/pdf")
    assert response.status_code == 202
    doc = response.json()["documents"][0]
    assert doc["status"] == "completed"
    assert len(doc["filename"]) <= 255
    assert doc["filename"].endswith(".pdf")


def test_invalid_second_file_leaves_no_orphan_blobs(client: TestClient) -> None:
    blob_root = get_settings().storage_dir / "blobs"
    response = client.post(
        "/api/v1/documents",
        files=[
            ("files", ("good.pdf", FIXTURE_PDF.read_bytes(), "application/pdf")),
            ("files", ("bad.pdf", b"not a pdf at all", "application/pdf")),
        ],
    )
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "MAGIC_MISMATCH"
    assert _count(Document) == 0
    committed = list(blob_root.glob("*/*")) if blob_root.exists() else []
    assert committed == [], f"orphan blobs committed: {committed}"
