"""Corrections, validation, approval, reprocess and history endpoints (Plan 3).

- ``PATCH /documents/{id}/extraction`` — manual correction → new ``extraction_versions``
  row (origin manual), record + line item update, re-validation, audit event.
- ``POST /documents/{id}/revalidate`` — re-run the rule registry against current data
  (duplicates/near-duplicates may appear as new documents arrive).
- ``POST /documents/{id}/reprocess`` — new job + queued reprocess; versions preserved.
- ``POST /documents/{id}/approve`` — manual approval (blocked while open blocking
  findings exist; invariant ``needs_review <=> open blocking finding``).
- ``GET /documents/{id}/history`` — versions, audit events and findings (incl. resolved).
- ``POST /documents/{id}/findings/{fid}/resolve`` — resolve / ignore with a reason.
"""

from __future__ import annotations

import copy
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...ai.schema import DOCUMENT_TYPES
from ...db import get_db
from ...errors import ApiError
from ...events import record_event
from ...models import (
    Document,
    DocumentEvent,
    DocumentStatus,
    ExtractionVersion,
    InvoiceRecord,
    Job,
    ReviewStatus,
    ValidationFinding,
)
from ...pipeline.findings import (
    open_blocking_findings,
    recompute_review_state,
    sync_findings,
)
from ...pipeline.indexing import refresh_document_search_text
from ...pipeline.normalize import CURRENCY_CODES, parse_date, to_money, to_quantity
from ...pipeline.persist import (
    apply_record_fields,
    persist_line_items,
)
from ...pipeline.tasks import process_document
from ...pipeline.validation_service import (
    detect_near_duplicate,
    load_pages_context,
    revalidate_document,
    validate_record,
)
from ...schemas import (
    ApproveOut,
    DocumentDetail,
    DocumentHistory,
    EventOut,
    ExtractionPatch,
    FindingOut,
    FindingResolveIn,
    ReprocessOut,
    RevalidateOut,
    VersionOut,
)
from ..views import build_document_detail, finding_out

router = APIRouter(prefix="/api/v1", tags=["documents"])

LINE_ITEM_FIELDS = ("description", "quantity", "unit_price", "tax_rate", "amount")
MANUAL_SCALAR_FIELDS = (
    "document_type",
    "invoice_number",
    "invoice_date",
    "due_date",
    "supplier_name",
    "supplier_address",
    "supplier_tax_id",
    "customer_name",
    "customer_address",
    "currency",
    "subtotal",
    "tax",
    "total",
)


def _now() -> datetime:
    return datetime.now(UTC)


def _get_doc_or_404(db: Session, document_id: uuid.UUID) -> Document:
    doc = db.get(Document, document_id)
    if doc is None:
        raise ApiError(404, "NOT_FOUND", "Document not found")
    return doc


def _field_error(field: str, message: str) -> ApiError:
    return ApiError(
        422,
        "VALIDATION_ERROR",
        f"Invalid value for '{field}': {message}",
        details=[{"field": field, "message": message}],
    )


def _clean_text(value: Any, field: str, limit: int) -> str | None:
    if value is None:
        return None
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and field == "invoice_number"
    ):
        value = str(value)
    if not isinstance(value, str):
        raise _field_error(field, "must be a string or null")
    cleaned = " ".join(value.replace("\u00a0", " ").split()).strip()
    if not cleaned:
        return None
    if len(cleaned) > limit:
        raise _field_error(field, f"must be at most {limit} characters")
    return cleaned


def _normalize_manual_fields(raw: dict[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for name, value in raw.items():
        if name not in MANUAL_SCALAR_FIELDS:
            raise _field_error(name, "field is not editable")
        if name == "document_type":
            if value in (None, ""):
                normalized[name] = None
            elif isinstance(value, str) and value in DOCUMENT_TYPES:
                normalized[name] = value
            else:
                raise _field_error(name, f"must be one of {', '.join(DOCUMENT_TYPES)}")
        elif name in ("invoice_number",):
            normalized[name] = _clean_text(value, name, 128)
        elif name in ("supplier_name", "customer_name"):
            normalized[name] = _clean_text(value, name, 255)
        elif name in ("supplier_address", "customer_address"):
            normalized[name] = _clean_text(value, name, 500)
        elif name == "supplier_tax_id":
            normalized[name] = _clean_text(value, name, 64)
        elif name in ("invoice_date", "due_date"):
            if value in (None, ""):
                normalized[name] = None
            else:
                iso = parse_date(value)
                if iso is None:
                    raise _field_error(name, "must be a valid date (YYYY-MM-DD)")
                normalized[name] = iso
        elif name == "currency":
            if value in (None, ""):
                normalized[name] = None
            elif isinstance(value, str) and value.strip().upper() in CURRENCY_CODES:
                normalized[name] = value.strip().upper()
            else:
                raise _field_error(name, "must be an ISO-4217 currency code")
        else:  # subtotal / tax / total
            if value in (None, ""):
                normalized[name] = None
            elif isinstance(value, bool) or not isinstance(value, (int, float, str)):
                raise _field_error(name, "must be a number or null")
            else:
                money = to_money(value)
                if money is None:
                    raise _field_error(name, "must be a number or null")
                normalized[name] = money
    return normalized


def _normalize_manual_line_items(
    raw_items: list[Any], max_items: int = 500
) -> list[dict[str, Any]]:
    if len(raw_items) > max_items:
        raise _field_error("line_items", f"at most {max_items} line items")
    items: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_items):
        if not isinstance(raw, dict):
            raise _field_error(f"line_items.{index}", "must be an object")
        prefix = f"line_items.{index}"
        description = _clean_text(raw.get("description"), f"{prefix}.description", 1000)
        numbers: dict[str, float | None] = {}
        for name, converter in (
            ("quantity", to_quantity),
            ("unit_price", to_quantity),
            ("tax_rate", to_quantity),
            ("amount", to_money),
        ):
            value = raw.get(name)
            if value in (None, ""):
                numbers[name] = None
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float, str)):
                raise _field_error(f"{prefix}.{name}", "must be a number or null")
            converted = converter(value)
            if converted is None:
                raise _field_error(f"{prefix}.{name}", "must be a number or null")
            numbers[name] = converted
        if description is None and all(numbers[name] is None for name in numbers):
            continue
        items.append(
            {
                "line_no": len(items) + 1,
                "description": description,
                "quantity": numbers["quantity"],
                "unit_price": numbers["unit_price"],
                "tax_rate": numbers["tax_rate"],
                "amount": numbers["amount"],
            }
        )
    return items


def _apply_manual_edits(
    current_data: dict[str, Any],
    current_conf: dict[str, Any],
    current_evidence: dict[str, Any],
    current_lic: list[Any],
    fields: dict[str, Any] | None,
    line_items: list[dict[str, Any]] | None,
) -> tuple[
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    list[dict[str, float]],
    list[str],
]:
    """Return (data, confidence, evidence, line_item_confidence, changed_fields)."""
    data = copy.deepcopy(current_data)
    confidence = dict(current_conf or {})
    evidence = copy.deepcopy(current_evidence or {})
    changed: list[str] = []

    for name, value in (fields or {}).items():
        if data.get(name) != value:
            data[name] = value
            changed.append(name)
            if value is None:
                confidence[name] = 0.0
                evidence.pop(name, None)
            else:
                confidence[name] = 1.0
                evidence[name] = [{"source": "manual"}]

    line_item_confidence: list[dict[str, float]]
    existing_items = data.get("line_items") if isinstance(data.get("line_items"), list) else []
    if line_items is not None and line_items != existing_items:
        data["line_items"] = line_items
        changed.append("line_items")
        confidence["line_items"] = 1.0 if line_items else 0.0
        line_item_confidence = []
        for index, item in enumerate(line_items):
            item_conf: dict[str, float] = {}
            for name in LINE_ITEM_FIELDS:
                present = item.get(name) not in (None, "")
                item_conf[name] = 1.0 if present else 0.0
                key = f"line_items.{index}.{name}"
                if present:
                    evidence[key] = [{"source": "manual"}]
                else:
                    evidence.pop(key, None)
            line_item_confidence.append(item_conf)
    else:
        line_item_confidence = [
            {str(k): float(v) for k, v in item.items() if isinstance(v, (int, float))}
            for item in current_lic
            if isinstance(item, dict)
        ]

    positive_conf: list[float] = []
    for key, conf_value in confidence.items():
        if key == "overall":
            continue
        if (
            isinstance(conf_value, (int, float))
            and not isinstance(conf_value, bool)
            and conf_value > 0
        ):
            positive_conf.append(float(conf_value))
    total_conf = sum(positive_conf)
    confidence["overall"] = (
        round(total_conf / len(positive_conf), 3) if positive_conf else 0.0
    )
    return data, confidence, evidence, line_item_confidence, changed


@router.patch("/documents/{document_id}/extraction", response_model=DocumentDetail)
def patch_extraction(
    document_id: uuid.UUID,
    body: ExtractionPatch,
    db: Session = Depends(get_db),
) -> DocumentDetail:
    # Row lock serializes concurrent corrections on the same document (version numbering).
    doc = db.scalars(
        select(Document).where(Document.id == document_id).with_for_update()
    ).first()
    if doc is None:
        raise ApiError(404, "NOT_FOUND", "Document not found")
    if doc.status != DocumentStatus.COMPLETED:
        raise ApiError(
            409,
            "WRONG_STATE",
            f"Document is '{doc.status}'; only completed documents can be corrected",
        )
    record = db.scalars(
        select(InvoiceRecord).where(
            InvoiceRecord.document_id == doc.id,
            InvoiceRecord.record_index == body.record_index,
        )
    ).first()
    if record is None:
        raise ApiError(404, "RECORD_NOT_FOUND", f"Record {body.record_index} not found")
    current_version = db.get(ExtractionVersion, record.extraction_version_id)
    if current_version is None:
        raise ApiError(409, "WRONG_STATE", "Document has no current extraction version")

    fields = _normalize_manual_fields(body.fields or {})
    line_items = (
        _normalize_manual_line_items(body.line_items)
        if body.line_items is not None
        else None
    )
    current_lic = (
        current_version.line_item_confidence
        if isinstance(current_version.line_item_confidence, list)
        else []
    )
    current_conf = dict(current_version.confidence or {})

    data, confidence, evidence, line_item_confidence, changed = _apply_manual_edits(
        current_version.data if isinstance(current_version.data, dict) else {},
        current_conf,
        current_version.evidence if isinstance(current_version.evidence, dict) else {},
        current_lic,
        fields,
        line_items,
    )
    if not changed:
        return build_document_detail(db, doc)

    max_version = db.scalar(
        select(func.coalesce(func.max(ExtractionVersion.version), 0)).where(
            ExtractionVersion.document_id == doc.id
        )
    )
    version = int(max_version or 0) + 1
    current_version.is_current = False
    version_row = ExtractionVersion(
        document_id=doc.id,
        version=version,
        is_current=True,
        origin="manual",
        provider="manual",
        model=None,
        prompt_version=None,
        runtime_ms=None,
        raw_response_digest=None,
        data=data,
        confidence=confidence,
        evidence=evidence,
        line_item_confidence=line_item_confidence,
        warnings=list(current_version.warnings or []),
        created_by="user",
    )
    db.add(version_row)
    db.flush()

    apply_record_fields(record, data, confidence, version_id=version_row.id)
    if "document_type" in changed:
        doc.doc_type = str(data.get("document_type") or "unknown")
    persist_line_items(db, doc.id, record.record_index, version_row.id, data, line_item_confidence)
    db.flush()
    refresh_document_search_text(db, doc)

    records = db.scalars(
        select(InvoiceRecord)
        .where(InvoiceRecord.document_id == doc.id)
        .order_by(InvoiceRecord.record_index)
    ).all()
    meta = doc.doc_metadata if isinstance(doc.doc_metadata, dict) else {}
    near_dup = detect_near_duplicate(
        db,
        document_id=doc.id,
        perceptual_hash=meta.get("perceptual_hash"),
        record_summaries=[
            {
                "supplier_name_norm": item.supplier_name_norm,
                "invoice_number_norm": item.invoice_number_norm,
                "invoice_date": item.invoice_date.isoformat() if item.invoice_date else None,
                "total": item.total,
            }
            for item in records
        ],
    )
    doc.is_near_duplicate = near_dup is not None
    drafts = validate_record(
        db,
        doc,
        data,
        confidence,
        record_index=record.record_index,
        pages=load_pages_context(db, doc.id),
        near_duplicate=near_dup,
    )
    sync_findings(db, doc.id, record.record_index, drafts, extraction_version=version)
    state = recompute_review_state(db, doc)
    record_event(
        db,
        doc.id,
        "extraction.updated",
        {
            "record_index": record.record_index,
            "version": version,
            "changed_fields": changed,
            "reason": body.reason,
            "findings": len(drafts),
            "needs_review": state["needs_review"],
        },
        actor="user",
    )
    db.commit()
    db.refresh(doc)
    return build_document_detail(db, doc)


@router.post("/documents/{document_id}/revalidate", response_model=RevalidateOut)
def revalidate(
    document_id: uuid.UUID, db: Session = Depends(get_db)
) -> RevalidateOut:
    doc = _get_doc_or_404(db, document_id)
    if doc.status != DocumentStatus.COMPLETED:
        raise ApiError(
            409,
            "WRONG_STATE",
            f"Document is '{doc.status}'; only completed documents can be re-validated",
        )
    result = revalidate_document(db, doc, actor="user")
    db.commit()
    db.refresh(doc)
    return RevalidateOut(
        document_id=doc.id,
        records=int(result["records"]),
        findings=int(result["findings"]),
        diff=dict(result["diff"]),
        needs_review=bool(result["needs_review"]),
        review_status=str(result["review_status"]),
        near_duplicate=bool(result["near_duplicate"]),
    )


@router.post("/documents/{document_id}/reprocess", response_model=ReprocessOut, status_code=202)
def reprocess(
    document_id: uuid.UUID, db: Session = Depends(get_db)
) -> ReprocessOut:
    doc = _get_doc_or_404(db, document_id)
    if doc.status in (DocumentStatus.QUEUED, DocumentStatus.PROCESSING):
        raise ApiError(
            409, "ALREADY_PROCESSING", f"Document is already '{doc.status}'"
        )
    doc.status = DocumentStatus.QUEUED
    doc.stage = "queued"
    doc.progress = 0
    doc.review_status = ReviewStatus.PENDING
    doc.error_code = None
    doc.error_message = None
    doc.completed_at = None
    doc.processing_ms = None
    doc.updated_at = _now()
    job = Job(
        document_id=doc.id,
        type="reprocess",
        status="queued",
        attempt=1,
        max_attempts=3,
        queue="doc",
        queued_at=_now(),
    )
    db.add(job)
    db.flush()
    record_event(
        db, doc.id, "document.reprocess_requested", {"job_id": str(job.id)}, actor="user"
    )
    db.commit()
    job_id = job.id
    try:
        process_document.delay(str(doc.id))
    except Exception:  # noqa: BLE001 - broker outage: job stays queued for a later worker
        import logging

        logging.getLogger(__name__).exception("Failed to enqueue reprocess for %s", doc.id)
    return ReprocessOut(document_id=doc.id, job_id=job_id, status="queued")


@router.post("/documents/{document_id}/approve", response_model=ApproveOut)
def approve_document(
    document_id: uuid.UUID, db: Session = Depends(get_db)
) -> ApproveOut:
    doc = _get_doc_or_404(db, document_id)
    if doc.status != DocumentStatus.COMPLETED:
        raise ApiError(
            409,
            "WRONG_STATE",
            f"Document is '{doc.status}'; only completed documents can be approved",
        )
    blocking = open_blocking_findings(db, doc.id)
    if blocking:
        raise ApiError(
            409,
            "OPEN_FINDINGS",
            f"Document has {len(blocking)} open blocking finding(s); resolve or ignore them first",
            details={"open_blocking": len(blocking)},
        )
    if doc.review_status != ReviewStatus.APPROVED:
        doc.review_status = ReviewStatus.APPROVED
        doc.needs_review = False
        doc.updated_at = _now()
        record_event(
            db,
            doc.id,
            "document.approved",
            {"previous": ReviewStatus.AUTO_APPROVED, "findings_open_blocking": 0},
            actor="user",
        )
        db.commit()
    return ApproveOut(
        document_id=doc.id,
        review_status=doc.review_status,
        needs_review=bool(doc.needs_review),
    )


@router.get("/documents/{document_id}/history", response_model=DocumentHistory)
def document_history(
    document_id: uuid.UUID, db: Session = Depends(get_db)
) -> DocumentHistory:
    doc = _get_doc_or_404(db, document_id)
    versions = db.scalars(
        select(ExtractionVersion)
        .where(ExtractionVersion.document_id == doc.id)
        .order_by(ExtractionVersion.version)
    ).all()
    events = db.scalars(
        select(DocumentEvent)
        .where(DocumentEvent.document_id == doc.id)
        .order_by(DocumentEvent.id)
        .limit(1000)
    ).all()
    findings = db.scalars(
        select(ValidationFinding)
        .where(ValidationFinding.document_id == doc.id)
        .order_by(ValidationFinding.id)
    ).all()
    return DocumentHistory(
        document_id=doc.id,
        versions=[
            VersionOut(
                version=row.version,
                origin=row.origin,
                provider=row.provider,
                model=row.model,
                prompt_version=row.prompt_version,
                runtime_ms=row.runtime_ms,
                raw_response_digest=row.raw_response_digest,
                is_current=row.is_current,
                created_at=row.created_at,
                created_by=row.created_by,
                data=row.data if isinstance(row.data, dict) else None,
                confidence=row.confidence if isinstance(row.confidence, dict) else None,
            )
            for row in versions
        ],
        events=[
            EventOut(
                id=row.id,
                at=row.at,
                actor=row.actor,
                event_type=row.event_type,
                detail=row.detail if isinstance(row.detail, dict) else {},
            )
            for row in events
        ],
        findings=[finding_out(row) for row in findings],
    )


@router.post("/documents/{document_id}/findings/{finding_id}/resolve", response_model=FindingOut)
def resolve_finding(
    document_id: uuid.UUID,
    finding_id: int,
    body: FindingResolveIn,
    db: Session = Depends(get_db),
) -> FindingOut:
    doc = _get_doc_or_404(db, document_id)
    finding = db.get(ValidationFinding, finding_id)
    if finding is None or finding.document_id != doc.id:
        raise ApiError(404, "NOT_FOUND", "Finding not found")
    if finding.status != "open":
        raise ApiError(
            409, "FINDING_NOT_OPEN", f"Finding is already '{finding.status}'"
        )
    note = (body.note or "").strip()
    if not note:
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            "A resolution note is required",
            details=[{"field": "note", "message": "must not be empty"}],
        )
    now = _now()
    finding.status = "resolved" if body.action == "resolve" else "ignored"
    finding.resolution_note = note[:500]
    finding.resolved_by = "user"
    finding.resolved_at = now
    finding.updated_at = now
    db.flush()
    state = recompute_review_state(db, doc)
    record_event(
        db,
        doc.id,
        "finding.resolved" if body.action == "resolve" else "finding.ignored",
        {
            "finding_id": finding.id,
            "rule_code": finding.rule_code,
            "field": finding.field,
            "note": finding.resolution_note,
            "needs_review": state["needs_review"],
        },
        actor="user",
    )
    db.commit()
    db.refresh(finding)
    return finding_out(finding)


__all__ = ["router"]
