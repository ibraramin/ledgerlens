"""Pipeline orchestration: parse (PDF/image/spreadsheet + OCR) → extract envelopes."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from ..ai.ocr import OcrPageCache, OcrPageInput, run_ocr_pages
from ..config import Settings
from ..formats import format_for_extension
from .classify import classify_document
from .content import Block, DocumentContent, PageContent
from .deterministic import extract_invoice_v0
from .errors import PipelineError
from .images import load_image_pages
from .pdf import extract_pdf_pages, render_pdf_pages
from .tabular import extract_tabular, parse_tabular


def check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.perf_counter() > deadline:
        raise PipelineError("TIMEOUT", "Document processing exceeded the configured timeout")


def _blocks_from_ocr(result: dict[str, Any]) -> list[Block]:
    return [
        Block(text=str(block["text"]), bbox=list(block["bbox"]), conf=block.get("conf"))
        for block in result.get("blocks", [])
    ]


def _mean_quality(pages: list[PageContent]) -> float | None:
    scores = [
        float(page.quality["score"])
        for page in pages
        if page.source == "ocr" and isinstance(page.quality.get("score"), (int, float))
    ]
    return round(sum(scores) / len(scores), 4) if scores else None


def _parse_pdf(
    path: Path,
    settings: Settings,
    cache: OcrPageCache | None,
    deadline: float | None,
) -> DocumentContent:
    content = extract_pdf_pages(path, settings=settings)
    check_deadline(deadline)
    ocr_page_nos = [page.page_no for page in content.pages if page.quality.get("needs_ocr")]
    if ocr_page_nos:
        rendered = render_pdf_pages(
            path,
            ocr_page_nos,
            dpi=settings.ocr_render_dpi,
            max_pixels=settings.ocr_max_render_pixels,
        )
        inputs = [
            OcrPageInput(
                page_no=page_no,
                png_bytes=rendered[page_no][0],
                width=rendered[page_no][1],
                height=rendered[page_no][2],
                dpi=float(settings.ocr_render_dpi),
            )
            for page_no in ocr_page_nos
        ]
        results = run_ocr_pages(inputs, settings=settings, cache=cache, deadline=deadline)
        by_no = {page.page_no: page for page in content.pages}
        for page_no in ocr_page_nos:
            page = by_no[page_no]
            result = results[page_no]
            text_layer_chars = int(page.quality.get("text_chars", 0))
            page.text = result["text"]
            page.blocks = _blocks_from_ocr(result)
            page.source = "ocr"
            page.mean_conf = result["mean_conf"]
            page.quality = {
                **result["quality"],
                "text_layer_chars": text_layer_chars,
                "needs_ocr": True,
            }
            page.char_count = len(page.text)
    check_deadline(deadline)
    content.has_text_layer = any(
        page.source == "text_layer" and page.text.strip() for page in content.pages
    )
    ocr_pages = [page for page in content.pages if page.source == "ocr"]
    content.ocr_used = bool(ocr_pages)
    content.ocr_pages = len(ocr_pages)
    content.quality_score = _mean_quality(content.pages)
    if not any(page.text.strip() for page in content.pages):
        raise PipelineError("NO_TEXT_FOUND", "No extractable text found in PDF (text layer or OCR)")
    return content


def _parse_image(
    path: Path,
    settings: Settings,
    cache: OcrPageCache | None,
    deadline: float | None,
) -> DocumentContent:
    image_pages, meta = load_image_pages(path, settings)
    check_deadline(deadline)
    inputs = [
        OcrPageInput(
            page_no=page.page_no,
            png_bytes=page.png_bytes,
            width=page.width,
            height=page.height,
            dpi=page.dpi,
        )
        for page in image_pages
    ]
    results = run_ocr_pages(inputs, settings=settings, cache=cache, deadline=deadline)
    check_deadline(deadline)
    pages: list[PageContent] = []
    for page in image_pages:
        result = results[page.page_no]
        pages.append(
            PageContent(
                page_no=page.page_no,
                width=float(page.width),
                height=float(page.height),
                text=result["text"],
                blocks=_blocks_from_ocr(result),
                source="ocr",
                quality=result["quality"],
                mean_conf=result["mean_conf"],
                char_count=len(result["text"]),
            )
        )
    if not any(page.text.strip() for page in pages):
        raise PipelineError("NO_TEXT_FOUND", "No text recognised in image")
    return DocumentContent(
        page_count=len(pages),
        pages=pages,
        kind="image",
        has_text_layer=False,
        ocr_used=True,
        ocr_pages=len(pages),
        quality_score=_mean_quality(pages),
        metadata=meta,
    )


def parse_document(
    path: Path | str,
    extension: str,
    settings: Settings,
    *,
    cache: OcrPageCache | None = None,
    deadline: float | None = None,
) -> DocumentContent:
    """Parse any supported upload into the unified page/sheet content model."""
    check_deadline(deadline)
    ext = extension.lower()
    if not ext.startswith("."):
        ext = f".{ext}"
    kind = format_for_extension(ext)
    if kind is None:
        raise PipelineError("UNSUPPORTED_TYPE", f"Unsupported file type '{ext}'")
    file_path = Path(path)
    if kind == "pdf":
        return _parse_pdf(file_path, settings, cache, deadline)
    if kind == "image":
        return _parse_image(file_path, settings, cache, deadline)
    return parse_tabular(file_path, ext, settings)


def sheet_pages(content: DocumentContent) -> list[PageContent]:
    """Build the page rows (text + quality) persisted for spreadsheet sheets."""
    pages: list[PageContent] = []
    for index, sheet in enumerate(content.sheets, start=1):
        max_cols = max((len(row) for row in sheet.rows), default=0)
        text = "\n".join(
            "\t".join("" if cell is None else str(cell) for cell in row) for row in sheet.rows
        )
        quality: dict[str, Any] = {
            "sheet": sheet.name,
            "row_count": len(sheet.rows),
            "col_count": max_cols,
            "warnings": list(sheet.warnings),
        }
        for key in ("encoding", "delimiter", "merged_cells", "formula_warnings"):
            if key in sheet.metadata:
                quality[key] = sheet.metadata[key]
        pages.append(
            PageContent(
                page_no=index,
                width=float(max_cols),
                height=float(len(sheet.rows)),
                text=text,
                blocks=[],
                source="sheet",
                quality=quality,
                mean_conf=None,
                char_count=len(text),
            )
        )
    return pages


def extract_document(content: DocumentContent, settings: Settings) -> list[dict[str, Any]]:
    """Turn parsed content into one canonical envelope per invoice record."""
    if content.kind == "spreadsheet":
        envelopes = extract_tabular(content, settings)
        doc_type = classify_document(content, envelopes[0]["data"])
        for envelope in envelopes:
            envelope["data"]["document_type"] = doc_type
            if content.warnings:
                merged = list(dict.fromkeys([*envelope.get("warnings", []), *content.warnings]))
                envelope["warnings"] = merged
        return envelopes

    envelope = extract_invoice_v0(content)
    doc_type = classify_document(content, envelope["data"])
    envelope["data"]["document_type"] = doc_type
    return [envelope]
