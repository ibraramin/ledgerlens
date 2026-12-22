"""PDF parsing via PyMuPDF: page text (reconstructed lines), blocks with normalized
bboxes, page metadata, selective-OCR flags, caps/encryption detection, capped-DPI page
rendering and table-extraction hooks (PyMuPDF find_tables, pdfplumber fallback).
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pymupdf

from ..config import Settings, get_settings
from .content import Block, DocumentContent, PageContent
from .errors import PipelineError

logger = logging.getLogger(__name__)

# Words further apart than this (PDF points) are separated by a space run wide enough
# for column-aware regexes (tables, label ... value rows).
_COLUMN_GAP_PT = 10.0


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.perf_counter() > deadline:
        raise PipelineError("TIMEOUT", "Document processing exceeded the configured timeout")


def _reconstruct_lines(page: Any) -> list[str]:
    """Group words into visual lines by y position and rebuild gap-aware text."""
    raw_words = page.get_text("words")
    words: list[tuple[float, float, float, float, str]] = [
        (float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4]))
        for w in raw_words
        if str(w[4]).strip()
    ]
    words.sort(key=lambda t: (t[1], t[0]))
    rows: list[list[tuple[float, float, float, float, str]]] = []
    for word in words:
        if rows and abs(word[1] - rows[-1][0][1]) <= 3.0:
            rows[-1].append(word)
        else:
            rows.append([word])

    lines: list[str] = []
    for row in rows:
        row.sort(key=lambda t: t[0])
        parts: list[str] = [row[0][4]]
        prev_x1 = row[0][2]
        for x0, _y0, x1, _y1, text in row[1:]:
            gap = x0 - prev_x1
            if gap > _COLUMN_GAP_PT:
                parts.append(" " * min(16, 2 + int(gap / 8)))
            else:
                parts.append(" ")
            parts.append(text)
            prev_x1 = x1
        lines.append("".join(parts))
    return lines


def extract_pdf_pages(
    path: Path | str,
    *,
    settings: Settings | None = None,
    on_page: Callable[[int, int], None] | None = None,
    deadline: float | None = None,
) -> DocumentContent:
    """Extract digital text + blocks for every page and flag pages that need OCR."""
    settings = settings or get_settings()
    try:
        doc = pymupdf.open(str(path))
    except Exception as exc:
        logger.debug("Could not open PDF %s: %s", path, exc)
        raise PipelineError("UNREADABLE_PDF", "Could not open PDF file") from exc

    try:
        if doc.needs_pass:
            raise PipelineError("ENCRYPTED_PDF", "PDF is password protected")
        if getattr(doc, "is_repaired", False):
            raise PipelineError("UNREADABLE_PDF", "PDF is truncated or damaged (needed repair)")
        page_count = int(doc.page_count)
        if page_count == 0:
            raise PipelineError("UNREADABLE_PDF", "PDF has no pages")
        if page_count > settings.max_pdf_pages:
            raise PipelineError(
                "FILE_TOO_LARGE",
                f"PDF has {page_count} pages; maximum is {settings.max_pdf_pages}",
            )

        pages: list[PageContent] = []
        for index in range(page_count):
            _check_deadline(deadline)
            page = doc.load_page(index)
            width = float(page.rect.width) or 1.0
            height = float(page.rect.height) or 1.0
            text = "\n".join(_reconstruct_lines(page))

            blocks: list[Block] = []
            for raw_block in page.get_text("blocks"):
                x0, y0, x1, y1, btext, _bno, btype = raw_block[:7]
                if int(btype) != 0:
                    continue
                block_text = str(btext).strip()
                if not block_text:
                    continue
                blocks.append(
                    Block(
                        text=block_text,
                        bbox=[
                            round(float(x0) / width, 4),
                            round(float(y0) / height, 4),
                            round(float(x1) / width, 4),
                            round(float(y1) / height, 4),
                        ],
                    )
                )
            stripped = text.strip()
            needs_ocr = len(stripped) < settings.ocr_min_text_chars
            pages.append(
                PageContent(
                    page_no=index + 1,
                    width=width,
                    height=height,
                    text=text,
                    blocks=blocks,
                    source="text_layer",
                    quality={"needs_ocr": needs_ocr, "text_chars": len(stripped)},
                )
            )
            if on_page is not None:
                on_page(index + 1, page_count)
        return DocumentContent(
            page_count=page_count,
            pages=pages,
            kind="pdf",
            has_text_layer=any(not page.quality.get("needs_ocr", False) for page in pages),
            metadata={"pdf_pages": page_count},
        )
    except PipelineError:
        raise
    except Exception as exc:
        logger.debug("Could not read PDF pages from %s: %s", path, exc)
        raise PipelineError("UNREADABLE_PDF", "Could not read PDF pages") from exc
    finally:
        doc.close()


def render_pdf_pages(
    path: Path | str,
    page_nos: list[int],
    *,
    dpi: int = 150,
    max_pixels: int = 20_000_000,
    deadline: float | None = None,
) -> dict[int, tuple[bytes, int, int]]:
    """Render 1-based PDF pages to PNG bytes at a capped DPI (pixel-budget aware)."""
    if not page_nos:
        return {}
    try:
        doc = pymupdf.open(str(path))
    except Exception as exc:
        logger.debug("Could not open PDF %s for rendering: %s", path, exc)
        raise PipelineError("UNREADABLE_PDF", "Could not open PDF file") from exc
    try:
        if doc.needs_pass:
            raise PipelineError("ENCRYPTED_PDF", "PDF is password protected")
        rendered: dict[int, tuple[bytes, int, int]] = {}
        for page_no in page_nos:
            _check_deadline(deadline)
            page = doc.load_page(page_no - 1)
            width_pt = float(page.rect.width) or 1.0
            height_pt = float(page.rect.height) or 1.0
            scale = float(dpi) / 72.0
            if width_pt * height_pt * scale * scale > max_pixels:
                # Small safety margin so integer pixel rounding stays inside the budget.
                scale = math.sqrt(max_pixels / (width_pt * height_pt)) * 0.995
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            rendered[page_no] = (pixmap.tobytes("png"), int(pixmap.width), int(pixmap.height))
        return rendered
    except PipelineError:
        raise
    except Exception as exc:
        logger.debug("Could not render PDF page from %s: %s", path, exc)
        raise PipelineError("UNREADABLE_PDF", "Could not render PDF page") from exc
    finally:
        doc.close()


def extract_page_tables(path: Path | str) -> list[dict[str, Any]]:
    """Table-extraction hook for Plan 3.

    Primary: PyMuPDF ``find_tables``; fallback: pdfplumber. Returns
    ``[{"page": 1, "bbox": [x0,y0,x1,y1] normalized | None, "rows": [[cell, ...]]}]``.
    """
    tables: list[dict[str, Any]] = []
    pymupdf_error: Exception | None = None
    try:
        doc = pymupdf.open(str(path))
        try:
            for index in range(doc.page_count):
                page = doc.load_page(index)
                width = float(page.rect.width) or 1.0
                height = float(page.rect.height) or 1.0
                finder = page.find_tables()
                for table in getattr(finder, "tables", []):
                    rows = [
                        [None if cell is None else str(cell) for cell in row]
                        for row in table.extract()
                    ]
                    bbox = list(table.bbox)
                    tables.append(
                        {
                            "page": index + 1,
                            "bbox": [
                                round(bbox[0] / width, 4),
                                round(bbox[1] / height, 4),
                                round(bbox[2] / width, 4),
                                round(bbox[3] / height, 4),
                            ],
                            "rows": rows,
                        }
                    )
        finally:
            doc.close()
    except Exception as exc:  # noqa: BLE001 - fall back to pdfplumber
        pymupdf_error = exc
        tables = []

    if tables or pymupdf_error is None:
        return tables

    try:
        import pdfplumber
    except Exception:  # pragma: no cover - optional fallback unavailable
        return []

    try:
        with pdfplumber.open(str(path)) as pdf:
            for page_index, page in enumerate(pdf.pages, start=1):
                for raw_table in page.extract_tables() or []:
                    rows = [
                        [None if cell is None else str(cell) for cell in row]
                        for row in raw_table
                    ]
                    tables.append({"page": page_index, "bbox": None, "rows": rows})
    except Exception:  # noqa: BLE001 - table extraction is best effort
        return tables
    return tables
