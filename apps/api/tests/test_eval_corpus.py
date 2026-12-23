"""Tests for eval corpus adapters, synthetic generator, and report rendering."""

from __future__ import annotations

import json
from pathlib import Path

from eval.datasets.adapters import load_public_documents, verify_public_files
from eval.harness.corpus import (
    docs_by_id,
    load_corpus,
    select_hybrid_docs,
    subset_counts,
)
from eval.harness.report import (
    check_results_block,
    merge_reports,
    render_results_block,
    replace_results_block,
)
from eval.synth.generate import generate_synthetic_corpus

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_synthetic_smoke_generator_is_deterministic(tmp_path):
    first = generate_synthetic_corpus(tmp_path / "first", seed=42, smoke=True)
    second = generate_synthetic_corpus(tmp_path / "second", seed=42, smoke=True)
    first_docs = [doc.to_dict() for doc in first]
    second_docs = [doc.to_dict() for doc in second]
    assert len(first_docs) == len(second_docs) >= 10
    assert [d["filename"] for d in first_docs] == [d["filename"] for d in second_docs]
    assert [d["layout"] for d in first_docs] == [d["layout"] for d in second_docs]
    assert all(Path(d["file"]).exists() for d in first_docs)
    # Prompt-injection + paired + expected-failure coverage in smoke too.
    assert any(d["forbidden_values"] for d in first_docs)
    assert any(d["pair_id"] for d in first_docs)
    assert any(d["expected_failure_codes"] for d in first_docs)


def test_synthetic_full_corpus_counts_and_holds(tmp_path):
    docs = [doc.to_dict() for doc in generate_synthetic_corpus(tmp_path / "full", seed=42)]
    core = [d for d in docs if d["id"].startswith("synth-") and not d["expected_failure_codes"]]
    assert len(core) == 150
    layouts = {d["layout"] for d in core}
    assert len(layouts) >= 10
    assert len({d["variant"] for d in core}) >= 5
    suffixes = {Path(d["filename"]).suffix for d in core if d["kind"] == "image"}
    assert {".jpg", ".png", ".tiff"} <= suffixes
    assert any(d["forbidden_values"] for d in core)
    pairs = [d for d in docs if d["pair_id"]]
    assert len({d["pair_id"] for d in pairs}) == 30
    assert sum(1 for d in pairs if d["pair_expected_mismatch"]) == 12
    assert sum(1 for d in docs if d["expected_failure_codes"]) >= 1
    assert all(Path(d["file"]).exists() for d in docs)
    # Generated files must live outside git-tracked paths: every output is under tmp_path.
    assert all(str(Path(d["file"])).startswith(str(tmp_path)) for d in docs)


def test_public_adapters_unique_ids_if_data_present():
    manifest = REPO_ROOT / "eval" / "manifest.json"
    if not manifest.exists():
        return
    try:
        docs = load_public_documents(REPO_ROOT)
    except FileNotFoundError:
        return
    if not docs:
        return
    if verify_public_files(REPO_ROOT, docs):
        return
    ids = [doc.id for doc in docs]
    assert len(ids) == len(set(ids))
    assert len(docs) == 375
    assert {doc.subset for doc in docs} == {"cord", "sroie", "synth", "confbench"}
    # GT coverage exclusions follow ADR-0005.
    cord = next(doc for doc in docs if doc.subset == "cord")
    assert "total" in cord.present_fields
    assert "invoice_number" not in cord.present_fields
    confidence = next(doc for doc in docs if doc.subset == "confbench")
    assert "customer_name" in confidence.present_fields
    assert "subtotal" not in confidence.present_fields
    synth = next(doc for doc in docs if doc.subset == "synth")
    assert synth.file.endswith(".png")
    assert synth.filename.endswith(".jpg")  # JPEG bytes shipped under .png names


def test_hybrid_sample_is_fixed_and_sized():
    try:
        docs = load_corpus(REPO_ROOT, "all")
    except FileNotFoundError:
        return
    if len(docs) < 500:
        return
    sample = select_hybrid_docs(docs, seed=42)
    counts = subset_counts(sample)
    assert counts["cord"] == 30
    assert counts["sroie"] == 30
    assert counts["synth"] == 30
    assert counts["confbench"] == 30
    assert counts["synthetic"] == 60
    assert len(sample) == 180
    assert len({d["id"] for d in sample}) == len(sample)
    synthetic = [d for d in sample if d["subset"] == "synthetic"]
    assert all(d["variant"] != "hostile_edge" for d in synthetic)
    assert sum(1 for d in synthetic if d["meta"].get("prompt_injection")) == 5
    assert sum(1 for d in synthetic if d["variant"] == "digital") == 30
    # Selecting again is stable.
    again = select_hybrid_docs(docs, seed=42)
    assert [d["id"] for d in sample] == [d["id"] for d in again]


def _minimal_raw():
    doc = {
        "id": "doc-1",
        "subset": "synthetic",
        "filename": "doc.pdf",
        "gt": {
            "invoice_number": "INV-1",
            "invoice_date": "2026-01-02",
            "supplier_name": "Acme Ltd",
            "currency": "USD",
            "subtotal": 100.0,
            "tax": 10.0,
            "total": 110.0,
            "line_items": [
                {
                    "description": "Widget",
                    "quantity": 2,
                    "unit_price": 50.0,
                    "amount": 100.0,
                    "tax_rate": 10.0,
                }
            ],
        },
        "present_fields": [
            "invoice_number",
            "invoice_date",
            "supplier_name",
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
    result = {
        "doc_id": "doc-1",
        "subset": "synthetic",
        "fields": {
            field: {
                "evaluated": True,
                "exact": True,
                "fuzzy": True,
                "gt": doc["gt"].get(field),
                "pred": doc["gt"].get(field),
            }
            for field in (
                "invoice_number",
                "invoice_date",
                "supplier_name",
                "currency",
                "subtotal",
                "tax",
                "total",
            )
        }
        | {"customer_name": {"evaluated": False}},
        "line_items": {
            "evaluated": True,
            "table_exact": True,
            "fields": {
                field: {"evaluated": True, "tp": 1, "fp": 0, "fn": 0}
                for field in ("description", "quantity", "unit_price", "tax_rate", "amount")
            },
        },
        "known_null_fields": [],
        "hallucinated_fields": [],
        "forbidden_hits": [],
        "expected_rules": [],
        "detected_rules": [],
        "expected_rules_detected": [],
        "unexpected_target_rules": [],
        "target_rule_findings": [],
        "finding_count": 0,
    }
    return {
        "schema": "ledgerlens-eval-raw/1",
        "mode": "deterministic",
        "suite": "smoke",
        "generated_at": "2026-12-24T00:00:00+00:00",
        "git_commit": "testcommit",
        "environment": {"python": "test"},
        "documents": [doc],
        "results": [result],
        "failures": [],
        "expected_failures": [],
        "reconciliation": {
            "total": 0,
            "precision": 0,
            "recall": 0,
            "f1": 0,
            "accuracy": 0,
            "rows": [],
        },
        "search": None,
        "timing": {"documents_total": 1, "documents_completed": 1},
    }


def test_report_merge_and_doc_block_check(tmp_path):
    raw = _minimal_raw()
    report = merge_reports(raw, None)
    assert report["schema"] == "ledgerlens-eval/1"
    assert report["runs"]["deterministic"]["documents_completed"] == 1
    block = render_results_block(report)
    assert "<!-- EVAL_RESULTS_START -->" in block
    assert "deterministic" in block
    doc = tmp_path / "EVALUATION.md"
    doc.write_text(
        "# Test\n\n<!-- EVAL_RESULTS_START -->\nold\n<!-- EVAL_RESULTS_END -->\n",
        encoding="utf-8",
    )
    updated = replace_results_block(doc.read_text(encoding="utf-8"), block)
    doc.write_text(updated, encoding="utf-8")
    assert check_results_block(doc, report) is True
    report["runs"]["deterministic"]["documents_completed"] = 99
    assert check_results_block(doc, report) is False


def test_report_json_serializable_and_docs_by_id():
    docs = load_corpus(REPO_ROOT, "smoke")
    by_id = docs_by_id(docs)
    assert len(by_id) == len(docs)
    json.dumps(docs, default=str)
