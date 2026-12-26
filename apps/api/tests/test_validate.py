from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from ledgerlens.pipeline.validate import (
    RULE_SPECS,
    Thresholds,
    ValidationContext,
    blocks_auto_approval,
    validate_invoice,
)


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


# ---------------------------------------------------------------------------
# Full Plan-3 registry (spec §8)
# ---------------------------------------------------------------------------

TODAY = date(2026, 12, 22)

EXPECTED_RULES = {
    "MISSING_REQUIRED_FIELD": ("error", True),
    "CURRENCY_MISSING": ("warning", True),
    "INVALID_FIELD_FORMAT": ("error", True),
    "DATE_OUT_OF_RANGE": ("warning", False),
    "LINE_ITEM_MATH": ("warning", True),
    "SUBTOTAL_MISMATCH": ("error", True),
    "TOTAL_MISMATCH": ("error", True),
    "INCOMPLETE_TOTALS": ("warning", True),
    "TAX_RATE_MISMATCH": ("warning", False),
    "DUPLICATE_INVOICE": ("error", True),
    "POSSIBLE_DUPLICATE": ("warning", True),
    "DUPLICATE_FILE": ("info", False),
    "DUPLICATE_LINE_ITEM": ("warning", False),
    "LOW_CONFIDENCE_FIELD": ("warning", True),
    "LOW_OCR_QUALITY": ("warning", True),
    "UNREADABLE_PAGES": ("warning", True),
    "NO_EXTRACTION": ("error", True),
    "CROSS_DOC_MISMATCH": ("error", True),
}


def _data(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "document_type": "invoice",
        "invoice_number": "INV-1",
        "invoice_date": "2026-01-15",
        "due_date": None,
        "supplier_name": "Acme Supplies Ltd",
        "supplier_address": None,
        "supplier_tax_id": None,
        "customer_name": "Globex Corporation",
        "customer_address": None,
        "currency": "USD",
        "subtotal": 1200.0,
        "tax": 120.0,
        "total": 1320.0,
        "line_items": [
            {
                "line_no": 1,
                "description": "Widget A",
                "quantity": 10,
                "unit_price": 100.0,
                "tax_rate": None,
                "amount": 1000.0,
            },
            {
                "line_no": 2,
                "description": "Widget B",
                "quantity": 5,
                "unit_price": 40.0,
                "tax_rate": None,
                "amount": 200.0,
            },
        ],
    }
    data.update(overrides)
    return data


def _codes_of(findings: list[Any]) -> list[str]:
    return [f.rule_code for f in findings]


def _run(data: dict[str, Any], **kwargs: Any) -> list[Any]:
    kwargs.setdefault("today", TODAY)
    return validate_invoice(data, **kwargs)


def _conf(**values: float) -> dict[str, float]:
    base = {
        "invoice_number": 0.95,
        "invoice_date": 0.95,
        "supplier_name": 0.95,
        "currency": 0.95,
        "total": 0.95,
    }
    base.update(values)
    return base


def test_rule_registry_matches_spec_table() -> None:
    assert set(RULE_SPECS) == set(EXPECTED_RULES)
    for code, (severity, blocks) in EXPECTED_RULES.items():
        spec = RULE_SPECS[code]
        assert spec.severity == severity, code
        assert spec.blocks_auto_approval is blocks, code
        assert blocks_auto_approval(code) is blocks
        assert spec.description
    assert blocks_auto_approval("NOT_A_RULE") is False


def test_valid_invoice_passes_all_rules_with_confidence() -> None:
    assert _run(_data(), confidence=_conf()) == []


def test_no_extraction_for_non_invoice_and_empty_invoice() -> None:
    findings = _run(_data(document_type="other"))
    assert _codes_of(findings) == ["NO_EXTRACTION"]
    assert findings[0].severity == "error" and findings[0].blocks_auto_approval

    empty = _run(
        _data(
            invoice_number=None,
            invoice_date=None,
            supplier_name=None,
            subtotal=None,
            tax=None,
            total=None,
            line_items=[],
            currency=None,
        )
    )
    assert _codes_of(empty) == ["NO_EXTRACTION"]

    # Missing document_type with data present is treated as invoice-like (legacy callers).
    legacy = _valid()
    assert _codes_of(_run(legacy)) == []


def test_invalid_field_format_date_currency_negative_amounts() -> None:
    bad_date = [
        f for f in _run(_data(invoice_date="not-a-date")) if f.rule_code == "INVALID_FIELD_FORMAT"
    ]
    assert {f.field for f in bad_date} == {"invoice_date"}
    assert all(f.severity == "error" and f.blocks_auto_approval for f in bad_date)

    bad_currency = [f for f in _run(_data(currency="usd")) if f.rule_code == "INVALID_FIELD_FORMAT"]
    assert {f.field for f in bad_currency} == {"currency"}
    bad_currency2 = [
        f for f in _run(_data(currency="ZZZ")) if f.rule_code == "INVALID_FIELD_FORMAT"
    ]
    assert {f.field for f in bad_currency2} == {"currency"}

    negative = [f for f in _run(_data(subtotal=-1.0)) if f.rule_code == "INVALID_FIELD_FORMAT"]
    assert any(f.field == "subtotal" for f in negative)

    bad_total = [f for f in _run(_data(total="abc")) if f.rule_code == "INVALID_FIELD_FORMAT"]
    assert {f.field for f in bad_total} == {"total"}


def test_invalid_field_format_bad_line_items() -> None:
    items = [
        {
            "line_no": 1,
            "description": "",
            "quantity": 0,
            "unit_price": -1,
            "tax_rate": 150,
            "amount": None,
        },
    ]
    findings = [f for f in _run(_data(line_items=items)) if f.rule_code == "INVALID_FIELD_FORMAT"]
    fields = {f.field for f in findings}
    assert fields == {
        "line_items.0.description",
        "line_items.0.quantity",
        "line_items.0.unit_price",
        "line_items.0.tax_rate",
        "line_items.0.amount",
    }


def test_date_out_of_range_edges() -> None:
    # >30 days in the future fires; within 30 days passes.
    assert "DATE_OUT_OF_RANGE" in _codes_of(_run(_data(invoice_date="2027-02-01")))
    assert "DATE_OUT_OF_RANGE" not in _codes_of(_run(_data(invoice_date="2027-01-21")))
    assert "DATE_OUT_OF_RANGE" not in _codes_of(_run(_data(invoice_date="2027-01-20")))
    # Year < 2000 fires; 2000 passes.
    assert "DATE_OUT_OF_RANGE" in _codes_of(_run(_data(invoice_date="1999-12-31")))
    assert "DATE_OUT_OF_RANGE" not in _codes_of(_run(_data(invoice_date="2000-01-01")))
    findings = [f for f in _run(_data(due_date="2027-06-01")) if f.rule_code == "DATE_OUT_OF_RANGE"]
    assert findings and findings[0].field == "due_date"
    assert findings[0].severity == "warning" and findings[0].blocks_auto_approval is False


def test_line_item_math_tolerance_edges() -> None:
    def item(amount: float) -> list[dict[str, Any]]:
        return [
            {
                "line_no": 1,
                "description": "X",
                "quantity": 3,
                "unit_price": 10.0,
                "tax_rate": None,
                "amount": amount,
            }
        ]

    # expected 30.00; tolerance = max(0.02, 30 * 0.001) = 0.03
    assert "LINE_ITEM_MATH" not in _codes_of(_run(_data(line_items=item(30.03), subtotal=30.03)))
    assert "LINE_ITEM_MATH" in _codes_of(_run(_data(line_items=item(30.04), subtotal=30.04)))
    # Large expected: tolerance scales with rel_tol (100 * 100 = 10000 -> 10.00)
    big = [
        {
            "line_no": 1,
            "description": "X",
            "quantity": 100,
            "unit_price": 100.0,
            "tax_rate": None,
            "amount": 10009.99,
        }
    ]
    assert "LINE_ITEM_MATH" not in _codes_of(_run(_data(line_items=big, subtotal=10009.99)))
    big[0]["amount"] = 10010.01
    assert "LINE_ITEM_MATH" in _codes_of(_run(_data(line_items=big, subtotal=10010.01)))


def test_subtotal_mismatch_fire_and_tolerance() -> None:
    ok = _run(_data(subtotal=1200.0))
    assert "SUBTOTAL_MISMATCH" not in _codes_of(ok)
    # tolerance = max(0.02, 1200 * 0.001) = 1.20
    ok_edge = _run(_data(subtotal=1201.2, total=1321.2))
    assert "SUBTOTAL_MISMATCH" not in _codes_of(ok_edge)
    bad = _run(_data(subtotal=1201.21, total=1321.21))
    finding = [f for f in bad if f.rule_code == "SUBTOTAL_MISMATCH"][0]
    assert finding.severity == "error" and finding.blocks_auto_approval
    assert finding.expected == "1200.00" and finding.actual == "1201.21"


def test_total_mismatch_and_tax_inclusive_alternative() -> None:
    assert "TOTAL_MISMATCH" in _codes_of(_run(_data(total=1330.0)))
    # tax-inclusive variant: total == subtotal with tax stated -> accepted.
    assert "TOTAL_MISMATCH" not in _codes_of(_run(_data(subtotal=100.0, tax=10.0, total=100.0)))
    # normal arithmetic tolerance
    assert "TOTAL_MISMATCH" not in _codes_of(_run(_data(subtotal=100.0, tax=10.0, total=110.1)))
    assert "TOTAL_MISMATCH" in _codes_of(_run(_data(subtotal=100.0, tax=10.0, total=110.2)))


def test_incomplete_totals() -> None:
    missing_tax = _run(_data(tax=None, subtotal=100.0, total=105.0))
    finding = [f for f in missing_tax if f.rule_code == "INCOMPLETE_TOTALS"][0]
    assert finding.severity == "warning" and finding.blocks_auto_approval
    assert finding.detail["missing"] == ["tax"]

    missing_subtotal = _run(_data(subtotal=None, tax=10.0, total=110.0))
    finding = [f for f in missing_subtotal if f.rule_code == "INCOMPLETE_TOTALS"][0]
    assert finding.detail["missing"] == ["subtotal"]

    # Tax missing but total == subtotal: verifiable (tax-free) -> no finding.
    assert "INCOMPLETE_TOTALS" not in _codes_of(_run(_data(tax=None, subtotal=100.0, total=100.0)))
    assert "INCOMPLETE_TOTALS" not in _codes_of(_run(_data(subtotal=100.0, tax=10.0, total=110.0)))


def test_tax_rate_mismatch_single_rate_only() -> None:
    items = [
        {
            "line_no": 1,
            "description": "X",
            "quantity": 1,
            "unit_price": 1000.0,
            "tax_rate": 10.0,
            "amount": 1000.0,
        }
    ]
    ok = _run(_data(line_items=items, subtotal=1000.0, tax=100.0, total=1100.0))
    assert "TAX_RATE_MISMATCH" not in _codes_of(ok)
    bad = _run(_data(line_items=items, subtotal=1000.0, tax=120.0, total=1120.0))
    finding = [f for f in bad if f.rule_code == "TAX_RATE_MISMATCH"][0]
    assert finding.severity == "warning" and finding.blocks_auto_approval is False
    assert finding.expected == "100.00" and finding.actual == "120.00"
    # Mixed rates cannot be verified against a single tax figure -> no finding.
    mixed = [
        {
            "line_no": 1,
            "description": "A",
            "quantity": 1,
            "unit_price": 50.0,
            "tax_rate": 10.0,
            "amount": 50.0,
        },
        {
            "line_no": 2,
            "description": "B",
            "quantity": 1,
            "unit_price": 50.0,
            "tax_rate": 5.0,
            "amount": 50.0,
        },
    ]
    assert "TAX_RATE_MISMATCH" not in _codes_of(
        _run(_data(line_items=mixed, subtotal=100.0, tax=15.0, total=115.0))
    )


def _candidate(**overrides: Any) -> dict[str, Any]:
    candidate: dict[str, Any] = {
        "document_id": "11111111-1111-1111-1111-111111111111",
        "supplier_name_norm": "acmesuppliesltd",
        "supplier_name": "Acme Supplies Ltd",
        "invoice_number_norm": "inv1",
        "invoice_number": "INV-1",
        "invoice_date": "2026-01-15",
        "total": 1320.0,
    }
    candidate.update(overrides)
    return candidate


def test_duplicate_invoice_exact_and_trigram_supplier() -> None:
    exact = _run(_data(), context=ValidationContext(duplicate_candidates=[_candidate()]))
    finding = [f for f in exact if f.rule_code == "DUPLICATE_INVOICE"][0]
    assert finding.severity == "error" and finding.blocks_auto_approval
    assert finding.detail["candidate_document_id"].startswith("11111111")
    assert finding.detail["matched_on"] == "supplier+invoice_number"

    # "ACME SUPPLIES LTD" (DB norm acmesuppliesltd) vs current "Acme Supplies Limited"
    variant = _run(
        _data(supplier_name="Acme Supplies Limited"),
        context=ValidationContext(duplicate_candidates=[_candidate()]),
    )
    assert "DUPLICATE_INVOICE" in _codes_of(variant)

    # Different supplier -> no duplicate finding.
    other = _run(
        _data(supplier_name="Globex Corporation"),
        context=ValidationContext(duplicate_candidates=[_candidate()]),
    )
    assert "DUPLICATE_INVOICE" not in _codes_of(other)


def test_possible_duplicate_key_and_near_duplicate_signal() -> None:
    # Same supplier, date and total but different invoice number.
    candidate = _candidate(invoice_number_norm="inv2", invoice_number="INV-2")
    findings = _run(_data(), context=ValidationContext(duplicate_candidates=[candidate]))
    possible = [f for f in findings if f.rule_code == "POSSIBLE_DUPLICATE"]
    assert len(possible) == 1
    assert possible[0].blocks_auto_approval and possible[0].severity == "warning"
    assert possible[0].detail["matched_on"] == "supplier+date+total"
    assert "DUPLICATE_INVOICE" not in _codes_of(findings)

    # Total outside tolerance -> no match.
    far = _candidate(invoice_number_norm="inv2", invoice_number="INV-2", total=1500.0)
    assert "POSSIBLE_DUPLICATE" not in _codes_of(
        _run(_data(), context=ValidationContext(duplicate_candidates=[far]))
    )
    # Different date -> no match.
    other_date = _candidate(
        invoice_number_norm="inv2", invoice_number="INV-2", invoice_date="2026-02-01"
    )
    assert "POSSIBLE_DUPLICATE" not in _codes_of(
        _run(_data(), context=ValidationContext(duplicate_candidates=[other_date]))
    )

    # Near-duplicate signal without any key match -> generic POSSIBLE_DUPLICATE.
    near = ValidationContext(
        near_duplicate={
            "document_id": "22222222-2222-2222-2222-222222222222",
            "reason": "perceptual_hash",
        }
    )
    findings = _run(_data(), context=near)
    possible = [f for f in findings if f.rule_code == "POSSIBLE_DUPLICATE"]
    assert len(possible) == 1 and possible[0].detail["matched_on"] == "perceptual_hash"

    # DUPLICATE_INVOICE already fired for the same document -> no duplicate POSSIBLE finding.
    dup = _run(
        _data(),
        context=ValidationContext(
            duplicate_candidates=[_candidate()],
            near_duplicate={
                "document_id": "11111111-1111-1111-1111-111111111111",
                "reason": "fuzzy_invoice_key",
            },
        ),
    )
    assert "DUPLICATE_INVOICE" in _codes_of(dup)
    assert "POSSIBLE_DUPLICATE" not in _codes_of(dup)


def test_duplicate_file_info_non_blocking() -> None:
    findings = _run(
        _data(),
        context=ValidationContext(exact_duplicate="33333333-3333-3333-3333-333333333333"),
    )
    finding = [f for f in findings if f.rule_code == "DUPLICATE_FILE"][0]
    assert finding.severity == "info" and finding.blocks_auto_approval is False


def test_duplicate_line_item() -> None:
    items = [
        {
            "line_no": 1,
            "description": "Widget A",
            "quantity": 1,
            "unit_price": 10.0,
            "tax_rate": None,
            "amount": 10.0,
        },
        {
            "line_no": 2,
            "description": "widget a",
            "quantity": 1,
            "unit_price": 10.0,
            "tax_rate": None,
            "amount": 10.01,
        },
    ]
    findings = _run(_data(line_items=items, subtotal=20.01, tax=0.0, total=20.01))
    dup = [f for f in findings if f.rule_code == "DUPLICATE_LINE_ITEM"]
    assert len(dup) == 1 and dup[0].blocks_auto_approval is False
    assert dup[0].detail == {"first_index": 0, "index": 1, "amount": "10.01"}

    distinct = [dict(items[0]), dict(items[1], amount=15.0, description="Other")]
    assert "DUPLICATE_LINE_ITEM" not in _codes_of(
        _run(_data(line_items=distinct, subtotal=25.0, tax=0.0, total=25.0))
    )


def test_low_confidence_field_thresholds() -> None:
    findings = _run(_data(), confidence=_conf(invoice_number=0.5))
    low = [f for f in findings if f.rule_code == "LOW_CONFIDENCE_FIELD"]
    assert [f.field for f in low] == ["invoice_number"]
    assert low[0].expected == ">= 0.70" and low[0].actual == "0.50"
    assert low[0].blocks_auto_approval

    assert "LOW_CONFIDENCE_FIELD" in _codes_of(_run(_data(), confidence=_conf(currency=0.69)))
    assert "LOW_CONFIDENCE_FIELD" not in _codes_of(_run(_data(), confidence=_conf(currency=0.70)))
    # Non-core field confidence is not checked.
    assert "LOW_CONFIDENCE_FIELD" not in _codes_of(
        _run(_data(), confidence={**_conf(), "due_date": 0.1})
    )
    # No confidence dict -> rule skipped (legacy callers).
    assert "LOW_CONFIDENCE_FIELD" not in _codes_of(_run(_data()))
    # Null field with low confidence does not fire.
    assert "LOW_CONFIDENCE_FIELD" not in _codes_of(
        _run(_data(due_date=None), confidence=_conf(due_date=0.0))
    )


def test_low_ocr_quality_and_unreadable_pages() -> None:
    bad_page = {
        "page_no": 1,
        "source": "ocr",
        "char_count": 100,
        "quality": {"score": 0.4},
        "mean_conf": 0.9,
    }
    findings = _run(_data(), context=ValidationContext(pages=[bad_page]))
    low = [f for f in findings if f.rule_code == "LOW_OCR_QUALITY"]
    assert len(low) == 1 and low[0].blocks_auto_approval

    bad_conf = {
        "page_no": 2,
        "source": "ocr",
        "char_count": 100,
        "quality": {"score": 0.9},
        "mean_conf": 0.5,
    }
    assert "LOW_OCR_QUALITY" in _codes_of(
        _run(_data(), context=ValidationContext(pages=[bad_conf]))
    )
    good = {
        "page_no": 1,
        "source": "ocr",
        "char_count": 100,
        "quality": {"score": 0.8},
        "mean_conf": 0.85,
    }
    assert "LOW_OCR_QUALITY" not in _codes_of(
        _run(_data(), context=ValidationContext(pages=[good]))
    )
    text_layer = {
        "page_no": 1,
        "source": "text_layer",
        "char_count": 100,
        "quality": {"score": 0.1},
        "mean_conf": 0.1,
    }
    assert "LOW_OCR_QUALITY" not in _codes_of(
        _run(_data(), context=ValidationContext(pages=[text_layer]))
    )

    unreadable = {"page_no": 3, "source": "ocr", "char_count": 3}
    findings = _run(_data(), context=ValidationContext(pages=[unreadable]))
    bad = [f for f in findings if f.rule_code == "UNREADABLE_PAGES"]
    assert len(bad) == 1 and bad[0].field == "pages.3" and bad[0].blocks_auto_approval
    ok_page = {"page_no": 1, "source": "text_layer", "char_count": 10}
    assert "UNREADABLE_PAGES" not in _codes_of(
        _run(_data(), context=ValidationContext(pages=[ok_page]))
    )
    sheet = {"page_no": 1, "source": "sheet", "char_count": 0}
    assert "UNREADABLE_PAGES" not in _codes_of(
        _run(_data(), context=ValidationContext(pages=[sheet]))
    )
    # Findings capped at 3 pages.
    many = [{"page_no": i, "source": "ocr", "char_count": 0} for i in range(1, 8)]
    assert (
        len(
            [
                f
                for f in _run(_data(), context=ValidationContext(pages=many))
                if f.rule_code == "UNREADABLE_PAGES"
            ]
        )
        == 3
    )


def test_cross_doc_mismatch() -> None:
    mismatches = [
        {
            "field": "total",
            "source_value": 1320.0,
            "target_value": 1300.0,
            "reconciliation_id": "rec-1",
        },
        {"field": "invoice_number", "source_value": "INV-1", "target_value": "INV-9"},
    ]
    findings = _run(_data(), context=ValidationContext(reconciliation_mismatches=mismatches))
    cross = [f for f in findings if f.rule_code == "CROSS_DOC_MISMATCH"]
    assert len(cross) == 2
    assert (
        cross[0].field == "total" and cross[0].expected == "1320.0" and cross[0].actual == "1300.0"
    )
    assert cross[0].severity == "error" and cross[0].blocks_auto_approval
    assert "CROSS_DOC_MISMATCH" not in _codes_of(_run(_data()))


def test_thresholds_are_configurable() -> None:
    loose = Thresholds(abs_tol=Decimal("0.50"), rel_tol=Decimal("0.001"), low_confidence=0.90)
    assert "TOTAL_MISMATCH" not in _codes_of(
        _run(
            _data(subtotal=100.0, tax=10.0, total=110.4),
            thresholds=Thresholds(abs_tol=Decimal("0.5"), rel_tol=Decimal("0.001")),
        )
    )
    assert "LOW_CONFIDENCE_FIELD" in _codes_of(
        _run(_data(), confidence=_conf(total=0.85), thresholds=loose)
    )
    strict = Thresholds(duplicate_supplier_similarity=0.99)
    typo = _run(
        _data(supplier_name="Acme Suplies Ltd"),
        context=ValidationContext(duplicate_candidates=[_candidate()]),
        thresholds=strict,
    )
    assert "DUPLICATE_INVOICE" not in _codes_of(typo)


def test_findings_are_ordered_by_registry() -> None:
    findings = _run(
        _data(invoice_number=None, currency=None, total=1400.0),
        confidence=_conf(invoice_number=0.1),
        context=ValidationContext(exact_duplicate="33333333-3333-3333-3333-333333333333"),
    )
    codes = _codes_of(findings)
    order = list(RULE_SPECS)
    positions = [order.index(code) for code in codes]
    assert positions == sorted(positions)
    assert codes.count("MISSING_REQUIRED_FIELD") == 1


def test_full_iso_4217_currency_codes_are_valid() -> None:
    for code in ("TWD", "HKD", "KRW", "THB", "VND", "NGN", "KES", "PLN"):
        findings = _run(_data(currency=code))
        bad = [f for f in findings if f.rule_code == "INVALID_FIELD_FORMAT"]
        assert bad == [], code
