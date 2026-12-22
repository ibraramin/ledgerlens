"""Document-type classification: invoice | receipt | spreadsheet_invoice | other | unknown.

Deterministic signal heuristics. Ambiguous ("unknown") classifications are refined by the
Tier-B LLM in ``pipeline/fuse.py`` (Plan 3); clear "other" signals stay deterministic.
"""

from __future__ import annotations

import re
from typing import Any

from .content import DocumentContent

_STRONG_INVOICE_RE = re.compile(
    r"(?i)\b(?:tax\s+invoice|invoice\s+(?:no|number|#|date)|inv\s*(?:no|#|number)|"
    r"bill\s+(?:from|to)|total\s+due|amount\s+due|invoice\s+total)\b"
)
_WEAK_INVOICE_RE = re.compile(r"(?i)\b(?:invoice|invoicing)\b")
_RECEIPT_RE = re.compile(
    r"(?i)\b(?:receipt|till|thank\s+you\s+for\s+(?:shopping|your\s+purchase)|"
    r"cash\s+tendered|card\s+ending|change\s+due|pos\s+terminal|merchant\s+copy|"
    r"total\s+items)\b"
)
_OTHER_RE = re.compile(
    r"(?i)\b(?:delivery\s+confirmation|delivery\s+slip|packing\s+slip|statement|"
    r"purchase\s+order|quotation|quote|confirmation\s+slip|shipping\s+label|waybill|"
    r"manifest|report)\b"
)
_INVOICE_FIELDS = ("invoice_number", "invoice_date", "supplier_name", "total")


def _content_text(content: DocumentContent) -> str:
    parts = [page.text for page in content.pages if page.text]
    for sheet in content.sheets:
        for row in sheet.rows:
            for cell in row:
                if cell is not None and str(cell).strip():
                    parts.append(str(cell))
    return "\n".join(parts)


def classify_document(content: DocumentContent, data: dict[str, Any] | None = None) -> str:
    text = _content_text(content)
    values = data or {}
    has_fields = any(values.get(name) not in (None, "", []) for name in _INVOICE_FIELDS)
    has_items = bool(values.get("line_items"))

    if content.kind == "spreadsheet":
        invoice_signal = (
            has_fields
            or has_items
            or bool(_STRONG_INVOICE_RE.search(text))
            or bool(_WEAK_INVOICE_RE.search(text))
        )
        if invoice_signal:
            return "spreadsheet_invoice"
        if _RECEIPT_RE.search(text):
            return "receipt"
        if text.strip():
            return "other"
        return "unknown"

    other = bool(_OTHER_RE.search(text))
    if _STRONG_INVOICE_RE.search(text) or (_WEAK_INVOICE_RE.search(text) and not other):
        return "invoice"
    if _RECEIPT_RE.search(text):
        return "receipt"
    if other:
        return "other"
    if has_fields:
        return "invoice"
    return "unknown"


__all__ = ["classify_document"]
