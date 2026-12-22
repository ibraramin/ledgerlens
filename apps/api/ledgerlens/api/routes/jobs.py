"""Jobs / dead-letter API: list, detail, reprocess one failed job, bulk retry (Plan 4)."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...db import get_db
from ...errors import ApiError
from ...events import record_event
from ...models import Document, DocumentStatus, Job, ReviewStatus
from ...pipeline.tasks import process_document
from ...schemas import JobList, JobOut, JobReprocessOut, ReprocessFailedOut

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["jobs"])


def _now() -> datetime:
    return datetime.now(UTC)


def _reset_document_for_reprocess(doc: Document) -> None:
    doc.status = DocumentStatus.QUEUED
    doc.stage = "queued"
    doc.progress = 0
    doc.review_status = ReviewStatus.PENDING
    doc.error_code = None
    doc.error_message = None
    doc.completed_at = None
    doc.processing_ms = None
    doc.updated_at = _now()


def _new_reprocess_job(doc: Document) -> Job:
    return Job(
        document_id=doc.id,
        type="reprocess",
        status="queued",
        attempt=1,
        max_attempts=3,
        queue="doc",
        queued_at=_now(),
    )


def _enqueue(document_id: str) -> None:
    try:
        process_document.delay(document_id)
    except Exception:  # noqa: BLE001 - broker outage: job stays queued
        logger.exception("Failed to enqueue reprocess for %s", document_id)


@router.get("/jobs", response_model=JobList, summary="List processing jobs (failures/DLQ)")
def list_jobs(
    db: Session = Depends(get_db),
    status: Annotated[str | None, Query()] = None,
    type: Annotated[str | None, Query()] = None,
    document_id: Annotated[uuid.UUID | None, Query()] = None,
    queue: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobList:
    conditions = []
    if status:
        conditions.append(Job.status == status)
    if type:
        conditions.append(Job.type == type)
    if document_id is not None:
        conditions.append(Job.document_id == document_id)
    if queue:
        conditions.append(Job.queue == queue)
    count_stmt = select(func.count()).select_from(Job)
    rows_stmt = (
        select(Job)
        .order_by(Job.queued_at.desc(), Job.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if conditions:
        count_stmt = count_stmt.where(*conditions)
        rows_stmt = rows_stmt.where(*conditions)
    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(rows_stmt).all()
    return JobList(
        items=[JobOut.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/jobs/{job_id}", response_model=JobOut, summary="Inspect a job")
def get_job(job_id: uuid.UUID, db: Session = Depends(get_db)) -> JobOut:
    job = db.get(Job, job_id)
    if job is None:
        raise ApiError(404, "NOT_FOUND", "Job not found")
    return JobOut.model_validate(job)


@router.post(
    "/jobs/{job_id}/reprocess",
    response_model=JobReprocessOut,
    status_code=202,
    summary="Retry a failed job (new job row; original kept in history)",
)
def reprocess_job(job_id: uuid.UUID, db: Session = Depends(get_db)) -> JobReprocessOut:
    job = db.get(Job, job_id)
    if job is None:
        raise ApiError(404, "NOT_FOUND", "Job not found")
    if job.status != "failed":
        raise ApiError(
            409, "JOB_NOT_FAILED", f"Job is '{job.status}'; only failed jobs can be reprocessed"
        )
    doc = db.get(Document, job.document_id)
    if doc is None:
        raise ApiError(404, "NOT_FOUND", "Document not found")
    if doc.status in (DocumentStatus.QUEUED, DocumentStatus.PROCESSING):
        raise ApiError(
            409, "ALREADY_PROCESSING", f"Document is already '{doc.status}'"
        )
    _reset_document_for_reprocess(doc)
    new_job = _new_reprocess_job(doc)
    db.add(new_job)
    db.flush()
    record_event(
        db,
        doc.id,
        "job.reprocess_requested",
        {"source_job_id": str(job.id), "job_id": str(new_job.id)},
        actor="user",
    )
    db.commit()
    new_job_id, document_id = new_job.id, doc.id
    _enqueue(str(document_id))
    return JobReprocessOut(
        source_job_id=job.id,
        job_id=new_job_id,
        document_id=document_id,
        status="queued",
    )


@router.post(
    "/jobs/reprocess-failed",
    response_model=ReprocessFailedOut,
    summary="Requeue every failed document (one retry per document)",
)
def reprocess_failed_jobs(db: Session = Depends(get_db)) -> ReprocessFailedOut:
    doc_ids = list(
        db.scalars(
            select(Document.id)
            .join(Job, Job.document_id == Document.id)
            .where(Job.status == "failed", Document.status == DocumentStatus.FAILED)
            .distinct()
            .order_by(Document.id)
        ).all()
    )
    queued: list[tuple[Job, Job, uuid.UUID]] = []
    for doc_id in doc_ids:
        doc = db.get(Document, doc_id)
        if doc is None:
            continue
        source_job = db.scalars(
            select(Job)
            .where(Job.document_id == doc_id, Job.status == "failed")
            .order_by(Job.queued_at.desc(), Job.id.desc())
        ).first()
        if source_job is None:
            continue
        if doc.status in (DocumentStatus.QUEUED, DocumentStatus.PROCESSING):
            continue
        _reset_document_for_reprocess(doc)
        new_job = _new_reprocess_job(doc)
        db.add(new_job)
        db.flush()
        record_event(
            db,
            doc.id,
            "job.reprocess_requested",
            {"source_job_id": str(source_job.id), "job_id": str(new_job.id), "bulk": True},
            actor="user",
        )
        queued.append((source_job, new_job, doc.id))
    db.commit()
    payload: list[JobReprocessOut] = []
    for source_job, new_job, document_id in queued:
        _enqueue(str(document_id))
        payload.append(
            JobReprocessOut(
                source_job_id=source_job.id,
                job_id=new_job.id,
                document_id=document_id,
                status="queued",
            )
        )
    return ReprocessFailedOut(requeued=len(payload), jobs=payload)


__all__ = ["router"]
