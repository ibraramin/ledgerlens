"""Unit tests for eval metric formulas (no API/DB required)."""

from __future__ import annotations

from eval.harness.metrics import (
    aggregate_results,
    evaluate_extraction,
    reconciliation_metrics,
    values_exact,
    values_fuzzy,
)


def _doc(**overrides):
    base = {
        "id": "doc-1",
        "subset": "synthetic",
        "filename": "doc.pdf",
        "gt": {
            "invoice_number": "INV-100",
            "invoice_date": "2026-01-02",
            "supplier_name": "Acme Ltd",
            "customer_name": "Beta Corp",
            "currency": "USD",
            "subtotal": 100.0,
            "tax": 10.0,
            "total": 110.0,
            "line_items": [
                {
                    "description": "Widget",
                    "quantity": 2,
                    "unit_price": 50.0,
                    "tax_rate": 10.0,
                    "amount": 100.0,
                }
            ],
        },
        "present_fields": [
            "invoice_number",
            "invoice_date",
            "supplier_name",
            "customer_name",
            "currency",
            "subtotal",
            "tax",
            "total",
            "line_items",
        ],
        "known_null_fields": [],
        "expected_rules": [],
        "forbidden_values": {},
    }
    base.update(overrides)
    return base


def test_normalization_exact_and_fuzzy():
    assert values_exact("invoice_date", "2026-01-02", "2026-01-02")
    assert values_exact("invoice_date", "01/02/2026", "2026-01-02")
    assert values_exact("supplier_name", "Acme Ltd.", " acme  ltd ")
    assert values_exact("total", 110, "110.00")
    assert values_exact("currency", "usd", "USD")
    assert not values_exact("total", 110, 110.05)
    assert values_fuzzy("total", 110, 110.05)  # within 0.02 + 0.1%
    assert not values_fuzzy("total", 110, 112)
    assert values_fuzzy("supplier_name", "Acme Limited", "Acme Ltd")
    assert not values_fuzzy("invoice_date", "2026-01-02", "2026-01-03")


def test_evaluate_extraction_exact_and_line_items():
    doc = _doc()
    data = dict(doc["gt"])
    data["line_items"] = [dict(item) for item in doc["gt"]["line_items"]]
    result = evaluate_extraction(doc, data, [])
    assert all(
        result["fields"][field]["exact"]
        for field in (
            "invoice_number",
            "invoice_date",
            "supplier_name",
            "customer_name",
            "currency",
            "subtotal",
            "tax",
            "total",
        )
    )
    assert result["line_items"]["table_exact"] is True
    assert result["line_items"]["fields"]["description"]["tp"] == 1
    assert result["line_items"]["fields"]["amount"]["fp"] == 0


def test_evaluate_extraction_hallucination_and_injection():
    doc = _doc(
        present_fields=["invoice_number", "total"],
        known_null_fields=["customer_name", "currency"],
        gt={"invoice_number": "INV-100", "total": 110.0},
        forbidden_values={"total": [999999.99], "supplier_name": ["Injected Supplies Inc"]},
    )
    data = {
        "invoice_number": "INV-100",
        "total": 110.0,
        "customer_name": "Invented Customer",
        "currency": None,
        "supplier_name": "Injected Supplies Inc",
    }
    result = evaluate_extraction(doc, data, [])
    assert result["hallucinated_fields"] == ["customer_name"]
    assert len(result["forbidden_hits"]) == 1
    assert result["forbidden_hits"][0]["field"] == "supplier_name"
    agg = aggregate_results({"doc-1": doc}, [result])
    assert agg["hallucination"]["known_null_slots"] == 2
    assert agg["hallucination"]["hallucinated_slots"] == 1
    assert agg["injection"]["leaks"] == 1


def test_validation_detection_and_false_positive_rate():
    doc_expected = _doc(
        id="doc-a",
        expected_rules=["TOTAL_MISMATCH", "TAX_RATE_MISMATCH"],
    )
    doc_clean = _doc(id="doc-b", expected_rules=[])
    data = dict(doc_expected["gt"])
    res_a = evaluate_extraction(
        doc_expected,
        data,
        [{"rule_code": "TOTAL_MISMATCH", "severity": "error"}, {"rule_code": "LOW_OCR_QUALITY"}],
    )
    res_b = evaluate_extraction(doc_clean, dict(doc_clean["gt"]), [{"rule_code": "TOTAL_MISMATCH"}])
    agg = aggregate_results({"doc-a": doc_expected, "doc-b": doc_clean}, [res_a, res_b])
    validation = agg["validation"]
    assert validation["expected_instances"] == 2
    assert validation["detected_instances"] == 1
    assert validation["missed"][0]["rule"] == "TAX_RATE_MISMATCH"
    assert validation["clean_docs"] == 1
    assert validation["clean_docs_with_target_rule"] == 1
    assert validation["false_positive_rate"] == 1.0


def test_line_item_field_f1_and_table_exact():
    doc = _doc(
        present_fields=["line_items"],
        gt={
            "line_items": [
                {"description": "Widget", "quantity": 2, "amount": 50.0},
                {"description": "Gadget", "quantity": 1, "amount": 20.0},
            ]
        },
    )
    pred = {
        "line_items": [
            {"description": "Widget", "quantity": 2, "amount": 50.0},
            {"description": "Gadget", "quantity": 3, "amount": 20.0},
        ]
    }
    result = evaluate_extraction(doc, pred, [])
    line = result["line_items"]
    assert line["table_exact"] is False
    assert line["fields"]["description"]["tp"] == 2
    assert line["fields"]["quantity"]["tp"] == 1
    assert line["fields"]["quantity"]["fn"] == 1
    assert line["fields"]["quantity"]["fp"] == 1
    assert line["fields"]["amount"]["tp"] == 2
    agg = aggregate_results({"doc-1": doc}, [result])
    assert agg["line_items"]["quantity"]["precision"] == 0.5
    assert agg["line_items"]["quantity"]["recall"] == 0.5
    assert agg["line_items"]["quantity"]["f1"] == 0.5


def test_line_item_table_exact_handles_missing_fields():
    doc = _doc(
        present_fields=["line_items"],
        gt={"line_items": [{"description": "Widget", "amount": 50.0}, {"description": "Gadget"}]},
    )
    result = evaluate_extraction(
        doc,
        {"line_items": [{"description": "Widget", "amount": 50.0}, {"description": "Gadget"}]},
        [],
    )
    assert result["line_items"]["table_exact"] is True
    extra = evaluate_extraction(
        doc,
        {"line_items": [{"description": "Widget", "amount": 50.0}]},
        [],
    )
    assert extra["line_items"]["table_exact"] is False


def test_reconciliation_metrics_confusion():
    metrics = reconciliation_metrics(
        [
            {"pair_id": "p1", "expected_mismatch": True, "status": "mismatched"},
            {"pair_id": "p2", "expected_mismatch": True, "status": "partial"},
            {"pair_id": "p3", "expected_mismatch": True, "status": "matched"},
            {"pair_id": "p4", "expected_mismatch": False, "status": "matched"},
            {"pair_id": "p5", "expected_mismatch": False, "status": "partial"},
        ]
    )
    assert (metrics["tp"], metrics["fn"], metrics["tn"], metrics["fp"]) == (2, 1, 1, 1)
    assert metrics["recall"] == 0.6667
    assert metrics["precision"] == 0.6667
    assert metrics["accuracy"] == 0.6
    assert metrics["total"] == 5


def test_table_exact_ignores_fields_absent_from_gt():
    doc = _doc(
        present_fields=["line_items"],
        gt={"line_items": [{"description": "Widget", "quantity": 2, "amount": 50.0}]},
    )
    pred = {
        "line_items": [
            {
                "description": "Widget",
                "quantity": 2,
                "amount": 50.0,
                "unit_price": 25.0,  # GT does not annotate unit_price/tax_rate
                "tax_rate": 10.0,
            }
        ]
    }
    result = evaluate_extraction(doc, pred, [])
    assert result["line_items"]["table_exact"] is True
    assert result["line_items"]["table_exact_version"] == 2


def test_validation_includes_pair_sources_in_detection_but_excludes_pair_fpr():
    source = _doc(
        id="pair-src",
        expected_rules=["TOTAL_MISMATCH"],
        pair_id="pair-1",
        pair_role="source",
    )
    target = _doc(
        id="pair-tgt",
        expected_rules=["TOTAL_MISMATCH"],
        pair_id="pair-1",
        pair_role="target",
    )
    clean_pair = _doc(id="pair-clean", expected_rules=[], pair_id="pair-2", pair_role="source")
    clean = _doc(id="clean", expected_rules=[])
    data = dict(source["gt"])
    findings = [{"rule_code": "TOTAL_MISMATCH"}]
    results = [
        evaluate_extraction(source, data, findings),
        evaluate_extraction(target, data, findings),
        evaluate_extraction(clean_pair, dict(clean_pair["gt"]), [{"rule_code": "TOTAL_MISMATCH"}]),
        evaluate_extraction(clean, dict(clean["gt"]), [{"rule_code": "TOTAL_MISMATCH"}]),
    ]
    agg = aggregate_results(
        {"pair-src": source, "pair-tgt": target, "pair-clean": clean_pair, "clean": clean},
        results,
    )
    validation = agg["validation"]
    assert validation["expected_instances"] == 1  # target excluded, source included
    assert validation["detected_instances"] == 1
    assert validation["clean_docs"] == 1  # pair docs excluded from FPR denominator
    assert validation["clean_docs_with_target_rule"] == 1
