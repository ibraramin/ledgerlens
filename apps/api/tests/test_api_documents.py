from __future__ import annotations

import uuid
from typing import Any

from conftest import FIXTURE_PDF, FIXTURE_SLIP, engine
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from ledgerlens.api.routes import documents as documents_routes
from ledgerlens.config import get_settings
from ledgerlens.db import get_sessionmaker
from ledgerlens.models import (
    Document,
    DocumentEvent,
    ExtractionVersion,
    InvoiceRecord,
    Job,
    ValidationFinding,
)
from ledgerlens.pipeline import tasks as tasks_module
from ledgerlens.pipeline.tasks import process_document

EXPECTED_EVENT_TYPES = {
    "document.uploaded",
    "stage.extracting_text",
    "stage.extracting_fields",
    "stage.validating",
    "extraction.created",
    "document.completed",
}


def _upload(
    client: TestClient,
    name: str = "sample_invoice.pdf",
    content: bytes | None = None,
    content_type: str = "application/pdf",
) -> Any:
    payload = content if content is not None else FIXTURE_PDF.read_bytes()
    return client.post("/api/v1/documents", files=[("files", (name, payload, content_type))])


def _count(model: Any) -> int:
    session = get_sessionmaker()()
    try:
        return int(session.scalar(select(func.count()).select_from(model)) or 0)
    finally:
        session.close()


def test_health_and_ready(client: TestClient) -> None:
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert "x-request-id" in health.headers
    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["checks"]["database"] is True


def test_upload_processes_and_returns_extraction(client: TestClient) -> None:
    response = _upload(client)
    assert response.status_code == 202
    body = response.json()
    assert len(body["documents"]) == 1
    assert body["duplicates"] == []
    doc = body["documents"][0]
    assert doc["status"] == "completed"
    assert doc["needs_review"] is False
    assert doc["review_status"] == "auto_approved"
    assert doc["invoice_number"] == "INV-2026-0042"
    assert doc["supplier_name"] == "ACME SUPPLIES LTD"
    assert doc["total"] == 1320.0
    doc_id = doc["id"]

    detail = client.get(f"/api/v1/documents/{doc_id}")
    assert detail.status_code == 200
    payload = detail.json()
    extraction = payload["extraction"]
    data = extraction["data"]
    assert payload["status"] == "completed"
    assert payload["progress"] == 100
    assert payload["page_count"] == 1
    assert payload["needs_review"] is False
    assert payload["findings"] == []
    assert extraction["provider"] == "deterministic"
    assert extraction["version"] == 1
    assert data["invoice_number"] == "INV-2026-0042"
    assert data["invoice_date"] == "2026-01-15"
    assert data["supplier_name"] == "ACME SUPPLIES LTD"
    assert data["customer_name"] == "Globex Corporation"
    assert data["currency"] == "USD"
    assert data["subtotal"] == 1200.0
    assert data["tax"] == 120.0
    assert data["total"] == 1320.0
    assert len(data["line_items"]) == 2
    assert data["line_items"][0]["description"] == "Widget A"
    assert data["line_items"][0]["amount"] == 1000.0
    assert "invoice_number" in extraction["evidence"]
    assert extraction["confidence"]["overall"] > 0
    assert extraction["line_item_confidence"] and len(extraction["line_item_confidence"]) == 2

    status_resp = client.get(f"/api/v1/documents/{doc_id}/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "completed"
    assert status_resp.json()["progress"] == 100

    file_resp = client.get(f"/api/v1/documents/{doc_id}/file")
    assert file_resp.status_code == 200
    assert file_resp.content.startswith(b"%PDF-")

    listing = client.get("/api/v1/documents")
    assert listing.status_code == 200
    listed = listing.json()
    assert listed["total"] == 1
    assert listed["items"][0]["invoice_number"] == "INV-2026-0042"
    assert listed["items"][0]["total"] == 1320.0

    session = get_sessionmaker()()
    try:
        assert session.scalar(select(func.count()).select_from(Document)) == 1
        assert session.scalar(select(func.count()).select_from(Job)) == 1
        assert session.scalar(select(func.count()).select_from(ExtractionVersion)) == 1
        assert session.scalar(select(func.count()).select_from(InvoiceRecord)) == 1
        job = session.scalars(select(Job)).one()
        assert job.status == "succeeded"
        event_types = set(session.scalars(select(DocumentEvent.event_type)).all())
        assert event_types >= EXPECTED_EVENT_TYPES
    finally:
        session.close()


def test_duplicate_upload_returns_existing(client: TestClient) -> None:
    first = _upload(client)
    assert first.status_code == 202
    first_id = first.json()["documents"][0]["id"]

    second = _upload(client)
    assert second.status_code == 200
    body = second.json()
    assert body["documents"] == []
    assert len(body["duplicates"]) == 1
    assert body["duplicates"][0]["id"] == first_id
    assert body["duplicates"][0]["duplicate_of"] == first_id

    assert _count(Document) == 1
    assert _count(Job) == 1


def test_non_pdf_rejected_with_415(client: TestClient) -> None:
    response = _upload(client, name="notes.txt", content=b"hello", content_type="text/plain")
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_TYPE"


def test_magic_mismatch_rejected(client: TestClient) -> None:
    response = _upload(client, name="fake.pdf", content=b"this is not a pdf")
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "MAGIC_MISMATCH"


def test_empty_file_rejected(client: TestClient) -> None:
    response = _upload(client, name="empty.pdf", content=b"")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "EMPTY_FILE"


def test_file_too_large_rejected(client: TestClient, monkeypatch: Any) -> None:
    monkeypatch.setattr(get_settings(), "max_upload_mb", 0)
    response = _upload(client)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "FILE_TOO_LARGE"
    assert _count(Document) == 0


def test_multifile_request_with_invalid_type_is_atomic(client: TestClient) -> None:
    payload = FIXTURE_PDF.read_bytes()
    response = client.post(
        "/api/v1/documents",
        files=[
            ("files", ("sample_invoice.pdf", payload, "application/pdf")),
            ("files", ("notes.txt", b"hello", "text/plain")),
        ],
    )
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_TYPE"
    assert _count(Document) == 0


def test_corrupt_pdf_fails_with_error_code(client: TestClient) -> None:
    garbage = b"%PDF-1.7\n" + b"this body is garbage " * 40
    response = _upload(client, name="corrupt.pdf", content=garbage)
    assert response.status_code == 202
    doc_id = response.json()["documents"][0]["id"]

    detail = client.get(f"/api/v1/documents/{doc_id}").json()
    assert detail["status"] == "failed"
    assert detail["error_code"] == "UNREADABLE_PDF"
    assert detail["error_message"]
    assert detail["extraction"] is None

    session = get_sessionmaker()()
    try:
        job = session.scalars(select(Job)).one()
        assert job.status == "failed"
        assert job.error_code == "UNREADABLE_PDF"
    finally:
        session.close()

    # Worker/API still healthy after the failure: a valid document still processes.
    ok = _upload(client)
    assert ok.status_code == 202
    assert ok.json()["documents"][0]["status"] == "completed"


def test_missing_document_returns_404_envelope(client: TestClient) -> None:
    missing = uuid.uuid4()
    response = client.get(f"/api/v1/documents/{missing}")
    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "NOT_FOUND"
    assert error["request_id"]
    assert error["request_id"] == response.headers["x-request-id"]


def test_validation_error_envelope(client: TestClient) -> None:
    response = client.post("/api/v1/documents")
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["request_id"] == response.headers["x-request-id"]


def test_unhandled_error_returns_json_envelope(client: TestClient, monkeypatch: Any) -> None:
    first = _upload(client)
    assert first.status_code == 202

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(documents_routes, "_summary", boom)
    response = client.get("/api/v1/documents")
    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "INTERNAL_ERROR"
    assert error["request_id"] == response.headers["x-request-id"]


def test_findings_persisted_for_incomplete_document(client: TestClient) -> None:
    response = _upload(client, name="incomplete_slip.pdf", content=FIXTURE_SLIP.read_bytes())
    assert response.status_code == 202
    doc = response.json()["documents"][0]
    assert doc["status"] == "completed"
    assert doc["needs_review"] is True
    assert doc["review_status"] == "pending"

    detail = client.get(f"/api/v1/documents/{doc['id']}").json()
    # A delivery slip is classified as "other" -> NO_EXTRACTION (Plan 3 registry) is the
    # single blocking finding; field-level rules are skipped for non-invoices.
    assert detail["doc_type"] == "other"
    assert [f["rule_code"] for f in detail["findings"]] == ["NO_EXTRACTION"]
    assert detail["findings"][0]["severity"] == "error"
    assert _count(ValidationFinding) == 1


def test_redelivery_is_idempotent(client: TestClient) -> None:
    first = _upload(client)
    doc_id = first.json()["documents"][0]["id"]
    assert first.json()["documents"][0]["status"] == "completed"

    # Same message delivered a second time (e.g. Celery redelivery) -> no-op, no duplicates.
    process_document.delay(doc_id)
    detail = client.get(f"/api/v1/documents/{doc_id}").json()
    assert detail["status"] == "completed"
    assert _count(ExtractionVersion) == 1
    assert _count(InvoiceRecord) == 1
    assert _count(Job) == 1


def test_document_already_processing_is_not_reclaimed(client: TestClient) -> None:
    first = _upload(client)
    doc_id = uuid.UUID(first.json()["documents"][0]["id"])

    session = get_sessionmaker()()
    try:
        doc = session.get(Document, doc_id)
        assert doc is not None
        doc.status = "processing"
        session.commit()
    finally:
        session.close()

    process_document.delay(str(doc_id))

    session = get_sessionmaker()()
    try:
        doc = session.get(Document, doc_id)
        assert doc is not None
        assert doc.status == "processing"  # claim guard left it untouched
        assert session.scalar(select(func.count()).select_from(ExtractionVersion)) == 1
        assert session.scalar(select(func.count()).select_from(InvoiceRecord)) == 1
        job = session.scalars(select(Job)).one()
        assert job.status == "succeeded"
    finally:
        session.close()


def test_unexpected_error_marks_document_failed(client: TestClient, monkeypatch: Any) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("synthetic boom")

    monkeypatch.setattr(tasks_module, "validate_record", boom)
    response = _upload(client)
    assert response.status_code == 202
    doc_id = response.json()["documents"][0]["id"]

    detail = client.get(f"/api/v1/documents/{doc_id}").json()
    assert detail["status"] == "failed"
    assert detail["error_code"] == "INTERNAL_ERROR"
    # Raw exception text must never leak through the API-visible error message.
    assert detail["error_message"] == "Internal error while processing document"
    assert "synthetic boom" not in detail["error_message"]

    session = get_sessionmaker()()
    try:
        job = session.scalars(select(Job)).one()
        assert job.status == "failed"
        assert job.error_code == "INTERNAL_ERROR"
    finally:
        session.close()

    # Session/API still healthy after an unexpected failure.
    listing = client.get("/api/v1/documents")
    assert listing.status_code == 200
    assert listing.json()["total"] == 1


def test_engine_is_clean() -> None:
    # Sanity: the autouse fixture truncates between tests, so this test starts empty.
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM documents").scalar() == 0
