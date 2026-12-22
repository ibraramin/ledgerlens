"""Shared API view builders (document summaries, detail, findings, versions)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Document, ExtractionVersion, InvoiceRecord, ValidationFinding
from ..pipeline.validate import blocks_auto_approval
from ..schemas import DocumentDetail, DocumentSummary, ExtractionOut, FindingOut, RecordOut


def summary(doc: Document, record: InvoiceRecord | None = None) -> DocumentSummary:
    base = DocumentSummary.model_validate(doc)
    if record is None:
        return base
    return base.model_copy(
        update={
            "invoice_number": record.invoice_number,
            "supplier_name": record.supplier_name,
            "invoice_date": record.invoice_date.isoformat() if record.invoice_date else None,
            "currency": record.currency,
            "total": record.total,
        }
    )


def summary_for_doc(db: Session, doc: Document) -> DocumentSummary:
    record = db.scalars(
        select(InvoiceRecord).where(
            InvoiceRecord.document_id == doc.id, InvoiceRecord.record_index == 0
        )
    ).first()
    return summary(doc, record)


def extraction_out(version_row: ExtractionVersion) -> ExtractionOut:
    return ExtractionOut(
        version=version_row.version,
        origin=version_row.origin,
        provider=version_row.provider,
        model=version_row.model,
        prompt_version=version_row.prompt_version,
        runtime_ms=version_row.runtime_ms,
        raw_response_digest=version_row.raw_response_digest,
        data=version_row.data,
        confidence=version_row.confidence,
        evidence=version_row.evidence,
        line_item_confidence=version_row.line_item_confidence,
        warnings=version_row.warnings,
        created_at=version_row.created_at,
    )


def finding_out(finding: ValidationFinding) -> FindingOut:
    out = FindingOut.model_validate(finding)
    return out.model_copy(
        update={"blocks_auto_approval": blocks_auto_approval(finding.rule_code)}
    )


def build_document_detail(db: Session, doc: Document) -> DocumentDetail:
    """Detail view: record 0 mirrored at top level + all records with findings."""
    base = summary_for_doc(db, doc)
    versions = db.scalars(
        select(ExtractionVersion).where(ExtractionVersion.document_id == doc.id)
    ).all()
    versions_by_id = {version.id: version for version in versions}
    current_versions = sorted(
        (version for version in versions if version.is_current), key=lambda v: v.version
    )
    records = db.scalars(
        select(InvoiceRecord)
        .where(InvoiceRecord.document_id == doc.id)
        .order_by(InvoiceRecord.record_index)
    ).all()
    findings = db.scalars(
        select(ValidationFinding)
        .where(ValidationFinding.document_id == doc.id)
        .order_by(ValidationFinding.id)
    ).all()
    findings_by_record: dict[int, list[FindingOut]] = {}
    for finding in findings:
        findings_by_record.setdefault(finding.record_index, []).append(finding_out(finding))

    record_outs: list[RecordOut] = []
    for record in records:
        version_row = versions_by_id.get(record.extraction_version_id)
        if version_row is None and current_versions:
            index = min(record.record_index, len(current_versions) - 1)
            version_row = current_versions[index]
        record_outs.append(
            RecordOut(
                record_index=record.record_index,
                extraction=extraction_out(version_row) if version_row is not None else None,
                findings=findings_by_record.get(record.record_index, []),
            )
        )
    if not record_outs and current_versions:
        record_outs.append(
            RecordOut(
                record_index=0,
                extraction=extraction_out(current_versions[0]),
                findings=findings_by_record.get(0, []),
            )
        )

    primary = record_outs[0] if record_outs else None
    return DocumentDetail(
        **base.model_dump(),
        extraction=primary.extraction if primary else None,
        findings=primary.findings if primary else [],
        records=record_outs,
    )


def doc_not_found(document_id: uuid.UUID) -> Exception:
    from ..errors import ApiError

    return ApiError(404, "NOT_FOUND", "Document not found")


__all__ = [
    "build_document_detail",
    "extraction_out",
    "finding_out",
    "summary",
    "summary_for_doc",
]
