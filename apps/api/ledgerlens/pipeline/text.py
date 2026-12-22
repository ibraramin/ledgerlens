"""Compatibility shim: Plan 1 imported page/text helpers from ``pipeline.text``.

The implementation now lives in ``pipeline.content`` + ``pipeline.pdf``.
"""

from __future__ import annotations

from .content import Block, DocumentContent, PageContent, PdfContent
from .pdf import extract_pdf_pages, render_pdf_pages

__all__ = [
    "Block",
    "DocumentContent",
    "PageContent",
    "PdfContent",
    "extract_pdf_pages",
    "render_pdf_pages",
]
