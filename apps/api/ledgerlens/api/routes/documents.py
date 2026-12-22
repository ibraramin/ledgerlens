from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...config import get_settings
from ...db import get_db
from ...errors import ApiError
from ...events import record_event
from ...models import Document, ExtractionVersion, InvoiceRecord, Job, ValidationFinding
from ...pipeline.tasks import process_document
from ...schemas import (
    DocumentDetail,
    DocumentList,
    DocumentSummary,
    ExtractionOut,
    FindingOut,
    StatusOut,
    UploadResponse,
)
from ...storage import FileTooLarge, StagedFile, get_blob_store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["documents"])
PDF_MAGIC = b"%PDF-"


def _now() -> datetime:
    return datetime.now(UTC)


def _summary(doc: Document, record: InvoiceRecord | None = None) -> DocumentSummary:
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


def _summary_for_doc(db: Session, doc: Document) -> DocumentSummary:
    record = db.scalars(
        select(InvoiceRecord).where(
            InvoiceRecord.document_id == doc.id, InvoiceRecord.record_index == 0
        )
    ).first()
    return _summary(doc, record)


def _get_doc_or_404(db: Session, document_id: uuid.UUID) -> Document:
    doc = db.get(Document, document_id)
    if doc is None:
        raise ApiError(404, "NOT_FOUND", "Document not found")
    return doc


@router.post("/documents", response_model=UploadResponse, status_code=202)
def upload_documents(
    files: Annotated[list[UploadFile], File(description="One or more PDF files")],
    batch_name: Annotated[str | None, Form()] = None,  # noqa: ARG001 - batch grouping arrives in Plan 4
    db: Session = Depends(get_db),
) -> JSONResponse:
    settings = get_settings()
    if not files:
        raise ApiError(400, "NO_FILES", "At least one file is required")
    if len(files) > settings.max_files_per_request:
        raise ApiError(
            400,
            "TOO_MANY_FILES",
            f"Maximum {settings.max_files_per_request} files per request",
        )

    # Phase 1: cheap validation of every filename/extension before any side effects.
    plan: list[tuple[UploadFile, str, str]] = []
    for upload in files:
        original = (upload.filename or "").strip() or "upload.bin"
        raw_name = Path(original.replace("\\", "/")).name.strip()[:255] or "upload.bin"
        ext = Path(raw_name).suffix.lower()
        if ext != ".pdf":
            raise ApiError(
                415,
                "UNSUPPORTED_TYPE",
                f"Unsupported file type '{ext or 'none'}' for '{raw_name}' — "
                "Plan 1 accepts PDF only",
            )
        plan.append((upload, raw_name, ext))

    store = get_blob_store()
    max_bytes = settings.max_upload_mb * 1024 * 1024
    staged_files: list[StagedFile] = []
    created: list[Document] = []
    duplicates: list[Document] = []

    try:
        for upload, raw_name, ext in plan:
            try:
                staged = store.stage(upload.file, max_bytes)
            except FileTooLarge:
                raise ApiError(
                    413,
                    "FILE_TOO_LARGE",
                    f"'{raw_name}' exceeds the {settings.max_upload_mb} MB limit",
                ) from None
            staged_files.append(staged)
            if staged.size_bytes == 0:
                raise ApiError(422, "EMPTY_FILE", f"'{raw_name}' is empty")
            with open(staged.temp_path, "rb") as handle:
                if handle.read(len(PDF_MAGIC)) != PDF_MAGIC:
                    raise ApiError(
                        415, "MAGIC_MISMATCH", f"'{raw_name}' content is not a PDF"
                    )

            existing = db.scalars(
                select(Document).where(Document.sha256 == staged.sha256)
            ).first()
            if existing is not None:
                duplicates.append(existing)
                continue

            rel_path = store.commit(staged, ext)
            doc = Document(
                sha256=staged.sha256,
                filename=raw_name,
                original_filename=raw_name,
                extension=ext,
                mime_type="application/pdf",
                size_bytes=staged.size_bytes,
                storage_path=rel_path,
                status="queued",
                stage="queued",
                progress=0,
            )
            try:
                with db.begin_nested():
                    db.add(doc)
                    db.flush()
                    db.add(
                        Job(
                            document_id=doc.id,
                            type="process",
                            status="queued",
                            attempt=1,
                            max_attempts=3,
                            queue="doc",
                            queued_at=_now(),
                        )
                    )
                    record_event(
                        db,
                        doc.id,
                        "document.uploaded",
                        {
                            "filename": raw_name,
                            "size_bytes": staged.size_bytes,
                            "sha256": staged.sha256,
                        },
                    )
            except IntegrityError:
                existing = db.scalars(
                    select(Document).where(Document.sha256 == staged.sha256)
                ).first()
                if existing is None:
                    raise
                duplicates.append(existing)
                continue
            created.append(doc)
        db.commit()
    except ApiError:
        db.rollback()
        raise
    finally:
        for staged in staged_files:
            store.delete_temp(staged)

    for doc in created:
        try:
            process_document.delay(str(doc.id))
        except Exception:  # noqa: BLE001 - broker outage: doc stays queued; reprocessing tools arrive in Plan 4
            logger.exception("Failed to enqueue document %s", doc.id)
    for doc in created:
        db.refresh(doc)

    payload = UploadResponse(
        documents=[_summary_for_doc(db, doc) for doc in created],
        # A duplicate response returns the existing document, marked with duplicate_of=self
        # so clients can tell the upload hit an already-ingested file.
        duplicates=[
            _summary_for_doc(db, doc).model_copy(update={"duplicate_of": doc.id})
            for doc in duplicates
        ],
    )
    status_code = 202 if created else 200
    return JSONResponse(status_code=status_code, content=payload.model_dump(mode="json"))


@router.get("/documents", response_model=DocumentList)
def list_documents(
    db: Session = Depends(get_db),
    status: Annotated[str | None, Query()] = None,
    needs_review: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentList:
    filters = []
    if status:
        filters.append(Document.status == status)
    if needs_review is not None:
        filters.append(Document.needs_review.is_(needs_review))

    count_stmt = select(func.count()).select_from(Document)
    rows_stmt = (
        select(Document, InvoiceRecord)
        .outerjoin(
            InvoiceRecord,
            (InvoiceRecord.document_id == Document.id) & (InvoiceRecord.record_index == 0),
        )
        .order_by(Document.created_at.desc(), Document.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if filters:
        count_stmt = count_stmt.where(*filters)
        rows_stmt = rows_stmt.where(*filters)
    total = db.scalar(count_stmt) or 0
    rows = db.execute(rows_stmt).all()
    items = [_summary(doc, record) for doc, record in rows]
    return DocumentList(items=items, total=int(total), limit=limit, offset=offset)


@router.get("/documents/{document_id}", response_model=DocumentDetail)
def get_document(document_id: uuid.UUID, db: Session = Depends(get_db)) -> DocumentDetail:
    doc = _get_doc_or_404(db, document_id)
    base = _summary_for_doc(db, doc)
    version_row = db.scalars(
        select(ExtractionVersion).where(
            ExtractionVersion.document_id == doc.id, ExtractionVersion.is_current.is_(True)
        )
    ).first()
    extraction = None
    if version_row is not None:
        extraction = ExtractionOut(
            version=version_row.version,
            origin=version_row.origin,
            provider=version_row.provider,
            model=version_row.model,
            prompt_version=version_row.prompt_version,
            runtime_ms=version_row.runtime_ms,
            data=version_row.data,
            confidence=version_row.confidence,
            evidence=version_row.evidence,
            line_item_confidence=version_row.line_item_confidence,
            warnings=version_row.warnings,
            created_at=version_row.created_at,
        )
    findings = db.scalars(
        select(ValidationFinding)
        .where(ValidationFinding.document_id == doc.id)
        .order_by(ValidationFinding.id)
    ).all()
    return DocumentDetail(
        **base.model_dump(),
        extraction=extraction,
        findings=[FindingOut.model_validate(finding) for finding in findings],
    )


@router.get("/documents/{document_id}/status", response_model=StatusOut)
def get_document_status(document_id: uuid.UUID, db: Session = Depends(get_db)) -> StatusOut:
    doc = _get_doc_or_404(db, document_id)
    return StatusOut(
        id=doc.id,
        status=doc.status,
        stage=doc.stage,
        progress=doc.progress,
        needs_review=doc.needs_review,
        review_status=doc.review_status,
        error_code=doc.error_code,
        error_message=doc.error_message,
        updated_at=doc.updated_at,
    )


@router.get("/documents/{document_id}/file")
def get_document_file(document_id: uuid.UUID, db: Session = Depends(get_db)) -> FileResponse:
    doc = _get_doc_or_404(db, document_id)
    path = get_blob_store().resolve(doc.storage_path)
    if not path.is_file():
        raise ApiError(410, "BLOB_MISSING", "Stored file is no longer available")
    return FileResponse(
        path, media_type=doc.mime_type or "application/pdf", filename=doc.original_filename
    )
