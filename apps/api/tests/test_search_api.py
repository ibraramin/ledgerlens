from __future__ import annotations

import hashlib
import io
import uuid
from typing import Any

from conftest import FIXTURE_PDF, FIXTURE_SLIP
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy import select, text

from ledgerlens.db import get_sessionmaker
from ledgerlens.models import Document, DocumentChunk


def _pdf(lines: list[str]) -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    y = 740
    for line in lines:
        pdf.drawString(50, y, line)
        y -= 20
    pdf.save()
    return buffer.getvalue()


def _upload(
    client: TestClient,
    name: str,
    payload: bytes,
    content_type: str = "application/pdf",
    batch_name: str | None = None,
) -> dict[str, Any]:
    data = {"batch_name": batch_name} if batch_name else None
    response = client.post(
        "/api/v1/documents",
        files=[("files", (name, payload, content_type))],
        data=data,
    )
    assert response.status_code == 202, response.text
    doc = response.json()["documents"][0]
    assert doc["status"] == "completed", response.text
    return doc


def _search(client: TestClient, **params: Any) -> dict[str, Any]:
    response = client.get("/api/v1/search", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_upload_indexes_chunks_embeddings_search_vectors_and_page_content(
    client: TestClient,
) -> None:
    doc = _upload(client, "sample_invoice.pdf", FIXTURE_PDF.read_bytes())
    doc_id = uuid.UUID(doc["id"])
    assert doc["batch_id"] is None

    session = get_sessionmaker()()
    try:
        chunks = session.scalars(
            select(DocumentChunk).where(DocumentChunk.document_id == doc_id)
        ).all()
        assert chunks
        assert all(chunk.token_count > 0 for chunk in chunks)
        assert all(chunk.embedding is not None and len(chunk.embedding) == 768 for chunk in chunks)
        assert {chunk.embedding_model for chunk in chunks} == {"hash-768-v1"}
        matched = session.scalar(
            text(
                "SELECT search_vector @@ websearch_to_tsquery('simple', :q) "
                "FROM documents WHERE id = :id"
            ).bindparams(q="acme", id=doc_id)
        )
        assert matched is True
    finally:
        session.close()

    pages = client.get(f"/api/v1/documents/{doc['id']}/pages").json()
    assert pages["document_id"] == doc["id"]
    assert len(pages["pages"]) == 1
    assert pages["pages"][0]["source"] in ("text_layer", "ocr")
    assert pages["pages"][0]["has_image"] is True

    text_body = client.get(f"/api/v1/documents/{doc['id']}/text").json()
    assert "ACME SUPPLIES LTD" in text_body["text"]
    assert text_body["page_count"] == 1

    image = client.get(f"/api/v1/documents/{doc['id']}/pages/1/image")
    assert image.status_code == 200, image.text
    assert image.headers["content-type"] == "image/png"
    assert image.content.startswith(b"\x89PNG")
    cached = client.get(f"/api/v1/documents/{doc['id']}/pages/1/image")
    assert cached.status_code == 200
    assert cached.headers["x-render-cache"] == "hit"

    missing_page = client.get(f"/api/v1/documents/{doc['id']}/pages/99/image")
    assert missing_page.status_code == 404


def test_keyword_semantic_hybrid_search_and_pagination(client: TestClient) -> None:
    acme = _upload(client, "acme.pdf", FIXTURE_PDF.read_bytes(), batch_name="batch-alpha")
    chairs_pdf = _pdf(
        [
            "INVOICE",
            "Invoice No: INV-CHAIR-002",
            "Invoice Date: 2026-04-02",
            "Bill From: BETA FURNISHINGS INC",
            "Bill To: Buyer Co",
            "Currency: USD",
            "Description Qty Unit Price Amount",
            "Ergonomic office chairs 2 100.00 200.00",
            "Subtotal 200.00",
            "Tax 20.00",
            "Total 220.00",
        ]
    )
    chairs = _upload(client, "chairs.pdf", chairs_pdf, batch_name="batch-alpha")
    gamma_csv = (
        b"Invoice Number,Invoice Date,Supplier Name,Customer Name,Currency,Subtotal,Tax,Total\n"
        b"INV-GAMMA-003,2026-04-03,Gamma Traders,Buyer Co,EUR,300.00,30.00,330.00\n"
    )
    gamma = _upload(
        client, "gamma.csv", gamma_csv, content_type="text/csv", batch_name="batch-beta"
    )
    assert acme["batch_id"] and acme["batch_id"] == chairs["batch_id"]
    assert gamma["batch_id"] and gamma["batch_id"] != acme["batch_id"]

    keyword = _search(client, q="ACME Widget", mode="keyword")
    assert keyword["items"], keyword
    assert keyword["items"][0]["document_id"] == acme["id"]
    assert keyword["items"][0]["page_no"] == 1
    assert keyword["items"][0]["snippet"]
    assert keyword["items"][0]["score_breakdown"]["bm25"] is not None
    session = get_sessionmaker()()
    try:
        has_pg_search = bool(
            session.scalar(text("SELECT 1 FROM pg_extension WHERE extname = 'pg_search'"))
        )
    finally:
        session.close()
    assert keyword["lexical_backend"] == ("bm25" if has_pg_search else "tsvector")
    assert keyword["took_ms"] >= 0

    semantic = _search(client, q="ergonomic office chairs", mode="semantic")
    assert semantic["items"], semantic
    assert semantic["items"][0]["document_id"] == chairs["id"]
    assert semantic["items"][0]["score_breakdown"]["vector"] is not None

    hybrid = _search(client, q="ACME Widget", mode="hybrid")
    assert hybrid["items"][0]["document_id"] == acme["id"]
    breakdown = hybrid["items"][0]["score_breakdown"]
    assert breakdown["rrf"] is not None
    assert breakdown["bm25"] is not None
    assert breakdown["vector"] is not None

    reranked = _search(client, q="office chairs", mode="hybrid", rerank="true")
    assert reranked["reranked"] is True
    assert reranked["items"][0]["document_id"] == chairs["id"]
    assert reranked["items"][0]["score_breakdown"]["rerank"] is not None

    # Filters
    by_supplier = _search(client, q="invoice", mode="keyword", supplier="beta")
    assert [item["document_id"] for item in by_supplier["items"]] == [chairs["id"]]
    by_currency = _search(client, q="invoice", mode="keyword", currency="eur")
    assert [item["document_id"] for item in by_currency["items"]] == [gamma["id"]]
    by_date = _search(
        client,
        q="invoice",
        mode="keyword",
        invoice_date_from="2026-04-02",
        invoice_date_to="2026-04-03",
    )
    assert {item["document_id"] for item in by_date["items"]} == {
        chairs["id"],
        gamma["id"],
    }
    by_total = _search(client, q="invoice", mode="keyword", total_min="300")
    assert {item["document_id"] for item in by_total["items"]} == {acme["id"], gamma["id"]}
    by_type = _search(client, q="invoice", mode="keyword", doc_type="spreadsheet_invoice")
    assert [item["document_id"] for item in by_type["items"]] == [gamma["id"]]
    by_batch = _search(
        client, q="invoice", mode="keyword", batch_id=acme["batch_id"]
    )
    assert {item["document_id"] for item in by_batch["items"]} == {
        acme["id"],
        chairs["id"],
    }
    by_status = _search(client, q="invoice", mode="keyword", status="completed")
    assert by_status["total"] == 3
    empty = _search(client, q="nonexistenttermxyz", mode="keyword")
    assert empty["items"] == [] and empty["total"] == 0

    # Keyset pagination: page through every match with limit=1.
    seen: list[str] = []
    cursor: str | None = None
    while True:
        params: dict[str, Any] = {"q": "invoice", "mode": "keyword", "limit": 1}
        if cursor:
            params["cursor"] = cursor
        page = _search(client, **params)
        assert len(page["items"]) <= 1
        seen.extend(item["document_id"] for item in page["items"])
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert set(seen) == {acme["id"], chairs["id"], gamma["id"]}
    assert len(seen) == 3

    bad_cursor = client.get(
        "/api/v1/search", params={"q": "invoice", "mode": "keyword", "cursor": "bad"}
    )
    assert bad_cursor.status_code == 422
    assert bad_cursor.json()["error"]["code"] == "INVALID_CURSOR"
    missing_q = client.get("/api/v1/search", params={"mode": "keyword"})
    assert missing_q.status_code == 422


def test_search_filters_for_findings_and_review_state(client: TestClient) -> None:
    first = _upload(client, "first.pdf", FIXTURE_PDF.read_bytes())
    duplicate_pdf = _pdf(
        [
            "INVOICE",
            "Invoice No: INV-2026-0042",
            "Invoice Date: 2026-01-15",
            "Bill From: ACME SUPPLIES LTD",
            "Bill To: Globex Corporation",
            "Currency: USD",
            "Subtotal 1200.00",
            "Tax 120.00",
            "Total 1320.00",
            "Copy reference",
        ]
    )
    second = _upload(client, "second.pdf", duplicate_pdf)
    assert second["needs_review"] is True

    with_findings = _search(client, q="ACME", mode="keyword", has_findings="true")
    assert [item["document_id"] for item in with_findings["items"]] == [second["id"]]
    without_findings = _search(client, q="ACME", mode="keyword", has_findings="false")
    assert [item["document_id"] for item in without_findings["items"]] == [first["id"]]
    by_rule = _search(
        client, q="ACME", mode="keyword", validation_rule="DUPLICATE_INVOICE"
    )
    assert [item["document_id"] for item in by_rule["items"]] == [second["id"]]
    needs_review = _search(client, q="ACME", mode="keyword", needs_review="true")
    assert [item["document_id"] for item in needs_review["items"]] == [second["id"]]

    slip = _upload(client, "incomplete_slip.pdf", FIXTURE_SLIP.read_bytes())
    assert slip["needs_review"] is True
    slip_search = _search(client, q="delivery", mode="keyword", validation_rule="NO_EXTRACTION")
    assert slip_search["items"] == [] or slip_search["items"][0]["document_id"] == slip["id"]


def test_keyword_and_hybrid_search_include_corrected_canonical_fields(
    client: TestClient,
) -> None:
    doc = _upload(client, "sample_invoice.pdf", FIXTURE_PDF.read_bytes())
    patched = client.patch(
        f"/api/v1/documents/{doc['id']}/extraction",
        json={"fields": {"supplier_name": "Contoso Holdings"}, "reason": "manual correction"},
    )
    assert patched.status_code == 200, patched.text
    assert "Contoso" not in client.get(f"/api/v1/documents/{doc['id']}/text").json()["text"]

    keyword = _search(client, q="Contoso Holdings", mode="keyword")
    assert len(keyword["items"]) == 1
    assert keyword["items"][0]["document_id"] == doc["id"]
    assert "Contoso" in keyword["items"][0]["snippet"]
    assert keyword["items"][0]["score_breakdown"]["bm25"] is not None
    hybrid = _search(client, q="Contoso Holdings", mode="hybrid")
    assert hybrid["items"] and hybrid["items"][0]["document_id"] == doc["id"]


def test_reranked_pagination_crosses_top_k_boundary_without_loss_or_duplicates(
    client: TestClient,
) -> None:
    session = get_sessionmaker()()
    try:
        docs: list[Document] = []
        for index in range(30):
            digest = hashlib.sha256(f"seed-{index}".encode()).hexdigest()
            docs.append(
                Document(
                    sha256=digest,
                    filename=f"seed-{index:02d}.pdf",
                    original_filename=f"seed-{index:02d}.pdf",
                    extension=".pdf",
                    mime_type="application/pdf",
                    size_bytes=1,
                    storage_path=f"blobs/{digest}.pdf",
                    status="completed",
                    stage="done",
                    progress=100,
                    doc_type="invoice",
                    review_status="auto_approved",
                )
            )
        session.add_all(docs)
        session.flush()
        session.add_all(
            [
                DocumentChunk(
                    document_id=doc.id,
                    page_no=1,
                    chunk_index=0,
                    content=f"sharedterm unique{index:02d} invoice",
                    token_count=4,
                )
                for index, doc in enumerate(docs)
            ]
        )
        session.commit()
        expected_ids = {str(doc.id) for doc in docs}
    finally:
        session.close()

    seen: list[str] = []
    cursor: str | None = None
    pages = 0
    while True:
        params: dict[str, Any] = {
            "q": "sharedterm",
            "mode": "keyword",
            "rerank": "true",
            "limit": 7,
        }
        if cursor:
            params["cursor"] = cursor
        page = _search(client, **params)
        assert page["reranked"] is True
        pages += 1
        seen.extend(item["document_id"] for item in page["items"])
        cursor = page["next_cursor"]
        if not cursor:
            break
        assert pages < 10
    assert pages >= 4  # 30 docs at 7/page crosses the top-25 rerank boundary
    assert len(seen) == 30
    assert len(set(seen)) == 30
    assert set(seen) == expected_ids

    first = _search(client, q="sharedterm", mode="keyword", rerank="true", limit=7)
    mismatch = client.get(
        "/api/v1/search",
        params={
            "q": "other-query",
            "mode": "keyword",
            "rerank": "true",
            "cursor": first["next_cursor"],
        },
    )
    assert mismatch.status_code == 422
    assert mismatch.json()["error"]["code"] == "INVALID_CURSOR"
