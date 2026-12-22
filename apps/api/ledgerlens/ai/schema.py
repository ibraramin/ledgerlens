"""Versioned extraction schema for the Tier-B LLM (prompt v1).

- ``INVOICE_JSON_SCHEMA`` — grammar schema sent as ``response_format`` (llama.cpp JSON
  schema mode): all properties required (strict), nullable counterparts, no extra keys.
- ``canonicalize_llm_output`` — defensive post-validation: type/format re-validation
  (spec §10 "types re-validated"), per-field coercion with None-on-invalid, capped
  sizes, and reference-id sanitization. Invalid values never raise; they become null
  plus a warning (or reject the whole payload when the top-level shape is wrong).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..pipeline.normalize import CURRENCY_CODES, parse_date, to_money, to_quantity

DOCUMENT_TYPES = ["invoice", "receipt", "spreadsheet_invoice", "other", "unknown"]

_STR = {"type": ["string", "null"]}
_NUM = {"type": ["number", "null"]}

LINE_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "description": _STR,
        "quantity": _NUM,
        "unit_price": _NUM,
        "tax_rate": _NUM,
        "amount": _NUM,
    },
    "required": ["description", "quantity", "unit_price", "tax_rate", "amount"],
    "additionalProperties": False,
}

INVOICE_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "data": {
            "type": "object",
            "properties": {
                "document_type": {"type": "string", "enum": DOCUMENT_TYPES},
                "invoice_number": _STR,
                "invoice_date": _STR,
                "due_date": _STR,
                "supplier_name": _STR,
                "supplier_address": _STR,
                "supplier_tax_id": _STR,
                "customer_name": _STR,
                "customer_address": _STR,
                "currency": _STR,
                "subtotal": _NUM,
                "tax": _NUM,
                "total": _NUM,
                "line_items": {"type": "array", "items": LINE_ITEM_SCHEMA},
            },
            "required": [
                "document_type",
                "invoice_number",
                "invoice_date",
                "due_date",
                "supplier_name",
                "supplier_address",
                "supplier_tax_id",
                "customer_name",
                "customer_address",
                "currency",
                "subtotal",
                "tax",
                "total",
                "line_items",
            ],
            "additionalProperties": False,
        },
        "field_refs": {
            "type": "object",
            "additionalProperties": {"type": "array", "items": {"type": "string"}},
        },
        "warnings": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["data", "field_refs", "warnings"],
    "additionalProperties": False,
}

_REF_RE = re.compile(r"^p(\d+):L(\d+)$")
_FIELD_PATHS = [
    "document_type",
    "invoice_number",
    "invoice_date",
    "due_date",
    "supplier_name",
    "supplier_address",
    "supplier_tax_id",
    "customer_name",
    "customer_address",
    "currency",
    "subtotal",
    "tax",
    "total",
]
LINE_ITEM_FIELDS = ["description", "quantity", "unit_price", "tax_rate", "amount"]
_MAX_REFS_PER_FIELD = 5
_MAX_REF_KEYS = 400
_MAX_WARNINGS = 10

_STR_LIMITS = {
    "invoice_number": 128,
    "supplier_name": 255,
    "customer_name": 255,
    "supplier_address": 500,
    "customer_address": 500,
    "supplier_tax_id": 64,
}


@dataclass
class LlmCanonical:
    """Canonicalized Tier-B payload ready for fusion."""

    data: dict[str, Any]
    field_refs: dict[str, list[str]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    rejected_values: int = 0


def _clean_str(value: Any, limit: int) -> str | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.replace("\u00a0", " ").split())
    cleaned = cleaned.strip(" \t\r\n")
    if not cleaned:
        return None
    return cleaned[:limit]


def _parse_refs(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    refs: list[str] = []
    for item in raw:
        if isinstance(item, str):
            ref = item.strip()
            if _REF_RE.match(ref) and ref not in refs:
                refs.append(ref)
        if len(refs) >= _MAX_REFS_PER_FIELD:
            break
    return refs


def canonicalize_llm_output(
    parsed: Any, *, max_line_items: int = 500, max_line_item_len: int = 500
) -> LlmCanonical | None:
    """Re-validate an LLM JSON object. Returns None when the top-level shape is wrong."""
    if not isinstance(parsed, dict):
        return None
    raw_data = parsed.get("data")
    if not isinstance(raw_data, dict):
        return None

    warnings: list[str] = []
    rejected = 0

    def reject(message: str) -> None:
        nonlocal rejected
        rejected += 1
        if len(warnings) < _MAX_WARNINGS:
            warnings.append(message)

    data: dict[str, Any] = {}

    doc_type = raw_data.get("document_type")
    if isinstance(doc_type, str) and doc_type in DOCUMENT_TYPES:
        data["document_type"] = doc_type
    else:
        data["document_type"] = "unknown"
        if doc_type not in (None, ""):
            reject("llm: invalid document_type ignored")

    for name, limit in _STR_LIMITS.items():
        cleaned = _clean_str(raw_data.get(name), limit)
        data[name] = cleaned
        if raw_data.get(name) not in (None, "") and cleaned is None:
            reject(f"llm: {name} was not a valid string")

    for name in ("invoice_date", "due_date"):
        raw_value = raw_data.get(name)
        if raw_value in (None, ""):
            data[name] = None
            continue
        iso = parse_date(raw_value)
        data[name] = iso
        if iso is None:
            reject(f"llm: unparseable {name} ignored")

    currency_raw = raw_data.get("currency")
    if currency_raw in (None, ""):
        data["currency"] = None
    else:
        code = currency_raw.strip().upper() if isinstance(currency_raw, str) else ""
        if code in CURRENCY_CODES:
            data["currency"] = code
        else:
            data["currency"] = None
            reject("llm: invalid currency ignored")

    for name in ("subtotal", "tax", "total"):
        raw_value = raw_data.get(name)
        money = to_money(raw_value)
        data[name] = money
        if raw_value is not None and money is None:
            reject(f"llm: non-numeric {name} ignored")

    raw_items = raw_data.get("line_items")
    items: list[dict[str, Any]] = []
    if raw_items is not None and not isinstance(raw_items, list):
        reject("llm: line_items was not a list")
        raw_items = []
    for raw_item in raw_items or []:
        if len(items) >= max_line_items:
            reject("llm: line_items truncated at cap")
            break
        if not isinstance(raw_item, dict):
            reject("llm: malformed line item ignored")
            continue
        description = _clean_str(raw_item.get("description"), max_line_item_len)
        quantity = to_quantity(raw_item.get("quantity"))
        unit_price = to_quantity(raw_item.get("unit_price"))
        tax_rate = to_quantity(raw_item.get("tax_rate"))
        amount = to_money(raw_item.get("amount"))
        if description is None and amount is None:
            reject("llm: line item without description/amount ignored")
            continue
        items.append(
            {
                "line_no": len(items) + 1,
                "description": description,
                "quantity": quantity,
                "unit_price": unit_price,
                "tax_rate": tax_rate,
                "amount": amount,
            }
        )
    data["line_items"] = items

    # --- evidence reference ids -------------------------------------------------
    raw_refs = parsed.get("field_refs")
    field_refs: dict[str, list[str]] = {}
    if isinstance(raw_refs, dict):
        for key, value in list(raw_refs.items())[:_MAX_REF_KEYS]:
            if not isinstance(key, str) or not key.strip():
                continue
            refs = _parse_refs(value)
            if refs:
                field_refs[key.strip()] = refs
    else:
        reject("llm: field_refs missing or malformed")

    raw_warnings = parsed.get("warnings")
    if isinstance(raw_warnings, list):
        for item in raw_warnings:
            if isinstance(item, str) and item.strip() and len(warnings) < _MAX_WARNINGS:
                warnings.append("llm: " + item.strip()[:200])

    return LlmCanonical(
        data=data, field_refs=field_refs, warnings=warnings, rejected_values=rejected
    )


def field_paths() -> list[str]:
    """Canonical scalar field paths (line item paths are dynamic)."""
    return list(_FIELD_PATHS)


__all__ = [
    "DOCUMENT_TYPES",
    "INVOICE_JSON_SCHEMA",
    "LINE_ITEM_FIELDS",
    "LINE_ITEM_SCHEMA",
    "LlmCanonical",
    "canonicalize_llm_output",
    "field_paths",
]
