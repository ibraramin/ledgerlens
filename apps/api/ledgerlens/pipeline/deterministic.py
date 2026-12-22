"""Tier-A deterministic invoice extraction (Plan 1 v0).

Label-anchored regex extraction over reconstructed page lines with confidence and
evidence (page + normalized bbox + snippet). The LLM tier and fusion arrive in Plan 3.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from .text import Block, PdfContent

CURRENCY_CODES = [
    "USD", "EUR", "GBP", "INR", "BDT", "CAD", "AUD", "JPY", "CNY", "CHF", "SGD",
    "AED", "SAR", "PKR", "NPR", "LKR", "MYR", "ZAR", "BRL", "MXN", "NZD", "SEK",
    "NOK", "DKK", "PLN",
]
CURRENCY_SYMBOLS = {
    "US$": "USD", "CA$": "CAD", "AU$": "AUD", "€": "EUR", "£": "GBP",
    "₹": "INR", "৳": "BDT", "¥": "JPY", "$": "USD",
}

_NUM = r"([0-9][0-9,]*\.[0-9]{2})"
_SYM = r"[$€£₹৳¥]?\s?"
_INVOICE_NO_PATTERNS = [
    re.compile(
        r"(?i)\b(?:invoice|inv)\s*(?:no\.?|num(?:ber)?|#)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9/\-]{1,29})"
    ),
    re.compile(r"(?i)\b(?:invoice|inv)\s*[:#]\s*([A-Z0-9][A-Z0-9/\-]{1,29})"),
]
_DATE_VALUE = (
    r"([A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4}"
    r"|\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}"
    r"|\d{4}-\d{2}-\d{2})"
)
_INVOICE_DATE_RE = re.compile(
    rf"(?i)\b(?:invoice\s+date|date\s+of\s+issue|issue\s+date)\b\s*[:\-]?\s*{_DATE_VALUE}"
)
_ANY_DATE_RE = re.compile(_DATE_VALUE)
_CUSTOMER_RE = re.compile(
    r"(?i)^\s*(?:bill(?:ed)?\s+to|sold\s+to|customer|buyer|client)\s*[:\-]\s*([^\n]+?)\s*$",
    re.M,
)
_SUPPLIER_LABEL_RE = re.compile(
    r"(?i)^\s*(?:bill(?:ed)?\s+from|supplier|seller|vendor|from)\s*[:\-]\s*([^\n]+?)\s*$",
    re.M,
)
_TITLE_RE = re.compile(r"(?i)(?:tax\s+)?(?:invoice|receipt|bill)")
_SUBTOTAL_RE = re.compile(
    rf"(?i)\b(?:sub[\s\-]?total|net\s+(?:amount|total))\b[^\n]{{0,30}}?{_SYM}{_NUM}"
)
_TAX_RE = re.compile(rf"(?i)\b(?:tax|vat|gst|sales\s+tax)\b[^\n]{{0,30}}?{_SYM}{_NUM}")
_TOTAL_RES = [
    re.compile(
        rf"(?i)\b(?:grand\s+total|total\s+due|amount\s+due|balance\s+due|invoice\s+total)\b"
        rf"[^\n]{{0,30}}?{_SYM}{_NUM}"
    ),
    re.compile(rf"(?i)(?<!sub)\btotal\b[^\n]{{0,30}}?{_SYM}{_NUM}"),
]
_LINE_ITEM_RE = re.compile(
    r"(?m)^\s*(?P<desc>[A-Za-z][^\n]*?)\s{2,}(?P<qty>\d{1,6}(?:\.\d+)?)\s{2,}"
    r"(?P<unit>[$€£₹৳¥]?\s?[0-9][0-9,]*\.\d{2})\s{2,}"
    r"(?P<amount>[$€£₹৳¥]?\s?[0-9][0-9,]*\.\d{2})\s*$"
)
_LINE_ITEM_SKIP_RE = re.compile(
    r"(?i)\b(?:sub[\s\-]?total|tax|vat|gst|total|balance|amount\s+due)\b"
)
_DATE_FORMATS = [
    "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%m/%d/%y", "%d/%m/%Y", "%d/%m/%y",
    "%B %d, %Y", "%B %d %Y", "%b %d, %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y",
    "%d %b, %Y", "%d.%m.%Y", "%d-%m-%Y",
]


def parse_date(value: str) -> str | None:
    cleaned = " ".join(value.replace("\u00a0", " ").split())
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _to_decimal(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    cleaned = re.sub(r"[^0-9.\-]", "", raw)
    if not cleaned:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def _to_float(raw: str | None) -> float | None:
    dec = _to_decimal(raw)
    if dec is None:
        return None
    return float(dec.quantize(Decimal("0.01")))


def _detect_currency(text: str) -> str | None:
    explicit = re.search(r"(?i)\bcurrency\s*[:\-]?\s*([A-Z]{3})\b", text)
    if explicit:
        return explicit.group(1).upper()
    for code in CURRENCY_CODES:
        if re.search(rf"(?i)\b{code}\b", text):
            return code
    for symbol, code in CURRENCY_SYMBOLS.items():
        if symbol in text:
            return code
    return None


def _evidence(
    pages_blocks: list[tuple[int, list[Block]]], *needles: str
) -> list[dict[str, Any]]:
    for needle in needles:
        normalized = " ".join(needle.split()).lower()
        if not normalized:
            continue
        for page_no, blocks in pages_blocks:
            for block in blocks:
                haystack = " ".join(block.text.split()).lower()
                if normalized in haystack:
                    return [
                        {
                            "page": page_no,
                            "bbox": block.bbox,
                            "snippet": " ".join(block.text.split())[:160],
                            "source": "text_layer",
                        }
                    ]
    return []


def extract_invoice_v0(content: PdfContent) -> dict[str, Any]:
    full_text = "\n".join(page.text for page in content.pages)
    pages_blocks = [(page.page_no, page.blocks) for page in content.pages]
    evidence: dict[str, Any] = {}
    confidence: dict[str, float] = {}

    # --- invoice number -----------------------------------------------------
    invoice_number: str | None = None
    for pattern in _INVOICE_NO_PATTERNS:
        match = pattern.search(full_text)
        if match:
            invoice_number = match.group(1).strip().rstrip(".,;")
            break
    confidence["invoice_number"] = 0.9 if invoice_number else 0.0
    if invoice_number:
        evidence["invoice_number"] = _evidence(pages_blocks, invoice_number)

    # --- date ---------------------------------------------------------------
    invoice_date: str | None = None
    match = _INVOICE_DATE_RE.search(full_text) or _ANY_DATE_RE.search(full_text)
    if match:
        invoice_date = parse_date(match.group(1))
    confidence["invoice_date"] = 0.9 if invoice_date else 0.0
    if invoice_date:
        date_snippet = match.group(1) if match else invoice_date
        evidence["invoice_date"] = _evidence(pages_blocks, date_snippet)

    # --- supplier -----------------------------------------------------------
    supplier_name: str | None = None
    supplier_conf = 0.0
    match = _SUPPLIER_LABEL_RE.search(full_text)
    if match:
        supplier_name = match.group(1).strip()
        supplier_conf = 0.9
    else:
        lines = [line.strip() for line in full_text.splitlines() if line.strip()]
        title_idx = next(
            (i for i, line in enumerate(lines[:10]) if _TITLE_RE.fullmatch(line)), None
        )
        if title_idx is not None and title_idx > 0:
            supplier_name = lines[0]
            supplier_conf = 0.75
        elif title_idx is not None and title_idx + 1 < len(lines):
            supplier_name = lines[title_idx + 1]
            supplier_conf = 0.65
        elif lines:
            supplier_name = lines[0]
            supplier_conf = 0.5
    confidence["supplier_name"] = supplier_conf
    if supplier_name:
        evidence["supplier_name"] = _evidence(pages_blocks, supplier_name)

    # --- customer -----------------------------------------------------------
    customer_name: str | None = None
    match = _CUSTOMER_RE.search(full_text)
    if match:
        customer_name = match.group(1).strip()
    confidence["customer_name"] = 0.85 if customer_name else 0.0
    if customer_name:
        evidence["customer_name"] = _evidence(pages_blocks, customer_name)

    # --- amounts ------------------------------------------------------------
    def _first_amount(pattern: re.Pattern[str]) -> tuple[float | None, str | None]:
        m = pattern.search(full_text)
        if not m:
            return None, None
        return _to_float(m.group(1)), m.group(1)

    subtotal, subtotal_raw = _first_amount(_SUBTOTAL_RE)
    tax, tax_raw = _first_amount(_TAX_RE)
    total: float | None = None
    total_raw: str | None = None
    for pattern in _TOTAL_RES:
        total, total_raw = _first_amount(pattern)
        if total is not None:
            break

    for key, value, raw in (
        ("subtotal", subtotal, subtotal_raw),
        ("tax", tax, tax_raw),
        ("total", total, total_raw),
    ):
        confidence[key] = 0.9 if value is not None else 0.0
        if value is not None and raw:
            evidence[key] = _evidence(pages_blocks, raw)

    # --- currency -----------------------------------------------------------
    currency = _detect_currency(full_text)
    confidence["currency"] = 0.9 if currency else 0.0
    if currency:
        evidence["currency"] = _evidence(pages_blocks, f"currency: {currency}".replace(": ", ":"))

    # --- line items ---------------------------------------------------------
    line_items: list[dict[str, Any]] = []
    line_item_confidence: list[dict[str, float]] = []
    for m in _LINE_ITEM_RE.finditer(full_text):
        description = m.group("desc").strip()
        if _LINE_ITEM_SKIP_RE.search(description):
            continue
        quantity = _to_float(m.group("qty"))
        unit_price = _to_float(m.group("unit"))
        amount = _to_float(m.group("amount"))
        if quantity is None or amount is None:
            continue
        line_no = len(line_items) + 1
        line_items.append(
            {
                "line_no": line_no,
                "description": description,
                "quantity": quantity,
                "unit_price": unit_price,
                "tax_rate": None,
                "amount": amount,
            }
        )
        line_item_confidence.append(
            {"description": 0.85, "quantity": 0.85, "unit_price": 0.85, "amount": 0.9}
        )
        evidence[f"line_items.{line_no - 1}.amount"] = _evidence(
            pages_blocks, m.group("amount"), description
        )
    confidence["line_items"] = 0.85 if line_items else 0.0

    data: dict[str, Any] = {
        "document_type": "invoice",
        "invoice_number": invoice_number,
        "invoice_date": invoice_date,
        "due_date": None,
        "supplier_name": supplier_name,
        "supplier_address": None,
        "supplier_tax_id": None,
        "customer_name": customer_name,
        "customer_address": None,
        "currency": currency,
        "subtotal": subtotal,
        "tax": tax,
        "total": total,
        "line_items": line_items,
    }

    present = [v for k, v in confidence.items() if v > 0]
    overall = round(sum(present) / len(present), 3) if present else 0.0
    confidence["overall"] = overall

    return {
        "data": data,
        "confidence": confidence,
        "evidence": evidence,
        "line_item_confidence": line_item_confidence,
        "warnings": [],
    }
