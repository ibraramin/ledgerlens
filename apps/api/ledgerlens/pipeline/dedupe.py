"""Near-duplicate detection helpers (FR-1.7): perceptual image hash + fuzzy invoice key.

Implemented in Plan 2 as document flags (``documents.is_near_duplicate``); Plan 3's validation
registry turns the same signals into ``POSSIBLE_DUPLICATE`` / ``DUPLICATE_INVOICE`` findings.
"""

from __future__ import annotations

import io
from decimal import Decimal, InvalidOperation
from typing import Any

from PIL import Image

PHASH_VERSION = "dhash-v1"
DEFAULT_MAX_HAMMING = 8
ABS_TOL = Decimal("0.02")
REL_TOL = Decimal("0.001")


def perceptual_hash(png_bytes: bytes) -> str | None:
    """64-bit difference hash (dHash) of a page image, prefixed with the algorithm version."""
    try:
        with Image.open(io.BytesIO(png_bytes)) as image:
            gray = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
            pixels = gray.tobytes()
    except Exception:  # noqa: BLE001 - hashing is best effort
        return None
    bits = 0
    for row in range(8):
        offset = row * 9
        for col in range(8):
            if pixels[offset + col] > pixels[offset + col + 1]:
                bits |= 1 << (63 - (row * 8 + col))
    return f"{PHASH_VERSION}:{bits:016x}"


def hamming_distance(hash_a: str, hash_b: str) -> int:
    def _bits(value: str) -> int:
        payload = value.split(":", 1)[-1]
        try:
            return int(payload, 16)
        except ValueError:
            return 0

    return bin(_bits(hash_a) ^ _bits(hash_b)).count("1")


def is_similar_hash(
    hash_a: str | None, hash_b: str | None, max_distance: int = DEFAULT_MAX_HAMMING
) -> bool:
    if not hash_a or not hash_b:
        return False
    if hash_a.split(":", 1)[0] != hash_b.split(":", 1)[0]:
        return False  # different hash algorithms are not comparable
    return hamming_distance(hash_a, hash_b) <= max_distance


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def fuzzy_invoice_match(record: dict[str, Any], existing: dict[str, Any]) -> bool:
    """Return True when ``existing`` is a near duplicate of ``record``.

    Two deterministic fuzzy keys (both require the same normalized supplier):
    - same normalized invoice number (duplicate invoice across documents), or
    - same invoice date and total within tolerance (possible duplicate; 0.02 abs / 0.1% rel).
    """
    supplier = record.get("supplier_name_norm")
    if not supplier or supplier != existing.get("supplier_name_norm"):
        return False
    number = record.get("invoice_number_norm")
    other_number = existing.get("invoice_number_norm")
    if number and other_number and number == other_number:
        return True
    record_date = record.get("invoice_date")
    other_date = existing.get("invoice_date")
    total = _decimal(record.get("total"))
    other_total = _decimal(existing.get("total"))
    if (
        record_date
        and other_date
        and record_date == other_date
        and total is not None
        and other_total is not None
    ):
        tolerance = max(ABS_TOL, abs(other_total) * REL_TOL)
        if abs(total - other_total) <= tolerance:
            return True
    return False


__all__ = [
    "DEFAULT_MAX_HAMMING",
    "PHASH_VERSION",
    "fuzzy_invoice_match",
    "hamming_distance",
    "is_similar_hash",
    "perceptual_hash",
]
