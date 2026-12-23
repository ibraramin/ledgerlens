"""Stale-claim recovery + orphan blob GC (Plan 6 reliability).

Workers claim a document (queued → processing) atomically. If a worker dies mid-task
the document can stay ``processing`` forever; :func:`recover_stale_documents` treats a
claim older than ``LL_STALE_CLAIM_TIMEOUT_S`` as lost, requeues it (bounded by the job's
``max_attempts``) and enqueues the task again. Exhausted claims become a structured
``failed`` document + job (code ``STALE_CLAIM``).

:func:`gc_orphan_blobs` removes content-addressed blobs not referenced by any document
(e.g. a DB failure after commit) and stale ``*.part`` staging files, after a grace
period.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select, text

from ..config import get_settings
from ..db import get_sessionmaker
from ..events import publish_event, record_event
from ..models import Document, DocumentStatus, Job
from ..storage import BLOB_GC_LOCK_KEY

logger = logging.getLogger(__name__)

STALE_ERROR_CODE = "STALE_CLAIM"


def _now() -> datetime:
    return datetime.now(UTC)


def recover_stale_documents(
    *,
    timeout_s: float | None = None,
    session_factory: Any | None = None,
    enqueue: bool = True,
    now: datetime | None = None,
) -> dict[str, list[str]]:
    """Requote or fail documents whose ``processing`` claim lease has expired.

    Returns ``{"requeued": [doc ids], "failed": [doc ids]}``.
    """
    settings = get_settings()
    timeout = settings.stale_claim_timeout_s if timeout_s is None else timeout_s
    current = now or _now()
    cutoff = current - timedelta(seconds=timeout)
    factory = session_factory or get_sessionmaker()
    requeued: list[str] = []
    failed: list[str] = []

    with factory() as session:
        stale_ids = list(
            session.scalars(
                select(Document.id)
                .where(
                    Document.status == DocumentStatus.PROCESSING,
                    Document.updated_at < cutoff,
                )
                .with_for_update(skip_locked=True)
            ).all()
        )
        for doc_id in stale_ids:
            doc = session.get(Document, doc_id)
            if doc is None or doc.status != DocumentStatus.PROCESSING:
                continue
            previous_stage = doc.stage
            job = session.scalars(
                select(Job)
                .where(Job.document_id == doc_id)
                .order_by(Job.queued_at.desc(), Job.id.desc())
                .limit(1)
            ).first()
            if job is not None and job.attempt < job.max_attempts:
                job.attempt += 1
                job.status = "queued"
                job.started_at = None
                job.queued_at = current
                doc.status = DocumentStatus.QUEUED
                doc.stage = "queued"
                doc.progress = 0
                doc.updated_at = current
                record_event(
                    session,
                    doc_id,
                    "document.recovered",
                    {
                        "reason": "stale_claim",
                        "previous_stage": previous_stage,
                        "attempt": job.attempt,
                        "max_attempts": job.max_attempts,
                    },
                )
                requeued.append(str(doc_id))
            else:
                doc.status = DocumentStatus.FAILED
                doc.stage = "failed"
                doc.error_code = STALE_ERROR_CODE
                doc.error_message = "Processing claim expired after worker loss; attempts exhausted"
                doc.updated_at = current
                doc.completed_at = current
                doc.processing_ms = int((current - doc.created_at).total_seconds() * 1000)
                if job is not None:
                    job.status = "failed"
                    job.error_code = STALE_ERROR_CODE
                    job.error_message = "Processing claim expired after worker loss"
                    job.finished_at = current
                record_event(
                    session,
                    doc_id,
                    "document.failed",
                    {
                        "code": STALE_ERROR_CODE,
                        "reason": "stale_claim",
                        "previous_stage": previous_stage,
                    },
                )
                failed.append(str(doc_id))
        session.commit()

    for doc_id in requeued:
        publish_event(
            doc_id,
            "document.progress",
            {"status": DocumentStatus.QUEUED, "stage": "queued", "progress": 0},
        )
    for doc_id in failed:
        publish_event(
            doc_id,
            "document.failed",
            {"code": STALE_ERROR_CODE, "stage": "failed", "progress": 0},
        )

    if enqueue and requeued:
        from .tasks import process_document

        for doc_id in requeued:
            try:
                process_document.delay(doc_id)
            except Exception:  # noqa: BLE001 - broker outage: doc stays queued for manual retry
                logger.exception("Failed to enqueue recovered document %s", doc_id)
    return {"requeued": requeued, "failed": failed}


def gc_orphan_blobs(
    *,
    grace_s: float | None = None,
    now_ts: float | None = None,
    storage_dir: Path | None = None,
    session_factory: Any | None = None,
) -> dict[str, int]:
    """Delete unreferenced content-addressed blobs + stale ``.part`` files older than grace."""
    settings = get_settings()
    grace = settings.orphan_grace_s if grace_s is None else grace_s
    cutoff = (now_ts if now_ts is not None else time.time()) - grace
    root = Path(storage_dir) if storage_dir is not None else Path(settings.storage_dir)
    factory = session_factory or get_sessionmaker()
    removed_blobs = 0
    removed_temp = 0
    with factory() as session:
        # Serialise GC against upload commits (which take the same transaction-level
        # advisory lock before committing blobs), so a blob reused by an in-flight
        # upload can never be deleted between the reference snapshot and unlink.
        session.execute(text("SELECT pg_advisory_lock(:key)"), {"key": BLOB_GC_LOCK_KEY})
        try:
            referenced = {
                str(path)
                for path in session.scalars(select(Document.storage_path)).all()
                if path
            }
            blobs_dir = root / "blobs"
            if blobs_dir.is_dir():
                for path in blobs_dir.glob("*/*"):
                    if not path.is_file():
                        continue
                    try:
                        rel = path.relative_to(root).as_posix()
                        if rel in referenced:
                            continue
                        if path.stat().st_mtime < cutoff:
                            path.unlink(missing_ok=True)
                            removed_blobs += 1
                    except OSError:
                        continue
            tmp_dir = root / "tmp"
            if tmp_dir.is_dir():
                for path in tmp_dir.glob("*.part"):
                    try:
                        if path.is_file() and path.stat().st_mtime < cutoff:
                            path.unlink(missing_ok=True)
                            removed_temp += 1
                    except OSError:
                        continue
            session.commit()
        finally:
            session.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": BLOB_GC_LOCK_KEY})
    return {
        "removed_blobs": removed_blobs,
        "removed_temp": removed_temp,
        "referenced": len(referenced),
    }


__all__ = ["STALE_ERROR_CODE", "gc_orphan_blobs", "recover_stale_documents"]
