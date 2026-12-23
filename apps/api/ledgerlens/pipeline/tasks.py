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
import random
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from ..ai.llm import build_provider
from ..ai.ocr import OcrPageCache
from ..celery_app import celery_app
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
)
from ..observability.metrics import observe_stage
from ..storage import get_blob_store
from .errors import PipelineError
from .findings import recompute_review_state, sync_findings
from .indexing import index_document, refresh_document_search_text
from .ingest import extract_document, parse_document, sheet_pages
from .persist import (
    CURRENCY_MAX,
    INVOICE_NUMBER_MAX,
    NAME_MAX,
    apply_record_fields,
    persist_line_items,
)
from .validate import FindingDraft
from .validation_service import (
    detect_near_duplicate,
    summaries_from_envelopes,
    validate_record,
)

logger = logging.getLogger(__name__)

class _DbCache:
    """Stage-result cache backed by ``processed_cache`` (insert ... on conflict do nothing)."""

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


def _pages_context_from_content(content: Any) -> list[dict[str, Any]]:
    """Page quality/text summary used by LOW_OCR_QUALITY / UNREADABLE_PAGES rules."""
    if content.kind == "spreadsheet":
        return [
            {
                "page_no": page.page_no,
                "source": "sheet",
                "char_count": len(page.text or ""),
                "quality": page.quality if isinstance(page.quality, dict) else {},
                "mean_conf": None,
            }
            for page in sheet_pages(content)
        ]
    pages: list[dict[str, Any]] = []
    for page in content.pages:
        pages.append(
            {
                "page_no": page.page_no,
                "source": page.source,
                "char_count": len((page.text or "").strip()),
                "quality": page.quality if isinstance(page.quality, dict) else {},
                "mean_conf": getattr(page, "mean_conf", None),
            }
        )
    return pages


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
        ("supplier_address", 500),
        ("customer_address", 500),
        ("supplier_tax_id", 64),
    ):
        value = data.get(field)
        if isinstance(value, str) and len(value) > limit:
            data[field] = value[:limit]
    items = data.get("line_items")
    if isinstance(items, list):
        for item in items:
            if (
                isinstance(item, dict)
                and isinstance(item.get("description"), str)
                and len(item["description"]) > 1000
            ):
                item["description"] = item["description"][:1000]


def _persist_extraction(
    session: Session,
    doc: Document,
    content: Any,
    envelopes: list[dict[str, Any]],
    findings_by_record: list[list[FindingDraft]],
    *,
    origin: str = "ai",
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
        raw_meta = extracted.get("meta")
        meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
        provider = str(meta.get("provider") or "deterministic")
        version_row = ExtractionVersion(
            document_id=doc.id,
            version=version,
            is_current=True,
            origin=origin,
            provider=provider,
            model=meta.get("model") if provider != "deterministic" else None,
            prompt_version=meta.get("prompt_version") if provider != "deterministic" else None,
            runtime_ms=meta.get("runtime_ms") if provider != "deterministic" else None,
            data=data,
            confidence=confidence,
            evidence=extracted["evidence"],
            line_item_confidence=extracted.get("line_item_confidence"),
            warnings=extracted.get("warnings", []),
            raw_response_digest=(
                meta.get("raw_response_digest") if provider != "deterministic" else None
            ),
        )
        session.add(version_row)
        session.flush()

        record = session.scalars(
            select(InvoiceRecord).where(
                InvoiceRecord.document_id == doc.id,
                InvoiceRecord.record_index == record_index,
            )
        ).first()
        if record is None:
            record = InvoiceRecord(document_id=doc.id, record_index=record_index)
            session.add(record)
        apply_record_fields(record, data, confidence, version_id=version_row.id)
        session.flush()
        persist_line_items(
            session,
            doc.id,
            record_index,
            version_row.id,
            data,
            extracted.get("line_item_confidence"),
        )
        total_findings += len(findings)
        sync_findings(
            session, doc.id, record_index, findings, extraction_version=version
        )

    providers = {
        str((env.get("meta") or {}).get("provider") or "deterministic") for env in envelopes
    }
    record_event(
        session,
        doc.id,
        "extraction.created",
        {
            "version": first_version,
            "origin": origin,
            "provider": providers.pop() if len(providers) == 1 else "hybrid",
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


def compute_retry_delay(attempt: int, settings: Settings) -> float:
    """Exponential backoff with positive jitter, capped at ``task_retry_max_s``."""
    exponent = max(0, int(attempt) - 1)
    base = min(settings.task_retry_max_s, settings.task_retry_base_s * (2**exponent))
    jitter = random.uniform(0, max(0.0, min(base * 0.25, settings.task_retry_max_s - base)))
    return min(settings.task_retry_max_s, base + jitter)


def _handle_transient_failure(
    session: Session,
    document_id: uuid.UUID,
    job_id: uuid.UUID | None,
    started: float,
) -> tuple[bool, int]:
    """Requeue on a transient infrastructure error, or fail once attempts are exhausted.

    Returns ``(should_retry, attempt)``; the claim is released back to ``queued``.
    """
    session.rollback()
    doc = session.get(Document, document_id)
    if doc is None:
        return False, 0
    job = session.get(Job, job_id) if job_id is not None else None
    if job is not None and job.attempt < job.max_attempts:
        job.attempt += 1
        job.status = "queued"
        job.started_at = None
        job.queued_at = _now()
        doc.status = DocumentStatus.QUEUED
        doc.stage = "queued"
        doc.progress = 0
        doc.updated_at = _now()
        record_event(
            session,
            doc.id,
            "job.retry_scheduled",
            {"attempt": job.attempt, "max_attempts": job.max_attempts},
        )
        session.commit()
        publish_event(
            str(doc.id),
            "document.progress",
            {"status": DocumentStatus.QUEUED, "stage": "queued", "progress": 0},
        )
        return True, job.attempt
    _fail(
        session,
        document_id,
        job_id,
        "INTERNAL_ERROR",
        "Transient infrastructure failure; retries exhausted",
        started,
    )
    return False, 0


@celery_app.task(name="ledgerlens.process_document", bind=True)
def process_document(self: Any, document_id: str) -> None:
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
                review_status=ReviewStatus.PENDING,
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
        origin = "reprocess" if job.type == "reprocess" else "ai"
        job.status = "running"
        job.started_at = _now()
        job.worker = str(getattr(self.request, "hostname", None) or "worker")[:128]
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
            cache: OcrPageCache = _DbCache(session, doc_uuid)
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

            stage_started = time.perf_counter()
            content = parse_document(
                blob_path,
                doc.extension,
                settings,
                cache=cache,
                deadline=deadline,
                on_progress=on_progress,
            )
            observe_stage("parse", time.perf_counter() - stage_started)

            doc.page_count = None if content.kind == "spreadsheet" else content.page_count
            doc.sheet_count = content.sheet_count
            doc.has_text_layer = None if content.kind == "spreadsheet" else content.has_text_layer
            doc.ocr_used = content.ocr_used
            doc.ocr_pages = content.ocr_pages
            doc.quality_score = content.quality_score
            doc.doc_metadata = content.metadata or None
            _set_stage(session, doc, "extracting_fields", 50)

            provider = build_provider(settings)
            stage_started = time.perf_counter()
            try:
                envelopes = extract_document(
                    content,
                    settings,
                    doc_sha=doc.sha256,
                    cache=cache,
                    provider=provider,
                    deadline=deadline,
                )
            finally:
                close = getattr(provider, "close", None)
                if callable(close):
                    close()
                observe_stage("extract", time.perf_counter() - stage_started)
            for envelope in envelopes:
                _cap_envelope(envelope)

            _set_stage(session, doc, "validating", 80)
            stage_started = time.perf_counter()
            pages_ctx = _pages_context_from_content(content)
            perceptual_hash = (
                content.metadata.get("perceptual_hash")
                if isinstance(content.metadata, dict)
                else None
            )
            near_dup = detect_near_duplicate(
                session,
                document_id=doc_uuid,
                perceptual_hash=perceptual_hash,
                record_summaries=summaries_from_envelopes(envelopes),
            )
            doc.is_near_duplicate = near_dup is not None
            findings_by_record = [
                validate_record(
                    session,
                    doc,
                    envelope["data"],
                    envelope["confidence"],
                    record_index=index,
                    pages=pages_ctx,
                    near_duplicate=near_dup,
                    settings=settings,
                )
                for index, envelope in enumerate(envelopes)
            ]
            version = _persist_extraction(
                session,
                doc,
                content,
                envelopes,
                findings_by_record,
                origin=origin,
            )
            refresh_document_search_text(session, doc)
            observe_stage("validate_persist", time.perf_counter() - stage_started)
            _set_stage(session, doc, "indexing", 90)
            stage_started = time.perf_counter()
            index_info = index_document(session, doc, settings, deadline=deadline)
            observe_stage("index", time.perf_counter() - stage_started)
            metadata = dict(doc.doc_metadata) if isinstance(doc.doc_metadata, dict) else {}
            metadata["indexing"] = index_info
            doc.doc_metadata = metadata
            total_findings = sum(len(items) for items in findings_by_record)
            finished = _now()
            doc.status = DocumentStatus.COMPLETED
            doc.stage = "done"
            doc.progress = 100
            doc.doc_type = str(envelopes[0]["data"].get("document_type") or "unknown")
            doc.processing_ms = int((time.perf_counter() - started) * 1000)
            doc.completed_at = finished
            doc.updated_at = finished
            job.status = "succeeded"
            job.finished_at = finished
            state = recompute_review_state(session, doc)
            needs_review = bool(state["needs_review"])
            providers = {
                str((env.get("meta") or {}).get("provider") or "deterministic")
                for env in envelopes
            }
            record_event(
                session,
                doc.id,
                "document.completed",
                {
                    "version": version,
                    "origin": origin,
                    "provider": providers.pop() if len(providers) == 1 else "hybrid",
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
        except SoftTimeLimitExceeded:
            logger.warning("Soft time limit exceeded processing %s", document_id)
            _fail(session, doc_uuid, job_id, "TIMEOUT", "Processing time limit exceeded", started)
        except OperationalError as exc:
            logger.warning(
                "Transient database error processing %s: %s", document_id, type(exc).__name__
            )
            will_retry, attempt = _handle_transient_failure(session, doc_uuid, job_id, started)
            if will_retry and not settings.celery_eager:
                raise self.retry(
                    exc=exc,
                    countdown=compute_retry_delay(attempt, settings),
                    max_retries=settings.task_max_retries,
                ) from exc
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


@celery_app.task(name="ledgerlens.recover_stale_claims")
def recover_stale_claims() -> dict[str, list[str]]:
    """Beat task: requeue/fail documents stranded in ``processing`` (worker crash)."""
    from .recovery import recover_stale_documents

    summary = recover_stale_documents()
    if summary["requeued"] or summary["failed"]:
        logger.warning(
            "Stale claims recovered: requeued=%d failed=%d",
            len(summary["requeued"]),
            len(summary["failed"]),
        )
    return summary


@celery_app.task(name="ledgerlens.gc_orphan_blobs")
def gc_orphan_blobs() -> dict[str, int]:
    """Beat task: remove unreferenced content-addressed blobs + stale staging files."""
    from .recovery import gc_orphan_blobs as _gc

    summary = _gc()
    if summary["removed_blobs"] or summary["removed_temp"]:
        logger.info("Orphan blob GC: %s", summary)
    return summary


# Register the LLM-queue task for every worker importing this module (doc, llm, beat).
from ..ai import llm_tasks as _llm_tasks  # noqa: E402,F401
