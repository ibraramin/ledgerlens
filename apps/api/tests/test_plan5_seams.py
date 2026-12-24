from __future__ import annotations

import hashlib
import io
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from conftest import FIXTURE_PDF, FIXTURE_SLIP
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy import func, select

from ledgerlens.config import get_settings
from ledgerlens.db import get_sessionmaker
from ledgerlens.models import (
    Document,
    DocumentChunk,
    DocumentEvent,
    DocumentPage,
    ExtractionVersion,
    InvoiceRecord,
    Job,
    LineItem,
    Reconciliation,
    ValidationFinding,
)
from ledgerlens.storage import get_blob_store


def _pdf(lines: list[str]) -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    y = 740
    for line in lines:
        pdf.drawString(50, y, line)
        y -= 20
    pdf.save()
    return buffer.getvalue()


def _beta_pdf() -> bytes:
    return _pdf(
        [
            "INVOICE",
            "Invoice No: INV-BETA-077",
            "Invoice Date: 2026-04-02",
            "Bill From: BETA FURNISHINGS INC",
            "Bill To: Buyer Co",
            "Currency: EUR",
            "Description Qty Unit Price Amount",
            "Ergonomic office chairs 2 100.00 200.00",
            "Subtotal 200.00",
            "Tax 20.00",
            "Total 220.00",
        ]
    )


def _upload(
    client: TestClient,
    name: str,
    payload: bytes,
    batch_name: str | None = None,
) -> dict[str, Any]:
    data = {"batch_name": batch_name} if batch_name else None
    response = client.post(
        "/api/v1/documents",
        files=[("files", (name, payload, "application/pdf"))],
        data=data,
    )
    assert response.status_code == 202, response.text
    return response.json()["documents"][0]


def _count(model: Any, *conditions: Any) -> int:
    session = get_sessionmaker()()
    try:
        stmt = select(func.count()).select_from(model)
        if conditions:
            stmt = stmt.where(*conditions)
        return int(session.scalar(stmt) or 0)
    finally:
        session.close()


def _seed_document(
    session: Any,
    *,
    seed: str,
    status: str,
    storage_path: str,
    duplicate_of: uuid.UUID | None = None,
) -> Document:
    digest = hashlib.sha256(seed.encode()).hexdigest()
    doc = Document(
        sha256=digest,
        filename=f"{seed}.pdf",
        original_filename=f"{seed}.pdf",
        extension=".pdf",
        mime_type="application/pdf",
        size_bytes=16,
        storage_path=storage_path,
        status=status,
        stage=status,
        progress=0,
        duplicate_of=duplicate_of,
    )
    session.add(doc)
    session.flush()
    return doc


def test_delete_document_204_removes_row_related_rows_and_blob(
    client: TestClient,
) -> None:
    first = _upload(client, "sample_invoice.pdf", FIXTURE_PDF.read_bytes())
    second = _upload(client, "beta.pdf", _beta_pdf())
    doc_id = uuid.UUID(first["id"])
    other_id = uuid.UUID(second["id"])

    session = get_sessionmaker()()
    try:
        row = session.get(Document, doc_id)
        assert row is not None
        storage_path = row.storage_path
    finally:
        session.close()
    blob_path = get_blob_store().resolve(storage_path)
    assert blob_path.is_file()

    reconciled = client.post(
        "/api/v1/reconciliations",
        json={
            "source_document_id": first["id"],
            "target_document_id": second["id"],
            "source_record_index": 0,
            "target_record_index": 0,
        },
    )
    assert reconciled.status_code == 200, reconciled.text
    assert _count(Reconciliation, Reconciliation.source_document_id == doc_id) == 1
    assert _count(Job, Job.document_id == doc_id) >= 1
    assert _count(DocumentEvent, DocumentEvent.document_id == doc_id) >= 1
    assert _count(DocumentPage, DocumentPage.document_id == doc_id) == 1
    assert _count(DocumentChunk, DocumentChunk.document_id == doc_id) >= 1
    assert _count(ExtractionVersion, ExtractionVersion.document_id == doc_id) == 1
    assert _count(InvoiceRecord, InvoiceRecord.document_id == doc_id) == 1
    assert _count(LineItem, LineItem.document_id == doc_id) >= 1

    response = client.delete(f"/api/v1/documents/{first['id']}")
    assert response.status_code == 204
    assert response.content == b""

    assert _count(Document, Document.id == doc_id) == 0
    assert _count(Document, Document.id == other_id) == 1
    assert _count(Job, Job.document_id == doc_id) == 0
    assert _count(DocumentEvent, DocumentEvent.document_id == doc_id) == 0
    assert _count(DocumentPage, DocumentPage.document_id == doc_id) == 0
    assert _count(DocumentChunk, DocumentChunk.document_id == doc_id) == 0
    assert _count(ExtractionVersion, ExtractionVersion.document_id == doc_id) == 0
    assert _count(InvoiceRecord, InvoiceRecord.document_id == doc_id) == 0
    assert _count(LineItem, LineItem.document_id == doc_id) == 0
    assert _count(ValidationFinding, ValidationFinding.document_id == doc_id) == 0
    assert _count(Reconciliation, Reconciliation.source_document_id == doc_id) == 0
    assert _count(Reconciliation, Reconciliation.target_document_id == other_id) == 0
    assert not blob_path.exists()

    assert client.get(f"/api/v1/documents/{first['id']}").status_code == 404
    remaining = client.get(f"/api/v1/documents/{second['id']}")
    assert remaining.status_code == 200


def test_delete_unknown_document_returns_404_envelope(client: TestClient) -> None:
    response = client.delete(f"/api/v1/documents/{uuid.uuid4()}")
    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "NOT_FOUND"
    assert error["request_id"] == response.headers["x-request-id"]


def test_delete_queued_or_processing_document_returns_409(client: TestClient) -> None:
    session = get_sessionmaker()()
    try:
        queued = _seed_document(
            session, seed="queued-doc", status="queued", storage_path="blobs/qq/queued.pdf"
        )
        processing = _seed_document(
            session,
            seed="processing-doc",
            status="processing",
            storage_path="blobs/pp/processing.pdf",
        )
        session.commit()
        queued_id, processing_id = queued.id, processing.id
    finally:
        session.close()

    for doc_id in (queued_id, processing_id):
        response = client.delete(f"/api/v1/documents/{doc_id}")
        assert response.status_code == 409
        error = response.json()["error"]
        assert error["code"] == "WRONG_STATE"
        assert error["request_id"] == response.headers["x-request-id"]
        assert _count(Document, Document.id == doc_id) == 1


def test_delete_keeps_blob_referenced_by_another_document_and_detaches_duplicate_of(
    client: TestClient,
) -> None:
    first = _upload(client, "sample_invoice.pdf", FIXTURE_PDF.read_bytes())
    first_id = uuid.UUID(first["id"])
    session = get_sessionmaker()()
    try:
        owner = session.get(Document, first_id)
        assert owner is not None
        storage_path = owner.storage_path
        sibling = _seed_document(
            session,
            seed="shared-blob-sibling",
            status="failed",
            storage_path=storage_path,
            duplicate_of=first_id,
        )
        session.commit()
        sibling_id = sibling.id
    finally:
        session.close()
    blob_path = get_blob_store().resolve(storage_path)
    assert blob_path.is_file()

    response = client.delete(f"/api/v1/documents/{first['id']}")
    assert response.status_code == 204
    assert blob_path.is_file()

    session = get_sessionmaker()()
    try:
        sibling = session.get(Document, sibling_id)
        assert sibling is not None
        assert sibling.duplicate_of is None
        assert sibling.storage_path == storage_path
    finally:
        session.close()

    response = client.delete(f"/api/v1/documents/{sibling_id}")
    assert response.status_code == 204
    assert not blob_path.exists()


def test_list_documents_filters_and_sorting(client: TestClient) -> None:
    acme = _upload(client, "acme.pdf", FIXTURE_PDF.read_bytes(), batch_name="batch-a")
    beta = _upload(client, "beta.pdf", _beta_pdf(), batch_name="batch-a")
    slip = _upload(client, "slip.pdf", FIXTURE_SLIP.read_bytes())

    acme_id, beta_id, slip_id = acme["id"], beta["id"], slip["id"]

    def get(**params: Any) -> dict[str, Any]:
        response = client.get("/api/v1/documents", params=params)
        assert response.status_code == 200, response.text
        return response.json()

    def ids(**params: Any) -> set[str]:
        return {item["id"] for item in get(**params)["items"]}

    assert ids(doc_type="invoice") == {acme_id, beta_id}
    assert ids(doc_type="other") == {slip_id}
    assert ids(supplier="beta") == {beta_id}
    assert ids(currency="eur") == {beta_id}
    assert ids(invoice_date_from="2026-03-01") == {beta_id}
    assert ids(invoice_date_to="2026-02-01") == {acme_id}
    assert ids(total_min="1000") == {acme_id}
    assert ids(total_max="500") == {beta_id}
    assert ids(has_findings="true") == {slip_id}
    assert ids(has_findings="false") == {acme_id, beta_id}
    assert ids(validation_rule="NO_EXTRACTION") == {slip_id}
    assert ids(status="completed") == {acme_id, beta_id, slip_id}
    assert ids(status="failed") == set()
    assert ids(needs_review="true") == {slip_id}
    assert acme["batch_id"]
    assert beta["batch_id"] == acme["batch_id"]
    assert ids(batch_id=acme["batch_id"]) == {acme_id, beta_id}

    today = datetime.now(UTC).date()
    tomorrow = today + timedelta(days=1)
    yesterday = today - timedelta(days=1)
    assert ids(created_from=today.isoformat(), created_to=today.isoformat()) == {
        acme_id,
        beta_id,
        slip_id,
    }
    assert ids(created_from=tomorrow.isoformat()) == set()
    assert ids(created_to=yesterday.isoformat()) == set()

    desc_by_total = get(sort="total", order="desc")["items"]
    assert [item["id"] for item in desc_by_total[:2]] == [acme_id, beta_id]
    assert desc_by_total[2]["id"] == slip_id  # NULL totals sort last
    asc_by_total = get(sort="total", order="asc")["items"]
    assert [item["id"] for item in asc_by_total] == [beta_id, acme_id, slip_id]

    assert [item["id"] for item in get(sort="filename", order="asc")["items"]] == [
        acme_id,
        beta_id,
        slip_id,
    ]
    assert [item["id"] for item in get(sort="filename", order="desc")["items"]] == [
        slip_id,
        beta_id,
        acme_id,
    ]

    for field in (
        "created_at",
        "updated_at",
        "total",
        "supplier_name",
        "invoice_date",
        "status",
        "filename",
    ):
        for direction in ("asc", "desc"):
            body = get(sort=field, order=direction)
            assert body["total"] == 3
            assert len(body["items"]) == 3
            assert get(sort=field, order=direction)["items"] == body["items"]

    default_page = get()
    explicit_default = get(sort="created_at", order="desc")
    assert default_page["items"] == explicit_default["items"]
    assert default_page["total"] == 3
    assert set(default_page) == {"items", "total", "limit", "offset"}

    bad_sort = client.get("/api/v1/documents", params={"sort": "password"})
    assert bad_sort.status_code == 422
    assert bad_sort.json()["error"]["code"] == "VALIDATION_ERROR"
    bad_order = client.get("/api/v1/documents", params={"order": "sideways"})
    assert bad_order.status_code == 422
    assert bad_order.json()["error"]["code"] == "VALIDATION_ERROR"


def test_system_info_shape_and_no_secret_values(
    client: TestClient, monkeypatch: Any
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_api_key", "sk-secret-sentinel")
    monkeypatch.setattr(
        settings, "database_url", "postgresql://user:supersecretpw@db:5432/ledgerlens"
    )
    monkeypatch.setattr(settings, "redis_url", "redis://:supersecretredis@redis:6379/0")
    monkeypatch.setattr(settings, "llm_base_url", "http://user:baseurlsecret@llm:8081/v1")

    response = client.get("/api/v1/system/info")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["version"] == settings.version
    assert body["environment"] == settings.environment
    assert body["extraction_mode"] == settings.extraction_mode
    assert body["llm_model"] == settings.llm_model
    assert body["embeddings"] == {
        "provider": settings.embeddings_provider,
        "model": settings.embeddings_model,
        "dim": settings.embeddings_dim,
    }
    assert body["reranker"] == {
        "provider": settings.reranker_provider,
        "model": settings.reranker_model,
    }
    assert body["search_limits"] == {
        "default_limit": settings.search_default_limit,
        "max_limit": settings.search_max_limit,
        "candidate_limit": settings.search_candidate_limit,
        "rrf_k": settings.rrf_k,
        "rerank_top_k": settings.reranker_top_k,
    }
    assert body["validation_thresholds"] == {
        "abs_tol": settings.validation_abs_tol,
        "rel_tol": settings.validation_rel_tol,
        "low_confidence": settings.low_confidence_threshold,
        "low_ocr_quality": settings.low_ocr_quality_threshold,
        "low_ocr_mean_conf": settings.low_ocr_mean_conf_threshold,
    }
    assert body["upload_limits"] == {
        "max_upload_mb": settings.max_upload_mb,
        "max_files_per_request": settings.max_files_per_request,
        "max_pdf_pages": settings.max_pdf_pages,
    }
    assert body["render_limits"] == {
        "max_image_pixels": settings.max_image_pixels,
        "ocr_render_dpi": settings.ocr_render_dpi,
        "ocr_max_render_pixels": settings.ocr_max_render_pixels,
        "page_image_default_dpi": settings.page_image_default_dpi,
        "page_image_max_dpi": settings.page_image_max_dpi,
    }
    assert body["auth"] == {"enabled": False, "note": "auth disabled by LL_AUTH_DISABLED"}

    text = response.text
    for secret in (
        "sk-secret-sentinel",
        "supersecretpw",
        "supersecretredis",
        "baseurlsecret",
        "llm_api_key",
        "database_url",
        "redis_url",
        "llm_base_url",
    ):
        assert secret not in text
    assert str(Path(settings.storage_dir)) not in text
    assert "password" not in text.lower()
    assert "secret" not in text.lower()


def test_system_info_exposes_llm_summary_without_secrets(
    client: TestClient, monkeypatch: Any
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_model", "vendor/model-x")
    monkeypatch.setattr(settings, "llm_api_style", "responses")
    monkeypatch.setattr(
        settings, "llm_base_url", "https://user:url-sentinel@gateway.example.com:8443/v1"
    )
    monkeypatch.setattr(settings, "llm_api_key", "key-sentinel")
    monkeypatch.setattr(
        settings, "llm_extra_headers", '{"X-Secret-Header":"header-value-sentinel"}'
    )
    monkeypatch.setattr(settings, "llm_session_id", "session-sentinel")

    response = client.get("/api/v1/system/info")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["llm"] == {
        "provider": "openai_compatible",
        "model": "vendor/model-x",
        "api_style": "responses",
        "endpoint_host": "gateway.example.com",
    }
    text = response.text
    for sentinel in (
        "key-sentinel",
        "url-sentinel",
        "header-value-sentinel",
        "session-sentinel",
        "X-Secret-Header",
        "8443",
    ):
        assert sentinel not in text
