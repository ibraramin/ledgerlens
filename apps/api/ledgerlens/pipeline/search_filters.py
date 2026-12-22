"""Shared document-filter SQL builder (FR-5 filters used by /search and /export)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import ColumnElement, exists, func, select
from sqlalchemy.orm import Session

from ..models import Document, InvoiceRecord, ValidationFinding
from .dedupe import normalize_key


@dataclass(frozen=True)
class DocumentFilters:
    doc_type: str | None = None
    status: str | None = None
    needs_review: bool | None = None
    supplier: str | None = None
    currency: str | None = None
    invoice_date_from: date | None = None
    invoice_date_to: date | None = None
    total_min: Decimal | None = None
    total_max: Decimal | None = None
    created_from: date | None = None
    created_to: date | None = None
    batch_id: uuid.UUID | None = None
    validation_rule: str | None = None
    has_findings: bool | None = None


def _day_start(value: date) -> datetime:
    return datetime.combine(value, time.min, tzinfo=UTC)


def document_filter_conditions(filters: DocumentFilters) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if filters.doc_type:
        conditions.append(Document.doc_type == filters.doc_type)
    if filters.status:
        conditions.append(Document.status == filters.status)
    if filters.needs_review is not None:
        conditions.append(Document.needs_review.is_(filters.needs_review))
    if filters.batch_id is not None:
        conditions.append(Document.batch_id == filters.batch_id)
    if filters.created_from is not None:
        conditions.append(Document.created_at >= _day_start(filters.created_from))
    if filters.created_to is not None:
        conditions.append(
            Document.created_at < _day_start(filters.created_to + timedelta(days=1))
        )

    record_conditions: list[ColumnElement[bool]] = []
    if filters.supplier:
        norm = normalize_key(filters.supplier)
        if norm:
            record_conditions.append(
                InvoiceRecord.supplier_name_norm.like(f"%{norm}%")
            )
    if filters.currency:
        record_conditions.append(
            func.upper(InvoiceRecord.currency) == filters.currency.strip().upper()
        )
    if filters.invoice_date_from is not None:
        record_conditions.append(
            InvoiceRecord.invoice_date >= filters.invoice_date_from
        )
    if filters.invoice_date_to is not None:
        record_conditions.append(InvoiceRecord.invoice_date <= filters.invoice_date_to)
    if filters.total_min is not None:
        record_conditions.append(InvoiceRecord.total >= filters.total_min)
    if filters.total_max is not None:
        record_conditions.append(InvoiceRecord.total <= filters.total_max)
    if record_conditions:
        conditions.append(
            exists(
                select(1).where(
                    InvoiceRecord.document_id == Document.id, *record_conditions
                )
            )
        )

    if filters.has_findings is not None:
        open_findings = exists(
            select(1).where(
                ValidationFinding.document_id == Document.id,
                ValidationFinding.status == "open",
            )
        )
        conditions.append(open_findings if filters.has_findings else ~open_findings)
    if filters.validation_rule:
        conditions.append(
            exists(
                select(1).where(
                    ValidationFinding.document_id == Document.id,
                    ValidationFinding.status == "open",
                    ValidationFinding.rule_code == filters.validation_rule,
                )
            )
        )
    return conditions


def document_query_conditions(
    session: Session, filters: DocumentFilters
) -> list[ColumnElement[bool]]:
    """Compatibility wrapper so callers can build conditions with a session in hand."""
    del session
    return document_filter_conditions(filters)


__all__ = [
    "DocumentFilters",
    "document_filter_conditions",
    "document_query_conditions",
]
