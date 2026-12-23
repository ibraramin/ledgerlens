from __future__ import annotations

import logging
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import asc, desc, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from ...config import get_settings
from ...db import get_db
from ...errors import ApiError
from ...events import record_event
from ...formats import (
    EXTENSION_FORMAT,
    EXTENSION_MIME,
    SUPPORTED_EXTENSIONS,
    magic_matches,
)
from ...models import Batch, Document, DocumentStatus, InvoiceRecord, Job
from ...pipeline.search_filters import DocumentFilters, document_filter_conditions
from ...pipeline.tasks import process_document
from ...schemas import (
    DocumentDetail,
    DocumentList,
    ErrorEnvelope,
    StatusOut,
    UploadResponse,
)
from ...storage import BLOB_GC_LOCK_KEY, FileTooLarge, StagedFile, get_blob_store
from ..views import build_document_detail
from ..views import summary as _summary
from ..views import summary_for_doc as _summary_for_doc

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["documents"])
MAGIC_HEAD_BYTES = 16


def _now() -> datetime:
    return datetime.now(UTC)


def _get_doc_or_404(db: Session, document_id: uuid.UUID) -> Document:
    doc = db.get(Document, document_id)
    if doc is None:
        raise ApiError(404, "NOT_FOUND", "Document not found")
    return doc


def _sanitize_upload_name(original: str | None) -> tuple[str, str]:
    """Return (display_name <= 255 chars, lowercased extension) preserving the suffix."""
    base = Path((original or "").strip().replace("\\", "/")).name.strip() or "upload.bin"
    ext = Path(base).suffix.lower()
    if len(base) > 255:
        if 0 < len(ext) <= 16:
            base = base[: 255 - len(ext)] + ext
        else:
            base = base[:255]
            ext = Path(base).suffix.lower()
    return base, ext


@router.post("/documents", response_model=UploadResponse, status_code=202)
def upload_documents(
    files: Annotated[
        list[UploadFile],
        File(description="One or more documents: PDF, JPG/PNG/TIFF, XLSX/XLS, CSV"),
    ],
    batch_name: Annotated[
        str | None, Form(description="Optional batch label; documents in this request share it")
    ] = None,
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
    batch_label = (batch_name or "").strip()
    if len(batch_label) > 255:
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            "batch_name must be at most 255 characters",
            details=[{"field": "batch_name", "message": "must be at most 255 characters"}],
        )
    batch: Batch | None = None

    # Phase 1: cheap validation of every filename/extension before any side effects.
    plan: list[tuple[UploadFile, str, str, str]] = []
    supported = ", ".join(SUPPORTED_EXTENSIONS)
    for upload in files:
        raw_name, ext = _sanitize_upload_name(upload.filename)
        if ext not in EXTENSION_FORMAT:
            raise ApiError(
                415,
                "UNSUPPORTED_TYPE",
                f"Unsupported file type '{ext or 'none'}' for '{raw_name}' — "
                f"supported: {supported}",
            )
        plan.append((upload, raw_name, ext, EXTENSION_MIME[ext]))

    store = get_blob_store()
    max_bytes = settings.max_upload_mb * 1024 * 1024
    staged_files: list[StagedFile] = []
    created: list[Document] = []
    duplicates: list[Document] = []

    try:
        # Phase 2: stage every file and validate emptiness + magic bytes BEFORE committing
        # any blob or row, so a later invalid file leaves no orphan blobs in storage.
        staged_plan: list[tuple[StagedFile, str, str, str]] = []
        for upload, raw_name, ext, mime_type in plan:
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
                head = handle.read(MAGIC_HEAD_BYTES)
            if not magic_matches(ext, head):
                raise ApiError(
                    415,
                    "MAGIC_MISMATCH",
                    f"'{raw_name}' content does not match extension '{ext}'",
                )
            staged_plan.append((staged, raw_name, ext, mime_type))

        # Phase 3: dedupe, commit blobs and persist rows. The transaction-level advisory
        # lock serialises this against the orphan GC (which snapshots references then
        # unlinks); it is released automatically when the transaction commits/rolls back.
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": BLOB_GC_LOCK_KEY})
        for staged, raw_name, ext, mime_type in staged_plan:
            existing = db.scalars(
                select(Document).where(Document.sha256 == staged.sha256)
            ).first()
            if existing is not None:
                duplicates.append(existing)
                continue

            if batch_label and batch is None:
                batch = db.scalars(
                    select(Batch)
                    .where(Batch.name == batch_label)
                    .order_by(Batch.created_at.desc(), Batch.id.desc())
                ).first()
                if batch is None:
                    batch = Batch(name=batch_label, source="upload", created_by="user")
                    db.add(batch)
                    db.flush()
            rel_path = store.commit(staged, ext)
            doc = Document(
                sha256=staged.sha256,
                filename=raw_name,
                original_filename=raw_name,
                extension=ext,
                mime_type=mime_type,
                size_bytes=staged.size_bytes,
                storage_path=rel_path,
                batch_id=batch.id if batch is not None else None,
                uploaded_by="user",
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


# Alias the display join so filter EXISTS subqueries (which reference the base
# InvoiceRecord table) never auto-correlate against the enclosing join.
_ListRecord = aliased(InvoiceRecord)
_SORT_COLUMNS: dict[str, Any] = {
    "created_at": Document.created_at,
    "updated_at": Document.updated_at,
    "total": _ListRecord.total,
    "supplier_name": _ListRecord.supplier_name,
    "invoice_date": _ListRecord.invoice_date,
    "status": Document.status,
    "filename": Document.filename,
}


@router.get(
    "/documents",
    response_model=DocumentList,
    summary="List documents with FR-5 filters, sorting and pagination",
)
def list_documents(
    db: Session = Depends(get_db),
    doc_type: Annotated[str | None, Query()] = None,
    status: Annotated[str | None, Query()] = None,
    needs_review: Annotated[bool | None, Query()] = None,
    supplier: Annotated[str | None, Query()] = None,
    currency: Annotated[str | None, Query()] = None,
    invoice_date_from: Annotated[date | None, Query()] = None,
    invoice_date_to: Annotated[date | None, Query()] = None,
    total_min: Annotated[Decimal | None, Query()] = None,
    total_max: Annotated[Decimal | None, Query()] = None,
    created_from: Annotated[date | None, Query()] = None,
    created_to: Annotated[date | None, Query()] = None,
    batch_id: Annotated[uuid.UUID | None, Query()] = None,
    validation_rule: Annotated[str | None, Query()] = None,
    has_findings: Annotated[bool | None, Query()] = None,
    sort: Annotated[
        Literal[
            "created_at",
            "updated_at",
            "total",
            "supplier_name",
            "invoice_date",
            "status",
            "filename",
        ],
        Query(description="Sort field", examples=["created_at"]),
    ] = "created_at",
    order: Annotated[
        Literal["asc", "desc"],
        Query(description="Sort direction", examples=["desc"]),
    ] = "desc",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentList:
    filters = DocumentFilters(
        doc_type=doc_type,
        status=status,
        needs_review=needs_review,
        supplier=supplier,
        currency=currency,
        invoice_date_from=invoice_date_from,
        invoice_date_to=invoice_date_to,
        total_min=total_min,
        total_max=total_max,
        created_from=created_from,
        created_to=created_to,
        batch_id=batch_id,
        validation_rule=validation_rule,
        has_findings=has_findings,
    )
    conditions = document_filter_conditions(filters)
    sort_column = _SORT_COLUMNS[sort]
    if order == "asc":
        ordering = (asc(sort_column).nulls_last(), asc(Document.id))
    else:
        ordering = (desc(sort_column).nulls_last(), desc(Document.id))

    count_stmt = select(func.count()).select_from(Document)
    rows_stmt = (
        select(Document, _ListRecord)
        .outerjoin(
            _ListRecord,
            (_ListRecord.document_id == Document.id) & (_ListRecord.record_index == 0),
        )
        .order_by(*ordering)
        .limit(limit)
        .offset(offset)
    )
    if conditions:
        count_stmt = count_stmt.where(*conditions)
        rows_stmt = rows_stmt.where(*conditions)
    total = db.scalar(count_stmt) or 0
    rows = db.execute(rows_stmt).all()
    items = [_summary(doc, record) for doc, record in rows]
    return DocumentList(items=items, total=int(total), limit=limit, offset=offset)


@router.get("/documents/{document_id}", response_model=DocumentDetail)
def get_document(document_id: uuid.UUID, db: Session = Depends(get_db)) -> DocumentDetail:
    doc = _get_doc_or_404(db, document_id)
    return build_document_detail(db, doc)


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


@router.delete(
    "/documents/{document_id}",
    status_code=204,
    response_class=Response,
    summary="Delete a document, its derived rows and stored blob",
    responses={
        404: {"model": ErrorEnvelope, "description": "Document not found"},
        409: {
            "model": ErrorEnvelope,
            "description": "Document is queued or processing; retry after it finishes",
        },
    },
)
def delete_document(document_id: uuid.UUID, db: Session = Depends(get_db)) -> Response:
    doc = _get_doc_or_404(db, document_id)
    if doc.status in (DocumentStatus.QUEUED, DocumentStatus.PROCESSING):
        raise ApiError(
            409,
            "WRONG_STATE",
            f"Document is '{doc.status}'; only completed or failed documents can be deleted",
        )
    storage_path = doc.storage_path
    other_references = int(
        db.scalar(
            select(func.count())
            .select_from(Document)
            .where(Document.storage_path == storage_path, Document.id != doc.id)
        )
        or 0
    )
    # documents.duplicate_of is the only FK to documents without ON DELETE CASCADE.
    db.execute(
        update(Document).where(Document.duplicate_of == doc.id).values(duplicate_of=None)
    )
    db.delete(doc)
    db.commit()
    if other_references == 0:
        try:
            get_blob_store().resolve(storage_path).unlink(missing_ok=True)
        except Exception:  # noqa: BLE001 - best-effort blob cleanup after committed delete
            logger.warning("Failed to remove blob for deleted document %s", document_id)
    return Response(status_code=204)
