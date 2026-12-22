"""Unified content model for parsed documents (pages, OCR blocks, sheets).

Persisted per spec §6 (``document_pages``) with the source that produced each page:
``text_layer`` | ``ocr`` | ``image`` | ``sheet``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Block:
    text: str
    bbox: list[float]  # normalized [x0, y0, x1, y1] in 0-1 page coordinates
    conf: float | None = None


@dataclass
class PageContent:
    page_no: int
    width: float
    height: float
    text: str
    blocks: list[Block] = field(default_factory=list)
    source: str = "text_layer"  # text_layer | ocr | image | sheet
    quality: dict[str, Any] = field(default_factory=dict)
    mean_conf: float | None = None
    char_count: int = 0

    def __post_init__(self) -> None:
        if not self.char_count:
            self.char_count = len(self.text or "")


@dataclass
class Sheet:
    name: str
    rows: list[list[Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class DocumentContent:
    page_count: int
    pages: list[PageContent] = field(default_factory=list)
    kind: str = "pdf"  # pdf | image | spreadsheet
    sheets: list[Sheet] = field(default_factory=list)
    has_text_layer: bool = False
    ocr_used: bool = False
    ocr_pages: int = 0
    quality_score: float | None = None
    sheet_count: int | None = None
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


# Backwards-compatible alias used by the Plan 1 text extractor and tests.
PdfContent = DocumentContent
