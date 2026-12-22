"""Persistence helpers shared by the pipeline and the correction API."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.orm import Session

from ..models import InvoiceRecord, LineItem
from .dedupe import normalize_key
from .normalize import parse_date

INVOICE_NUMBER_MAX = 128
NAME_MAX = 255
CURRENCY_MAX = 3


def truncate(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    return value[:limit]


def dec_or_none(value: Any, places: str = "0.01") -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return dec.quantize(Decimal(places)) if dec.is_finite() else None


def dec4(value: Any) -> Decimal | None:
    return dec_or_none(value, "0.0001")


def date_or_none(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    iso = parse_date(value)
    if iso is None:
        return None
    try:
        return date.fromisoformat(iso)
    except ValueError:
        return None


def apply_record_fields(
    record: InvoiceRecord,
    data: dict[str, Any],
    confidence: dict[str, Any] | None,
    *,
    version_id: int | None = None,
) -> None:
    """Copy canonical extraction fields onto an ``invoice_records`` row."""
    if version_id is not None:
        record.extraction_version_id = version_id
    raw_number = data.get("invoice_number")
    invoice_number = (
        truncate(raw_number.strip(), INVOICE_NUMBER_MAX)
        if isinstance(raw_number, str) and raw_number.strip()
        else None
    )
    raw_supplier = data.get("supplier_name")
    supplier_name = (
        truncate(raw_supplier.strip(), NAME_MAX)
        if isinstance(raw_supplier, str) and raw_supplier.strip()
        else None
    )
    raw_customer = data.get("customer_name")
    customer_name = (
        truncate(raw_customer.strip(), NAME_MAX)
        if isinstance(raw_customer, str) and raw_customer.strip()
        else None
    )
    raw_currency = data.get("currency")
    currency = (
        truncate(raw_currency.strip().upper(), CURRENCY_MAX)
        if isinstance(raw_currency, str) and raw_currency.strip()
        else None
    )
    raw_items = data.get("line_items")
    items: list[Any] = raw_items if isinstance(raw_items, list) else []
    overall = confidence.get("overall") if isinstance(confidence, dict) else None
    record.invoice_number = invoice_number
    record.invoice_number_norm = truncated_norm(invoice_number, INVOICE_NUMBER_MAX)
    record.invoice_date = date_or_none(data.get("invoice_date"))
    record.due_date = date_or_none(data.get("due_date"))
    record.supplier_name = supplier_name
    record.supplier_name_norm = truncated_norm(supplier_name, NAME_MAX)
    record.customer_name = customer_name
    record.currency = currency
    record.subtotal = dec_or_none(data.get("subtotal"))
    record.tax = dec_or_none(data.get("tax"))
    record.total = dec_or_none(data.get("total"))
    record.line_items_count = len(items)
    try:
        record.confidence_overall = float(overall) if overall is not None else None
    except (TypeError, ValueError):
        record.confidence_overall = None


def truncated_norm(value: str | None, limit: int) -> str | None:
    return truncate(normalize_key(value), limit)


def persist_line_items(
    session: Session,
    document_id: uuid.UUID,
    record_index: int,
    version_id: int,
    data: dict[str, Any],
    line_item_confidence: Any,
) -> None:
    items = data.get("line_items")
    if not isinstance(items, list):
        return
    confidences = line_item_confidence if isinstance(line_item_confidence, list) else []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        confidence = (
            confidences[index]
            if index < len(confidences) and isinstance(confidences[index], dict)
            else None
        )
        description = item.get("description")
        session.add(
            LineItem(
                document_id=document_id,
                record_index=record_index,
                extraction_version_id=version_id,
                line_no=int(item.get("line_no") or index + 1),
                description=str(description)[:2000] if description is not None else None,
                quantity=dec4(item.get("quantity")),
                unit_price=dec4(item.get("unit_price")),
                tax_rate=dec4(item.get("tax_rate")),
                amount=dec_or_none(item.get("amount")),
                confidence=confidence,
            )
        )


def invoice_record_summaries(records: list[InvoiceRecord]) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for record in records:
        summaries.append(
            {
                "supplier_name_norm": record.supplier_name_norm,
                "invoice_number_norm": record.invoice_number_norm,
                "invoice_date": record.invoice_date.isoformat() if record.invoice_date else None,
                "total": record.total,
            }
        )
    return summaries


__all__ = [
    "INVOICE_NUMBER_MAX",
    "NAME_MAX",
    "apply_record_fields",
    "date_or_none",
    "dec4",
    "dec_or_none",
    "invoice_record_summaries",
    "persist_line_items",
    "truncate",
    "truncated_norm",
]
