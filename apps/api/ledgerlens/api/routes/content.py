"""Document page/text browsing and cached page-image rendering (Plan 4)."""

from __future__ import annotations

import io
import os
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...db import get_db
from ...errors import ApiError
from ...models import Document, DocumentPage
from ...pipeline.errors import PipelineError
from ...pipeline.images import _normalize_frame
from ...pipeline.pdf import render_pdf_pages
from ...schemas import DocumentPagesOut, DocumentTextOut, PageOut, PageTextOut
from ...storage import StorageError, get_blob_store

router = APIRouter(prefix="/api/v1", tags=["documents"])

IMAGE_EXTENSIONS = ("jpg", "jpeg", "png", "tif", "tiff")


def _get_doc(db: Session, document_id: uuid.UUID) -> Document:
    doc = db.get(Document, document_id)
    if doc is None:
        raise ApiError(404, "NOT_FOUND", "Document not found")
    return doc


def _extension(doc: Document) -> str:
    return doc.extension.lower().lstrip(".")


def _has_image_source(doc: Document) -> bool:
    ext = _extension(doc)
    return ext == "pdf" or ext in IMAGE_EXTENSIONS


@router.get(
    "/documents/{document_id}/pages",
    response_model=DocumentPagesOut,
    summary="List extracted/normalized document pages",
)
def list_pages(document_id: uuid.UUID, db: Session = Depends(get_db)) -> DocumentPagesOut:
    doc = _get_doc(db, document_id)
    rows = db.scalars(
        select(DocumentPage)
        .where(DocumentPage.document_id == doc.id)
        .order_by(DocumentPage.page_no)
    ).all()
    image_capable = _has_image_source(doc)
    return DocumentPagesOut(
        document_id=doc.id,
        pages=[
            PageOut(
                page_no=row.page_no,
                width=row.width,
                height=row.height,
                source=row.source,
                char_count=row.char_count,
                mean_conf=row.mean_conf,
                quality=row.quality if isinstance(row.quality, dict) else {},
                blocks_count=len(row.blocks) if isinstance(row.blocks, list) else 0,
                has_image=image_capable and row.source != "sheet",
            )
            for row in rows
        ],
    )


@router.get(
    "/documents/{document_id}/text",
    response_model=DocumentTextOut,
    summary="Return normalized text for every page",
)
def get_document_text(
    document_id: uuid.UUID, db: Session = Depends(get_db)
) -> DocumentTextOut:
    doc = _get_doc(db, document_id)
    rows = db.scalars(
        select(DocumentPage)
        .where(DocumentPage.document_id == doc.id)
        .order_by(DocumentPage.page_no)
    ).all()
    pages = [
        PageTextOut(
            page_no=row.page_no,
            source=row.source,
            text=row.text,
            char_count=row.char_count,
        )
        for row in rows
    ]
    text = "\n\n".join(page.text for page in pages if page.text)
    return DocumentTextOut(
        document_id=doc.id,
        page_count=len(pages),
        char_count=sum(page.char_count for page in pages),
        text=text,
        pages=pages,
    )


def _cache_path(doc: Document, page_no: int, dpi: int) -> Path:
    root = get_blob_store().root / "renders" / doc.sha256[:2] / doc.sha256
    return root / f"page-{page_no}-dpi{dpi}.png"


def _render_image_page(path: Path, page_no: int, settings: object) -> bytes:
    max_pixels = int(getattr(settings, "max_image_pixels", 80_000_000))
    try:
        with Image.open(path) as image:
            frames = int(getattr(image, "n_frames", 1) or 1)
            if page_no < 1 or page_no > frames:
                raise ApiError(404, "PAGE_NOT_FOUND", "Page does not exist")
            image.seek(page_no - 1)
            width, height = image.size
            if width * height > max_pixels:
                raise ApiError(422, "IMAGE_TOO_LARGE", "Page image exceeds the pixel limit")
            frame = ImageOps.exif_transpose(image)
            if frame is None:
                frame = image.copy()
            normalized = _normalize_frame(frame)
            buffer = io.BytesIO()
            normalized.save(buffer, format="PNG")
            return buffer.getvalue()
    except ApiError:
        raise
    except (UnidentifiedImageError, OSError) as exc:
        raise ApiError(422, "RENDER_FAILED", "Could not render page image") from exc


@router.get(
    "/documents/{document_id}/pages/{page_no}/image",
    summary="Rendered page image (PNG, cached on disk)",
    response_class=Response,
)
def get_page_image(
    document_id: uuid.UUID,
    page_no: int,
    db: Session = Depends(get_db),
    dpi: Annotated[int | None, Query(ge=36, le=300)] = None,
) -> Response:
    settings = get_settings()
    doc = _get_doc(db, document_id)
    if page_no < 1:
        raise ApiError(404, "PAGE_NOT_FOUND", "Page does not exist")
    page = db.scalars(
        select(DocumentPage).where(
            DocumentPage.document_id == doc.id, DocumentPage.page_no == page_no
        )
    ).first()
    if page is None:
        raise ApiError(404, "PAGE_NOT_FOUND", "Page does not exist")
    if not _has_image_source(doc) or page.source == "sheet":
        raise ApiError(
            409, "UNSUPPORTED_DOCUMENT", "Page images are not available for spreadsheets"
        )
    effective_dpi = min(
        max(dpi or settings.page_image_default_dpi, 36), settings.page_image_max_dpi
    )
    cache_path = _cache_path(doc, page_no, effective_dpi)
    if cache_path.is_file():
        return Response(
            content=cache_path.read_bytes(),
            media_type="image/png",
            headers={"Cache-Control": "private, max-age=3600", "X-Render-Cache": "hit"},
        )
    try:
        blob_path = get_blob_store().resolve(doc.storage_path)
    except StorageError as exc:
        raise ApiError(410, "BLOB_MISSING", "Stored file is no longer available") from exc
    if not blob_path.is_file():
        raise ApiError(410, "BLOB_MISSING", "Stored file is no longer available")
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if _extension(doc) == "pdf":
            rendered = render_pdf_pages(
                blob_path,
                [page_no],
                dpi=effective_dpi,
                max_pixels=settings.ocr_max_render_pixels,
            )
            item = rendered.get(page_no)
            if item is None:
                raise ApiError(404, "PAGE_NOT_FOUND", "Page does not exist")
            png_bytes = item[0]
        else:
            png_bytes = _render_image_page(blob_path, page_no, settings)
    except PipelineError as exc:
        raise ApiError(
            422, exc.code, "Could not render page image"
        ) from exc
    temp_path = cache_path.with_suffix(f".{uuid.uuid4().hex}.tmp")
    try:
        temp_path.write_bytes(png_bytes)
        os.replace(temp_path, cache_path)
    finally:
        temp_path.unlink(missing_ok=True)
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=3600", "X-Render-Cache": "miss"},
    )


__all__ = ["router"]
