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
from ...formats import (
    EXTENSION_FORMAT,
    EXTENSION_MIME,
    SUPPORTED_EXTENSIONS,
    magic_matches,
)
from ...models import Document, ExtractionVersion, InvoiceRecord, Job, ValidationFinding
from ...pipeline.tasks import process_document
from ...schemas import (
    DocumentDetail,
    DocumentList,
    DocumentSummary,
    ExtractionOut,
    FindingOut,
    RecordOut,
    StatusOut,
    UploadResponse,
)
from ...storage import FileTooLarge, StagedFile, get_blob_store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["documents"])
MAGIC_HEAD_BYTES = 16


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

        # Phase 3: dedupe, commit blobs and persist rows.
        for staged, raw_name, ext, mime_type in staged_plan:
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
                mime_type=mime_type,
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


def _extraction_out(version_row: ExtractionVersion) -> ExtractionOut:
    return ExtractionOut(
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


@router.get("/documents/{document_id}", response_model=DocumentDetail)
def get_document(document_id: uuid.UUID, db: Session = Depends(get_db)) -> DocumentDetail:
    doc = _get_doc_or_404(db, document_id)
    base = _summary_for_doc(db, doc)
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
        findings_by_record.setdefault(finding.record_index, []).append(
            FindingOut.model_validate(finding)
        )

    record_outs: list[RecordOut] = []
    for record in records:
        version_row = versions_by_id.get(record.extraction_version_id)
        if version_row is None and current_versions:
            index = min(record.record_index, len(current_versions) - 1)
            version_row = current_versions[index]
        record_outs.append(
            RecordOut(
                record_index=record.record_index,
                extraction=_extraction_out(version_row) if version_row is not None else None,
                findings=findings_by_record.get(record.record_index, []),
            )
        )
    if not record_outs and current_versions:
        record_outs.append(
            RecordOut(
                record_index=0,
                extraction=_extraction_out(current_versions[0]),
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
