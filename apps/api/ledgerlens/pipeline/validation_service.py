"""Validation orchestration shared by the Celery pipeline and the API endpoints.

Builds the ``ValidationContext`` (duplicate candidates, near-duplicate signal, page
quality, exact-duplicate marker), validates each record, persists findings with diff /
keep-resolved semantics, and recomputes ``needs_review`` / ``review_status``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..events import record_event
from ..models import (
    Document,
    DocumentPage,
    ExtractionVersion,
    InvoiceRecord,
    Reconciliation,
)
from .dedupe import fuzzy_invoice_match, is_similar_hash, normalize_key
from .findings import SyncSummary, recompute_review_state, sync_findings
from .normalize import parse_date, to_decimal
from .validate import FindingDraft, Thresholds, ValidationContext, validate_invoice


def load_pages_context(session: Session, document_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = session.scalars(
        select(DocumentPage)
        .where(DocumentPage.document_id == document_id)
        .order_by(DocumentPage.page_no)
    ).all()
    return [
        {
            "page_no": row.page_no,
            "source": row.source,
            "char_count": row.char_count,
            "quality": row.quality if isinstance(row.quality, dict) else {},
            "mean_conf": row.mean_conf,
        }
        for row in rows
    ]


def load_duplicate_candidates(
    session: Session,
    *,
    exclude_document_id: uuid.UUID,
    data: dict[str, Any],
    limit: int = 1000,
) -> list[dict[str, Any]]:
    """Fetch candidate invoice records from other documents that could be duplicates."""
    supplier_norm = normalize_key(data.get("supplier_name"))
    number_norm = normalize_key(data.get("invoice_number"))
    date_iso = parse_date(data.get("invoice_date"))
    total = to_decimal(data.get("total"))
    conditions = []
    if supplier_norm:
        conditions.append(InvoiceRecord.supplier_name_norm == supplier_norm[:255])
    if number_norm:
        conditions.append(InvoiceRecord.invoice_number_norm == number_norm[:128])
    if date_iso and total is not None:
        try:
            target_date = date.fromisoformat(date_iso)
        except ValueError:
            target_date = None
        if target_date is not None:
            tol = max(Decimal("0.02"), abs(total) * Decimal("0.001"))
            conditions.append(
                and_(
                    InvoiceRecord.invoice_date == target_date,
                    InvoiceRecord.total >= total - tol,
                    InvoiceRecord.total <= total + tol,
                )
            )
    if not conditions:
        return []
    rows = session.execute(
        select(InvoiceRecord, Document.id)
        .join(Document, Document.id == InvoiceRecord.document_id)
        .where(
            InvoiceRecord.document_id != exclude_document_id,
            or_(*conditions),
        )
        .limit(limit)
    ).all()
    candidates: list[dict[str, Any]] = []
    for record, doc_id in rows:
        candidates.append(
            {
                "document_id": str(doc_id),
                "supplier_name_norm": record.supplier_name_norm,
                "supplier_name": record.supplier_name,
                "invoice_number_norm": record.invoice_number_norm,
                "invoice_number": record.invoice_number,
                "invoice_date": record.invoice_date.isoformat() if record.invoice_date else None,
                "total": float(record.total) if record.total is not None else None,
            }
        )
    return candidates


def detect_near_duplicate(
    session: Session,
    *,
    document_id: uuid.UUID,
    perceptual_hash: str | None,
    record_summaries: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Return {"document_id", "reason"} when the document resembles another one."""
    if isinstance(perceptual_hash, str) and perceptual_hash:
        rows = session.execute(
            select(Document.id, Document.doc_metadata).where(
                Document.id != document_id, Document.doc_metadata.is_not(None)
            )
        ).all()
        for other_id, meta in rows:
            if isinstance(meta, dict) and is_similar_hash(
                perceptual_hash, meta.get("perceptual_hash")
            ):
                return {"document_id": str(other_id), "reason": "perceptual_hash"}

    candidates: list[dict[str, Any]] = []
    for summary in record_summaries:
        supplier = summary.get("supplier_name_norm")
        if not supplier:
            continue
        candidates.append(
            {
                "supplier_name_norm": supplier[:255],
                "invoice_number_norm": summary.get("invoice_number_norm"),
                "invoice_date": summary.get("invoice_date"),
                "total": summary.get("total"),
            }
        )
    if not candidates:
        return None
    rows = session.execute(
        select(
            InvoiceRecord.supplier_name_norm,
            InvoiceRecord.invoice_number_norm,
            InvoiceRecord.invoice_date,
            InvoiceRecord.total,
            InvoiceRecord.document_id,
        ).where(
            InvoiceRecord.document_id != document_id,
            InvoiceRecord.supplier_name_norm.is_not(None),
        )
    ).all()
    for supplier_norm, number_norm, invoice_date, total, other_id in rows:
        existing = {
            "supplier_name_norm": supplier_norm,
            "invoice_number_norm": number_norm,
            "invoice_date": invoice_date.isoformat() if isinstance(invoice_date, date) else None,
            "total": total,
        }
        if any(fuzzy_invoice_match(candidate, existing) for candidate in candidates):
            return {"document_id": str(other_id), "reason": "fuzzy_invoice_key"}
    return None


def summaries_from_envelopes(envelopes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for envelope in envelopes:
        data = envelope.get("data") or {}
        summaries.append(
            {
                "supplier_name_norm": normalize_key(data.get("supplier_name")),
                "invoice_number_norm": normalize_key(data.get("invoice_number")),
                "invoice_date": parse_date(data.get("invoice_date")),
                "total": data.get("total"),
            }
        )
    return summaries


def load_reconciliation_mismatches(
    session: Session,
    document_id: uuid.UUID,
    *,
    record_index: int | None = None,
) -> list[dict[str, Any]]:
    """Flatten stored reconciliation mismatches for ``CROSS_DOC_MISMATCH`` validation."""
    stmt = (
        select(Reconciliation)
        .where(
            Reconciliation.source_document_id == document_id,
            Reconciliation.status != "matched",
        )
        .order_by(Reconciliation.created_at, Reconciliation.id)
    )
    if record_index is not None:
        stmt = stmt.where(Reconciliation.source_record_index == record_index)
    rows = session.scalars(stmt).all()
    mismatches: list[dict[str, Any]] = []
    for row in rows:
        field_results = row.field_results if isinstance(row.field_results, list) else []
        for item in field_results:
            if not isinstance(item, dict) or item.get("status") != "mismatch":
                continue
            field_name = str(item.get("field") or "unknown")
            mismatches.append(
                {
                    "field": field_name,
                    "source_value": item.get("source_value"),
                    "target_value": item.get("target_value"),
                    "reconciliation_id": str(row.id),
                    "source_document_id": str(row.source_document_id),
                    "target_document_id": str(row.target_document_id),
                }
            )
        line_results = (
            row.line_item_results if isinstance(row.line_item_results, dict) else {}
        )
        pairs_value = line_results.get("pairs")
        pairs: list[Any] = pairs_value if isinstance(pairs_value, list) else []
        for pair in pairs:
            if not isinstance(pair, dict) or pair.get("status") != "mismatch":
                continue
            source_line = pair.get("source_line_no")
            differences = pair.get("differences")
            if not isinstance(differences, list):
                continue
            for diff in differences:
                if not isinstance(diff, dict):
                    continue
                diff_field = str(diff.get("field") or "line_item")
                mismatches.append(
                    {
                        "field": f"line_items.{source_line}.{diff_field}"[:64],
                        "source_value": diff.get("source_value"),
                        "target_value": diff.get("target_value"),
                        "reconciliation_id": str(row.id),
                        "source_document_id": str(row.source_document_id),
                        "target_document_id": str(row.target_document_id),
                    }
                )
        for key, field_name in (
            ("unmatched_source", "line_items.unmatched_source"),
            ("unmatched_target", "line_items.unmatched_target"),
        ):
            unmatched = line_results.get(key)
            if isinstance(unmatched, list) and unmatched:
                mismatches.append(
                    {
                        "field": field_name,
                        "source_value": str(len(unmatched)) if key == "unmatched_source" else "0",
                        "target_value": "0" if key == "unmatched_source" else str(len(unmatched)),
                        "reconciliation_id": str(row.id),
                        "source_document_id": str(row.source_document_id),
                        "target_document_id": str(row.target_document_id),
                    }
                )
        if len(mismatches) >= 100:
            break
    return mismatches[:100]


def build_context(
    session: Session,
    doc: Document,
    data: dict[str, Any],
    *,
    record_index: int,
    pages: list[dict[str, Any]],
    near_duplicate: dict[str, Any] | None = None,
) -> ValidationContext:
    return ValidationContext(
        duplicate_candidates=load_duplicate_candidates(
            session, exclude_document_id=doc.id, data=data
        ),
        near_duplicate=near_duplicate if record_index == 0 else None,
        exact_duplicate=str(doc.duplicate_of) if doc.duplicate_of else None,
        pages=pages,
        reconciliation_mismatches=load_reconciliation_mismatches(
            session, doc.id, record_index=record_index
        ),
    )


def validate_record(
    session: Session,
    doc: Document,
    data: dict[str, Any],
    confidence: dict[str, Any] | None,
    *,
    record_index: int,
    pages: list[dict[str, Any]],
    near_duplicate: dict[str, Any] | None = None,
    thresholds: Thresholds | None = None,
    settings: Settings | None = None,
) -> list[FindingDraft]:
    context = build_context(
        session,
        doc,
        data,
        record_index=record_index,
        pages=pages,
        near_duplicate=near_duplicate,
    )
    resolved_thresholds = thresholds or Thresholds.from_settings(settings or get_settings())
    return validate_invoice(data, confidence, context=context, thresholds=resolved_thresholds)


def revalidate_document(
    session: Session,
    doc: Document,
    *,
    actor: str = "system",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Re-run validation on all current records; diff findings; update review state."""
    settings = settings or get_settings()
    thresholds = Thresholds.from_settings(settings)
    records = session.scalars(
        select(InvoiceRecord)
        .where(InvoiceRecord.document_id == doc.id)
        .order_by(InvoiceRecord.record_index)
    ).all()
    pages = load_pages_context(session, doc.id)
    meta = doc.doc_metadata if isinstance(doc.doc_metadata, dict) else {}

    record_payloads: list[tuple[InvoiceRecord, ExtractionVersion | None]] = []
    summaries: list[dict[str, Any]] = []
    for record in records:
        version_row = session.get(ExtractionVersion, record.extraction_version_id)
        record_payloads.append((record, version_row))
        data = (
            version_row.data
            if version_row is not None and isinstance(version_row.data, dict)
            else {}
        )
        summaries.append(
            {
                "supplier_name_norm": record.supplier_name_norm,
                "invoice_number_norm": record.invoice_number_norm,
                "invoice_date": record.invoice_date.isoformat() if record.invoice_date else None,
                "total": record.total,
            }
        )
    near_dup = detect_near_duplicate(
        session,
        document_id=doc.id,
        perceptual_hash=meta.get("perceptual_hash") if isinstance(meta, dict) else None,
        record_summaries=summaries,
    )
    doc.is_near_duplicate = near_dup is not None

    totals = SyncSummary()
    total_findings = 0
    for record, version_row in record_payloads:
        data = (
            version_row.data
            if version_row is not None and isinstance(version_row.data, dict)
            else {}
        )
        confidence = (
            version_row.confidence
            if version_row is not None and isinstance(version_row.confidence, dict)
            else None
        )
        drafts = validate_record(
            session,
            doc,
            data,
            confidence,
            record_index=record.record_index,
            pages=pages,
            near_duplicate=near_dup,
            thresholds=thresholds,
            settings=settings,
        )
        total_findings += len(drafts)
        summary = sync_findings(
            session,
            doc.id,
            record.record_index,
            drafts,
            extraction_version=version_row.version if version_row is not None else None,
        )
        totals.created += summary.created
        totals.kept_open += summary.kept_open
        totals.reopened += summary.reopened
        totals.auto_resolved += summary.auto_resolved
        totals.kept_resolved += summary.kept_resolved
        totals.kept_ignored += summary.kept_ignored
    session.flush()

    state = recompute_review_state(session, doc)
    result = {
        "records": len(record_payloads),
        "findings": total_findings,
        "diff": totals.as_dict(),
        "needs_review": state["needs_review"],
        "review_status": state["review_status"],
        "near_duplicate": near_dup is not None,
        "at": datetime.now(UTC).isoformat(),
    }
    record_event(session, doc.id, "validation.revalidated", result, actor=actor)
    return result


__all__ = [
    "build_context",
    "detect_near_duplicate",
    "load_duplicate_candidates",
    "load_pages_context",
    "load_reconciliation_mismatches",
    "revalidate_document",
    "summaries_from_envelopes",
    "validate_record",
]
