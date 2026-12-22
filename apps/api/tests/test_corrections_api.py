from __future__ import annotations

import io
import json
import re
import uuid
from typing import Any

from conftest import FIXTURE_FLAT_CSV, FIXTURE_PDF
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy import func, select

from ledgerlens.ai.llm import LlmResult
from ledgerlens.config import get_settings
from ledgerlens.db import get_sessionmaker
from ledgerlens.models import (
    Document,
    DocumentEvent,
    ExtractionVersion,
    InvoiceRecord,
    Job,
    LineItem,
)
from ledgerlens.pipeline import tasks as tasks_module
from ledgerlens.pipeline.findings import AUTO_RESOLVE_NOTE


def _upload(
    client: TestClient,
    name: str = "sample_invoice.pdf",
    content: bytes | None = None,
    content_type: str = "application/pdf",
) -> Any:
    payload = content if content is not None else FIXTURE_PDF.read_bytes()
    return client.post("/api/v1/documents", files=[("files", (name, payload, content_type))])


def _upload_ok(
    client: TestClient,
    name: str = "sample_invoice.pdf",
    content: bytes | None = None,
    content_type: str = "application/pdf",
) -> dict[str, Any]:
    response = _upload(client, name=name, content=content, content_type=content_type)
    assert response.status_code == 202, response.text
    doc = response.json()["documents"][0]
    assert doc["status"] == "completed", response.text
    return doc


def _pdf(lines: list[str]) -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    y = 740
    for line in lines:
        pdf.drawString(50, y, line)
        y -= 20
    pdf.save()
    return buffer.getvalue()


def _session_count(model: Any) -> int:
    session = get_sessionmaker()()
    try:
        return int(session.scalar(select(func.count()).select_from(model)) or 0)
    finally:
        session.close()


def _detail(client: TestClient, doc_id: str) -> dict[str, Any]:
    response = client.get(f"/api/v1/documents/{doc_id}")
    assert response.status_code == 200, response.text
    return response.json()


def _codes(detail: dict[str, Any]) -> list[str]:
    return [finding["rule_code"] for finding in detail["findings"]]


def _finding(detail: dict[str, Any], code: str) -> dict[str, Any]:
    matches = [f for f in detail["findings"] if f["rule_code"] == code]
    assert matches, f"no finding {code} in {_codes(detail)}"
    return matches[0]


def _patch(client: TestClient, doc_id: str, body: dict[str, Any]) -> Any:
    return client.patch(f"/api/v1/documents/{doc_id}/extraction", json=body)


def _dup_pdf(number: str, *, extra: str = "", total: str = "110.00") -> bytes:
    lines = [
        "INVOICE",
        f"Invoice No: {number}",
        "Invoice Date: 2026-01-15",
        "Bill From: ACME SUPPLIES LTD",
        "Bill To: Buyer Co",
        "Currency: USD",
        "Subtotal  100.00",
        "Tax  10.00",
        f"Total  {total}",
    ]
    if extra:
        lines.append(extra)
    return _pdf(lines)


# ---------------------------------------------------------------------------
# PATCH corrections + versioning + revalidation
# ---------------------------------------------------------------------------


def test_patch_creates_manual_version_and_revalidates(client: TestClient) -> None:
    doc = _upload_ok(client)
    doc_id = doc["id"]
    detail = _detail(client, doc_id)
    assert detail["extraction"]["version"] == 1
    assert detail["extraction"]["origin"] == "ai"
    assert detail["extraction"]["provider"] == "deterministic"
    assert detail["extraction"]["raw_response_digest"] is None
    assert detail["findings"] == []

    response = _patch(
        client, doc_id, {"fields": {"total": 1400.0}, "reason": "corrected total from bank"}
    )
    assert response.status_code == 200, response.text
    detail = response.json()
    extraction = detail["extraction"]
    assert extraction["version"] == 2
    assert extraction["origin"] == "manual"
    assert extraction["provider"] == "manual"
    assert extraction["raw_response_digest"] is None
    assert extraction["data"]["total"] == 1400.0
    assert extraction["confidence"]["total"] == 1.0
    assert extraction["evidence"]["total"] == [{"source": "manual"}]
    assert detail["needs_review"] is True
    assert detail["review_status"] == "pending"
    mismatch = _finding(detail, "TOTAL_MISMATCH")
    assert mismatch["blocks_auto_approval"] is True
    assert mismatch["status"] == "open"
    assert mismatch["expected"] == "1320.00" and mismatch["actual"] == "1400.00"

    # Record summary + current version pointers updated; old line items kept per version.
    session = get_sessionmaker()()
    try:
        record = session.scalars(
            select(InvoiceRecord).where(InvoiceRecord.document_id == uuid.UUID(doc_id))
        ).one()
        assert record.total == 1400
        versions = session.scalars(
            select(ExtractionVersion)
            .where(ExtractionVersion.document_id == uuid.UUID(doc_id))
            .order_by(ExtractionVersion.version)
        ).all()
        assert [(v.version, v.is_current, v.origin) for v in versions] == [
            (1, False, "ai"),
            (2, True, "manual"),
        ]
        assert versions[1].created_by == "user"
        assert versions[1].data["total"] == 1400.0
        line_items = session.scalars(select(LineItem)).all()
        assert len(line_items) == 4  # 2 rows per version
        assert {row.extraction_version_id for row in line_items} == {
            versions[0].id,
            versions[1].id,
        }
    finally:
        session.close()

    history = client.get(f"/api/v1/documents/{doc_id}/history").json()
    assert [v["version"] for v in history["versions"]] == [1, 2]
    assert history["versions"][1]["origin"] == "manual"
    updated_events = [e for e in history["events"] if e["event_type"] == "extraction.updated"]
    assert len(updated_events) == 1
    assert updated_events[0]["actor"] == "user"
    assert updated_events[0]["detail"]["changed_fields"] == ["total"]
    assert updated_events[0]["detail"]["reason"] == "corrected total from bank"
    assert any(f["rule_code"] == "TOTAL_MISMATCH" for f in history["findings"])

    # No-op patch (same value) does not create a new version.
    again = _patch(client, doc_id, {"fields": {"total": 1400.0}})
    assert again.status_code == 200
    assert again.json()["extraction"]["version"] == 2
    assert _session_count(ExtractionVersion) == 2

    # Correcting the value back clears the finding via auto-resolve.
    fixed = _patch(client, doc_id, {"fields": {"total": 1320.0}, "reason": "reverted"})
    assert fixed.status_code == 200
    detail = fixed.json()
    assert detail["extraction"]["version"] == 3
    assert detail["needs_review"] is False
    assert detail["review_status"] == "auto_approved"
    resolved = [f for f in detail["findings"] if f["rule_code"] == "TOTAL_MISMATCH"]
    assert len(resolved) == 1
    assert resolved[0]["status"] == "resolved"
    assert resolved[0]["resolution_note"] == AUTO_RESOLVE_NOTE
    assert resolved[0]["resolved_by"] == "system-auto"


def test_patch_validation_errors(client: TestClient) -> None:
    doc = _upload_ok(client)
    doc_id = doc["id"]

    unknown = _patch(client, doc_id, {"fields": {"bogus": 1}})
    assert unknown.status_code == 422
    assert unknown.json()["error"]["code"] == "VALIDATION_ERROR"

    bad_date = _patch(client, doc_id, {"fields": {"invoice_date": "not-a-date"}})
    assert bad_date.status_code == 422

    bad_currency = _patch(client, doc_id, {"fields": {"currency": "XYZ"}})
    assert bad_currency.status_code == 422

    bad_total = _patch(client, doc_id, {"fields": {"total": "abc"}})
    assert bad_total.status_code == 422

    # Oversized magnitudes must be rejected as 422 (never a 500 from Decimal.quantize).
    huge_total = _patch(client, doc_id, {"fields": {"total": 1e30}})
    assert huge_total.status_code == 422
    huge_str = _patch(client, doc_id, {"fields": {"total": "9" * 50}})
    assert huge_str.status_code == 422
    huge_item = _patch(
        client, doc_id, {"line_items": [{"description": "X", "amount": "9" * 50}]}
    )
    assert huge_item.status_code == 422

    bad_item = _patch(client, doc_id, {"line_items": [{"description": "X", "quantity": "many"}]})
    assert bad_item.status_code == 422

    bad_record = _patch(client, doc_id, {"record_index": 9, "fields": {"total": 1.0}})
    assert bad_record.status_code == 404

    missing_doc = _patch(client, str(uuid.uuid4()), {"fields": {"total": 1.0}})
    assert missing_doc.status_code == 404

    bad_json_type = _patch(client, doc_id, {"fields": {"invoice_number": ["x"]}})
    assert bad_json_type.status_code == 422

    # Nothing was persisted by any rejected request.
    detail = _detail(client, doc_id)
    assert detail["extraction"]["version"] == 1


def test_patch_document_type_reclassifies(client: TestClient) -> None:
    doc = _upload_ok(client)
    doc_id = doc["id"]
    response = _patch(client, doc_id, {"fields": {"document_type": "other"}, "reason": "slip"})
    assert response.status_code == 200
    detail = response.json()
    assert detail["doc_type"] == "other"
    assert [f["rule_code"] for f in detail["findings"]] == ["NO_EXTRACTION"]
    assert detail["needs_review"] is True


def test_patch_line_items_and_duplicate_line_item_rule(client: TestClient) -> None:
    doc = _upload_ok(client)
    doc_id = doc["id"]
    duplicate_items = [
        {"description": "Widget A", "quantity": 10, "unit_price": 100.0, "amount": 1000.0},
        {"description": "widget a", "quantity": 10, "unit_price": 100.0, "amount": 1000.0},
    ]
    response = _patch(
        client,
        doc_id,
        {
            "fields": {"subtotal": 2000.0, "tax": 200.0, "total": 2200.0},
            "line_items": duplicate_items,
            "reason": "re-entered line items",
        },
    )
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["extraction"]["data"]["line_items"][0]["line_no"] == 1
    assert detail["extraction"]["line_item_confidence"][0]["amount"] == 1.0
    assert detail["extraction"]["evidence"]["line_items.0.amount"] == [{"source": "manual"}]
    dup = _finding(detail, "DUPLICATE_LINE_ITEM")
    assert dup["blocks_auto_approval"] is False
    # Non-blocking warning only -> needs_review stays false (strict derivation).
    assert detail["needs_review"] is False
    assert detail["review_status"] == "auto_approved"

    session = get_sessionmaker()()
    try:
        newest_items = session.scalars(
            select(LineItem)
            .join(ExtractionVersion, ExtractionVersion.id == LineItem.extraction_version_id)
            .where(ExtractionVersion.is_current.is_(True))
        ).all()
        assert len(newest_items) == 2
        assert newest_items[0].description == "Widget A"
        assert newest_items[0].amount == 1000
        assert newest_items[0].confidence is not None
        record = session.scalars(select(InvoiceRecord)).one()
        assert record.line_items_count == 2
        assert record.subtotal == 2000
    finally:
        session.close()

    # Bad math on a manual line item -> LINE_ITEM_MATH (blocking).
    bad_math = _patch(
        client,
        doc_id,
        {
            "fields": {"subtotal": 25.0, "tax": 0.0, "total": 25.0},
            "line_items": [
                {"description": "Widget A", "quantity": 2, "unit_price": 10.0, "amount": 25.0}
            ],
        },
    )
    assert bad_math.status_code == 200
    detail = bad_math.json()
    math = _finding(detail, "LINE_ITEM_MATH")
    assert math["blocks_auto_approval"] is True
    assert detail["needs_review"] is True
    assert detail["review_status"] == "pending"


def test_clear_field_to_null_and_revalidation(client: TestClient) -> None:
    doc = _upload_ok(client)
    doc_id = doc["id"]
    response = _patch(client, doc_id, {"fields": {"supplier_name": None}, "reason": "missing"})
    assert response.status_code == 200
    detail = response.json()
    assert detail["extraction"]["data"]["supplier_name"] is None
    assert "supplier_name" not in detail["extraction"]["evidence"]
    assert detail["extraction"]["confidence"]["supplier_name"] == 0.0
    missing = [f for f in detail["findings"] if f["rule_code"] == "MISSING_REQUIRED_FIELD"]
    assert {f["field"] for f in missing} == {"supplier_name"}
    assert detail["needs_review"] is True


# ---------------------------------------------------------------------------
# Findings resolution + approval invariant
# ---------------------------------------------------------------------------


def test_resolve_ignore_and_approve_flow(client: TestClient) -> None:
    doc = _upload_ok(client)
    doc_id = doc["id"]
    detail = _patch(client, doc_id, {"fields": {"total": 1400.0}}).json()
    finding = _finding(detail, "TOTAL_MISMATCH")
    fid = finding["id"]

    # Cannot approve while a blocking finding is open.
    blocked = client.post(f"/api/v1/documents/{doc_id}/approve")
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "OPEN_FINDINGS"

    # Resolution requires a note.
    no_note = client.post(
        f"/api/v1/documents/{doc_id}/findings/{fid}/resolve",
        json={"action": "resolve", "note": "  "},
    )
    assert no_note.status_code == 422

    resolved = client.post(
        f"/api/v1/documents/{doc_id}/findings/{fid}/resolve",
        json={"action": "resolve", "note": "verified against bank statement"},
    )
    assert resolved.status_code == 200, resolved.text
    body = resolved.json()
    assert body["status"] == "resolved"
    assert body["resolved_by"] == "user"
    assert body["resolution_note"] == "verified against bank statement"
    assert body["resolved_at"] is not None

    detail = _detail(client, doc_id)
    assert detail["needs_review"] is False
    assert detail["review_status"] == "auto_approved"

    # Re-validating keeps the manual resolution for the same key.
    reval = client.post(f"/api/v1/documents/{doc_id}/revalidate")
    assert reval.status_code == 200, reval.text
    body = reval.json()
    assert body["diff"]["kept_resolved"] == 1
    assert body["diff"]["created"] == 0
    assert body["needs_review"] is False
    detail = _detail(client, doc_id)
    assert _finding(detail, "TOTAL_MISMATCH")["status"] == "resolved"

    # Resolving again is a 409.
    again = client.post(
        f"/api/v1/documents/{doc_id}/findings/{fid}/resolve",
        json={"action": "resolve", "note": "x"},
    )
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "FINDING_NOT_OPEN"

    approved = client.post(f"/api/v1/documents/{doc_id}/approve")
    assert approved.status_code == 200
    assert approved.json()["review_status"] == "approved"
    assert approved.json()["needs_review"] is False
    # Idempotent.
    assert client.post(f"/api/v1/documents/{doc_id}/approve").status_code == 200
    history = client.get(f"/api/v1/documents/{doc_id}/history").json()
    assert any(e["event_type"] == "document.approved" for e in history["events"])
    assert any(
        e["event_type"] == "finding.resolved" and e["detail"]["finding_id"] == fid
        for e in history["events"]
    )

    # A new blocking finding after approval re-opens review (pending).
    new_bad = _patch(client, doc_id, {"fields": {"total": 1500.0}})
    assert new_bad.status_code == 200
    detail = new_bad.json()
    assert detail["needs_review"] is True
    assert detail["review_status"] == "pending"
    # Old resolved row remains in history; a new open finding row exists for the new key.
    mismatch_rows = [f for f in detail["findings"] if f["rule_code"] == "TOTAL_MISMATCH"]
    assert {f["status"] for f in mismatch_rows} == {"resolved", "open"}

    new_fid = next(f["id"] for f in mismatch_rows if f["status"] == "open")
    ignored = client.post(
        f"/api/v1/documents/{doc_id}/findings/{new_fid}/resolve",
        json={"action": "ignore", "note": "known rounding artifact"},
    )
    assert ignored.status_code == 200
    assert ignored.json()["status"] == "ignored"
    detail = _detail(client, doc_id)
    assert detail["needs_review"] is False
    # Ignored decision also persists across revalidation.
    reval = client.post(f"/api/v1/documents/{doc_id}/revalidate").json()
    assert reval["diff"]["kept_ignored"] == 1
    assert reval["needs_review"] is False


def test_auto_resolved_finding_reopens_on_same_key(client: TestClient) -> None:
    doc = _upload_ok(client)
    doc_id = doc["id"]
    _patch(client, doc_id, {"fields": {"total": 1400.0}})  # open, expected 1320 actual 1400
    fixed = _patch(client, doc_id, {"fields": {"total": 1320.0}}).json()
    assert fixed["needs_review"] is False
    assert _finding(fixed, "TOTAL_MISMATCH")["status"] == "resolved"

    reopened = _patch(client, doc_id, {"fields": {"total": 1400.0}}).json()
    mismatch = [f for f in reopened["findings"] if f["rule_code"] == "TOTAL_MISMATCH"]
    assert len(mismatch) == 1  # same key -> same row reopened, not duplicated
    assert mismatch[0]["status"] == "open"
    assert mismatch[0]["resolution_note"] is None
    assert reopened["needs_review"] is True


def test_revalidate_across_records_and_no_change_stability(client: TestClient) -> None:
    doc = _upload_ok(client)
    doc_id = doc["id"]
    first = client.post(f"/api/v1/documents/{doc_id}/revalidate").json()
    assert first["records"] == 1 and first["findings"] == 0
    assert first["diff"]["created"] == 0 and first["diff"]["kept_open"] == 0
    assert first["near_duplicate"] is False
    session = get_sessionmaker()()
    try:
        events = session.scalars(
            select(DocumentEvent).where(DocumentEvent.event_type == "validation.revalidated")
        ).all()
        assert len(events) == 1 and events[0].actor == "user"
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Duplicate rules end-to-end
# ---------------------------------------------------------------------------


def test_duplicate_invoice_and_possible_duplicate_end_to_end(client: TestClient) -> None:
    doc_a = _upload_ok(client, "inv-a.pdf", _dup_pdf("INV-DUP-1"))
    assert doc_a["needs_review"] is False
    doc_a_id = doc_a["id"]

    doc_b = _upload_ok(client, "inv-b.pdf", _dup_pdf("INV-DUP-1", extra="Scan copy reference B"))
    doc_b_id = doc_b["id"]
    assert doc_b["needs_review"] is True
    detail_b = _detail(client, doc_b_id)
    duplicate = _finding(detail_b, "DUPLICATE_INVOICE")
    assert duplicate["blocks_auto_approval"] is True
    assert duplicate["detail"]["candidate_document_id"] == doc_a_id
    assert "POSSIBLE_DUPLICATE" not in _codes(detail_b)

    # Revalidating A surfaces the duplicate now that B exists.
    reval_a = client.post(f"/api/v1/documents/{doc_a_id}/revalidate")
    assert reval_a.status_code == 200
    body = reval_a.json()
    assert body["near_duplicate"] is True
    assert body["needs_review"] is True
    assert body["diff"]["created"] >= 1
    detail_a = _detail(client, doc_a_id)
    duplicate_a = _finding(detail_a, "DUPLICATE_INVOICE")
    assert duplicate_a["detail"]["candidate_document_id"] == doc_b_id
    assert detail_a["review_status"] == "pending"

    # C: same supplier/date/total, different invoice number -> POSSIBLE_DUPLICATE.
    doc_c = _upload_ok(client, "inv-c.pdf", _dup_pdf("INV-DUP-2"))
    detail_c = _detail(client, doc_c["id"])
    assert "DUPLICATE_INVOICE" not in _codes(detail_c)
    possible = _finding(detail_c, "POSSIBLE_DUPLICATE")
    assert possible["blocks_auto_approval"] is True
    assert possible["detail"]["matched_on"] == "supplier+date+total"
    assert doc_c["is_near_duplicate"] is True


def test_distinct_invoices_have_no_duplicate_findings(client: TestClient) -> None:
    doc_a = _upload_ok(client, "inv-x.pdf", _dup_pdf("INV-AAA", extra="alpha"))
    doc_b = _upload_ok(
        client,
        "inv-y.pdf",
        _pdf(
            [
                "INVOICE",
                "Invoice No: INV-BBB",
                "Invoice Date: 2026-02-20",
                "Bill From: ACME SUPPLIES LTD",
                "Bill To: Buyer Co",
                "Currency: USD",
                "Subtotal  100.00",
                "Tax  10.00",
                "Total  110.00",
            ]
        ),
    )
    for doc in (doc_a, doc_b):
        detail = _detail(client, doc["id"])
        assert "DUPLICATE_INVOICE" not in _codes(detail)
        assert "POSSIBLE_DUPLICATE" not in _codes(detail)
        assert detail["needs_review"] is False


# ---------------------------------------------------------------------------
# Reprocess
# ---------------------------------------------------------------------------


def test_reprocess_creates_new_version_and_job(client: TestClient) -> None:
    doc = _upload_ok(client)
    doc_id = doc["id"]
    response = client.post(f"/api/v1/documents/{doc_id}/reprocess")
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["document_id"] == doc_id and body["status"] == "queued"
    job_id = body["job_id"]

    detail = _detail(client, doc_id)
    assert detail["status"] == "completed"
    assert detail["extraction"]["version"] == 2
    assert detail["extraction"]["origin"] == "reprocess"
    assert detail["extraction"]["provider"] == "deterministic"
    history = client.get(f"/api/v1/documents/{doc_id}/history").json()
    assert [(v["version"], v["origin"], v["is_current"]) for v in history["versions"]] == [
        (1, "ai", False),
        (2, "reprocess", True),
    ]
    events = [e["event_type"] for e in history["events"]]
    assert "document.reprocess_requested" in events

    session = get_sessionmaker()()
    try:
        job = session.get(Job, uuid.UUID(job_id))
        assert job is not None
        assert job.type == "reprocess" and job.status == "succeeded"
        record = session.scalars(select(InvoiceRecord)).one()
        current = session.scalars(
            select(ExtractionVersion).where(ExtractionVersion.is_current.is_(True))
        ).one()
        assert record.extraction_version_id == current.id
        assert current.version == 2
    finally:
        session.close()


def test_reprocess_rejects_while_processing(client: TestClient) -> None:
    doc = _upload_ok(client)
    doc_id = doc["id"]
    session = get_sessionmaker()()
    try:
        row = session.get(Document, uuid.UUID(doc_id))
        assert row is not None
        row.status = "processing"
        session.commit()
    finally:
        session.close()
    response = client.post(f"/api/v1/documents/{doc_id}/reprocess")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ALREADY_PROCESSING"


# ---------------------------------------------------------------------------
# Multi-record corrections
# ---------------------------------------------------------------------------


def test_patch_multi_record_only_updates_target_record(client: TestClient) -> None:
    doc = _upload_ok(client, "flat_invoices.csv", FIXTURE_FLAT_CSV.read_bytes(), "text/csv")
    doc_id = doc["id"]
    detail = _detail(client, doc_id)
    records = detail["records"]
    assert len(records) == 3
    assert [r["extraction"]["version"] for r in records] == [1, 2, 3]
    original_total = records[1]["extraction"]["data"]["total"]

    response = _patch(
        client,
        doc_id,
        {"record_index": 1, "fields": {"total": original_total + 100.0}, "reason": "record 2 fix"},
    )
    assert response.status_code == 200, response.text
    detail = response.json()
    records = detail["records"]
    assert [r["extraction"]["version"] for r in records] == [1, 4, 3]
    assert records[1]["extraction"]["origin"] == "manual"
    assert records[1]["extraction"]["data"]["total"] == original_total + 100.0
    assert any(f["rule_code"] == "TOTAL_MISMATCH" for f in records[1]["findings"])
    assert records[0]["findings"] == [] and records[2]["findings"] == []
    assert detail["needs_review"] is True

    history = client.get(f"/api/v1/documents/{doc_id}/history").json()
    assert [(v["version"], v["is_current"]) for v in history["versions"]] == [
        (1, True),
        (2, False),
        (3, True),
        (4, True),
    ]


# ---------------------------------------------------------------------------
# LLM-mocked pipeline (hybrid metadata + fallback) and state errors
# ---------------------------------------------------------------------------


class _DynamicStubProvider:
    """Answers from the prompt lines so refs are real page/line references."""

    def __init__(self, *, error: str | None = None, corrupt: bool = False) -> None:
        self.model = "stub-model"
        self.calls = 0
        self.error = error
        self.corrupt = corrupt

    def health(self, timeout_s: float = 2.0) -> bool:
        del timeout_s
        return self.error is None

    def extract_json(
        self,
        *,
        system: str,
        user: str,
        schema: dict[str, Any],
        schema_name: str = "invoice_extraction",
        timeout_s: float = 60.0,
        max_tokens: int = 2048,
        deadline: float | None = None,
    ) -> LlmResult:
        del system, schema, schema_name, timeout_s, max_tokens, deadline
        self.calls += 1
        if self.error is not None:
            return LlmResult(ok=False, model=self.model, error=self.error, latency_ms=4)
        lines = re.findall(r"\[(p\d+:L\d+)\] (.*)", user)
        if self.corrupt:
            return LlmResult(ok=True, model=self.model, data={"oops": True}, latency_ms=4)

        def ref(needle: str, *, startswith: bool = False) -> list[str]:
            for line_ref, text in lines:
                low = text.strip().lower()
                if startswith:
                    if low.startswith(needle.lower()):
                        return [line_ref]
                elif needle.lower() in low:
                    return [line_ref]
            return []

        def find_line_text(needle: str, *, startswith: bool = False) -> str | None:
            for _line_ref, text in lines:
                low = text.strip().lower()
                if startswith:
                    if low.startswith(needle.lower()):
                        return text
                elif needle.lower() in low:
                    return text
            return None

        total_line = find_line_text("total", startswith=True) or ""
        subtotal_ref = ref("subtotal")
        tax_ref = ref("tax")
        total_ref = ref("total", startswith=True)
        m = re.search(r"([0-9][0-9,]*\.[0-9]{2})", total_line)
        total = float(m.group(1).replace(",", "")) if m else None
        payload = {
            "data": {
                "document_type": "invoice",
                "invoice_number": "INV-2026-0042" if ref("INV-2026-0042") else None,
                "invoice_date": "2026-01-15" if ref("2026-01-15") else None,
                "due_date": None,
                "supplier_name": "ACME SUPPLIES LTD" if ref("ACME SUPPLIES") else None,
                "supplier_address": None,
                "supplier_tax_id": None,
                "customer_name": "Globex Corporation" if ref("Globex") else None,
                "customer_address": None,
                "currency": "USD" if find_line_text("$") else None,
                "subtotal": 1200.0 if subtotal_ref else None,
                "tax": 120.0 if tax_ref else None,
                "total": total,
                "line_items": [
                    {
                        "description": "Widget A",
                        "quantity": 10,
                        "unit_price": 100.0,
                        "tax_rate": None,
                        "amount": 1000.0,
                    },
                    {
                        "description": "Widget B",
                        "quantity": 5,
                        "unit_price": 40.0,
                        "tax_rate": None,
                        "amount": 200.0,
                    },
                ]
                if ref("Widget A") and ref("Widget B")
                else [],
            },
            "field_refs": {
                "invoice_number": ref("INV-2026-0042"),
                "invoice_date": ref("2026-01-15"),
                "supplier_name": ref("ACME SUPPLIES"),
                "customer_name": ref("Globex"),
                "subtotal": subtotal_ref,
                "tax": tax_ref,
                "total": total_ref,
                "line_items.0.description": ref("Widget A"),
                "line_items.0.amount": ref("Widget A"),
                "line_items.1.description": ref("Widget B"),
                "line_items.1.amount": ref("Widget B"),
            },
            "warnings": [],
        }
        return LlmResult(
            ok=True,
            model=self.model,
            data=payload,
            raw_text=json.dumps(payload),
            latency_ms=9,
        )


def _patch_llm_settings(monkeypatch: Any, **overrides: Any) -> Any:
    settings = get_settings().model_copy(update={"extraction_mode": "always", **overrides})
    monkeypatch.setattr(tasks_module, "get_settings", lambda: settings)
    return settings


def test_llm_hybrid_pipeline_metadata_and_evidence(client: TestClient, monkeypatch: Any) -> None:
    provider = _DynamicStubProvider()
    _patch_llm_settings(monkeypatch)
    monkeypatch.setattr(tasks_module, "build_provider", lambda settings: provider)

    doc = _upload_ok(client)
    detail = _detail(client, doc["id"])
    extraction = detail["extraction"]
    assert extraction["provider"] == "hybrid"
    assert extraction["model"] == "stub-model"
    assert extraction["prompt_version"] == "extract-invoice-v1"
    assert isinstance(extraction["runtime_ms"], int)
    digest = extraction["raw_response_digest"]
    assert isinstance(digest, str) and len(digest) == 64
    assert all(ch in "0123456789abcdef" for ch in digest)
    assert provider.calls == 1
    assert detail["needs_review"] is False
    total_evidence = extraction["evidence"]["total"]
    assert {entry["via"] for entry in total_evidence} == {"deterministic", "llm"}
    llm_entry = next(entry for entry in total_evidence if entry["via"] == "llm")
    assert llm_entry["page"] == 1 and len(llm_entry["bbox"]) == 4
    assert "1,320.00" in llm_entry["snippet"]
    assert extraction["data"]["total"] == 1320.0

    # Cached LLM result is reused on reprocess (no second provider call).
    reprocess = client.post(f"/api/v1/documents/{doc['id']}/reprocess")
    assert reprocess.status_code == 202
    assert provider.calls == 1
    detail = _detail(client, doc["id"])
    assert detail["extraction"]["version"] == 2
    assert detail["extraction"]["provider"] == "hybrid"


def test_llm_failure_falls_back_in_pipeline(client: TestClient, monkeypatch: Any) -> None:
    provider = _DynamicStubProvider(error="llm_timeout")
    _patch_llm_settings(monkeypatch)
    monkeypatch.setattr(tasks_module, "build_provider", lambda settings: provider)

    doc = _upload_ok(client)
    detail = _detail(client, doc["id"])
    extraction = detail["extraction"]
    assert detail["status"] == "completed"
    assert extraction["provider"] == "deterministic"
    assert extraction["model"] is None and extraction["prompt_version"] is None
    assert "llm_fallback:llm_timeout" in extraction["warnings"]
    assert extraction["data"]["total"] == 1320.0
    assert detail["needs_review"] is False
    assert provider.calls == 1


def test_llm_invalid_shape_falls_back_in_pipeline(client: TestClient, monkeypatch: Any) -> None:
    provider = _DynamicStubProvider(corrupt=True)
    _patch_llm_settings(monkeypatch)
    monkeypatch.setattr(tasks_module, "build_provider", lambda settings: provider)

    doc = _upload_ok(client)
    detail = _detail(client, doc["id"])
    assert detail["extraction"]["provider"] == "deterministic"
    assert "llm_fallback:llm_invalid_shape" in detail["extraction"]["warnings"]
    assert detail["needs_review"] is False


def test_approve_revalidate_patch_wrong_state(client: TestClient) -> None:
    doc = _upload_ok(client)
    doc_id = doc["id"]
    session = get_sessionmaker()()
    try:
        row = session.get(Document, uuid.UUID(doc_id))
        assert row is not None
        row.status = "failed"
        row.error_code = "TIMEOUT"
        session.commit()
    finally:
        session.close()
    assert client.post(f"/api/v1/documents/{doc_id}/approve").status_code == 409
    assert client.post(f"/api/v1/documents/{doc_id}/revalidate").status_code == 409
    assert _patch(client, doc_id, {"fields": {"total": 1.0}}).status_code == 409
