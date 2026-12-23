"""Merge raw evaluation passes into the committed report and rendered docs block."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eval.harness.metrics import aggregate_results

EVAL_RESULTS_START = "<!-- EVAL_RESULTS_START -->"
EVAL_RESULTS_END = "<!-- EVAL_RESULTS_END -->"
SCALAR_FIELDS = (
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "currency",
    "subtotal",
    "tax",
    "total",
)
LINE_ITEM_FIELDS = ("description", "quantity", "unit_price", "tax_rate", "amount")


def _run_section(raw: dict[str, Any]) -> dict[str, Any]:
    docs_by_id = {str(doc["id"]): doc for doc in raw.get("documents", [])}
    metrics = aggregate_results(
        docs_by_id,
        raw.get("results", []),
        reconciliation=raw.get("reconciliation") or {},
        failures=raw.get("failures", []),
    )
    return {
        "mode": raw.get("mode"),
        "suite": raw.get("suite"),
        "generated_at": raw.get("generated_at"),
        "git_commit": raw.get("git_commit"),
        "environment": raw.get("environment"),
        "documents_total": len(raw.get("documents", [])),
        "documents_completed": len(raw.get("results", [])),
        "expected_failures": raw.get("expected_failures", []),
        "failures": raw.get("failures", []),
        "timing": raw.get("timing"),
        "metrics": metrics,
        "reconciliation": raw.get("reconciliation") or {},
        "search": raw.get("search"),
    }


def merge_reports(
    deterministic_raw: dict[str, Any],
    hybrid_raw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    deterministic = _run_section(deterministic_raw)
    runs: dict[str, Any] = {"deterministic": deterministic}
    ablation: dict[str, Any] | None = None
    if hybrid_raw is not None:
        hybrid = _run_section(hybrid_raw)
        runs["hybrid"] = hybrid
        det_docs = {str(d["id"]): d for d in deterministic_raw.get("documents", [])}
        hyb_docs = {str(d["id"]): d for d in hybrid_raw.get("documents", [])}
        hyb_ids = {str(r["doc_id"]) for r in hybrid_raw.get("results", [])}
        det_subset = [
            r
            for r in deterministic_raw.get("results", [])
            if str(r["doc_id"]) in hyb_ids
        ]
        shared_docs = {k: v for k, v in det_docs.items() if k in hyb_ids}
        det_sample = aggregate_results(
            shared_docs,
            det_subset,
            reconciliation={},
            failures=[],
        )
        hyb_sample = aggregate_results(
            hyb_docs,
            hybrid_raw.get("results", []),
            reconciliation={},
            failures=[],
        )
        delta_fields: dict[str, float] = {}
        for field in SCALAR_FIELDS:
            left = det_sample["scalar"][field]
            right = hyb_sample["scalar"][field]
            delta_fields[field] = round(
                float(right.get("f1", 0.0)) - float(left.get("f1", 0.0)), 4
            )
        ablation = {
            "sample_docs": len(hyb_ids),
            "deterministic": det_sample,
            "hybrid": hyb_sample,
            "delta_scalar_f1": delta_fields,
        }
    report = {
        "schema": "ledgerlens-eval/1",
        "generated_at": datetime.now(UTC).isoformat(),
        "seed": int(deterministic_raw.get("seed", 42)),
        "git_commit": deterministic_raw.get("git_commit"),
        "environment": deterministic_raw.get("environment"),
        "runs": runs,
        "ablation": ablation,
    }
    return report


def _macro_f1(metrics: dict[str, Any]) -> float:
    values = [
        float(bucket.get("f1", 0.0))
        for bucket in (metrics.get("scalar") or {}).values()
        if int(bucket.get("gt_present", 0)) > 0
    ]
    return round(sum(values) / len(values), 4) if values else 0.0


def _macro(buckets: dict[str, Any], key: str) -> float:
    values = [
        float(bucket.get(key, 0.0))
        for bucket in buckets.values()
        if int(bucket.get("gt_present", 0)) > 0
    ]
    return round(sum(values) / len(values), 4) if values else 0.0


def _macro_exact(metrics: dict[str, Any]) -> float:
    values = [
        float(bucket.get("exact_accuracy", 0.0))
        for bucket in (metrics.get("scalar") or {}).values()
        if int(bucket.get("gt_present", 0)) > 0
    ]
    return round(sum(values) / len(values), 4) if values else 0.0


def _pct(value: Any) -> str:
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return "n/a"


def _num(value: Any, digits: int = 3) -> str:
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "n/a"


def render_results_block(report: dict[str, Any]) -> str:
    runs = report.get("runs") or {}
    deterministic = runs.get("deterministic") or {}
    hybrid = runs.get("hybrid")
    lines: list[str] = [
        EVAL_RESULTS_START,
        f"*Report generated: {report.get('generated_at')} · seed {report.get('seed')} · "
        f"commit `{report.get('git_commit')}`*",
        "",
        "| Run | Docs evaluated | Expected failures | Unexpected failures | Macro field F1 | "
        "Macro exact acc | Table exact | Validation det/FPR | Hallucination rate | "
        "Reconciliation F1 |",
        "|---|---:|---:|---:|---:|---:|---:|---|---|---|",
    ]
    for label in ("deterministic", "hybrid"):
        run = runs.get(label)
        if not run:
            continue
        metrics = run["metrics"]
        table = metrics["table_exact"]
        validation = metrics["validation"]
        hallucination = metrics["hallucination"]
        rec = metrics.get("reconciliation") or {}
        rec_cell = _num(rec.get("f1")) if int(rec.get("total", 0)) else "—"
        lines.append(
            f"| {label} | {run['documents_completed']} | {len(run['expected_failures'])} | "
            f"{len(run['failures'])} | {_num(_macro_f1(metrics))} | "
            f"{_num(_macro_exact(metrics))} | {_pct(table.get('table_exact_rate'))} | "
            f"{_pct(validation.get('detection_rate'))} / "
            f"{_pct(validation.get('false_positive_rate'))} | "
            f"{_pct(hallucination.get('hallucination_rate'))} | {rec_cell} |"
        )
    lines += [
        "",
        "### Per-corpus accuracy",
        "",
        "| Run | Corpus | Docs | Macro exact | Macro F1 | Table exact | Validation det/FPR |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for label in ("deterministic", "hybrid"):
        run = runs.get(label)
        if not run:
            continue
        run_metrics = run["metrics"]
        by_subset = run_metrics.get("by_subset") or {}
        for subset in sorted(by_subset):
            section = by_subset[subset]
            scalars = section.get("scalars", {})
            det_rate = ""
            if subset == "synthetic":
                val = run_metrics.get("validation") or {}
                det_rate = (
                    f"{_pct(val.get('detection_rate'))} / "
                    f"{_pct(val.get('false_positive_rate'))}"
                )
            table_cell = (
                _pct(section.get("table_exact_rate"))
                if section.get("table_evaluated_docs")
                else "—"
            )
            lines.append(
                f"| {label} | {subset} | {section.get('documents_evaluated', 0)} | "
                f"{_num(_macro(scalars, 'exact_accuracy'))} | "
                f"{_num(_macro(scalars, 'f1'))} | {table_cell} | {det_rate or '—'} |"
            )
    ablation = report.get("ablation")
    if ablation:
        lines += [
            "",
            f"### Ablation on the shared {ablation.get('sample_docs', 0)}-doc hybrid sample",
            "",
            "| Run on shared sample | Macro exact | Macro F1 | Table exact |",
            "|---|---:|---:|---:|",
        ]
        for label, key in (("deterministic", "deterministic"), ("hybrid", "hybrid")):
            sample = (ablation or {}).get(key) or {}
            table = sample.get("table_exact") or {}
            table_cell = _pct(table.get("table_exact_rate")) if table.get("evaluated_docs") else "—"
            lines.append(
                f"| {label} | {_num(_macro(sample.get('scalar') or {}, 'exact_accuracy'))} | "
                f"{_num(_macro(sample.get('scalar') or {}, 'f1'))} | {table_cell} |"
            )
    lines += [
        "",
        "### Field metrics",
        "",
        "| Field | Deterministic exact | Deterministic F1 | Hybrid exact | Hybrid F1 |",
        "|---|---:|---:|---:|---:|",
    ]
    det_scalar = deterministic.get("metrics", {}).get("scalar", {})
    hyb_scalar = (hybrid or {}).get("metrics", {}).get("scalar", {}) if hybrid else {}
    for field in SCALAR_FIELDS:
        left = det_scalar.get(field, {})
        right = hyb_scalar.get(field, {}) if hyb_scalar else {}
        lines.append(
            f"| {field} | {_pct(left.get('exact_accuracy'))} | {_num(left.get('f1'))} | "
            f"{_pct(right.get('exact_accuracy')) if right else '—'} | "
            f"{_num(right.get('f1')) if right else '—'} |"
        )
    lines += [
        "",
        "### Line items",
        "",
        "| Field | Deterministic precision | Deterministic recall | Deterministic F1 | "
        "Hybrid F1 |",
        "|---|---:|---:|---:|---:|",
    ]
    det_line = deterministic.get("metrics", {}).get("line_items", {})
    hyb_line = (hybrid or {}).get("metrics", {}).get("line_items", {}) if hybrid else {}
    for field in LINE_ITEM_FIELDS:
        left = det_line.get(field, {})
        right = hyb_line.get(field, {}) if hyb_line else {}
        lines.append(
            f"| {field} | {_pct(left.get('precision'))} | {_pct(left.get('recall'))} | "
            f"{_num(left.get('f1'))} | {_num(right.get('f1')) if right else '—'} |"
        )
    det_table = deterministic.get("metrics", {}).get("table_exact", {}).get("table_exact_rate")
    text = f"Table exact match: deterministic {_pct(det_table)}"
    if hybrid:
        hyb_table = hybrid.get("metrics", {}).get("table_exact", {}).get("table_exact_rate")
        text += f", hybrid {_pct(hyb_table)}"
    lines += [
        "",
        text + ".",
        "",
        "### Validation, reliability, and search",
        "",
        "| Check | Value |",
        "|---|---|",
    ]
    for label in ("deterministic", "hybrid"):
        run = runs.get(label)
        if not run:
            continue
        metrics = run["metrics"]
        val = metrics["validation"]
        lines.append(
            f"| {label} validation detection | {val.get('detected_instances')} / "
            f"{val.get('expected_instances')} ({_pct(val.get('detection_rate'))}) |"
        )
        lines.append(
            f"| {label} validation false positives | {val.get('clean_docs_with_target_rule')} / "
            f"{val.get('clean_docs')} clean docs ({_pct(val.get('false_positive_rate'))}) |"
        )
        halluc = metrics["hallucination"]
        lines.append(
            f"| {label} explicit-null hallucination | "
            f"{halluc.get('hallucinated_slots')} / {halluc.get('known_null_slots')} slots "
            f"({_pct(halluc.get('hallucination_rate'))}) |"
        )
        lines.append(
            f"| {label} injection leakage | {metrics['injection'].get('leaks')} leaks across "
            f"{metrics['injection'].get('docs')} docs |"
        )
        rec = metrics.get("reconciliation") or {}
        if rec.get("total"):
            lines.append(
                f"| {label} reconciliation | P {_pct(rec.get('precision'))} / "
                f"R {_pct(rec.get('recall'))} / F1 {_num(rec.get('f1'))} / acc "
                f"{_pct(rec.get('accuracy'))} (n={rec.get('total')}) |"
            )
    search = deterministic.get("search") or {}
    for label, data in (search.get("modes") or {}).items():
        lines.append(
            f"| Search {label} | MRR {_num(data.get('mrr'), 4)} · nDCG@10 "
            f"{_num(data.get('ndcg@10'), 4)} · p95 wall "
            f"{_num((data.get('wall_ms') or {}).get('p95'), 2)} ms |"
        )
    lines.append(EVAL_RESULTS_END)
    return "\n".join(lines) + "\n"


def replace_results_block(doc_text: str, block: str) -> str:
    if EVAL_RESULTS_START in doc_text and EVAL_RESULTS_END in doc_text:
        before, rest = doc_text.split(EVAL_RESULTS_START, 1)
        _old, after = rest.split(EVAL_RESULTS_END, 1)
        return before + block.rstrip("\n") + after
    raise ValueError("docs/EVALUATION.md is missing EVAL_RESULTS_START/END markers")


def check_results_block(doc_path: Path, report: dict[str, Any]) -> bool:
    current = doc_path.read_text(encoding="utf-8")
    expected = render_results_block(report)
    if EVAL_RESULTS_START not in current or EVAL_RESULTS_END not in current:
        return False
    before, rest = current.split(EVAL_RESULTS_START, 1)
    _old, after = rest.split(EVAL_RESULTS_END, 1)
    current_block = (
        EVAL_RESULTS_START + rest.split(EVAL_RESULTS_END, 1)[0] + EVAL_RESULTS_END + "\n"
    )
    return current_block == expected


def write_summary(report: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    block = render_results_block(report)
    path.write_text("# LedgerLens evaluation summary\n\n" + block, encoding="utf-8")


def load_report(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))
