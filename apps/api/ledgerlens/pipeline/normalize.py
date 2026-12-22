"""Shared value normalizers for deterministic + LLM extraction tiers.

Dates normalize to ISO-8601 strings, currencies to ISO-4217 codes, money to 2-dp floats
(JSON numbers per spec §7) and quantities to 4-dp floats.
"""

from __future__ import annotations

import math
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

CURRENCY_CODES = [
    "USD", "EUR", "GBP", "INR", "BDT", "CAD", "AUD", "JPY", "CNY", "CHF", "SGD",
    "AED", "SAR", "PKR", "NPR", "LKR", "MYR", "ZAR", "BRL", "MXN", "NZD", "SEK",
    "NOK", "DKK", "PLN",
]
CURRENCY_SYMBOLS = {
    "US$": "USD", "CA$": "CAD", "AU$": "AUD", "€": "EUR", "£": "GBP",
    "₹": "INR", "৳": "BDT", "¥": "JPY", "$": "USD",
}
DATE_FORMATS = [
    "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%m/%d/%Y", "%m/%d/%y", "%d/%m/%Y", "%d/%m/%y",
    "%B %d, %Y", "%B %d %Y", "%b %d, %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y",
    "%d %b, %Y", "%d.%m.%Y", "%d-%m-%Y", "%d-%b-%Y", "%d-%b-%y",
]


def parse_date(value: Any) -> str | None:
    """Parse a date string into ISO-8601 (YYYY-MM-DD) or return None."""
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.replace("\u00a0", " ").split()).strip(" .,;")
    if not cleaned:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def to_decimal(raw: Any) -> Decimal | None:
    """Parse a numeric/currency-ish value into a finite Decimal, else None."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, Decimal):
        return raw if raw.is_finite() else None
    if isinstance(raw, (int, float)):
        if isinstance(raw, float) and not math.isfinite(raw):
            return None
        try:
            return Decimal(str(raw))
        except InvalidOperation:
            return None
    if not isinstance(raw, str):
        return None
    cleaned = re.sub(r"[^0-9.\-]", "", raw)
    if not cleaned or cleaned in {"-", ".", "-."}:
        return None
    try:
        dec = Decimal(cleaned)
    except InvalidOperation:
        return None
    return dec if dec.is_finite() else None


_MAX_MAGNITUDE = Decimal("1e12")


def _quantize_bounded(dec: Decimal | None, places: str) -> float | None:
    """Bound magnitude before quantize (huge exponents would raise InvalidOperation)."""
    if dec is None or abs(dec) > _MAX_MAGNITUDE:
        return None
    try:
        quantized = dec.quantize(Decimal(places))
    except InvalidOperation:
        return None
    return float(quantized)


def to_money(raw: Any) -> float | None:
    """Money value rounded to 2 decimal places as a JSON number, else None."""
    return _quantize_bounded(to_decimal(raw), "0.01")


def to_quantity(raw: Any) -> float | None:
    """Quantity / unit price / tax rate rounded to 4 decimal places, else None."""
    return _quantize_bounded(to_decimal(raw), "0.0001")
