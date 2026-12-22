"""Validation rule engine — full §8 registry (Plan 3).

Every rule in spec §8 is declared in ``RULE_SPECS`` (code, default severity,
``blocks_auto_approval``) and evaluated by ``validate_invoice``. Rules are pure functions
of the canonical data, per-field confidence, and an optional ``ValidationContext``
(duplicate candidates, page quality, reconciliation mismatches). Tolerances and
thresholds are configurable (``Thresholds``); defaults match FR-3.4 (abs 0.02 / rel 0.1%).

``needs_review`` derives strictly from open findings whose rule spec blocks auto
approval (``blocks_auto_approval(rule_code)``).
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field as dc_field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from ..config import Settings
from .dedupe import normalize_key, supplier_names_match, trigram_similarity
from .normalize import CURRENCY_CODES

INVOICE_DOC_TYPES = ("invoice", "receipt", "spreadsheet_invoice")
REQUIRED_FIELDS = ["invoice_number", "invoice_date", "supplier_name", "total"]
CORE_CONFIDENCE_FIELDS = ["invoice_number", "invoice_date", "supplier_name", "currency", "total"]
INVOICE_LIKE_TYPES = ("invoice", "receipt", "spreadsheet_invoice")


@dataclass(frozen=True)
class RuleSpec:
    code: str
    severity: str  # error | warning | info
    blocks_auto_approval: bool
    description: str


RULE_SPECS: dict[str, RuleSpec] = {
    spec.code: spec
    for spec in [
        RuleSpec(
            "MISSING_REQUIRED_FIELD", "error", True,
            "invoice_number, invoice_date, supplier_name or total missing",
        ),
        RuleSpec("CURRENCY_MISSING", "warning", True, "amounts present but currency null"),
        RuleSpec(
            "INVALID_FIELD_FORMAT", "error", True,
            "unparseable date/currency, negative amount, bad line item",
        ),
        RuleSpec(
            "DATE_OUT_OF_RANGE", "warning", False,
            "date more than 30 days in the future or year < 2000",
        ),
        RuleSpec("LINE_ITEM_MATH", "warning", True, "qty x unit_price != amount"),
        RuleSpec("SUBTOTAL_MISMATCH", "error", True, "sum of line amounts != subtotal"),
        RuleSpec(
            "TOTAL_MISMATCH", "error", True,
            "subtotal + tax != total (tax-inclusive variant accepted)",
        ),
        RuleSpec(
            "INCOMPLETE_TOTALS", "warning", True,
            "subtotal or tax missing so totals cannot be verified",
        ),
        RuleSpec("TAX_RATE_MISMATCH", "warning", False, "stated tax_rate x subtotal != tax"),
        RuleSpec(
            "DUPLICATE_INVOICE", "error", True,
            "same normalized supplier + invoice number in another document",
        ),
        RuleSpec(
            "POSSIBLE_DUPLICATE", "warning", True,
            "same supplier + total + date (different number) or near-identical content",
        ),
        RuleSpec("DUPLICATE_FILE", "info", False, "exact sha256 upload (not reprocessed)"),
        RuleSpec(
            "DUPLICATE_LINE_ITEM", "warning", False,
            "identical description+amount line repeated in a record",
        ),
        RuleSpec("LOW_CONFIDENCE_FIELD", "warning", True, "core field confidence < 0.70"),
        RuleSpec(
            "LOW_OCR_QUALITY", "warning", True,
            "page quality / mean OCR confidence below threshold",
        ),
        RuleSpec("UNREADABLE_PAGES", "warning", True, "pages with no extractable text after OCR"),
        RuleSpec("NO_EXTRACTION", "error", True, "not an invoice / no fields extractable"),
        RuleSpec("CROSS_DOC_MISMATCH", "error", True, "reconciliation found mismatching fields"),
    ]
}


@dataclass(frozen=True)
class Thresholds:
    abs_tol: Decimal = Decimal("0.02")
    rel_tol: Decimal = Decimal("0.001")
    low_confidence: float = 0.70
    low_ocr_quality: float = 0.60
    low_ocr_mean_conf: float = 0.60
    unreadable_min_chars: int = 10
    date_max_future_days: int = 30
    date_min_year: int = 2000
    duplicate_supplier_similarity: float = 0.85

    @classmethod
    def from_settings(cls, settings: Settings) -> Thresholds:
        return cls(
            abs_tol=Decimal(str(settings.validation_abs_tol)),
            rel_tol=Decimal(str(settings.validation_rel_tol)),
            low_confidence=float(settings.low_confidence_threshold),
            low_ocr_quality=float(settings.low_ocr_quality_threshold),
            low_ocr_mean_conf=float(settings.low_ocr_mean_conf_threshold),
            unreadable_min_chars=int(settings.unreadable_page_min_chars),
            date_max_future_days=int(settings.date_max_future_days),
            date_min_year=int(settings.date_min_year),
            duplicate_supplier_similarity=float(settings.duplicate_supplier_similarity),
        )


@dataclass
class ValidationContext:
    """Extra evidence available to rules beyond the envelope itself."""

    # [{document_id, supplier_name_norm, invoice_number_norm, invoice_date, total}]
    duplicate_candidates: list[dict[str, Any]] = dc_field(default_factory=list)
    # {"document_id": ..., "reason": "perceptual_hash"|"fuzzy_invoice_key"}
    near_duplicate: dict[str, Any] | None = None
    exact_duplicate: str | None = None
    # [{page_no, source, char_count, quality, mean_conf}]
    pages: list[dict[str, Any]] = dc_field(default_factory=list)
    # [{"field", "source_value", "target_value", "reconciliation_id"}]
    reconciliation_mismatches: list[dict[str, Any]] = dc_field(default_factory=list)


@dataclass(frozen=True)
class FindingDraft:
    rule_code: str
    severity: str  # error | warning | info
    field: str | None
    message: str
    expected: str | None = None
    actual: str | None = None
    blocks_auto_approval: bool = True
    detail: dict[str, Any] = dc_field(default_factory=dict)


def blocks_auto_approval(rule_code: str) -> bool:
    spec = RULE_SPECS.get(rule_code)
    return spec.blocks_auto_approval if spec is not None else False


def rule_severity(rule_code: str) -> str:
    spec = RULE_SPECS.get(rule_code)
    return spec.severity if spec is not None else "warning"


def _draft(
    code: str,
    field: str | None,
    message: str,
    *,
    expected: str | None = None,
    actual: str | None = None,
    detail: dict[str, Any] | None = None,
) -> FindingDraft:
    spec = RULE_SPECS[code]
    return FindingDraft(
        rule_code=code,
        severity=spec.severity,
        field=field,
        message=message,
        expected=expected,
        actual=actual,
        blocks_auto_approval=spec.blocks_auto_approval,
        detail=detail or {},
    )


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return dec if dec.is_finite() else None


def _tolerance(expected: Decimal, thresholds: Thresholds) -> Decimal:
    return max(thresholds.abs_tol, abs(expected) * thresholds.rel_tol)


def _fmt(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))


def _within(actual: Decimal, expected: Decimal, thresholds: Thresholds) -> bool:
    return abs(actual - expected) <= _tolerance(expected, thresholds)


def _is_iso_date(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _valid_currency(value: Any) -> bool:
    return (
        isinstance(value, str)
        and value.isupper()
        and len(value) == 3
        and value in CURRENCY_CODES
    )


def _has_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return bool(value)
    return True


# ---------------------------------------------------------------------------
# Rule evaluators (registry dispatch)
# ---------------------------------------------------------------------------


def _eval_no_extraction(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    doc_type = data.get("document_type")
    if doc_type is not None and doc_type not in INVOICE_LIKE_TYPES:
        return [
            _draft(
                "NO_EXTRACTION", "document_type",
                f"Document type '{doc_type}' has no extractable invoice fields",
                actual=str(doc_type),
            )
        ]
    if doc_type in INVOICE_LIKE_TYPES:
        core_present = any(_has_value(data.get(name)) for name in REQUIRED_FIELDS) or _has_value(
            data.get("subtotal")
        )
        if not core_present and not data.get("line_items"):
            return [
                _draft(
                    "NO_EXTRACTION", None,
                    "No invoice fields could be extracted from this document",
                )
            ]
    return []


def _eval_missing_required(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    findings: list[FindingDraft] = []
    for field_name in REQUIRED_FIELDS:
        value = data.get(field_name)
        missing = value is None or (isinstance(value, str) and not value.strip())
        if missing:
            findings.append(
                _draft(
                    "MISSING_REQUIRED_FIELD", field_name,
                    f"Required field '{field_name}' is missing",
                )
            )
    return findings


def _eval_currency_missing(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    amounts = [_to_decimal(data.get(name)) for name in ("subtotal", "tax", "total")]
    if not data.get("currency") and any(x is not None for x in amounts):
        return [
            _draft(
                "CURRENCY_MISSING", "currency",
                "Currency is missing while amounts are present",
            )
        ]
    return []


def _eval_invalid_format(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    findings: list[FindingDraft] = []

    for name in ("invoice_date", "due_date"):
        value = data.get(name)
        if _has_value(value) and not _is_iso_date(value):
            findings.append(
                _draft(
                    "INVALID_FIELD_FORMAT", name,
                    f"'{name}' is not a valid ISO-8601 date",
                    expected="YYYY-MM-DD", actual=str(value)[:60],
                )
            )

    currency = data.get("currency")
    if _has_value(currency) and not _valid_currency(currency):
        findings.append(
            _draft(
                "INVALID_FIELD_FORMAT", "currency",
                f"Currency '{str(currency)[:12]}' is not a supported ISO-4217 code",
                expected="ISO-4217 code", actual=str(currency)[:12],
            )
        )

    for name in ("subtotal", "tax", "total"):
        raw = data.get(name)
        if raw is None:
            continue
        dec = _to_decimal(raw)
        if dec is None:
            findings.append(
                _draft(
                    "INVALID_FIELD_FORMAT", name,
                    f"'{name}' is not a valid number",
                    actual=str(raw)[:60],
                )
            )
        elif dec < 0:
            findings.append(
                _draft(
                    "INVALID_FIELD_FORMAT", name,
                    f"'{name}' must not be negative",
                    expected=">= 0.00", actual=_fmt(dec),
                )
            )

    items = data.get("line_items")
    if isinstance(items, list):
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                findings.append(
                    _draft(
                        "INVALID_FIELD_FORMAT", f"line_items.{index}",
                        f"Line item {index + 1} is malformed",
                    )
                )
                continue
            description = item.get("description")
            amount = _to_decimal(item.get("amount"))
            quantity = _to_decimal(item.get("quantity"))
            unit_price = _to_decimal(item.get("unit_price"))
            tax_rate = _to_decimal(item.get("tax_rate"))
            prefix = f"line_items.{index}"
            if not isinstance(description, str) or not description.strip():
                findings.append(
                    _draft(
                        "INVALID_FIELD_FORMAT", f"{prefix}.description",
                        f"Line item {index + 1} has no description",
                    )
                )
            if item.get("amount") is None or amount is None:
                findings.append(
                    _draft(
                        "INVALID_FIELD_FORMAT", f"{prefix}.amount",
                        f"Line item {index + 1} has no valid amount",
                        actual=None if item.get("amount") is None else str(item.get("amount"))[:60],
                    )
                )
            elif amount < 0:
                findings.append(
                    _draft(
                        "INVALID_FIELD_FORMAT", f"{prefix}.amount",
                        f"Line item {index + 1} amount must not be negative",
                        expected=">= 0.00", actual=_fmt(amount),
                    )
                )
            if quantity is not None and quantity <= 0:
                findings.append(
                    _draft(
                        "INVALID_FIELD_FORMAT", f"{prefix}.quantity",
                        f"Line item {index + 1} quantity must be positive",
                        expected="> 0", actual=str(quantity),
                    )
                )
            if unit_price is not None and unit_price < 0:
                findings.append(
                    _draft(
                        "INVALID_FIELD_FORMAT", f"{prefix}.unit_price",
                        f"Line item {index + 1} unit price must not be negative",
                        expected=">= 0.00", actual=_fmt(unit_price),
                    )
                )
            if tax_rate is not None and (tax_rate < 0 or tax_rate > 100):
                findings.append(
                    _draft(
                        "INVALID_FIELD_FORMAT", f"{prefix}.tax_rate",
                        f"Line item {index + 1} tax rate must be between 0 and 100",
                        expected="0..100", actual=str(tax_rate),
                    )
                )
    return findings


def _eval_date_out_of_range(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    findings: list[FindingDraft] = []
    max_date = today + timedelta(days=th.date_max_future_days)
    for name in ("invoice_date", "due_date"):
        value = data.get(name)
        if not isinstance(value, str) or not _is_iso_date(value):
            continue
        parsed = date.fromisoformat(value)
        if parsed > max_date:
            findings.append(
                _draft(
                    "DATE_OUT_OF_RANGE", name,
                    f"'{name}' is more than {th.date_max_future_days} days in the future",
                    expected=f"<= {max_date.isoformat()}", actual=parsed.isoformat(),
                )
            )
        elif parsed.year < th.date_min_year:
            findings.append(
                _draft(
                    "DATE_OUT_OF_RANGE", name,
                    f"'{name}' year is before {th.date_min_year}",
                    expected=f">= {th.date_min_year}", actual=parsed.isoformat(),
                )
            )
    return findings


def _eval_line_item_math(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    findings: list[FindingDraft] = []
    items = data.get("line_items")
    if not isinstance(items, list):
        return findings
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        quantity = _to_decimal(item.get("quantity"))
        unit_price = _to_decimal(item.get("unit_price"))
        amount = _to_decimal(item.get("amount"))
        if quantity is None or unit_price is None or amount is None:
            continue
        expected = quantity * unit_price
        if abs(expected - amount) > _tolerance(expected, th):
            findings.append(
                _draft(
                    "LINE_ITEM_MATH", f"line_items.{index}.amount",
                    f"Line item {index + 1}: {quantity} x {unit_price} = {_fmt(expected)}, "
                    f"but amount is {_fmt(amount)}",
                    expected=_fmt(expected), actual=_fmt(amount),
                    detail={
                        "index": index,
                        "quantity": str(quantity),
                        "unit_price": str(unit_price),
                        "amount": str(amount),
                    },
                )
            )
    return findings


def _eval_subtotal_mismatch(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    items = data.get("line_items")
    subtotal = _to_decimal(data.get("subtotal"))
    if not isinstance(items, list) or not items or subtotal is None:
        return []
    amounts = [
        _to_decimal(item.get("amount"))
        for item in items
        if isinstance(item, dict) and _to_decimal(item.get("amount")) is not None
    ]
    if not amounts:
        return []
    expected = sum((a for a in amounts if a is not None), Decimal("0"))
    if abs(expected - subtotal) > _tolerance(expected, th):
        return [
            _draft(
                "SUBTOTAL_MISMATCH", "subtotal",
                f"Sum of line items ({_fmt(expected)}) does not equal subtotal "
                f"({_fmt(subtotal)})",
                expected=_fmt(expected), actual=_fmt(subtotal),
                detail={"line_item_count": len(amounts)},
            )
        ]
    return []


def _eval_total_mismatch(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    subtotal = _to_decimal(data.get("subtotal"))
    tax = _to_decimal(data.get("tax"))
    total = _to_decimal(data.get("total"))
    if subtotal is None or total is None:
        return []
    expected = subtotal + (tax if tax is not None else Decimal("0"))
    if _within(total, expected, th):
        return []
    # Tax-inclusive alternative: some invoices state total including tax with net subtotal.
    if tax is not None and _within(total, subtotal, th):
        return []
    return [
        _draft(
            "TOTAL_MISMATCH", "total",
            f"total ({_fmt(total)}) does not equal subtotal + tax ({_fmt(expected)})",
            expected=_fmt(expected), actual=_fmt(total),
            detail={
                "subtotal": _fmt(subtotal),
                "tax": _fmt(tax) if tax is not None else None,
                "total": _fmt(total),
            },
        )
    ]


def _eval_incomplete_totals(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    subtotal = _to_decimal(data.get("subtotal"))
    tax = _to_decimal(data.get("tax"))
    total = _to_decimal(data.get("total"))
    if subtotal is not None and tax is not None:
        return []
    # Tax missing but total equals subtotal: totals are verifiable (tax-free document).
    if (
        subtotal is not None
        and tax is None
        and total is not None
        and _within(total, subtotal, th)
    ):
        return []
    missing = [
        name for name, val in (("subtotal", subtotal), ("tax", tax)) if val is None
    ]
    return [
        _draft(
            "INCOMPLETE_TOTALS", missing[0] if missing else "total",
            "Totals cannot be fully verified: missing " + ", ".join(missing or ["total"]),
            detail={"missing": missing},
        )
    ]


def _eval_tax_rate_mismatch(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    items = data.get("line_items")
    subtotal = _to_decimal(data.get("subtotal"))
    tax = _to_decimal(data.get("tax"))
    if not isinstance(items, list) or subtotal is None or tax is None:
        return []
    rates: list[Decimal] = []
    for item in items:
        if isinstance(item, dict):
            rate = _to_decimal(item.get("tax_rate"))
            if rate is not None and rate not in rates:
                rates.append(rate)
    if len(rates) != 1:
        return []  # no stated rate, or mixed rates we cannot verify with one number
    rate = rates[0]
    expected = subtotal * rate / Decimal("100")
    if abs(expected - tax) > _tolerance(expected, th):
        return [
            _draft(
                "TAX_RATE_MISMATCH", "tax",
                f"Stated tax rate {rate}% on subtotal {_fmt(subtotal)} implies tax "
                f"{_fmt(expected)}, but tax is {_fmt(tax)}",
                expected=_fmt(expected), actual=_fmt(tax),
                detail={"tax_rate": str(rate)},
            )
        ]
    return []


def _eval_duplicates(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    findings: list[FindingDraft] = []
    cur_supplier = normalize_key(data.get("supplier_name"))
    cur_number = normalize_key(data.get("invoice_number"))
    cur_date = data.get("invoice_date") if _is_iso_date(data.get("invoice_date")) else None
    cur_total = _to_decimal(data.get("total"))

    duplicate_doc_ids: set[str] = set()
    possible_found = False

    if cur_supplier:
        for candidate in ctx.duplicate_candidates:
            cand_doc = str(candidate.get("document_id") or "")
            if not cand_doc:
                continue
            cand_supplier = candidate.get("supplier_name_norm")
            if not supplier_names_match(
                cur_supplier, cand_supplier, threshold=th.duplicate_supplier_similarity
            ):
                continue
            similarity = trigram_similarity(cur_supplier, str(cand_supplier or ""))
            cand_number = candidate.get("invoice_number_norm")
            cand_number = str(cand_number) if cand_number else None
            if cur_number and cand_number and cur_number == cand_number:
                duplicate_doc_ids.add(cand_doc)
                findings.append(
                    _draft(
                        "DUPLICATE_INVOICE", "invoice_number",
                        f"Duplicate invoice: same supplier and invoice number already exists "
                        f"in document {cand_doc[:8]}",
                        expected=str(candidate.get("invoice_number") or cand_number),
                        actual=str(data.get("invoice_number") or cur_number),
                        detail={
                            "candidate_document_id": cand_doc,
                            "supplier_similarity": round(similarity, 4),
                            "matched_on": "supplier+invoice_number",
                        },
                    )
                )
                continue
            # Possible duplicate: same supplier + total + date, different invoice number.
            cand_date = candidate.get("invoice_date")
            cand_total = _to_decimal(candidate.get("total"))
            if (
                cur_date
                and cand_date
                and str(cand_date) == str(cur_date)
                and cur_total is not None
                and cand_total is not None
                and _within(cur_total, cand_total, th)
                and (cur_number != cand_number)
            ):
                possible_found = True
                findings.append(
                    _draft(
                        "POSSIBLE_DUPLICATE", "total",
                        f"Possible duplicate of document {cand_doc[:8]}: same supplier, date "
                        f"and total with a different invoice number",
                        expected=str(candidate.get("invoice_number") or ""),
                        actual=str(data.get("invoice_number") or ""),
                        detail={
                            "candidate_document_id": cand_doc,
                            "supplier_similarity": round(similarity, 4),
                            "matched_on": "supplier+date+total",
                        },
                    )
                )

    if ctx.near_duplicate and not possible_found:
        near_doc = str(ctx.near_duplicate.get("document_id") or "")
        reason = str(ctx.near_duplicate.get("reason") or "near-duplicate content")
        if near_doc not in duplicate_doc_ids:
            findings.append(
                _draft(
                    "POSSIBLE_DUPLICATE", "total",
                    f"Possible duplicate of document {near_doc[:8]}: near-identical content "
                    f"detected ({reason})",
                    detail={
                        "candidate_document_id": near_doc,
                        "matched_on": reason,
                    },
                )
            )
    return findings


def _eval_duplicate_file(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    if not ctx.exact_duplicate:
        return []
    return [
        _draft(
            "DUPLICATE_FILE", None,
            f"Exact duplicate file already uploaded (document {ctx.exact_duplicate[:8]})",
            actual=ctx.exact_duplicate,
            detail={"duplicate_of": ctx.exact_duplicate},
        )
    ]


def _eval_duplicate_line_item(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    items = data.get("line_items")
    if not isinstance(items, list):
        return []
    findings: list[FindingDraft] = []
    seen: list[tuple[int, str, Decimal | None]] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        description = item.get("description")
        desc_key = normalize_key(description if isinstance(description, str) else None)
        amount = _to_decimal(item.get("amount"))
        if not desc_key:
            continue
        duplicate_of: int | None = None
        for prev_index, prev_desc, prev_amount in seen:
            if prev_desc != desc_key:
                continue
            if amount is None and prev_amount is None:
                duplicate_of = prev_index
                break
            if amount is not None and prev_amount is not None and _within(amount, prev_amount, th):
                duplicate_of = prev_index
                break
        if duplicate_of is not None:
            findings.append(
                _draft(
                    "DUPLICATE_LINE_ITEM", f"line_items.{index}.description",
                    f"Line item '{str(description)[:60]}' with amount "
                    f"{_fmt(amount) if amount is not None else 'n/a'} is repeated "
                    f"(rows {duplicate_of + 1} and {index + 1})",
                    expected=str(items[duplicate_of].get("description"))[:255]
                    if isinstance(items[duplicate_of], dict) else None,
                    actual=str(description)[:255],
                    detail={
                        "first_index": duplicate_of,
                        "index": index,
                        "amount": _fmt(amount) if amount is not None else None,
                    },
                )
            )
        else:
            seen.append((index, desc_key, amount))
    return findings


def _eval_low_confidence(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    if not isinstance(confidence, dict):
        return []
    findings: list[FindingDraft] = []
    for name in CORE_CONFIDENCE_FIELDS:
        if not _has_value(data.get(name)):
            continue
        raw_conf = confidence.get(name, 0.0)
        try:
            value = float(raw_conf)
        except (TypeError, ValueError):
            value = 0.0
        if value < th.low_confidence:
            findings.append(
                _draft(
                    "LOW_CONFIDENCE_FIELD", name,
                    f"Low confidence for '{name}' ({value:.2f} < {th.low_confidence:.2f})",
                    expected=f">= {th.low_confidence:.2f}", actual=f"{value:.2f}",
                    detail={"confidence": value},
                )
            )
    return findings


def _eval_low_ocr_quality(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    findings: list[FindingDraft] = []
    for page in ctx.pages:
        if page.get("source") != "ocr":
            continue
        raw_quality = page.get("quality")
        quality: dict[str, Any] = raw_quality if isinstance(raw_quality, dict) else {}
        score = quality.get("score")
        mean_conf = page.get("mean_conf", quality.get("mean_conf"))
        score_val = float(score) if isinstance(score, (int, float)) else None
        conf_val = float(mean_conf) if isinstance(mean_conf, (int, float)) else None
        bad_score = score_val is not None and score_val < th.low_ocr_quality
        bad_conf = conf_val is not None and conf_val < th.low_ocr_mean_conf
        if bad_score or bad_conf:
            findings.append(
                _draft(
                    "LOW_OCR_QUALITY", f"pages.{page.get('page_no')}",
                    f"Low OCR quality on page {page.get('page_no')} "
                    f"(score={score_val}, mean_conf={conf_val})",
                    expected=f">= {th.low_ocr_quality:.2f}",
                    actual=f"{score_val if bad_score else conf_val}",
                    detail={
                        "page": page.get("page_no"),
                        "score": score_val,
                        "mean_conf": conf_val,
                    },
                )
            )
            if len(findings) >= 3:
                break
    return findings


def _eval_unreadable_pages(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    findings: list[FindingDraft] = []
    for page in ctx.pages:
        if page.get("source") == "sheet":
            continue
        chars = int(page.get("char_count") or 0)
        if chars < th.unreadable_min_chars:
            findings.append(
                _draft(
                    "UNREADABLE_PAGES", f"pages.{page.get('page_no')}",
                    f"Page {page.get('page_no')} has no extractable text after OCR",
                    expected=f">= {th.unreadable_min_chars} chars", actual=str(chars),
                    detail={"page": page.get("page_no"), "char_count": chars},
                )
            )
            if len(findings) >= 3:
                break
    return findings


def _eval_cross_doc_mismatch(
    data: dict[str, Any], confidence: dict[str, Any] | None, ctx: ValidationContext,
    th: Thresholds, today: date,
) -> list[FindingDraft]:
    findings: list[FindingDraft] = []
    for mismatch in ctx.reconciliation_mismatches:
        field_name = str(mismatch.get("field") or "unknown")
        findings.append(
            _draft(
                "CROSS_DOC_MISMATCH", field_name,
                f"Reconciliation mismatch on '{field_name}': "
                f"{mismatch.get('source_value')} vs {mismatch.get('target_value')}",
                expected=str(mismatch.get("source_value")),
                actual=str(mismatch.get("target_value")),
                detail={
                    "reconciliation_id": mismatch.get("reconciliation_id"),
                    "source_document_id": mismatch.get("source_document_id"),
                    "target_document_id": mismatch.get("target_document_id"),
                },
            )
        )
    return findings


_EVALUATORS = [
    _eval_no_extraction,
    _eval_missing_required,
    _eval_currency_missing,
    _eval_invalid_format,
    _eval_date_out_of_range,
    _eval_line_item_math,
    _eval_subtotal_mismatch,
    _eval_total_mismatch,
    _eval_incomplete_totals,
    _eval_tax_rate_mismatch,
    _eval_duplicates,
    _eval_duplicate_file,
    _eval_duplicate_line_item,
    _eval_low_confidence,
    _eval_low_ocr_quality,
    _eval_unreadable_pages,
    _eval_cross_doc_mismatch,
]


def validate_invoice(
    data: dict[str, Any],
    confidence: dict[str, Any] | None = None,
    *,
    context: ValidationContext | None = None,
    thresholds: Thresholds | None = None,
    today: date | None = None,
) -> list[FindingDraft]:
    """Evaluate the full §8 registry for one invoice record."""
    ctx = context or ValidationContext()
    th = thresholds or Thresholds()
    ref_day = today or date.today()

    no_extraction = _eval_no_extraction(data, confidence, ctx, th, ref_day)
    if no_extraction:
        return no_extraction

    findings: list[FindingDraft] = []
    for evaluator in _EVALUATORS:
        if evaluator is _eval_no_extraction:
            continue
        findings.extend(evaluator(data, confidence, ctx, th, ref_day))

    # Guarantee stable order by registry declaration order.
    order = {code: index for index, code in enumerate(RULE_SPECS)}
    findings.sort(key=lambda finding: order.get(finding.rule_code, 999))
    return findings


__all__ = [
    "CORE_CONFIDENCE_FIELDS",
    "INVOICE_DOC_TYPES",
    "REQUIRED_FIELDS",
    "RULE_SPECS",
    "FindingDraft",
    "RuleSpec",
    "Thresholds",
    "ValidationContext",
    "blocks_auto_approval",
    "rule_severity",
    "validate_invoice",
]
