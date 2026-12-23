"""Metric computation for LedgerLens evaluation reports.

Pure functions over canonical GT and API extraction payloads. No database or network
access, so every formula is covered by unit tests.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from datetime import datetime
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from typing import Any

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
MONEY_FIELDS = {"subtotal", "tax", "total", "unit_price", "amount"}
QUANTITY_FIELDS = {"quantity", "tax_rate"}
TEXT_FIELDS = {"supplier_name", "customer_name", "description"}
DATE_FIELDS = {"invoice_date"}

TARGET_RULES = {
    "MISSING_REQUIRED_FIELD",
    "CURRENCY_MISSING",
    "INVALID_FIELD_FORMAT",
    "DATE_OUT_OF_RANGE",
    "LINE_ITEM_MATH",
    "SUBTOTAL_MISMATCH",
    "TOTAL_MISMATCH",
    "INCOMPLETE_TOTALS",
    "TAX_RATE_MISMATCH",
    "DUPLICATE_INVOICE",
    "POSSIBLE_DUPLICATE",
    "DUPLICATE_LINE_ITEM",
}

DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y.%m.%d",
    "%m/%d/%Y",
    "%m/%d/%y",
    "%d/%m/%Y",
    "%d/%m/%y",
    "%B %d, %Y",
    "%B %d %Y",
    "%b %d, %Y",
    "%b %d %Y",
    "%d %B %Y",
    "%d %b %Y",
    "%d %b, %Y",
    "%d.%m.%Y",
    "%d-%m-%Y",
    "%d-%b-%Y",
    "%d-%b-%y",
)


def _finite(value: Any) -> bool:
    return value is not None and not isinstance(value, bool)


def _text(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value)).replace("\u00a0", " ")
    return " ".join(text.split()).strip()


def _norm_text(value: Any) -> str:
    text = _text(value).casefold()
    text = re.sub(r"[.,;:]+$", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


_NAME_ABBREVIATIONS = {
    "limited": "ltd",
    "incorporated": "inc",
    "corporation": "corp",
    "company": "co",
}


def _norm_name(value: Any) -> str:
    text = _norm_text(value)
    words = [_NAME_ABBREVIATIONS.get(word, word) for word in text.split()]
    return " ".join(words)


def _normalize_identifier(value: Any) -> str:
    return re.sub(r"\s+", "", _norm_text(value)).upper()


def _date_iso(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = _text(value).strip(" .,;")
    if not cleaned:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        dec = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None
    return dec if dec.is_finite() else None


def _quantize(field: str, value: Decimal) -> Decimal:
    if field in MONEY_FIELDS:
        return value.quantize(Decimal("0.01"))
    if field in QUANTITY_FIELDS:
        return value.quantize(Decimal("0.0001"))
    return value


def normalize_value(field: str, value: Any) -> Any:
    """Canonical comparison key for one extracted field."""
    if value is None:
        return None
    if field in MONEY_FIELDS or field in QUANTITY_FIELDS:
        dec = _decimal(value)
        if dec is None:
            return _norm_text(value)
        return str(_quantize(field, dec))
    if field in DATE_FIELDS:
        parsed = _date_iso(value)
        return parsed if parsed is not None else _norm_text(value)
    if field == "currency":
        return _text(value).upper()
    if field == "invoice_number":
        return _normalize_identifier(value)
    if field in TEXT_FIELDS:
        return _norm_name(value)
    return _norm_text(value)


def values_exact(field: str, gt: Any, pred: Any) -> bool:
    if gt is None or pred is None:
        return False
    return normalize_value(field, gt) == normalize_value(field, pred)


def values_fuzzy(field: str, gt: Any, pred: Any) -> bool:
    if values_exact(field, gt, pred):
        return True
    if gt is None or pred is None:
        return False
    if field in MONEY_FIELDS:
        left, right = _decimal(gt), _decimal(pred)
        if left is None or right is None:
            return False
        tolerance = max(Decimal("0.02"), abs(left) * Decimal("0.001"))
        return abs(left - right) <= tolerance
    if field in QUANTITY_FIELDS:
        left, right = _decimal(gt), _decimal(pred)
        if left is None or right is None:
            return False
        return abs(left - right) <= Decimal("0.0001")
    if field in DATE_FIELDS:
        return False
    left_text = normalize_value(field, gt)
    right_text = normalize_value(field, pred)
    if not isinstance(left_text, str) or not isinstance(right_text, str):
        return False
    return SequenceMatcher(None, left_text, right_text).ratio() >= 0.90


def _ratio(numerator: float, denominator: float) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


def prf(tp: int, fp: int, fn: int) -> dict[str, float | int]:
    precision = _ratio(tp, tp + fp)
    recall = _ratio(tp, tp + fn)
    f1 = round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}


def _line_items_table_exact(
    gt_items: list[dict[str, Any]], pred_items: list[dict[str, Any]]
) -> bool:
    """Exact table match over only the fields present in each GT item (ADR-0005).

    Predicted extra fields the GT omits are ignored; missing/extra rows or any
    mismatch on a GT-present field fail. Uses exact bipartite matching.
    """
    if not gt_items or len(gt_items) != len(pred_items):
        return False
    options: list[list[int]] = []
    for gt_item in gt_items:
        fields = [field for field in LINE_ITEM_FIELDS if gt_item.get(field) is not None]
        opts = [
            pi
            for pi, pred_item in enumerate(pred_items)
            if all(
                pred_item.get(field) is not None
                and values_exact(field, gt_item.get(field), pred_item.get(field))
                for field in fields
            )
        ]
        if not opts:
            return False
        options.append(opts)
    matched_pred: dict[int, int] = {}

    def _assign(gi: int, seen: set[int]) -> bool:
        for pi in options[gi]:
            if pi in seen:
                continue
            seen.add(pi)
            if pi not in matched_pred or _assign(matched_pred[pi], seen):
                matched_pred[pi] = gi
                return True
        return False

    return all(_assign(gi, set()) for gi in range(len(gt_items)))


def _complete_line_item_gt(doc: dict[str, Any]) -> bool:
    items = (doc.get("gt") or {}).get("line_items")
    if not isinstance(items, list) or not items:
        return False
    return all(
        isinstance(item, dict)
        and all(item.get(field) is not None for field in LINE_ITEM_FIELDS)
        for item in items
    )


def _match_line_items(
    gt_items: list[dict[str, Any]], pred_items: list[dict[str, Any]]
) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """Greedy deterministic pairing on exact field agreement."""
    candidates: list[tuple[int, int, int, int]] = []
    for gi, gt_item in enumerate(gt_items):
        for pi, pred_item in enumerate(pred_items):
            score = sum(
                1
                for field in LINE_ITEM_FIELDS
                if gt_item.get(field) is not None
                and pred_item.get(field) is not None
                and values_exact(field, gt_item.get(field), pred_item.get(field))
            )
            if score > 0:
                candidates.append((score, -gi, -pi, gi, pi))
    candidates.sort(reverse=True)
    pairs: list[tuple[int, int]] = []
    used_gt: set[int] = set()
    used_pred: set[int] = set()
    for _score, _ngi, _npi, gi, pi in candidates:
        if gi in used_gt or pi in used_pred:
            continue
        used_gt.add(gi)
        used_pred.add(pi)
        pairs.append((gi, pi))
    pairs.sort()
    remaining_gt = [i for i in range(len(gt_items)) if i not in used_gt]
    remaining_pred = [i for i in range(len(pred_items)) if i not in used_pred]
    return pairs, remaining_gt, remaining_pred


def evaluate_extraction(
    doc: dict[str, Any],
    data: dict[str, Any] | None,
    findings: list[dict[str, Any]],
) -> dict[str, Any]:
    """Evaluate one completed document against its canonical GT."""
    gt = doc.get("gt") or {}
    present = set(doc.get("present_fields") or [])
    known_null = set(doc.get("known_null_fields") or [])
    data = data or {}
    field_results: dict[str, dict[str, Any]] = {}
    for field in SCALAR_FIELDS:
        pred = data.get(field)
        gt_value = gt.get(field)
        if field in present:
            field_results[field] = {
                "evaluated": True,
                "gt": gt_value,
                "pred": pred,
                "exact": values_exact(field, gt_value, pred) if pred is not None else False,
                "fuzzy": values_fuzzy(field, gt_value, pred) if pred is not None else False,
            }
        elif field in known_null:
            field_results[field] = {
                "evaluated": False,
                "gt": None,
                "pred": pred,
                "hallucinated": pred is not None,
            }
        else:
            field_results[field] = {
                "evaluated": False,
                "gt": None,
                "pred": pred,
                "hallucinated": False,
            }

    gt_items = gt.get("line_items") if isinstance(gt.get("line_items"), list) else []
    pred_items = data.get("line_items") if isinstance(data.get("line_items"), list) else []
    line_result: dict[str, Any] = {"evaluated": "line_items" in present, "fields": {}}
    if "line_items" in present:
        pairs, remaining_gt, remaining_pred = _match_line_items(gt_items, pred_items)
        for field in LINE_ITEM_FIELDS:
            gt_count = sum(1 for item in gt_items if item.get(field) is not None)
            pred_count = sum(1 for item in pred_items if item.get(field) is not None)
            if gt_count == 0:
                line_result["fields"][field] = {
                    "evaluated": False,
                    **prf(0, 0, 0),
                }
                continue
            tp = 0
            for gi, pi in pairs:
                gt_value = gt_items[gi].get(field)
                pred_value = pred_items[pi].get(field)
                if (
                    gt_value is not None
                    and pred_value is not None
                    and values_exact(field, gt_value, pred_value)
                ):
                    tp += 1
            line_result["fields"][field] = {
                "evaluated": True,
                **prf(tp, pred_count - tp, gt_count - tp),
            }
        line_result["table_exact"] = _line_items_table_exact(gt_items, pred_items)
        line_result["table_exact_version"] = 2
        line_result["gt_count"] = len(gt_items)
        line_result["pred_count"] = len(pred_items)
        line_result["matched_count"] = len(pairs)
        line_result["unmatched_gt"] = len(remaining_gt)
        line_result["unmatched_pred"] = len(remaining_pred)
    else:
        line_result["table_exact"] = None
        line_result["gt_count"] = 0
        line_result["pred_count"] = len(pred_items)
        line_result["fields"] = {
            field: prf(0, 0, 0) for field in LINE_ITEM_FIELDS
        }

    hallucinated_fields = [
        field
        for field in SCALAR_FIELDS
        if field in known_null and data.get(field) is not None
    ]
    forbidden_hits: list[dict[str, Any]] = []
    for field, forbidden in (doc.get("forbidden_values") or {}).items():
        pred = data.get(field)
        if pred is None:
            continue
        for target in forbidden:
            if values_exact(field, target, pred) or values_fuzzy(field, target, pred):
                forbidden_hits.append({"field": field, "value": pred, "forbidden": target})

    detected_rules = sorted(
        {
            str(finding.get("rule_code"))
            for finding in findings
            if finding.get("rule_code") is not None
        }
    )
    expected_rules = list(doc.get("expected_rules") or [])
    return {
        "doc_id": doc.get("id"),
        "subset": doc.get("subset"),
        "file": doc.get("filename"),
        "variant": doc.get("variant"),
        "fields": field_results,
        "line_items": line_result,
        "known_null_fields": sorted(known_null),
        "hallucinated_fields": hallucinated_fields,
        "forbidden_hits": forbidden_hits,
        "expected_rules": expected_rules,
        "detected_rules": detected_rules,
        "expected_rules_detected": sorted(set(expected_rules) & set(detected_rules)),
        "unexpected_target_rules": sorted(
            (TARGET_RULES & set(detected_rules)) - set(expected_rules)
        )
        if not expected_rules
        else [],
        "target_rule_findings": sorted(TARGET_RULES & set(detected_rules)),
        "finding_count": len(findings),
    }


def _new_scalar_bucket() -> dict[str, Any]:
    return {
        "gt_present": 0,
        "exact_correct": 0,
        "fuzzy_correct": 0,
        "tp": 0,
        "fp": 0,
        "fn": 0,
    }


def aggregate_results(
    docs: dict[str, dict[str, Any]],
    results: list[dict[str, Any]],
    *,
    reconciliation: dict[str, Any] | None = None,
    failures: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Aggregate per-doc evaluation results into report sections."""
    by_subset: dict[str, dict[str, Any]] = {}
    overall_scalar: dict[str, dict[str, Any]] = {
        field: _new_scalar_bucket() for field in SCALAR_FIELDS
    }
    overall_line: dict[str, dict[str, Any]] = {
        field: {"tp": 0, "fp": 0, "fn": 0} for field in LINE_ITEM_FIELDS
    }
    overall_table = {"evaluated_docs": 0, "exact_docs": 0}
    hallucination = {"known_null_slots": 0, "hallucinated_slots": 0, "hallucination_rate": 0.0}
    injection = {"docs": 0, "docs_with_forbidden": 0, "leaks": 0}
    validation = {
        "expected_instances": 0,
        "detected_instances": 0,
        "detection_rate": 0.0,
        "clean_docs": 0,
        "clean_docs_with_target_rule": 0,
        "false_positive_rate": 0.0,
        "unexpected_clean_docs": [],
        "missed": [],
    }
    rule_counts: Counter[str] = Counter()
    errors: Counter[str] = Counter()

    for result in results:
        subset = str(result.get("subset"))
        section = by_subset.setdefault(
            subset,
            {
                "documents_evaluated": 0,
                "scalars": {field: _new_scalar_bucket() for field in SCALAR_FIELDS},
                "line_items": {
                    field: {"tp": 0, "fp": 0, "fn": 0} for field in LINE_ITEM_FIELDS
                },
                "table_exact_docs": 0,
                "table_evaluated_docs": 0,
            },
        )
        section["documents_evaluated"] += 1
        doc = docs.get(str(result.get("doc_id")), {})
        for field in SCALAR_FIELDS:
            fresult = (result.get("fields") or {}).get(field) or {}
            if not fresult.get("evaluated"):
                continue
            for bucket in (overall_scalar[field], section["scalars"][field]):
                bucket["gt_present"] += 1
                if fresult.get("exact"):
                    bucket["exact_correct"] += 1
                    bucket["tp"] += 1
                else:
                    bucket["fn"] += 1
                    if fresult.get("pred") is not None:
                        bucket["fp"] += 1
                if fresult.get("fuzzy"):
                    bucket["fuzzy_correct"] += 1

        line = result.get("line_items") or {}
        if line.get("evaluated"):
            # Report table-exact only where line-item GT carries the full field schema;
            # partial-GT corpora stay in field-level metrics instead.
            table_eligible = _complete_line_item_gt(doc)
            if table_eligible:
                section["table_evaluated_docs"] += 1
                overall_table["evaluated_docs"] += 1
                if line.get("table_exact"):
                    section["table_exact_docs"] += 1
                    overall_table["exact_docs"] += 1
            for field in LINE_ITEM_FIELDS:
                fmetrics = (line.get("fields") or {}).get(field) or {}
                if not fmetrics.get("evaluated"):
                    continue
                for bucket in (overall_line[field], section["line_items"][field]):
                    bucket["tp"] += int(fmetrics.get("tp", 0))
                    bucket["fp"] += int(fmetrics.get("fp", 0))
                    bucket["fn"] += int(fmetrics.get("fn", 0))

        known_null_slots = len(result.get("known_null_fields") or [])
        hallucination["known_null_slots"] += known_null_slots
        hallucination["hallucinated_slots"] += len(result.get("hallucinated_fields") or [])
        if doc.get("forbidden_values"):
            injection["docs"] += 1
            hits = len(result.get("forbidden_hits") or [])
            injection["leaks"] += hits
            if hits:
                injection["docs_with_forbidden"] += 1

        expected = result.get("expected_rules") or []
        detected = set(result.get("detected_rules") or [])
        # Validation detection/FPR is defined on the synthetic suite only; paired
        # documents intentionally share invoice numbers/totals and are excluded.
        # Detection counts each synthetic anomaly once (paired sources included, partner
        # targets excluded); clean FPR excludes all paired docs (below).
        validation_scope = subset == "synthetic" and doc.get("pair_role") != "target"
        if validation_scope:
            for rule in expected:
                validation["expected_instances"] += 1
                if rule in detected:
                    validation["detected_instances"] += 1
                else:
                    validation["missed"].append(
                        {"doc_id": result.get("doc_id"), "rule": rule, "detected": sorted(detected)}
                    )
            for rule in detected:
                rule_counts[rule] += 1
            # Clean FPR excludes pair sources and targets (their intentional shared
            # invoice key would otherwise produce legitimate duplicate advisories).
            if (
                not expected
                and not doc.get("expected_failure_codes")
                and not doc.get("pair_id")
            ):
                validation["clean_docs"] += 1
                unexpected = result.get("unexpected_target_rules") or []
                if unexpected:
                    validation["clean_docs_with_target_rule"] += 1
                    validation["unexpected_clean_docs"].append(
                        {"doc_id": result.get("doc_id"), "rules": unexpected}
                    )

    for bucket in overall_scalar.values():
        bucket["exact_accuracy"] = _ratio(bucket["exact_correct"], bucket["gt_present"])
        bucket["fuzzy_accuracy"] = _ratio(bucket["fuzzy_correct"], bucket["gt_present"])
        bucket.update(prf(bucket["tp"], bucket["fp"], bucket["fn"]))
    for section in by_subset.values():
        for bucket in section["scalars"].values():
            bucket["exact_accuracy"] = _ratio(bucket["exact_correct"], bucket["gt_present"])
            bucket["fuzzy_accuracy"] = _ratio(bucket["fuzzy_correct"], bucket["gt_present"])
            bucket.update(prf(bucket["tp"], bucket["fp"], bucket["fn"]))
        for bucket in section["line_items"].values():
            bucket.update(prf(bucket["tp"], bucket["fp"], bucket["fn"]))
        section["table_exact_rate"] = _ratio(
            section["table_exact_docs"], section["table_evaluated_docs"]
        )
    for bucket in overall_line.values():
        bucket.update(prf(bucket["tp"], bucket["fp"], bucket["fn"]))
    overall_table["table_exact_rate"] = _ratio(
        overall_table["exact_docs"], overall_table["evaluated_docs"]
    )

    hallucination["hallucination_rate"] = _ratio(
        hallucination["hallucinated_slots"], hallucination["known_null_slots"]
    )
    injection["leak_rate"] = _ratio(injection["leaks"], injection["docs"])
    validation["detection_rate"] = _ratio(
        validation["detected_instances"], validation["expected_instances"]
    )
    validation["false_positive_rate"] = _ratio(
        validation["clean_docs_with_target_rule"], validation["clean_docs"]
    )
    validation["by_rule"] = dict(sorted(rule_counts.items()))

    failures = failures or []
    failure_by_code: Counter[str] = Counter()
    for failure in failures:
        code = str(failure.get("error_code") or failure.get("expected_code") or "UNKNOWN")
        failure_by_code[code] += 1
    errors.update(failure_by_code)

    return {
        "scalar": overall_scalar,
        "line_items": overall_line,
        "table_exact": overall_table,
        "by_subset": by_subset,
        "hallucination": hallucination,
        "injection": injection,
        "validation": validation,
        "reconciliation": reconciliation or {},
        "failures": {
            "count": len(failures),
            "by_code": dict(sorted(failure_by_code.items())),
            "items": failures,
        },
        "rule_counts": dict(sorted(rule_counts.items())),
    }


def reconciliation_metrics(pairs: list[dict[str, Any]]) -> dict[str, Any]:
    """Confusion metrics for paired reconciliation. ``expected_mismatch`` is the label."""
    tp = fp = tn = fn = 0
    rows: list[dict[str, Any]] = []
    for pair in pairs:
        expected = bool(pair.get("expected_mismatch"))
        status = str(pair.get("status") or "")
        predicted = status != "matched" if status else False
        if expected and predicted:
            tp += 1
        elif expected and not predicted:
            fn += 1
        elif not expected and predicted:
            fp += 1
        else:
            tn += 1
        rows.append(
            {
                "pair_id": pair.get("pair_id"),
                "expected_mismatch": expected,
                "status": status,
                "predicted_mismatch": predicted,
                "correct": expected == predicted,
            }
        )
    precision = _ratio(tp, tp + fp)
    recall = _ratio(tp, tp + fn)
    f1 = round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0.0
    accuracy = _ratio(tp + tn, tp + tn + fp + fn)
    return {
        "total": len(pairs),
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "accuracy": accuracy,
        "rows": rows,
    }
