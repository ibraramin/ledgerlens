"""Celery worker task: process one document through the Plan 1 pipeline.

Concurrency: the task claims a document atomically (queued → processing) before doing any
work, so overlapping/redelivered messages are safe no-ops. Failures roll back the session
before recording terminal state.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from celery import Celery
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_sessionmaker
from ..events import publish_event, record_event
from ..models import (
    Document,
    DocumentStatus,
    ExtractionVersion,
    InvoiceRecord,
    Job,
    ReviewStatus,
    ValidationFinding,
)
from ..storage import get_blob_store
from .deterministic import extract_invoice_v0
from .errors import PipelineError
from .text import extract_pdf_pages
from .validate import FindingDraft, validate_invoice

logger = logging.getLogger(__name__)

_settings = get_settings()
celery_app = Celery("ledgerlens", broker=_settings.redis_url, backend=_settings.redis_url)
celery_app.conf.update(
    task_always_eager=_settings.celery_eager,
    task_eager_propagates=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_default_queue="doc",
    broker_connection_retry_on_startup=True,
)


def _now() -> datetime:
    return datetime.now(UTC)


def _norm(value: str | None) -> str | None:
    if not value:
        return None
    return "".join(ch for ch in value.lower() if ch.isalnum()) or None


def _dec_or_none(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def _set_stage(session: Session, doc: Document, stage: str, progress: int) -> None:
    doc.status = DocumentStatus.PROCESSING
    doc.stage = stage
    doc.progress = progress
    doc.updated_at = _now()
    record_event(session, doc.id, f"stage.{stage}", {"progress": progress})
    session.commit()
    publish_event(
        str(doc.id),
        "document.progress",
        {"status": doc.status, "stage": stage, "progress": progress},
    )


def _persist_extraction(
    session: Session,
    doc: Document,
    extracted: dict[str, Any],
    findings: list[FindingDraft],
) -> int:
    max_version = session.scalar(
        select(func.coalesce(func.max(ExtractionVersion.version), 0)).where(
            ExtractionVersion.document_id == doc.id
        )
    )
    version = int(max_version or 0) + 1
    session.execute(
        update(ExtractionVersion)
        .where(ExtractionVersion.document_id == doc.id, ExtractionVersion.is_current.is_(True))
        .values(is_current=False)
    )

    data: dict[str, Any] = extracted["data"]
    confidence: dict[str, Any] = extracted["confidence"]
    version_row = ExtractionVersion(
        document_id=doc.id,
        version=version,
        is_current=True,
        origin="ai",
        provider="deterministic",
        model=None,
        prompt_version="deterministic-v0",
        runtime_ms=None,
        data=data,
        confidence=confidence,
        evidence=extracted["evidence"],
        line_item_confidence=extracted.get("line_item_confidence"),
        warnings=extracted.get("warnings", []),
    )
    session.add(version_row)
    session.flush()

    invoice_date = None
    if isinstance(data.get("invoice_date"), str):
        try:
            invoice_date = date.fromisoformat(data["invoice_date"])
        except ValueError:
            invoice_date = None

    line_items = data.get("line_items") or []
    overall = confidence.get("overall")
    record = InvoiceRecord(
        document_id=doc.id,
        record_index=0,
        extraction_version_id=version_row.id,
        invoice_number=data.get("invoice_number"),
        invoice_number_norm=_norm(data.get("invoice_number")),
        invoice_date=invoice_date,
        supplier_name=data.get("supplier_name"),
        supplier_name_norm=_norm(data.get("supplier_name")),
        customer_name=data.get("customer_name"),
        currency=data.get("currency"),
        subtotal=_dec_or_none(data.get("subtotal")),
        tax=_dec_or_none(data.get("tax")),
        total=_dec_or_none(data.get("total")),
        line_items_count=len(line_items),
        confidence_overall=float(overall) if overall is not None else None,
    )
    session.add(record)

    for draft in findings:
        session.add(
            ValidationFinding(
                document_id=doc.id,
                record_index=0,
                rule_code=draft.rule_code,
                severity=draft.severity,
                field=draft.field,
                message=draft.message,
                expected=draft.expected,
                actual=draft.actual,
                status="open",
                detail=draft.detail or None,
                extraction_version=version,
            )
        )

    record_event(
        session,
        doc.id,
        "extraction.created",
        {"version": version, "provider": "deterministic", "findings": len(findings)},
    )
    return version


def _fail(
    session: Session,
    document_id: uuid.UUID,
    job_id: uuid.UUID | None,
    code: str,
    message: str,
    started: float,
) -> None:
    """Record a terminal failure on a fresh transaction (rolls back any partial work)."""
    session.rollback()
    doc = session.get(Document, document_id)
    if doc is None:
        return
    finished = _now()
    doc.status = DocumentStatus.FAILED
    doc.stage = "failed"
    doc.error_code = code
    doc.error_message = message[:2000]
    doc.processing_ms = int((time.perf_counter() - started) * 1000)
    doc.updated_at = finished
    doc.completed_at = finished
    job = session.get(Job, job_id) if job_id is not None else None
    if job is not None:
        job.status = "failed"
        job.error_code = code
        job.error_message = message[:2000]
        job.finished_at = finished
    record_event(session, doc.id, "document.failed", {"code": code, "message": message[:500]})
    session.commit()
    publish_event(
        str(doc.id),
        "document.failed",
        {"status": doc.status, "stage": "failed", "progress": doc.progress, "error_code": code},
    )


@celery_app.task(name="ledgerlens.process_document", bind=True, max_retries=0)
def process_document(self: Any, document_id: str) -> None:  # noqa: ARG001
    started = time.perf_counter()
    try:
        doc_uuid = uuid.UUID(document_id)
    except ValueError:
        logger.warning("Ignoring task with invalid document id: %r", document_id)
        return

    session_factory = get_sessionmaker()
    with session_factory() as session:
        # Atomic claim: exactly one delivery can move a document from queued → processing.
        claimed = session.execute(
            update(Document)
            .where(Document.id == doc_uuid, Document.status == DocumentStatus.QUEUED)
            .values(
                status=DocumentStatus.PROCESSING,
                stage="extracting_text",
                progress=5,
                updated_at=_now(),
            )
            .returning(Document.id)
        ).first()
        if claimed is None:
            session.rollback()
            return  # already claimed by another delivery, or already terminal

        doc = session.get(Document, doc_uuid)
        if doc is None:
            session.rollback()
            return
        job = session.scalars(
            select(Job).where(Job.document_id == doc_uuid).order_by(Job.queued_at.desc())
        ).first()
        if job is None:
            job = Job(document_id=doc_uuid, type="process", status="queued")
            session.add(job)
            session.flush()
        job.status = "running"
        job.started_at = _now()
        job_id = job.id
        record_event(session, doc_uuid, "stage.extracting_text", {"progress": 5})
        session.commit()
        publish_event(
            str(doc_uuid),
            "document.progress",
            {"status": DocumentStatus.PROCESSING, "stage": "extracting_text", "progress": 5},
        )

        try:
            blob_path = get_blob_store().resolve(doc.storage_path)
            content = extract_pdf_pages(blob_path)
            doc.page_count = content.page_count
            has_text = any(page.text.strip() for page in content.pages)
            doc.has_text_layer = has_text
            if not has_text:
                raise PipelineError(
                    "NO_TEXT_FOUND",
                    "No extractable text layer found (scanned documents / OCR arrive in Plan 2)",
                )

            _set_stage(session, doc, "extracting_fields", 50)
            extracted = extract_invoice_v0(content)

            _set_stage(session, doc, "validating", 80)
            findings = validate_invoice(extracted["data"], extracted["confidence"])
            version = _persist_extraction(session, doc, extracted, findings)

            needs_review = any(f.blocks_auto_approval for f in findings)
            finished = _now()
            doc.status = DocumentStatus.COMPLETED
            doc.stage = "done"
            doc.progress = 100
            doc.doc_type = str(extracted["data"].get("document_type") or "unknown")
            doc.needs_review = needs_review
            doc.review_status = (
                ReviewStatus.PENDING if needs_review else ReviewStatus.AUTO_APPROVED
            )
            doc.processing_ms = int((time.perf_counter() - started) * 1000)
            doc.completed_at = finished
            doc.updated_at = finished
            job.status = "succeeded"
            job.finished_at = finished
            record_event(
                session,
                doc.id,
                "document.completed",
                {
                    "version": version,
                    "findings": len(findings),
                    "needs_review": needs_review,
                    "processing_ms": doc.processing_ms,
                },
            )
            session.commit()
            publish_event(
                str(doc.id),
                "document.completed",
                {
                    "status": doc.status,
                    "stage": "done",
                    "progress": 100,
                    "needs_review": needs_review,
                },
            )
        except PipelineError as exc:
            logger.warning("Pipeline error for %s: %s (%s)", document_id, exc.code, exc.message)
            _fail(session, doc_uuid, job_id, exc.code, exc.message, started)
        except Exception as exc:  # noqa: BLE001 - boundary: any unexpected error fails the doc
            logger.exception("Unexpected error processing %s", document_id)
            _fail(session, doc_uuid, job_id, "INTERNAL_ERROR", str(exc), started)
