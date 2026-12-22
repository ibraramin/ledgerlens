"""Celery worker task: process one document through the ingestion/extraction pipeline.

Concurrency: the task claims a document atomically (queued → processing) before doing any
work, so overlapping/redelivered messages are safe no-ops. Failures roll back the session
before recording terminal state. Pages, records and findings are persisted in the final
transaction; OCR page results are cached in ``processed_cache`` keyed by page-image hash.
Progress is reported per page during parsing (throttled to progress-bucket changes to avoid
write amplification on 1,000-page files) and per stage afterwards.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from celery import Celery
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..ai.ocr import OcrPageCache
from ..config import Settings, get_settings
from ..db import get_sessionmaker
from ..events import publish_event, record_event
from ..models import (
    Document,
    DocumentPage,
    DocumentStatus,
    ExtractionVersion,
    InvoiceRecord,
    Job,
    ProcessedCache,
    ReviewStatus,
    ValidationFinding,
)
from ..storage import get_blob_store
from .dedupe import fuzzy_invoice_match, is_similar_hash
from .errors import PipelineError
from .ingest import extract_document, parse_document, sheet_pages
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

# DB column limits for persisted invoice record summaries.
INVOICE_NUMBER_MAX = 128
NAME_MAX = 255
CURRENCY_MAX = 3


class _DbOcrCache:
    """OCR page cache backed by ``processed_cache`` (insert ... on conflict do nothing)."""

    def __init__(self, session: Session, document_id: uuid.UUID) -> None:
        self._session = session
        self._document_id = document_id

    def get(self, key: str) -> dict[str, Any] | None:
        row = self._session.get(ProcessedCache, key)
        if row is None or not isinstance(row.result, dict):
            return None
        return dict(row.result)

    def put(self, key: str, value: dict[str, Any]) -> None:
        stmt = (
            pg_insert(ProcessedCache)
            .values(cache_key=key, document_id=self._document_id, result=value)
            .on_conflict_do_nothing(index_elements=["cache_key"])
        )
        self._session.execute(stmt)


def _now() -> datetime:
    return datetime.now(UTC)


def _norm(value: str | None) -> str | None:
    if not value:
        return None
    return "".join(ch for ch in value.lower() if ch.isalnum()) or None


def _truncate(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    return value[:limit]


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


def _progress_update(
    session: Session, doc: Document, progress: int, detail: dict[str, Any]
) -> None:
    doc.status = DocumentStatus.PROCESSING
    doc.stage = "extracting_text"
    doc.progress = progress
    doc.updated_at = _now()
    record_event(session, doc.id, "stage.extracting_text.progress", detail)
    session.commit()
    publish_event(
        str(doc.id),
        "document.progress",
        {
            "status": doc.status,
            "stage": doc.stage,
            "progress": progress,
            "phase": detail.get("phase"),
        },
    )


def _page_rows(content: Any) -> Iterator[dict[str, Any]]:
    """Serialize parsed content into ``document_pages`` row payloads."""
    if content.kind == "spreadsheet":
        page_rows = sheet_pages(content)
        for sheet, page in zip(content.sheets, page_rows, strict=True):
            yield {
                "page_no": page.page_no,
                "width": page.width,
                "height": page.height,
                "source": "sheet",
                "text": page.text,
                "blocks": sheet.rows,
                "quality": page.quality,
                "char_count": page.char_count,
                "mean_conf": None,
            }
        return
    for page in content.pages:
        yield {
            "page_no": page.page_no,
            "width": page.width,
            "height": page.height,
            "source": page.source,
            "text": page.text,
            "blocks": [
                {"text": block.text, "bbox": block.bbox, "conf": block.conf}
                for block in page.blocks
            ],
            "quality": page.quality,
            "char_count": len(page.text),
            "mean_conf": page.mean_conf,
        }


def _persist_pages(session: Session, doc: Document, content: Any) -> None:
    session.execute(delete(DocumentPage).where(DocumentPage.document_id == doc.id))
    rows = [DocumentPage(document_id=doc.id, **row) for row in _page_rows(content)]
    if rows:
        session.add_all(rows)


def _cap_envelope(envelope: dict[str, Any]) -> None:
    """Keep canonical string fields within the persisted column limits."""
    data = envelope["data"]
    for field, limit in (
        ("invoice_number", INVOICE_NUMBER_MAX),
        ("supplier_name", NAME_MAX),
        ("customer_name", NAME_MAX),
        ("currency", CURRENCY_MAX),
    ):
        value = data.get(field)
        if isinstance(value, str) and len(value) > limit:
            data[field] = value[:limit]


def _detect_near_duplicate(
    session: Session,
    document_id: uuid.UUID,
    content: Any,
    envelopes: list[dict[str, Any]],
) -> bool:
    """FR-1.7 near-duplicate flag: perceptual image hash and/or fuzzy invoice key."""
    my_hash = (
        content.metadata.get("perceptual_hash") if isinstance(content.metadata, dict) else None
    )
    if isinstance(my_hash, str) and my_hash:
        meta_rows = session.execute(
            select(Document.doc_metadata).where(
                Document.id != document_id, Document.doc_metadata.is_not(None)
            )
        ).all()
        for (meta,) in meta_rows:
            if isinstance(meta, dict) and is_similar_hash(my_hash, meta.get("perceptual_hash")):
                return True

    candidates: list[dict[str, Any]] = []
    for envelope in envelopes:
        data = envelope["data"]
        supplier = _norm(data.get("supplier_name"))
        if not supplier:
            continue
        candidates.append(
            {
                "supplier_name_norm": supplier[:NAME_MAX],
                "invoice_number_norm": _truncate(
                    _norm(data.get("invoice_number")), INVOICE_NUMBER_MAX
                ),
                "invoice_date": data.get("invoice_date"),
                "total": data.get("total"),
            }
        )
    if not candidates:
        return False
    existing_rows = session.execute(
        select(
            InvoiceRecord.supplier_name_norm,
            InvoiceRecord.invoice_number_norm,
            InvoiceRecord.invoice_date,
            InvoiceRecord.total,
        ).where(
            InvoiceRecord.document_id != document_id,
            InvoiceRecord.supplier_name_norm.is_not(None),
        )
    ).all()
    for supplier_norm, number_norm, invoice_date, total in existing_rows:
        existing = {
            "supplier_name_norm": supplier_norm,
            "invoice_number_norm": number_norm,
            "invoice_date": invoice_date.isoformat() if isinstance(invoice_date, date) else None,
            "total": total,
        }
        if any(fuzzy_invoice_match(candidate, existing) for candidate in candidates):
            return True
    return False


def _persist_extraction(
    session: Session,
    doc: Document,
    content: Any,
    envelopes: list[dict[str, Any]],
    findings_by_record: list[list[FindingDraft]],
) -> int:
    max_version = session.scalar(
        select(func.coalesce(func.max(ExtractionVersion.version), 0)).where(
            ExtractionVersion.document_id == doc.id
        )
    )
    base_version = int(max_version or 0)
    session.execute(
        update(ExtractionVersion)
        .where(ExtractionVersion.document_id == doc.id, ExtractionVersion.is_current.is_(True))
        .values(is_current=False)
    )

    _persist_pages(session, doc, content)
    first_version = base_version + 1
    total_findings = 0
    for record_index, (extracted, findings) in enumerate(
        zip(envelopes, findings_by_record, strict=True)
    ):
        version = base_version + record_index + 1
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
        invoice_number = _truncate(data.get("invoice_number"), INVOICE_NUMBER_MAX)
        supplier_name = _truncate(data.get("supplier_name"), NAME_MAX)
        customer_name = _truncate(data.get("customer_name"), NAME_MAX)
        currency = _truncate(data.get("currency"), CURRENCY_MAX)
        record = InvoiceRecord(
            document_id=doc.id,
            record_index=record_index,
            extraction_version_id=version_row.id,
            invoice_number=invoice_number,
            invoice_number_norm=_truncate(_norm(invoice_number), INVOICE_NUMBER_MAX),
            invoice_date=invoice_date,
            supplier_name=supplier_name,
            supplier_name_norm=_truncate(_norm(supplier_name), NAME_MAX),
            customer_name=customer_name,
            currency=currency,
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
                    record_index=record_index,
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
            total_findings += 1

    record_event(
        session,
        doc.id,
        "extraction.created",
        {
            "version": first_version,
            "provider": "deterministic",
            "findings": total_findings,
            "records": len(envelopes),
        },
    )
    return first_version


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
    settings: Settings = get_settings()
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
            deadline = started + float(settings.document_timeout_s)
            blob_path = get_blob_store().resolve(doc.storage_path)
            cache: OcrPageCache = _DbOcrCache(session, doc_uuid)
            last_progress = {"value": 5}

            def on_progress(done: int, total: int, phase: str) -> None:
                if total <= 0:
                    return
                clamped = max(0, min(done, total))
                if phase == "text":
                    progress = 5 + int(25 * clamped / total)
                elif phase == "ocr":
                    progress = 30 + int(18 * clamped / total)
                else:  # sheets
                    progress = 5 + int(43 * clamped / total)
                progress = max(5, min(49, progress))
                if progress > last_progress["value"]:
                    last_progress["value"] = progress
                    _progress_update(
                        session,
                        doc,
                        progress,
                        {"phase": phase, "done": clamped, "total": total},
                    )

            content = parse_document(
                blob_path,
                doc.extension,
                settings,
                cache=cache,
                deadline=deadline,
                on_progress=on_progress,
            )

            doc.page_count = None if content.kind == "spreadsheet" else content.page_count
            doc.sheet_count = content.sheet_count
            doc.has_text_layer = None if content.kind == "spreadsheet" else content.has_text_layer
            doc.ocr_used = content.ocr_used
            doc.ocr_pages = content.ocr_pages
            doc.quality_score = content.quality_score
            doc.doc_metadata = content.metadata or None
            _set_stage(session, doc, "extracting_fields", 50)

            envelopes = extract_document(content, settings)
            for envelope in envelopes:
                _cap_envelope(envelope)

            _set_stage(session, doc, "validating", 80)
            findings_by_record = [
                validate_invoice(envelope["data"], envelope["confidence"])
                for envelope in envelopes
            ]
            doc.is_near_duplicate = _detect_near_duplicate(
                session, doc_uuid, content, envelopes
            )
            version = _persist_extraction(session, doc, content, envelopes, findings_by_record)
            needs_review = any(
                finding.blocks_auto_approval
                for record_findings in findings_by_record
                for finding in record_findings
            )
            total_findings = sum(len(items) for items in findings_by_record)
            finished = _now()
            doc.status = DocumentStatus.COMPLETED
            doc.stage = "done"
            doc.progress = 100
            doc.doc_type = str(envelopes[0]["data"].get("document_type") or "unknown")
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
                    "findings": total_findings,
                    "needs_review": needs_review,
                    "records": len(envelopes),
                    "near_duplicate": bool(doc.is_near_duplicate),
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
        except Exception:  # noqa: BLE001 - boundary: any unexpected error fails the doc
            logger.exception("Unexpected error processing %s", document_id)
            # Never expose raw exception text through the API-visible error message.
            _fail(
                session,
                doc_uuid,
                job_id,
                "INTERNAL_ERROR",
                "Internal error while processing document",
                started,
            )
