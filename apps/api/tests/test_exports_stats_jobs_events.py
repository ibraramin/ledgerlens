from __future__ import annotations

import csv
import io
import uuid
from typing import Any

import redis
from conftest import FIXTURE_PDF, FIXTURE_SCANNED_PNG
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy import func, select

from ledgerlens.api.routes import stats as stats_module
from ledgerlens.config import get_settings
from ledgerlens.db import get_sessionmaker
from ledgerlens.models import Document, Job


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
    client: TestClient, name: str, payload: bytes, content_type: str = "application/pdf"
) -> dict[str, Any]:
    response = client.post(
        "/api/v1/documents", files=[("files", (name, payload, content_type))]
    )
    assert response.status_code == 202, response.text
    return response.json()["documents"][0]


def _duplicate_pdf() -> bytes:
    return _pdf(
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


def test_exports_csv_xlsx_and_json_with_filters(client: TestClient) -> None:
    sample = _upload(client, "sample_invoice.pdf", FIXTURE_PDF.read_bytes())
    duplicate = _upload(client, "duplicate.pdf", _duplicate_pdf())
    assert duplicate["needs_review"] is True

    csv_response = client.post(
        "/api/v1/export", json={"format": "csv", "supplier": "acme", "has_findings": False}
    )
    assert csv_response.status_code == 200, csv_response.text
    assert csv_response.headers["content-type"].startswith("text/csv")
    assert "attachment" in csv_response.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(csv_response.text)))
    assert len(rows) == 1
    assert rows[0]["document_id"] == sample["id"]
    assert rows[0]["invoice_number"] == "INV-2026-0042"
    assert rows[0]["finding_codes"] == ""
    assert float(rows[0]["total"]) == 1320.0

    csv_all = client.post("/api/v1/export", json={"format": "csv"})
    assert csv_all.status_code == 200
    all_rows = list(csv.DictReader(io.StringIO(csv_all.text)))
    assert {row["document_id"] for row in all_rows} == {sample["id"], duplicate["id"]}
    duplicate_row = next(row for row in all_rows if row["document_id"] == duplicate["id"])
    assert "DUPLICATE_INVOICE" in duplicate_row["finding_codes"]

    xlsx_response = client.post("/api/v1/export", json={"format": "xlsx"})
    assert xlsx_response.status_code == 200, xlsx_response.text
    assert xlsx_response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    workbook = load_workbook(io.BytesIO(xlsx_response.content), read_only=True)
    sheet = workbook["documents"]
    xlsx_rows = list(sheet.iter_rows(values_only=True))
    assert xlsx_rows[0][0] == "document_id"
    assert len(xlsx_rows) == 3  # header + 2 records
    workbook.close()

    json_response = client.post(
        "/api/v1/export", json={"format": "json", "doc_type": "invoice"}
    )
    assert json_response.status_code == 200, json_response.text
    payload = json_response.json()
    assert payload["format"] == "json"
    assert payload["filters"]["doc_type"] == "invoice"
    docs = {doc["id"]: doc for doc in payload["documents"]}
    assert docs[sample["id"]]["records"][0]["invoice_number"] == "INV-2026-0042"
    dup_findings = docs[duplicate["id"]]["records"][0]["findings"]
    assert any(item["rule_code"] == "DUPLICATE_INVOICE" for item in dup_findings)
    assert docs[duplicate["id"]]["records"][0]["findings"][0]["status"] == "open"

    invalid = client.post("/api/v1/export", json={"format": "pdf"})
    assert invalid.status_code == 422


def test_exports_neutralize_spreadsheet_formulas(client: TestClient) -> None:
    doc = _upload(client, "=SUM(A1:A2).pdf", FIXTURE_PDF.read_bytes())
    patched = client.patch(
        f"/api/v1/documents/{doc['id']}/extraction",
        json={
            "fields": {"supplier_name": '=HYPERLINK("http://evil.example","click")'},
            "reason": "formula-injection fixture",
        },
    )
    assert patched.status_code == 200, patched.text

    csv_response = client.post("/api/v1/export", json={"format": "csv"})
    assert csv_response.status_code == 200
    rows = list(csv.DictReader(io.StringIO(csv_response.text)))
    assert len(rows) == 1
    row = rows[0]
    assert row["filename"].startswith("'=SUM")
    assert row["supplier_name"].startswith("'=HYPERLINK")
    assert float(row["total"]) == 1320.0  # numeric cells remain numeric

    xlsx_response = client.post("/api/v1/export", json={"format": "xlsx"})
    assert xlsx_response.status_code == 200
    workbook = load_workbook(io.BytesIO(xlsx_response.content), read_only=True)
    sheet = workbook["documents"]
    xlsx_rows = list(sheet.iter_rows(values_only=True))
    workbook.close()
    header = list(xlsx_rows[0])
    data_row = xlsx_rows[1]
    filename_cell = data_row[header.index("filename")]
    supplier_cell = data_row[header.index("supplier_name")]
    total_cell = data_row[header.index("total")]
    assert str(filename_cell).startswith("'=SUM")
    assert str(supplier_cell).startswith("'=HYPERLINK")
    assert isinstance(total_cell, (int, float)) and float(total_cell) == 1320.0


def test_stats_overview_timeseries_and_cache(client: TestClient, monkeypatch: Any) -> None:
    _upload(client, "sample_invoice.pdf", FIXTURE_PDF.read_bytes())
    _upload(client, "duplicate.pdf", _duplicate_pdf())
    corrupt = _upload(
        client, "corrupt.pdf", b"%PDF-1.7\n" + b"not a real pdf body " * 30
    )
    assert corrupt["status"] == "failed"

    overview = client.get("/api/v1/stats/overview")
    assert overview.status_code == 200, overview.text
    body = overview.json()
    assert body["total_documents"] == 3
    assert body["by_status"]["completed"] == 2
    assert body["by_status"]["failed"] == 1
    assert body["by_type"]["invoice"] == 2
    assert body["needs_review"] == 1
    assert body["total_pages"] == 2
    assert body["processing_count"] == 3
    assert body["processing_p50_ms"] is not None
    assert body["processing_p95_ms"] is not None
    assert body["queue_depth"] == 0
    assert body["jobs"].get("succeeded") == 2
    assert body["jobs"].get("failed") == 1
    assert body["findings_open"] >= 1
    assert body["findings_by_rule"].get("DUPLICATE_INVOICE") == 1
    assert any(item["supplier"] == "ACME SUPPLIES LTD" for item in body["top_suppliers"])
    assert len(body["daily_volume"]) == 14
    assert body["daily_volume"][-1]["documents"] == 3
    assert body["daily_volume"][-1]["pages"] == 2

    series = client.get("/api/v1/stats/timeseries", params={"days": 7})
    assert series.status_code == 200
    points = series.json()["points"]
    assert len(points) == 7
    assert points[-1]["documents"] == 3
    assert points[-1]["completed"] == 2
    assert points[-1]["failed"] == 1
    assert sum(point["documents"] for point in points) == 3
    assert client.get("/api/v1/stats/timeseries", params={"days": 0}).status_code == 422
    assert client.get("/api/v1/stats/timeseries", params={"days": 91}).status_code == 422

    # Redis cache: second call is served from cache while the TTL is positive.
    settings = get_settings()
    monkeypatch.setattr(settings, "stats_cache_ttl_s", 60)
    cache_client = redis.Redis.from_url(settings.redis_url, socket_timeout=0.5)
    try:
        cache_client.flushdb()
    finally:
        cache_client.close()
    calls = {"count": 0}
    original = stats_module._build_overview

    def counted(session: Any) -> Any:
        calls["count"] += 1
        return original(session)

    monkeypatch.setattr(stats_module, "_build_overview", counted)
    first = client.get("/api/v1/stats/overview").json()
    second = client.get("/api/v1/stats/overview").json()
    assert calls["count"] == 1
    assert first["generated_at"] == second["generated_at"]


def test_jobs_list_detail_and_reprocess_failed_success(client: TestClient) -> None:
    doc = _upload(client, "sample_invoice.pdf", FIXTURE_PDF.read_bytes())
    session = get_sessionmaker()()
    try:
        row = session.get(Document, uuid.UUID(doc["id"]))
        assert row is not None
        job = session.scalars(select(Job).where(Job.document_id == row.id)).one()
        row.status = "failed"
        row.stage = "failed"
        row.error_code = "TRANSIENT"
        row.error_message = "simulated broker failure"
        job.status = "failed"
        job.error_code = "TRANSIENT"
        session.commit()
    finally:
        session.close()

    failed = client.get("/api/v1/jobs", params={"status": "failed"}).json()
    assert failed["total"] == 1
    old_job_id = failed["items"][0]["id"]
    detail = client.get(f"/api/v1/jobs/{old_job_id}")
    assert detail.status_code == 200
    assert detail.json()["error_code"] == "TRANSIENT"

    retried = client.post("/api/v1/jobs/reprocess-failed")
    assert retried.status_code == 200, retried.text
    body = retried.json()
    assert body["requeued"] == 1
    new_job_id = body["jobs"][0]["job_id"]
    assert new_job_id != old_job_id

    refreshed = client.get(f"/api/v1/documents/{doc['id']}").json()
    assert refreshed["status"] == "completed"
    assert refreshed["extraction"]["version"] == 2
    assert refreshed["extraction"]["origin"] == "reprocess"
    new_job = client.get(f"/api/v1/jobs/{new_job_id}").json()
    assert new_job["type"] == "reprocess"
    assert new_job["status"] == "succeeded"

    conflict = client.post(f"/api/v1/jobs/{new_job_id}/reprocess")
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "JOB_NOT_FAILED"
    missing = client.get(f"/api/v1/jobs/{uuid.uuid4()}")
    assert missing.status_code == 404


def test_failed_job_single_reprocess_and_failed_list_filters(client: TestClient) -> None:
    failed_doc = _upload(
        client, "corrupt.pdf", b"%PDF-1.7\n" + b"garbage body " * 40
    )
    assert failed_doc["status"] == "failed"
    jobs = client.get("/api/v1/jobs", params={"status": "failed"}).json()
    assert jobs["total"] == 1
    job = jobs["items"][0]
    assert job["error_code"] == "UNREADABLE_PDF"

    response = client.post(f"/api/v1/jobs/{job['id']}/reprocess")
    assert response.status_code == 202, response.text
    assert response.json()["source_job_id"] == job["id"]
    assert response.json()["document_id"] == failed_doc["id"]

    session = get_sessionmaker()()
    try:
        count = session.scalar(select(func.count()).select_from(Job))
        assert count == 2
    finally:
        session.close()


def test_page_image_for_image_and_spreadsheet(client: TestClient) -> None:
    image_doc = _upload(
        client, "scanned.png", FIXTURE_SCANNED_PNG.read_bytes(), "image/png"
    )
    assert image_doc["status"] == "completed"
    pages = client.get(f"/api/v1/documents/{image_doc['id']}/pages").json()
    assert pages["pages"] and pages["pages"][0]["has_image"] is True
    rendered = client.get(f"/api/v1/documents/{image_doc['id']}/pages/1/image")
    assert rendered.status_code == 200
    assert rendered.content.startswith(b"\x89PNG")

    csv_body = (
        b"Invoice Number,Invoice Date,Supplier Name,Customer Name,Currency,Subtotal,Tax,Total\n"
        b"INV-PAGE-1,2026-07-01,Page Supplier,Buyer,USD,10.00,1.00,11.00\n"
    )
    sheet_doc = _upload(client, "sheet.csv", csv_body, "text/csv")
    listed = client.get(f"/api/v1/documents/{sheet_doc['id']}/pages").json()
    assert listed["pages"][0]["has_image"] is False
    unsupported = client.get(f"/api/v1/documents/{sheet_doc['id']}/pages/1/image")
    assert unsupported.status_code == 409
    assert unsupported.json()["error"]["code"] == "UNSUPPORTED_DOCUMENT"


def test_sse_connected_event(client: TestClient) -> None:
    document_id = str(uuid.uuid4())
    with client.stream(
        "GET", "/api/v1/events/stream", params={"document_id": document_id}
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        lines = response.iter_lines()
        first = next(lines)
        assert first == "event: connected"
        data_line = next(lines)
        assert data_line.startswith("data: ")
        assert document_id in data_line
