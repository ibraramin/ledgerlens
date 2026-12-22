"""Validation rule engine (Plan 1: 3 rules; full registry arrives in Plan 3)."""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field as dc_field
from decimal import Decimal, InvalidOperation
from typing import Any

ABS_TOL = Decimal("0.02")
REL_TOL = Decimal("0.001")

REQUIRED_FIELDS = ["invoice_number", "invoice_date", "supplier_name", "total"]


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


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _tolerance(expected: Decimal) -> Decimal:
    return max(ABS_TOL, abs(expected) * REL_TOL)


def _fmt(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))


def validate_invoice(
    data: dict[str, Any], confidence: dict[str, Any] | None = None
) -> list[FindingDraft]:
    del confidence  # reserved for confidence-aware rules in Plan 3
    findings: list[FindingDraft] = []

    for field_name in REQUIRED_FIELDS:
        value = data.get(field_name)
        missing = value is None or (isinstance(value, str) and not value.strip())
        if missing:
            findings.append(
                FindingDraft(
                    rule_code="MISSING_REQUIRED_FIELD",
                    severity="error",
                    field=field_name,
                    message=f"Required field '{field_name}' is missing",
                )
            )

    subtotal = _to_decimal(data.get("subtotal"))
    tax = _to_decimal(data.get("tax"))
    total = _to_decimal(data.get("total"))

    if subtotal is not None and total is not None:
        expected = subtotal + (tax if tax is not None else Decimal("0"))
        if abs(expected - total) > _tolerance(expected):
            findings.append(
                FindingDraft(
                    rule_code="TOTAL_MISMATCH",
                    severity="error",
                    field="total",
                    message=(
                        f"total ({_fmt(total)}) does not equal subtotal + tax ({_fmt(expected)})"
                    ),
                    expected=_fmt(expected),
                    actual=_fmt(total),
                    detail={
                        "subtotal": _fmt(subtotal),
                        "tax": _fmt(tax) if tax is not None else None,
                        "total": _fmt(total),
                    },
                )
            )

    if not data.get("currency") and any(x is not None for x in (subtotal, tax, total)):
        findings.append(
            FindingDraft(
                rule_code="CURRENCY_MISSING",
                severity="warning",
                field="currency",
                message="Currency is missing while amounts are present",
            )
        )

    return findings
