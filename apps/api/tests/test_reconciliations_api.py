from __future__ import annotations

import io
from typing import Any

from conftest import FIXTURE_PDF
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from ledgerlens.config import get_settings
from ledgerlens.pipeline.reconcile import compare_field, compare_line_items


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
) -> dict[str, Any]:
    response = client.post(
        "/api/v1/documents", files=[("files", (name, payload, content_type))]
    )
    assert response.status_code == 202, response.text
    doc = response.json()["documents"][0]
    assert doc["status"] == "completed", response.text
    return doc


def _patch(
    client: TestClient, doc_id: str, fields: dict[str, Any], line_items: list[dict[str, Any]]
) -> dict[str, Any]:
    response = client.patch(
        f"/api/v1/documents/{doc_id}/extraction",
        json={"fields": fields, "line_items": line_items, "reason": "reconcile fixture"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _detail(client: TestClient, doc_id: str) -> dict[str, Any]:
    response = client.get(f"/api/v1/documents/{doc_id}")
    assert response.status_code == 200, response.text
    return response.json()


def _cross_doc_findings(detail: dict[str, Any]) -> list[dict[str, Any]]:
    return [f for f in detail["findings"] if f["rule_code"] == "CROSS_DOC_MISMATCH"]


def test_reconcile_pair_reports_field_mismatch_and_creates_source_finding(
    client: TestClient,
) -> None:
    source = _upload(client, "source.pdf", FIXTURE_PDF.read_bytes())
    target = _upload(
        client,
        "target.pdf",
        _pdf(
            [
                "INVOICE",
                "Invoice No: INV-OTHER-777",
                "Invoice Date: 2026-05-02",
                "Bill From: OTHER SUPPLIER LLC",
                "Bill To: Buyer Co",
                "Currency: USD",
                "Subtotal 50.00",
                "Tax 5.00",
                "Total 55.00",
            ]
        ),
    )
    common = {
        "invoice_number": "REC-100",
        "invoice_date": "2026-05-01",
        "supplier_name": "Acme Supplies Ltd",
        "customer_name": "Buyer Co",
        "currency": "USD",
        "subtotal": 1000.0,
        "tax": 100.0,
    }
    items = [{"description": "Widget A", "quantity": 10, "unit_price": 100.0, "amount": 1000.0}]
    _patch(client, source["id"], {**common, "total": 1100.0}, items)
    _patch(client, target["id"], {**common, "total": 1090.0}, items)

    response = client.post(
        "/api/v1/reconciliations",
        json={"source_document_id": source["id"], "target_document_id": target["id"]},
    )
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["status"] == "partial"
    assert 0 < report["score"] < 1
    fields = {item["field"]: item for item in report["field_results"]}
    assert fields["total"]["status"] == "mismatch"
    assert fields["total"]["source_value"] == "1100.00"
    assert fields["total"]["target_value"] == "1090.00"
    assert fields["subtotal"]["status"] == "match"
    assert fields["invoice_number"]["status"] == "match"
    assert report["line_item_results"]["status"] == "matched"
    assert report["line_item_results"]["matched_count"] == 1

    source_detail = _detail(client, source["id"])
    mismatches = _cross_doc_findings(source_detail)
    assert len(mismatches) == 1
    assert mismatches[0]["field"] == "total"
    assert mismatches[0]["expected"] == "1100.00"
    assert mismatches[0]["actual"] == "1090.00"
    assert source_detail["needs_review"] is True
    target_detail = _detail(client, target["id"])
    assert _cross_doc_findings(target_detail) == []

    # Re-running the same pair replaces the report (no duplicate rows/findings).
    again = client.post(
        "/api/v1/reconciliations",
        json={"source_document_id": source["id"], "target_document_id": target["id"]},
    )
    assert again.status_code == 200
    listed = client.get(
        "/api/v1/reconciliations", params={"document_id": source["id"]}
    ).json()
    assert listed["total"] == 1
    source_detail = _detail(client, source["id"])
    assert len(_cross_doc_findings(source_detail)) == 1

    # Correct the source, reconcile again -> matched and the stale finding auto-resolves.
    _patch(client, source["id"], {**common, "total": 1090.0}, items)
    matched = client.post(
        "/api/v1/reconciliations",
        json={"source_document_id": source["id"], "target_document_id": target["id"]},
    )
    assert matched.status_code == 200, matched.text
    assert matched.json()["status"] == "matched"
    assert matched.json()["score"] == 1.0
    source_detail = _detail(client, source["id"])
    resolved = _cross_doc_findings(source_detail)
    assert resolved and all(item["status"] == "resolved" for item in resolved)

    # List filters
    by_status = client.get("/api/v1/reconciliations", params={"status": "matched", "limit": 10})
    assert by_status.status_code == 200
    assert by_status.json()["total"] == 1
    missing = client.post(
        "/api/v1/reconciliations",
        json={
            "source_document_id": "00000000-0000-0000-0000-000000000000",
            "target_document_id": target["id"],
        },
    )
    assert missing.status_code == 404


def test_auto_reconcile_matches_spreadsheet_to_invoice_by_number(client: TestClient) -> None:
    csv_body = (
        b"Invoice Number,Invoice Date,Supplier Name,Customer Name,Currency,Subtotal,Tax,Total\n"
        b"INV-AUTO-9001,2026-06-01,Alpha Parts Ltd,Buyer Co,USD,100.00,10.00,110.00\n"
    )
    sheet = _upload(client, "auto.csv", csv_body, content_type="text/csv")
    invoice = _upload(
        client,
        "auto-invoice.pdf",
        _pdf(
            [
                "INVOICE",
                "Invoice No: INV-UNRELATED-9001",
                "Invoice Date: 2026-06-09",
                "Bill From: Unrelated Supplier",
                "Bill To: Buyer Co",
                "Currency: USD",
                "Subtotal 50.00",
                "Tax 5.00",
                "Total 55.00",
            ]
        ),
    )
    sheet_detail = _detail(client, sheet["id"])
    sheet_data = sheet_detail["extraction"]["data"]
    fields = {
        key: sheet_data.get(key)
        for key in (
            "invoice_number",
            "invoice_date",
            "due_date",
            "supplier_name",
            "customer_name",
            "currency",
            "subtotal",
            "tax",
            "total",
        )
    }
    _patch(client, invoice["id"], fields, list(sheet_data.get("line_items") or []))

    response = client.post("/api/v1/reconciliations/auto", json={})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == 1
    report = body["reconciliations"][0]
    assert report["source_document_id"] == sheet["id"]
    assert report["target_document_id"] == invoice["id"]
    assert report["status"] == "matched"


def test_auto_reconcile_falls_back_to_supplier_and_total(client: TestClient) -> None:
    csv_body = (
        b"Invoice Number,Invoice Date,Supplier Name,Customer Name,Currency,Subtotal,Tax,Total\n"
        b"INV-SHEET-7001,2026-06-02,Gamma Supplies Ltd,Buyer Co,USD,200.00,20.00,220.00\n"
    )
    sheet = _upload(client, "fallback.csv", csv_body, content_type="text/csv")
    invoice = _upload(
        client,
        "fallback.pdf",
        _pdf(
            [
                "INVOICE",
                "Invoice No: INV-PDF-7001",
                "Invoice Date: 2026-06-02",
                "Bill From: GAMMA SUPPLIES LTD",
                "Bill To: Buyer Co",
                "Currency: USD",
                "Subtotal 200.00",
                "Tax 20.00",
                "Total 220.00",
            ]
        ),
    )
    response = client.post("/api/v1/reconciliations/auto")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == 1
    report = body["reconciliations"][0]
    assert report["source_document_id"] == sheet["id"]
    assert report["target_document_id"] == invoice["id"]
    assert report["status"] == "partial"
    fields = {item["field"]: item for item in report["field_results"]}
    assert fields["invoice_number"]["status"] == "mismatch"
    assert fields["supplier_name"]["status"] == "match"
    assert fields["total"]["status"] == "match"
    source_detail = _detail(client, sheet["id"])
    assert _cross_doc_findings(source_detail)


def test_reconciliation_tolerance_fuzzy_names_and_line_item_multiset() -> None:
    settings = get_settings()
    assert compare_field("total", 100.02, 100.00, settings)["status"] == "match"
    assert compare_field("total", 100.11, 100.00, settings)["status"] == "mismatch"
    assert compare_field("subtotal", "10.00", "10.005", settings)["status"] == "match"
    fuzzy_name = compare_field(
        "supplier_name", "Acme Supplies Limited", "ACME SUPPLIES LTD", settings
    )
    assert fuzzy_name["status"] == "match"
    assert compare_field(
        "supplier_name", "Acme Supplies Ltd", "Totally Different Co", settings
    )["status"] == "mismatch"

    source_items = [
        {
            "line_no": 1,
            "description": "Widget A",
            "quantity": 10,
            "unit_price": 100,
            "amount": 1000,
        },
        {
            "line_no": 2,
            "description": "Widget B",
            "quantity": 5,
            "unit_price": 40,
            "amount": 200,
        },
    ]
    target_items = [
        {
            "line_no": 1,
            "description": "widget b",
            "quantity": 5,
            "unit_price": 40,
            "amount": 200,
        },
        {
            "line_no": 2,
            "description": "Widget A",
            "quantity": 10,
            "unit_price": 100,
            "amount": 1000,
        },
    ]
    matched = compare_line_items(source_items, target_items, settings)
    assert matched["status"] == "matched"
    assert matched["matched_count"] == 2
    assert matched["unmatched_source"] == [] and matched["unmatched_target"] == []

    perturbed_items = [dict(source_items[0], amount=900), source_items[1]]
    perturbed = compare_line_items(source_items, perturbed_items, settings)
    assert perturbed["status"] == "partial"
    differences = perturbed["pairs"][0]["differences"]
    assert any(diff["field"] == "amount" for diff in differences)

    extra = compare_line_items(source_items, [source_items[0]], settings)
    assert extra["unmatched_source"]
    assert extra["status"] == "partial"
