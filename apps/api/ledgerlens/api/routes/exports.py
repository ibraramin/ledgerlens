"""Filtered exports: JSON, streaming CSV and XLSX (documents + records + findings)."""

from __future__ import annotations

import csv
import io
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response, StreamingResponse
from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db import get_db, get_sessionmaker
from ...models import Document, ExtractionVersion, InvoiceRecord, ValidationFinding
from ...pipeline.search_filters import DocumentFilters, document_filter_conditions
from ...schemas import ErrorEnvelope, ExportIn

router = APIRouter(prefix="/api/v1", tags=["exports"])

CSV_HEADERS = [
    "document_id",
    "filename",
    "status",
    "doc_type",
    "needs_review",
    "review_status",
    "batch_id",
    "created_at",
    "completed_at",
    "error_code",
    "record_index",
    "extraction_version",
    "provider",
    "origin",
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "currency",
    "subtotal",
    "tax",
    "total",
    "line_items_count",
    "findings_count",
    "finding_codes",
    "finding_messages",
]


def _filters(body: ExportIn) -> DocumentFilters:
    return DocumentFilters(
        doc_type=body.doc_type,
        status=body.status,
        needs_review=body.needs_review,
        supplier=body.supplier,
        currency=body.currency,
        invoice_date_from=body.invoice_date_from,
        invoice_date_to=body.invoice_date_to,
        total_min=body.total_min,
        total_max=body.total_max,
        created_from=body.created_from,
        created_to=body.created_to,
        batch_id=body.batch_id,
        validation_rule=body.validation_rule,
        has_findings=body.has_findings,
    )


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _number(data: dict[str, Any], key: str) -> Any:
    value = data.get(key)
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    return str(value)


def _finding_brief(finding: ValidationFinding) -> dict[str, Any]:
    return {
        "id": finding.id,
        "record_index": finding.record_index,
        "rule_code": finding.rule_code,
        "severity": finding.severity,
        "field": finding.field,
        "message": finding.message,
        "expected": finding.expected,
        "actual": finding.actual,
        "status": finding.status,
        "resolution_note": finding.resolution_note,
        "resolved_by": finding.resolved_by,
    }


def _document_payloads(
    session: Session, docs: list[Document]
) -> list[dict[str, Any]]:
    if not docs:
        return []
    doc_ids = [doc.id for doc in docs]
    record_rows = session.execute(
        select(InvoiceRecord, ExtractionVersion)
        .join(ExtractionVersion, ExtractionVersion.id == InvoiceRecord.extraction_version_id)
        .where(InvoiceRecord.document_id.in_(doc_ids))
        .order_by(InvoiceRecord.document_id, InvoiceRecord.record_index)
    ).all()
    records_by_doc: dict[uuid.UUID, list[tuple[InvoiceRecord, ExtractionVersion]]] = {
        doc.id: [] for doc in docs
    }
    for record, version in record_rows:
        records_by_doc[record.document_id].append((record, version))
    findings = session.scalars(
        select(ValidationFinding)
        .where(ValidationFinding.document_id.in_(doc_ids))
        .order_by(ValidationFinding.id)
    ).all()
    findings_by_doc: dict[uuid.UUID, list[ValidationFinding]] = {doc.id: [] for doc in docs}
    for finding in findings:
        findings_by_doc[finding.document_id].append(finding)

    payloads: list[dict[str, Any]] = []
    for doc in docs:
        doc_findings = findings_by_doc.get(doc.id, [])
        records_payload: list[dict[str, Any]] = []
        for record, version in records_by_doc.get(doc.id, []):
            data = version.data if isinstance(version.data, dict) else {}
            record_findings = [
                item for item in doc_findings if item.record_index == record.record_index
            ]
            records_payload.append(
                {
                    "record_index": record.record_index,
                    "extraction_version": version.version,
                    "provider": version.provider,
                    "origin": version.origin,
                    "model": version.model,
                    "prompt_version": version.prompt_version,
                    "raw_response_digest": version.raw_response_digest,
                    "invoice_number": record.invoice_number,
                    "invoice_date": record.invoice_date.isoformat()
                    if record.invoice_date
                    else None,
                    "supplier_name": record.supplier_name,
                    "customer_name": record.customer_name,
                    "currency": record.currency,
                    "subtotal": _number(data, "subtotal"),
                    "tax": _number(data, "tax"),
                    "total": _number(data, "total"),
                    "data": data,
                    "confidence": version.confidence
                    if isinstance(version.confidence, dict)
                    else {},
                    "evidence": version.evidence if isinstance(version.evidence, dict) else {},
                    "line_item_confidence": version.line_item_confidence,
                    "warnings": version.warnings or [],
                    "findings": [_finding_brief(item) for item in record_findings],
                }
            )
        if not records_payload and doc_findings:
            # Failed/non-extracted documents still surface their findings.
            records_payload.append(
                {
                    "record_index": None,
                    "extraction_version": None,
                    "provider": None,
                    "origin": None,
                    "model": None,
                    "prompt_version": None,
                    "raw_response_digest": None,
                    "invoice_number": None,
                    "invoice_date": None,
                    "supplier_name": None,
                    "customer_name": None,
                    "currency": None,
                    "subtotal": None,
                    "tax": None,
                    "total": None,
                    "data": {},
                    "confidence": {},
                    "evidence": {},
                    "line_item_confidence": None,
                    "warnings": [],
                    "findings": [_finding_brief(item) for item in doc_findings],
                }
            )
        payloads.append(
            {
                "id": str(doc.id),
                "filename": doc.filename,
                "original_filename": doc.original_filename,
                "extension": doc.extension,
                "mime_type": doc.mime_type,
                "size_bytes": doc.size_bytes,
                "status": doc.status,
                "doc_type": doc.doc_type,
                "needs_review": doc.needs_review,
                "review_status": doc.review_status,
                "batch_id": str(doc.batch_id) if doc.batch_id else None,
                "page_count": doc.page_count,
                "sheet_count": doc.sheet_count,
                "created_at": _iso(doc.created_at),
                "completed_at": _iso(doc.completed_at),
                "error_code": doc.error_code,
                "error_message": doc.error_message,
                "processing_ms": doc.processing_ms,
                "records": records_payload,
            }
        )
    return payloads


_FORMULA_PREFIXES = ("=", "+", "-", "@")


def _spreadsheet_safe(value: Any) -> Any:
    """Neutralize spreadsheet formula injection while leaving numeric cells numeric."""
    if not isinstance(value, str) or not value:
        return value
    probe = value.lstrip(" \t\r\n")
    if value[:1] in ("\t", "\r") or (probe and probe[0] in _FORMULA_PREFIXES):
        return "'" + value
    return value


def _flatten_row(doc: Document, record_payload: dict[str, Any]) -> list[Any]:
    findings = record_payload.get("findings") or []
    row = [
        str(doc.id),
        doc.filename,
        doc.status,
        doc.doc_type,
        doc.needs_review,
        doc.review_status,
        str(doc.batch_id) if doc.batch_id else None,
        _iso(doc.created_at),
        _iso(doc.completed_at),
        doc.error_code,
        record_payload.get("record_index"),
        record_payload.get("extraction_version"),
        record_payload.get("provider"),
        record_payload.get("origin"),
        record_payload.get("invoice_number"),
        record_payload.get("invoice_date"),
        record_payload.get("supplier_name"),
        record_payload.get("customer_name"),
        record_payload.get("currency"),
        record_payload.get("subtotal"),
        record_payload.get("tax"),
        record_payload.get("total"),
        len(record_payload.get("data", {}).get("line_items") or []),
        len(findings),
        ";".join(str(item.get("rule_code")) for item in findings),
        " | ".join(str(item.get("message")) for item in findings),
    ]
    return [_spreadsheet_safe(value) for value in row]


def _iter_export_rows(body: ExportIn) -> Iterator[list[Any]]:
    """Yield flattened rows one document at a time (keeps memory bounded)."""
    filters = _filters(body)
    conditions = document_filter_conditions(filters)
    session = get_sessionmaker()()
    try:
        stmt = select(Document).order_by(Document.created_at.asc(), Document.id.asc())
        if conditions:
            stmt = stmt.where(*conditions)
        docs = list(session.scalars(stmt).all())
        for doc in docs:
            payload = _document_payloads(session, [doc])[0]
            for record_payload in payload["records"]:
                yield _flatten_row(doc, record_payload)
            if not payload["records"]:
                yield _flatten_row(
                    doc,
                    {
                        "record_index": None,
                        "findings": [],
                    },
                )
    finally:
        session.close()


def _timestamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%d-%H%M%S")


def _attachment(filename: str) -> dict[str, str]:
    return {"Content-Disposition": f'attachment; filename="{filename}"'}


def _csv_line(row: list[Any]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(row)
    return buffer.getvalue()


def _csv_stream(body: ExportIn) -> Iterator[str]:
    yield _csv_line(CSV_HEADERS)
    for row in _iter_export_rows(body):
        yield _csv_line(row)


@router.post(
    "/export",
    summary="Export filtered documents, records and findings (csv|xlsx|json)",
    responses={
        200: {
            "description": "Export file (content type depends on `format`)",
            "content": {
                "text/csv": {"schema": {"type": "string"}},
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {
                    "schema": {"type": "string", "format": "binary"}
                },
                "application/json": {"schema": {"type": "object"}},
            },
        },
        422: {"model": ErrorEnvelope, "description": "Validation error envelope"},
    },
)
def export_documents(body: ExportIn, db: Session = Depends(get_db)) -> Response:
    stamp = _timestamp()
    if body.format == "csv":
        return StreamingResponse(
            _csv_stream(body),
            media_type="text/csv; charset=utf-8",
            headers=_attachment(f"ledgerlens-export-{stamp}.csv"),
        )
    if body.format == "xlsx":
        workbook = Workbook(write_only=True)
        sheet = workbook.create_sheet("documents")
        sheet.append(CSV_HEADERS)
        for row in _iter_export_rows(body):
            sheet.append(row)
        target = io.BytesIO()
        workbook.save(target)
        return Response(
            content=target.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers=_attachment(f"ledgerlens-export-{stamp}.xlsx"),
        )
    # JSON: nested documents -> records -> findings
    filters = _filters(body)
    conditions = document_filter_conditions(filters)
    stmt = select(Document).order_by(Document.created_at.asc(), Document.id.asc())
    if conditions:
        stmt = stmt.where(*conditions)
    docs = list(db.scalars(stmt).all())
    payload = {
        "format": "json",
        "generated_at": datetime.now(UTC).isoformat(),
        "filters": body.model_dump(mode="json", exclude={"format"}),
        "documents": _document_payloads(db, docs),
    }
    return JSONResponse(
        content=jsonable_encoder(payload),
        headers=_attachment(f"ledgerlens-export-{stamp}.json"),
    )


__all__ = ["router"]
