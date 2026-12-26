"""Tier-A deterministic invoice extraction (Plan 3 v1).

Label-anchored regex extraction over reconstructed page lines with confidence and
evidence (page + normalized bbox + snippet + source). Every field is populated **only**
from an explicit label/pattern match — unrecognised values stay ``null`` (never invented).

v1 upgrades over v0: due date, tax id, section addresses, more label variants, ``@``
line-item rows, amount-only receipt rows, optional per-row tax %, totals-in-words
cross-check (confidence adjustment + warning) and richer evidence lookup.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from ..config import Settings
from .normalize import (
    CURRENCY_CODES,
    CURRENCY_SYMBOLS,
    parse_date,
    to_decimal,
)
from .text import Block, DocumentContent

__all__ = [
    "CURRENCY_CODES",
    "CURRENCY_SYMBOLS",
    "extract_invoice_deterministic",
    "extract_invoice_v0",
    "parse_date",
    "words_to_number",
]

_INVOICE_NO_CHARS = r"[A-Z0-9][A-Z0-9_/\-]{1,29}"
_INVOICE_NO_PATTERNS = [
    re.compile(
        rf"(?i)\b(?:invoice|inv)\s*(?:no\.?|num(?:ber)?|#)\s*[:#\-]?\s*({_INVOICE_NO_CHARS})"
    ),
    re.compile(rf"(?i)\b(?:invoice|inv)\s*[:#]\s*({_INVOICE_NO_CHARS})"),
    re.compile(
        rf"(?i)\b(?:bill|document|doc|receipt)\s*(?:no\.?|num(?:ber)?|#)\s*[:#\-]?\s*"
        rf"({_INVOICE_NO_CHARS})"
    ),
]
_NUM = r"([0-9][0-9,]*\.[0-9]{2})"
_SYM = r"[$€£₹৳¥]?\s?"
_DATE_VALUE = (
    r"([A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4}"
    r"|\d{1,2}\s+[A-Za-z]{3,9}\.?,?\s+\d{4}"
    r"|\d{1,2}-[A-Za-z]{3,9}-\d{2,4}"
    r"|\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}"
    r"|\d{4}[/.\-]\d{1,2}[/.\-]\d{1,2})"
)
_INVOICE_DATE_RE = re.compile(
    rf"(?i)\b(?:invoice\s+date|date\s+of\s+issue|issue\s+date|bill\s+date|date\s+billed)\b"
    rf"\s*[:\-]?\s*{_DATE_VALUE}"
)
_DUE_DATE_RE = re.compile(
    rf"(?i)\b(?:due\s+date|payment\s+due(?:\s+date)?|due\s+on|pay\s+by)\b\s*[:\-]?\s*{_DATE_VALUE}"
)
_CUSTOMER_RE = re.compile(
    r"(?i)^\s*(?:bill(?:ed)?\s+to|sold\s+to|invoice\s+to|customer|buyer|client)\s*[:\-]\s*([^\n]+?)\s*$",
    re.M,
)
_SUPPLIER_LABEL_RE = re.compile(
    r"(?i)^\s*(?:bill(?:ed)?\s+from|supplier|seller|vendor|issued\s+by|issuer|from)\s*[:\-]\s*([^\n]+?)\s*$",
    re.M,
)
_SUPPLIER_TAX_ID_RE = re.compile(
    r"(?i)\b(?:supplier\s+)?(?:tax\s+id(?:entification)?"
    r"(?:\s*(?:no\.?|number))?|vat\s*(?:no\.?|number|reg(?:istration)?(?:\s*no\.?)?)|"
    r"gstin|abn|ein|tin)\b"
    r"\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-]{4,19})\b"
)
_ADDRESS_LABEL_RE = re.compile(
    r"(?i)^\s*(?:(?P<who>supplier|customer|bill\s+to|bill\s+from|ship\s+to)\s+)?"
    r"address\s*[:\-]\s*(?P<addr>[^\n]+?)\s*$",
    re.M,
)
_ADDRESS_HINT_RE = re.compile(
    r"(?i)(?:\d|street|\bst\.?\b|road|\brd\b|avenue|\bave\b|lane|\bln\b|blvd|boulevard|"
    r"suite|floor|building|bldg|city|zip|postal|\b\d{5,}\b)"
)
_LABEL_LINE_RE = re.compile(
    r"(?i)^\s*(?:invoice|inv|bill|tax|vat|gst|subtotal|sub[\s\-]?total|total|amount|date|due|"
    r"customer|supplier|from|to|ship|po\b|purchase|terms|payment|currency|address|phone|tel|"
    r"email|fax|website|bank|iban|swift|account)\b"
)
_SUBTOTAL_RE = re.compile(
    rf"(?i)\b(?:sub[\s\-]*total|net\s+(?:amount|total)|total\s+before\s+tax|"
    rf"taxable\s+amount)\b[^\n]{{0,30}}?{_SYM}{_NUM}"
)
_TAX_RE = re.compile(
    rf"(?i)\b(?:tax|vat|gst|sales\s+tax|hst|pst|iva|mwst)\b[^\n]{{0,30}}?{_SYM}{_NUM}"
)
_TOTAL_STRONG_RE = re.compile(
    rf"(?i)\b(?:grand\s+total|total\s+due|amount\s+due|balance\s+due|invoice\s+total|"
    rf"total\s+amount|amount\s+payable|net\s+payable|total\s+payable)\b"
    rf"[^\n]{{0,30}}?{_SYM}{_NUM}"
)
_TOTAL_GENERIC_RE = re.compile(rf"(?i)\btotal\b[^\n]{{0,30}}?{_SYM}{_NUM}")
_SUBLABEL_PREFIX_RE = re.compile(r"(?i)\b(?:sub[\s\-]*|net\s+)\s*$")
_TOTALS_WORDS_RE = re.compile(
    r"(?i)\b(?:total\s+(?:amount\s+)?in\s+words|amount\s+in\s+words|in\s+words)\b\s*[:\-]?\s*([^\n]{3,120})"
)
_LINE_ITEM_RE = re.compile(
    r"(?m)^\s*(?P<desc>[A-Za-z][^\n]*?)\s{2,}(?P<qty>\d{1,6}(?:\.\d+)?)\s{2,}"
    r"(?:@\s*)?(?P<unit>[$€£₹৳¥]?\s?[0-9][0-9,]*\.\d{2})\s{2,}"
    r"(?P<amount>[$€£₹৳¥]?\s?[0-9][0-9,]*\.\d{2})"
    r"(?:\s{2,}(?P<tax>\d{1,2}(?:\.\d+)?)\s*%)?\s*$"
)
_LINE_ITEM_AMOUNT_ONLY_RE = re.compile(
    r"(?m)^\s*(?P<desc>[A-Za-z][^\n]{2,}?)\s{2,}(?P<amount>[$€£₹৳¥]?\s?[0-9][0-9,]*\.\d{2})\s*$"
)
_LINE_ITEM_SKIP_RE = re.compile(
    r"(?i)\b(?:sub[\s\-]?total|tax|vat|gst|hst|total|balance|amount\s+due|discount|shipping|"
    r"freight|paid|change|cash|card|rounding|amount\s+payable|in\s+words)\b"
)
_MAX_LINE_ITEMS = 500

_WORD_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19,
}
_WORD_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}
_WORD_SCALES = {"hundred": 100, "thousand": 1000, "million": 1_000_000}
_WORD_IGNORE = {
    "and", "only", "dollars", "dollar", "usd", "cents", "cent", "euros", "euro", "eur",
    "pounds", "pound", "gbp", "rupees", "rupee", "inr", "taka", "bdt", "the", "of",
}


def _parse_int_words(tokens: list[str]) -> int | None:
    """Parse integer number words (units, tens, hundred, thousand, million)."""
    total = 0
    current = 0
    seen = False
    for token in tokens:
        if token.isdigit():
            current += int(token)
            seen = True
        elif token in _WORD_UNITS:
            current += _WORD_UNITS[token]
            seen = True
        elif token in _WORD_TENS:
            current += _WORD_TENS[token]
            seen = True
        elif token in _WORD_SCALES:
            scale = _WORD_SCALES[token]
            seen = True
            if scale == 100:
                current = max(current, 1) * scale
            else:
                total += max(current, 1) * scale
                current = 0
    return total + current if seen else None


def _strip_cents_clause(lowered: str) -> tuple[str, int]:
    """Remove a ``<number words> cents`` clause; return (remaining text, cents)."""
    tokens = lowered.split()
    cents_idx = next(
        (i for i, tok in enumerate(tokens) if tok.strip(".,;:") in ("cent", "cents")), None
    )
    if cents_idx is None:
        return lowered, 0
    start = cents_idx - 1
    numeric: list[str] = []
    while start >= 0:
        tok = tokens[start].strip(".,;:")
        if tok.isdigit() or tok in _WORD_UNITS or tok in _WORD_TENS or tok in _WORD_SCALES:
            numeric.insert(0, tok)
            start -= 1
        else:
            break
    value = _parse_int_words(numeric) if numeric else None
    if value is None or not 0 <= value < 100:
        # Not a numeric cents clause; drop just the word so parsing continues.
        del tokens[cents_idx]
        return " ".join(tokens), 0
    del tokens[start + 1 : cents_idx + 1]
    return " ".join(tokens), value


def words_to_number(text: str) -> Decimal | None:
    """Parse an English amount-in-words phrase (e.g. "One Hundred Fifteen and 00/100")."""
    lowered = text.lower().replace("-", " ").replace(",", " ")
    cents = 0
    frac = re.search(r"(\d{1,2})\s*/\s*100", lowered)
    if frac:
        cents = int(frac.group(1))
        lowered = lowered[: frac.start()] + " " + lowered[frac.end() :]
    else:
        lowered, cents = _strip_cents_clause(lowered)

    total = 0
    current = 0
    seen = False
    for raw_token in lowered.split():
        token = raw_token.strip(".,;:")
        if not token or token in _WORD_IGNORE:
            continue
        if token in _WORD_UNITS:
            current += _WORD_UNITS[token]
            seen = True
        elif token in _WORD_TENS:
            current += _WORD_TENS[token]
            seen = True
        elif token in _WORD_SCALES:
            scale = _WORD_SCALES[token]
            seen = True
            if scale == 100:
                current = max(current, 1) * scale
            else:
                total += max(current, 1) * scale
                current = 0
        elif token.isdigit():
            # Mixed numerals (e.g. "115.00") — treat as the whole amount.
            dec = to_decimal(token)
            if dec is not None:
                return dec + (Decimal(cents) / Decimal(100))
        else:
            # Unknown word after numbers: stop parsing (avoid swallowing footer text).
            if seen:
                break
    if not seen:
        return None
    value = Decimal(total + current) + (Decimal(cents) / Decimal(100))
    return value if value > 0 else None


def _to_float(raw: str | None) -> float | None:
    dec = to_decimal(raw)
    if dec is None:
        return None
    return float(dec.quantize(Decimal("0.01")))


def _to_quantity(raw: str | None) -> float | None:
    dec = to_decimal(raw)
    if dec is None:
        return None
    return float(dec.quantize(Decimal("0.0001")))


def _detect_currency(text: str) -> tuple[str | None, str | None]:
    """Return (currency_code, evidence needle)."""
    explicit = re.search(r"(?i)\bcurrency\s*[:\-]?\s*([A-Z]{3})\b", text)
    if explicit and explicit.group(1).upper() in CURRENCY_CODES:
        return explicit.group(1).upper(), explicit.group(0)
    for code in CURRENCY_CODES:
        # Case-sensitive: ISO codes are uppercase; lowercase English words such as
        # "all", "try", "top" or "pen" must not be mistaken for currency codes.
        if re.search(rf"\b{code}\b", text):
            return code, code
    for symbol, code in CURRENCY_SYMBOLS.items():
        if symbol in text:
            return code, symbol
    return None, None


def _evidence(
    pages_blocks: list[tuple[int, str, list[Block]]],
    *needles: str,
    max_items: int = 2,
    max_blocks: int = 12,
) -> list[dict[str, Any]]:
    """Resolve evidence blocks containing any needle (in priority order)."""
    results: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()
    scanned = 0
    for needle in needles:
        normalized = " ".join((needle or "").split()).lower()
        if not normalized:
            continue
        for page_no, source, blocks in pages_blocks:
            for block in blocks:
                scanned += 1
                if scanned > 20000:
                    return results
                haystack = " ".join(block.text.split()).lower()
                if normalized in haystack:
                    key = (page_no, haystack)
                    if key in seen:
                        continue
                    seen.add(key)
                    results.append(
                        {
                            "page": page_no,
                            "bbox": block.bbox,
                            "snippet": " ".join(block.text.split())[:160],
                            "source": source,
                        }
                    )
                    if len(results) >= max_items:
                        return results
    return results


def _section_address(
    full_text: str,
    label_match: re.Match[str] | None,
    page_blocks: list[tuple[int, str, list[Block]]],
) -> tuple[str | None, list[dict[str, Any]]]:
    """Return the address-like line directly under a Bill From/To label, if present."""
    if label_match is None:
        return None, []
    lines = full_text.splitlines()
    try:
        start = full_text[: label_match.start()].count("\n")
    except ValueError:
        return None, []
    for offset in range(1, 4):
        index = start + offset
        if index >= len(lines):
            break
        candidate = " ".join(lines[index].split()).strip()
        if not candidate:
            continue
        if _LABEL_LINE_RE.match(candidate):
            break
        if 4 <= len(candidate) <= 120 and _ADDRESS_HINT_RE.search(candidate):
            return candidate, _evidence(page_blocks, candidate)
        break
    return None, []


def _line_items(
    full_text: str,
    page_blocks: list[tuple[int, str, list[Block]]],
) -> tuple[list[dict[str, Any]], list[dict[str, float]], dict[str, Any]]:
    """Extract line items from table rows and amount-only rows in source order."""
    raw_entries: list[dict[str, Any]] = []
    matched_lines: set[int] = set()
    line_offsets = [0]
    for line in full_text.splitlines(keepends=True):
        line_offsets.append(line_offsets[-1] + len(line))

    def _line_index(offset: int) -> int:
        lo, hi = 0, len(line_offsets) - 2
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if line_offsets[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        return lo

    for match in _LINE_ITEM_RE.finditer(full_text):
        description = " ".join(match.group("desc").split())
        if not description or _LINE_ITEM_SKIP_RE.search(description):
            continue
        quantity = _to_quantity(match.group("qty"))
        unit_price = _to_float(match.group("unit"))
        amount = _to_float(match.group("amount"))
        if quantity is None or amount is None:
            continue
        tax_raw = match.group("tax")
        tax_rate = _to_quantity(tax_raw) if tax_raw is not None else None
        conf = {"description": 0.85, "quantity": 0.85, "unit_price": 0.85, "amount": 0.9}
        conf["tax_rate"] = 0.85 if tax_rate is not None else 0.0
        raw_entries.append(
            {
                "offset": match.start(),
                "item": {
                    "description": description,
                    "quantity": quantity,
                    "unit_price": unit_price,
                    "tax_rate": tax_rate,
                    "amount": amount,
                },
                "confidence": conf,
                "amount_raw": match.group("amount"),
                "description": description,
            }
        )
        matched_lines.add(_line_index(match.start()))

    for match in _LINE_ITEM_AMOUNT_ONLY_RE.finditer(full_text):
        line_idx = _line_index(match.start())
        if line_idx in matched_lines:
            continue
        description = " ".join(match.group("desc").split())
        if not description or _LINE_ITEM_SKIP_RE.search(description):
            continue
        amount = _to_float(match.group("amount"))
        if amount is None:
            continue
        raw_entries.append(
            {
                "offset": match.start(),
                "item": {
                    "description": description,
                    "quantity": None,
                    "unit_price": None,
                    "tax_rate": None,
                    "amount": amount,
                },
                "confidence": {
                    "description": 0.75,
                    "quantity": 0.0,
                    "unit_price": 0.0,
                    "amount": 0.8,
                    "tax_rate": 0.0,
                },
                "amount_raw": match.group("amount"),
                "description": description,
            }
        )
        matched_lines.add(line_idx)

    raw_entries.sort(key=lambda entry: entry["offset"])
    items: list[dict[str, Any]] = []
    confidences: list[dict[str, float]] = []
    evidence: dict[str, Any] = {}
    for entry in raw_entries[:_MAX_LINE_ITEMS]:
        line_no = len(items) + 1
        items.append({"line_no": line_no, **entry["item"]})
        confidences.append(entry["confidence"])
        resolved = _evidence(page_blocks, entry["amount_raw"], entry["description"])
        if resolved:
            evidence[f"line_items.{line_no - 1}.amount"] = resolved
    return items, confidences, evidence


def extract_invoice_deterministic(
    content: DocumentContent, settings: Settings | None = None
) -> dict[str, Any]:
    del settings  # thresholds are not needed for deterministic extraction itself
    full_text = "\n".join(page.text for page in content.pages)
    page_blocks = [
        (page.page_no, page.source or "text_layer", page.blocks) for page in content.pages
    ]
    evidence: dict[str, Any] = {}
    confidence: dict[str, float] = {}
    warnings: list[str] = []

    # --- invoice number -----------------------------------------------------
    invoice_number: str | None = None
    for pattern in _INVOICE_NO_PATTERNS:
        match = pattern.search(full_text)
        if match:
            invoice_number = match.group(1).strip().rstrip(".,;")
            break
    confidence["invoice_number"] = 0.9 if invoice_number else 0.0
    if invoice_number:
        evidence["invoice_number"] = _evidence(page_blocks, invoice_number)

    # --- dates (label-anchored only; never guess from an arbitrary date) ----
    invoice_date: str | None = None
    date_match = _INVOICE_DATE_RE.search(full_text)
    if date_match:
        invoice_date = parse_date(date_match.group(1))
    confidence["invoice_date"] = 0.9 if invoice_date else 0.0
    if invoice_date and date_match:
        evidence["invoice_date"] = _evidence(page_blocks, date_match.group(1))

    due_date: str | None = None
    due_match = _DUE_DATE_RE.search(full_text)
    if due_match:
        due_date = parse_date(due_match.group(1))
    confidence["due_date"] = 0.9 if due_date else 0.0
    if due_date and due_match:
        evidence["due_date"] = _evidence(page_blocks, due_match.group(1))

    # --- supplier / customer (explicit labels only) --------------------------
    supplier_name: str | None = None
    supplier_match = _SUPPLIER_LABEL_RE.search(full_text)
    if supplier_match:
        supplier_name = supplier_match.group(1).strip()
    confidence["supplier_name"] = 0.9 if supplier_name else 0.0
    if supplier_name:
        evidence["supplier_name"] = _evidence(page_blocks, supplier_name)

    customer_name: str | None = None
    customer_match = _CUSTOMER_RE.search(full_text)
    if customer_match:
        customer_name = customer_match.group(1).strip()
    confidence["customer_name"] = 0.85 if customer_name else 0.0
    if customer_name:
        evidence["customer_name"] = _evidence(page_blocks, customer_name)

    # --- addresses (line under the label, or explicit "<who> address" line) --
    supplier_address: str | None = None
    customer_address: str | None = None
    supplier_addr_confidence = 0.0
    customer_addr_confidence = 0.0
    explicit_addr = _ADDRESS_LABEL_RE.search(full_text)
    if explicit_addr:
        who = (explicit_addr.group("who") or "").lower()
        address = explicit_addr.group("addr").strip()
        if address:
            if "to" in who or who == "customer":
                customer_address = address
                customer_addr_confidence = 0.88
                evidence["customer_address"] = _evidence(page_blocks, address)
            else:
                supplier_address = address
                supplier_addr_confidence = 0.88
                evidence["supplier_address"] = _evidence(page_blocks, address)
    if supplier_address is None:
        supplier_address, addr_ev = _section_address(full_text, supplier_match, page_blocks)
        if supplier_address:
            supplier_addr_confidence = 0.65
            evidence["supplier_address"] = addr_ev
    if customer_address is None:
        customer_address, addr_ev = _section_address(full_text, customer_match, page_blocks)
        if customer_address:
            customer_addr_confidence = 0.65
            evidence["customer_address"] = addr_ev
    confidence["supplier_address"] = supplier_addr_confidence
    confidence["customer_address"] = customer_addr_confidence

    # --- supplier tax id ------------------------------------------------------
    supplier_tax_id: str | None = None
    tax_id_match = _SUPPLIER_TAX_ID_RE.search(full_text)
    if tax_id_match:
        supplier_tax_id = tax_id_match.group(1).strip().rstrip(".,;")
    confidence["supplier_tax_id"] = 0.85 if supplier_tax_id else 0.0
    if supplier_tax_id:
        evidence["supplier_tax_id"] = _evidence(page_blocks, supplier_tax_id)

    # --- amounts --------------------------------------------------------------
    def _first_amount(pattern: re.Pattern[str]) -> tuple[float | None, str | None]:
        m = pattern.search(full_text)
        if not m:
            return None, None
        return _to_float(m.group(1)), m.group(1)

    subtotal, subtotal_raw = _first_amount(_SUBTOTAL_RE)
    tax, tax_raw = _first_amount(_TAX_RE)

    def _first_total() -> tuple[float | None, str | None]:
        strong: tuple[float | None, str | None] | None = None
        generic: tuple[float | None, str | None] | None = None
        for line in full_text.splitlines():
            strong_match = _TOTAL_STRONG_RE.search(line)
            if strong_match is not None:
                value = _to_float(strong_match.group(1))
                if value is not None:
                    return value, strong_match.group(1)
            if generic is None:
                generic_match = _TOTAL_GENERIC_RE.search(line)
                if generic_match is not None and not _SUBLABEL_PREFIX_RE.search(
                    line[: generic_match.start()]
                ):
                    value = _to_float(generic_match.group(1))
                    if value is not None:
                        generic = (value, generic_match.group(1))
        if strong is not None:
            return strong
        return generic if generic is not None else (None, None)

    total, total_raw = _first_total()

    for key, value, raw in (
        ("subtotal", subtotal, subtotal_raw),
        ("tax", tax, tax_raw),
        ("total", total, total_raw),
    ):
        confidence[key] = 0.9 if value is not None else 0.0
        if value is not None and raw:
            raw_evidence = _evidence(page_blocks, raw)
            if raw_evidence:
                evidence[key] = raw_evidence

    # --- totals in words cross-check (confidence adjustment + warning) --------
    words_match = _TOTALS_WORDS_RE.search(full_text)
    if words_match and total is not None:
        words_value = words_to_number(words_match.group(1))
        if words_value is not None:
            diff = abs(words_value - Decimal(str(total)))
            tol = max(Decimal("0.02"), abs(Decimal(str(total))) * Decimal("0.001"))
            if diff <= tol:
                confidence["total"] = round(min(0.97, confidence["total"] + 0.05), 3)
            else:
                confidence["total"] = round(confidence["total"] * 0.8, 3)
                warnings.append(
                    f"totals_in_words_mismatch: words={words_value:.2f} total={total:.2f}"
                )

    # --- currency -------------------------------------------------------------
    currency, currency_needle = _detect_currency(full_text)
    confidence["currency"] = 0.9 if currency else 0.0
    if currency and currency_needle:
        evidence["currency"] = _evidence(page_blocks, currency_needle)

    # --- line items -----------------------------------------------------------
    line_items, line_item_confidence, line_evidence = _line_items(full_text, page_blocks)
    evidence.update(line_evidence)
    confidence["line_items"] = 0.85 if line_items else 0.0

    data: dict[str, Any] = {
        "document_type": "invoice",
        "invoice_number": invoice_number,
        "invoice_date": invoice_date,
        "due_date": due_date,
        "supplier_name": supplier_name,
        "supplier_address": supplier_address,
        "supplier_tax_id": supplier_tax_id,
        "customer_name": customer_name,
        "customer_address": customer_address,
        "currency": currency,
        "subtotal": subtotal,
        "tax": tax,
        "total": total,
        "line_items": line_items,
    }

    present = [v for k, v in confidence.items() if v > 0]
    overall = round(sum(present) / len(present), 3) if present else 0.0
    confidence["overall"] = overall
    evidence = {key: value for key, value in evidence.items() if value}

    return {
        "data": data,
        "confidence": confidence,
        "evidence": evidence,
        "line_item_confidence": line_item_confidence,
        "warnings": warnings,
    }


def extract_invoice_v0(content: DocumentContent) -> dict[str, Any]:
    """Backwards-compatible entry point used by Plan 1 tests."""
    return extract_invoice_deterministic(content)
