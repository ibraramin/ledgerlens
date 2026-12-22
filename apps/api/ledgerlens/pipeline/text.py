"""PDF text extraction via PyMuPDF: page text (reconstructed lines), blocks with
normalized bboxes (for evidence), and per-page metadata. Scanned/OCR path arrives in Plan 2."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf

from .errors import PipelineError

# Words further apart than this (PDF points) are separated by a space run wide enough
# for column-aware regexes (tables, label ... value rows).
_COLUMN_GAP_PT = 10.0


@dataclass
class Block:
    text: str
    bbox: list[float]  # normalized [x0, y0, x1, y1]


@dataclass
class PageContent:
    page_no: int
    width: float
    height: float
    text: str
    blocks: list[Block] = field(default_factory=list)


@dataclass
class PdfContent:
    page_count: int
    pages: list[PageContent]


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


def extract_pdf_pages(path: Path) -> PdfContent:
    try:
        doc = pymupdf.open(str(path))
    except Exception as exc:
        raise PipelineError("UNREADABLE_PDF", f"Could not open PDF: {exc}") from exc

    try:
        if doc.needs_pass:
            raise PipelineError("ENCRYPTED_PDF", "PDF is password protected")
        if doc.page_count == 0:
            raise PipelineError("UNREADABLE_PDF", "PDF has no pages")

        pages: list[PageContent] = []
        for index in range(doc.page_count):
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
            pages.append(
                PageContent(
                    page_no=index + 1,
                    width=width,
                    height=height,
                    text=text,
                    blocks=blocks,
                )
            )
        return PdfContent(page_count=doc.page_count, pages=pages)
    finally:
        doc.close()
