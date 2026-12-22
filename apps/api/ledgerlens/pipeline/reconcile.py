"""Cross-document reconciliation engine (Plan 4).

Compares canonical invoice fields (normalized/tolerant/fuzzy) and line-item
multisets between two extraction records. Results are persisted as
``reconciliations`` rows and feeding mismatches into the source document's
``CROSS_DOC_MISMATCH`` validation rule.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..models import (
    Batch,
    Document,
    DocumentStatus,
    ExtractionVersion,
    InvoiceRecord,
    Reconciliation,
)
from .dedupe import normalize_key, supplier_canonical, supplier_names_match, trigram_similarity
from .normalize import parse_date

SPREADSHEET_EXTENSIONS = ("csv", "xls", "xlsx")
TEXT_FIELDS = (
    "invoice_number",
    "invoice_date",
    "due_date",
    "supplier_name",
    "customer_name",
    "currency",
)
NUMERIC_FIELDS = ("subtotal", "tax", "total")
NAME_FIELDS = ("supplier_name", "customer_name")
LINE_ITEM_NUMERIC_FIELDS = ("quantity", "unit_price", "tax_rate", "amount")


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return dec if dec.is_finite() else None


def _display_value(value: Any, field: str) -> str | None:
    if value is None:
        return None
    if field in NUMERIC_FIELDS or field in LINE_ITEM_NUMERIC_FIELDS:
        dec = _to_decimal(value)
        if dec is not None:
            if field in ("quantity", "unit_price", "tax_rate"):
                return f"{dec.quantize(Decimal('0.0001'))}"
            return f"{dec.quantize(Decimal('0.01'))}"
    if field in ("invoice_date", "due_date"):
        parsed = parse_date(value) if isinstance(value, str) else value
        if isinstance(parsed, date):
            return parsed.isoformat()
        if isinstance(value, str):
            return value
    if isinstance(value, str):
        cleaned = " ".join(value.split())
        return cleaned or None
    return str(value)


def _date_value(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        return parse_date(value) or (value.strip() or None)
    return str(value)


def _within(value_a: Any, value_b: Any, settings: Settings) -> bool:
    left = _to_decimal(value_a)
    right = _to_decimal(value_b)
    if left is None or right is None:
        return False
    abs_tol = Decimal(str(settings.validation_abs_tol))
    rel_tol = Decimal(str(settings.validation_rel_tol))
    tolerance = max(abs_tol, max(abs(left), abs(right)) * rel_tol)
    return abs(left - right) <= tolerance


def compare_field(
    field: str, source: Any, target: Any, settings: Settings
) -> dict[str, Any]:
    """Compare one canonical field; returns a JSON-serializable field result."""
    if field in NUMERIC_FIELDS:
        source_dec = _to_decimal(source)
        target_dec = _to_decimal(target)
        source_display = _display_value(source, field)
        target_display = _display_value(target, field)
        if source_dec is None and target_dec is None:
            status, method = "match", "both_missing"
        elif source_dec is None or target_dec is None:
            status, method = "mismatch", "missing"
        elif _within(source_dec, target_dec, settings):
            status, method = "match", "tolerance"
        else:
            status, method = "mismatch", "tolerance"
        return {
            "field": field,
            "source_value": source_display,
            "target_value": target_display,
            "status": status,
            "method": method,
        }

    if field in ("invoice_date", "due_date"):
        source_display = _date_value(source)
        target_display = _date_value(target)
        if source_display is None and target_display is None:
            status, method = "match", "both_missing"
        elif source_display is None or target_display is None:
            status, method = "mismatch", "missing"
        elif source_display == target_display:
            status, method = "match", "exact"
        else:
            status, method = "mismatch", "exact"
        return {
            "field": field,
            "source_value": source_display,
            "target_value": target_display,
            "status": status,
            "method": method,
        }

    if field in NAME_FIELDS:
        source_display = _display_value(source, field)
        target_display = _display_value(target, field)
        threshold = settings.reconciliation_supplier_threshold
        if source_display is None and target_display is None:
            status, method = "match", "both_missing"
        elif source_display is None or target_display is None:
            status, method = "mismatch", "missing"
        elif supplier_names_match(source_display, target_display, threshold=threshold):
            if supplier_canonical(source_display) == supplier_canonical(target_display):
                status, method = "match", "normalized"
            else:
                status, method = "match", "fuzzy"
        else:
            status, method = "mismatch", "fuzzy"
        return {
            "field": field,
            "source_value": source_display,
            "target_value": target_display,
            "status": status,
            "method": method,
        }

    # invoice_number / currency (and anything else): normalized exact comparison.
    source_display = _display_value(source, field)
    target_display = _display_value(target, field)
    source_key = (
        source_display.upper() if field == "currency" and source_display else source_display
    )
    target_key = (
        target_display.upper() if field == "currency" and target_display else target_display
    )
    if source_key is None and target_key is None:
        status, method = "match", "both_missing"
    elif source_key is None or target_key is None:
        status, method = "mismatch", "missing"
    elif normalize_key(source_key) == normalize_key(target_key):
        status, method = "match", "normalized"
    else:
        status, method = "mismatch", "normalized"
    return {
        "field": field,
        "source_value": source_display,
        "target_value": target_display,
        "status": status,
        "method": method,
    }


def _line_item_display(item: dict[str, Any], index: int) -> dict[str, Any]:
    result: dict[str, Any] = {
        "line_no": int(item.get("line_no") or index + 1),
        "description": _display_value(item.get("description"), "description"),
    }
    for field in LINE_ITEM_NUMERIC_FIELDS:
        result[field] = _display_value(item.get(field), field)
    return result


def _line_item_similarity(
    source: dict[str, Any], target: dict[str, Any], settings: Settings
) -> tuple[float, float]:
    source_desc = source.get("description")
    target_desc = target.get("description")
    source_key = supplier_canonical(source_desc if isinstance(source_desc, str) else None)
    target_key = supplier_canonical(target_desc if isinstance(target_desc, str) else None)
    if not source_key and not target_key or source_key == target_key:
        desc_similarity = 1.0
    else:
        desc_similarity = trigram_similarity(source_key, target_key)
    numeric_total = 0
    numeric_matches = 0
    for field in LINE_ITEM_NUMERIC_FIELDS:
        left = _to_decimal(source.get(field))
        right = _to_decimal(target.get(field))
        if left is None and right is None:
            continue
        numeric_total += 1
        if left is not None and right is not None and (
            _within(left, right, settings) if field != "quantity" else left == right
        ):
            numeric_matches += 1
    numeric_similarity = numeric_matches / numeric_total if numeric_total else 1.0
    return desc_similarity, numeric_similarity


def compare_line_items(
    source_items: list[Any],
    target_items: list[Any],
    settings: Settings,
) -> dict[str, Any]:
    source = [item for item in source_items if isinstance(item, dict)]
    target = [item for item in target_items if isinstance(item, dict)]
    used_target: set[int] = set()
    pairs: list[dict[str, Any]] = []
    unmatched_source: list[dict[str, Any]] = []

    for s_index, s_item in enumerate(source):
        best: tuple[float, int, float, float] | None = None
        for t_index, t_item in enumerate(target):
            if t_index in used_target:
                continue
            desc_sim, num_sim = _line_item_similarity(s_item, t_item, settings)
            eligible = desc_sim >= 0.5 or (desc_sim >= 0.3 and num_sim >= 1.0)
            if not eligible:
                continue
            score = 0.6 * desc_sim + 0.4 * num_sim
            if best is None or score > best[0]:
                best = (score, t_index, desc_sim, num_sim)
        if best is None:
            unmatched_source.append(_line_item_display(s_item, s_index))
            continue
        _, t_index, desc_sim, _ = best
        used_target.add(t_index)
        t_item = target[t_index]
        differences: list[dict[str, Any]] = []
        source_description = _display_value(s_item.get("description"), "description")
        target_description = _display_value(t_item.get("description"), "description")
        if desc_sim < 1.0 and source_description != target_description:
            differences.append(
                {
                    "field": "description",
                    "source_value": source_description,
                    "target_value": target_description,
                }
            )
        for field in LINE_ITEM_NUMERIC_FIELDS:
            s_dec = _to_decimal(s_item.get(field))
            t_dec = _to_decimal(t_item.get(field))
            if field == "quantity":
                mismatch = s_dec != t_dec
            else:
                mismatch = (
                    (s_dec is None) != (t_dec is None)
                    or (
                        s_dec is not None
                        and t_dec is not None
                        and not _within(s_dec, t_dec, settings)
                    )
                )
            if mismatch:
                differences.append(
                    {
                        "field": field,
                        "source_value": _display_value(s_item.get(field), field),
                        "target_value": _display_value(t_item.get(field), field),
                    }
                )
        pairs.append(
            {
                "source_line_no": int(s_item.get("line_no") or s_index + 1),
                "target_line_no": int(t_item.get("line_no") or t_index + 1),
                "status": "mismatch" if differences else "match",
                "description_similarity": round(desc_sim, 4),
                "differences": differences,
            }
        )

    unmatched_target = [
        _line_item_display(item, index)
        for index, item in enumerate(target)
        if index not in used_target
    ]
    mismatched_pairs = sum(1 for pair in pairs if pair["status"] == "mismatch")
    has_gap = bool(mismatched_pairs or unmatched_source or unmatched_target)
    if not has_gap:
        status = "matched"
    elif pairs and (mismatched_pairs + len(unmatched_source) + len(unmatched_target)) < (
        len(source) + len(target)
    ):
        status = "partial"
    else:
        status = "mismatched"
    return {
        "status": status,
        "source_count": len(source),
        "target_count": len(target),
        "matched_count": sum(1 for pair in pairs if pair["status"] == "match"),
        "mismatched_count": mismatched_pairs,
        "pairs": pairs,
        "unmatched_source": unmatched_source,
        "unmatched_target": unmatched_target,
    }


def compare_records(
    source_data: dict[str, Any],
    target_data: dict[str, Any],
    settings: Settings | None = None,
) -> tuple[str, float, list[dict[str, Any]], dict[str, Any]]:
    """Return (status, score, field_results, line_item_results)."""
    settings = settings or get_settings()
    field_results = [
        compare_field(field, source_data.get(field), target_data.get(field), settings)
        for field in (*TEXT_FIELDS, *NUMERIC_FIELDS)
    ]
    source_items = source_data.get("line_items")
    target_items = target_data.get("line_items")
    line_results = compare_line_items(
        source_items if isinstance(source_items, list) else [],
        target_items if isinstance(target_items, list) else [],
        settings,
    )
    matched_units = sum(1 for result in field_results if result["status"] == "match")
    matched_units += int(line_results["matched_count"])
    total_units = len(field_results) + (
        int(line_results["matched_count"])
        + int(line_results["mismatched_count"])
        + len(line_results["unmatched_source"])
        + len(line_results["unmatched_target"])
    )
    has_field_mismatch = any(result["status"] == "mismatch" for result in field_results)
    line_mismatch = bool(
        line_results["mismatched_count"]
        or line_results["unmatched_source"]
        or line_results["unmatched_target"]
    )
    if not has_field_mismatch and not line_mismatch:
        status = "matched"
    elif matched_units > 0:
        status = "partial"
    else:
        status = "mismatched"
    score = round(matched_units / total_units, 4) if total_units else 0.0
    return status, score, field_results, line_results


def _current_record(
    session: Session, document_id: uuid.UUID, record_index: int
) -> tuple[Document, InvoiceRecord, ExtractionVersion]:
    doc = session.get(Document, document_id)
    if doc is None:
        raise LookupError("document_not_found")
    record = session.scalars(
        select(InvoiceRecord).where(
            InvoiceRecord.document_id == document_id,
            InvoiceRecord.record_index == record_index,
        )
    ).first()
    if record is None:
        raise LookupError("record_not_found")
    version = session.get(ExtractionVersion, record.extraction_version_id)
    if version is None:
        raise LookupError("version_not_found")
    return doc, record, version


def create_reconciliation(
    session: Session,
    *,
    source_document_id: uuid.UUID,
    target_document_id: uuid.UUID,
    source_record_index: int = 0,
    target_record_index: int = 0,
    batch_id: uuid.UUID | None = None,
    created_by: str = "user",
    settings: Settings | None = None,
) -> Reconciliation:
    """Compare a pair, replace any prior row for the same pair, persist new result."""
    settings = settings or get_settings()
    source_doc, _, source_version = _current_record(
        session, source_document_id, source_record_index
    )
    target_doc, _, target_version = _current_record(
        session, target_document_id, target_record_index
    )
    source_data = source_version.data if isinstance(source_version.data, dict) else {}
    target_data = target_version.data if isinstance(target_version.data, dict) else {}
    status, score, field_results, line_item_results = compare_records(
        source_data, target_data, settings
    )
    if batch_id is None and source_doc.batch_id and source_doc.batch_id == target_doc.batch_id:
        batch_id = source_doc.batch_id
    session.execute(
        delete(Reconciliation).where(
            Reconciliation.source_document_id == source_document_id,
            Reconciliation.source_record_index == source_record_index,
            Reconciliation.target_document_id == target_document_id,
            Reconciliation.target_record_index == target_record_index,
        )
    )
    row = Reconciliation(
        batch_id=batch_id,
        source_document_id=source_document_id,
        target_document_id=target_document_id,
        source_record_index=source_record_index,
        target_record_index=target_record_index,
        status=status,
        score=score,
        field_results=field_results,
        line_item_results=line_item_results,
        created_by=created_by,
        created_at=datetime.now(UTC),
    )
    session.add(row)
    session.flush()
    return row


def _record_matches(
    source: InvoiceRecord, target: InvoiceRecord, settings: Settings
) -> tuple[bool, float]:
    number_match = bool(
        source.invoice_number_norm
        and target.invoice_number_norm
        and source.invoice_number_norm == target.invoice_number_norm
    )
    supplier_match = supplier_names_match(
        source.supplier_name_norm,
        target.supplier_name_norm,
        threshold=settings.reconciliation_supplier_threshold,
    )
    total_match = bool(
        source.total is not None
        and target.total is not None
        and _within(source.total, target.total, settings)
    )
    if not (number_match or (supplier_match and total_match)):
        return False, 0.0
    score = 0.0
    if number_match:
        score += 2.0
    if supplier_match:
        score += 1.0
    if total_match:
        score += 1.0
    if source.invoice_date and target.invoice_date and source.invoice_date == target.invoice_date:
        score += 0.5
    return True, score


def find_auto_matches(
    session: Session,
    *,
    batch_id: uuid.UUID | None = None,
    settings: Settings | None = None,
) -> list[tuple[InvoiceRecord, InvoiceRecord]]:
    """Match spreadsheet records to invoice documents by number or supplier+total."""
    settings = settings or get_settings()
    stmt = (
        select(InvoiceRecord, Document)
        .join(Document, Document.id == InvoiceRecord.document_id)
        .where(Document.status == DocumentStatus.COMPLETED)
        .order_by(Document.created_at, Document.id, InvoiceRecord.record_index)
    )
    if batch_id is not None:
        stmt = stmt.where(Document.batch_id == batch_id)
    rows = session.execute(stmt).all()
    source_rows: list[tuple[InvoiceRecord, Document]] = []
    target_rows: list[tuple[InvoiceRecord, Document]] = []
    for record, doc in rows:
        is_sheet = (
            doc.extension.lower().lstrip(".") in SPREADSHEET_EXTENSIONS
            or doc.doc_type == "spreadsheet_invoice"
        )
        if is_sheet:
            source_rows.append((record, doc))
        else:
            target_rows.append((record, doc))
    matches: list[tuple[InvoiceRecord, InvoiceRecord]] = []
    for source, source_doc in source_rows:
        best_target: InvoiceRecord | None = None
        best_score = 0.0
        for target, target_doc in target_rows:
            if target_doc.id == source_doc.id:
                continue
            ok, score = _record_matches(source, target, settings)
            if ok and score > best_score:
                best_target = target
                best_score = score
        if best_target is not None:
            matches.append((source, best_target))
    return matches


def resolve_batch_id(
    session: Session, batch_id: uuid.UUID | None
) -> uuid.UUID | None:
    if batch_id is None:
        return None
    if session.get(Batch, batch_id) is None:
        raise LookupError("batch_not_found")
    return batch_id


__all__ = [
    "NUMERIC_FIELDS",
    "SPREADSHEET_EXTENSIONS",
    "TEXT_FIELDS",
    "compare_field",
    "compare_line_items",
    "compare_records",
    "create_reconciliation",
    "find_auto_matches",
    "resolve_batch_id",
]
