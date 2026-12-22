from __future__ import annotations

from typing import Any

from ledgerlens.pipeline.validate import validate_invoice


def _valid(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "invoice_number": "INV-1",
        "invoice_date": "2026-01-15",
        "supplier_name": "Acme",
        "currency": "USD",
        "subtotal": 100.0,
        "tax": 10.0,
        "total": 110.0,
    }
    data.update(overrides)
    return data


def _codes(findings: list[Any]) -> list[str]:
    return [f.rule_code for f in findings]


def test_valid_invoice_has_no_findings() -> None:
    assert validate_invoice(_valid()) == []


def test_missing_required_fields() -> None:
    findings = validate_invoice(
        _valid(invoice_number=None, invoice_date=None, supplier_name=None, total=None)
    )
    missing = [f for f in findings if f.rule_code == "MISSING_REQUIRED_FIELD"]
    expected = {"invoice_number", "invoice_date", "supplier_name", "total"}
    assert {f.field for f in missing} == expected
    assert all(f.severity == "error" and f.blocks_auto_approval for f in missing)


def test_total_mismatch() -> None:
    findings = validate_invoice(_valid(subtotal=100.0, tax=10.0, total=115.0))
    mismatches = [f for f in findings if f.rule_code == "TOTAL_MISMATCH"]
    assert len(mismatches) == 1
    assert mismatches[0].expected == "110.00"
    assert mismatches[0].actual == "115.00"
    assert mismatches[0].field == "total"


def test_total_within_tolerance_passes() -> None:
    findings = validate_invoice(_valid(subtotal=1000.0, tax=100.0, total=1100.01))
    assert "TOTAL_MISMATCH" not in _codes(findings)
    # 0.1% of 1100 = 1.10 tolerance -> a 1.50 error must be flagged
    findings = validate_invoice(_valid(subtotal=1000.0, tax=100.0, total=1101.5))
    assert "TOTAL_MISMATCH" in _codes(findings)


def test_tax_missing_treated_as_zero() -> None:
    ok = validate_invoice(_valid(tax=None, subtotal=100.0, total=100.0))
    assert "TOTAL_MISMATCH" not in _codes(ok)
    bad = validate_invoice(_valid(tax=None, subtotal=100.0, total=105.0))
    assert "TOTAL_MISMATCH" in _codes(bad)


def test_currency_missing() -> None:
    findings = validate_invoice(_valid(currency=None))
    currency_findings = [f for f in findings if f.rule_code == "CURRENCY_MISSING"]
    assert len(currency_findings) == 1
    assert currency_findings[0].severity == "warning"
    assert currency_findings[0].field == "currency"
