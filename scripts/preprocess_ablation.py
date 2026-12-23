#!/usr/bin/env python
"""Deterministic OCR preprocess ablation on 30 synthetic scanned documents.

Runs the real parse + deterministic extraction pipeline twice in-process
(``LL_OCR_PREPROCESS`` on vs off) on the same seed-42 scanned subset and writes
``eval/reports/preprocess-ablation.json``. Run from the repo root:

    cd apps/api && uv run python ../../scripts/preprocess_ablation.py
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))
sys.path.insert(0, str(REPO_ROOT))

from eval.harness.metrics import evaluate_extraction  # noqa: E402

from ledgerlens.config import get_settings  # noqa: E402
from ledgerlens.pipeline.ingest import extract_document, parse_document  # noqa: E402

SYNTH_DIR = REPO_ROOT / "eval" / "data" / "synth_suite"
SCANNED_VARIANTS = {
    "scanned_degraded_L0",
    "scanned_degraded_L1",
    "scanned_degraded_L2",
    "degraded_L0",
    "degraded_L1",
    "degraded_L2",
}


def _select_docs(count: int) -> list[dict[str, Any]]:
    manifest = json.loads((SYNTH_DIR / "corpus.json").read_text(encoding="utf-8"))
    docs = [
        doc
        for doc in manifest["documents"]
        if str(doc.get("id", "")).startswith("synth-")
        and doc.get("variant") in SCANNED_VARIANTS
        and doc.get("pair_role") != "target"
        and not doc.get("expected_failure_codes")
    ]
    docs.sort(key=lambda item: int((item.get("meta") or {}).get("index", 0)))
    if len(docs) <= count:
        return docs
    # Deterministic spread across PDF/JPG/PNG/TIFF variants (not just first indexes).
    selected = random.Random(42).sample(docs, count)
    selected.sort(key=lambda item: int((item.get("meta") or {}).get("index", 0)))
    return selected


def _run_mode(
    docs: list[dict[str, Any]], *, preprocess: bool
) -> dict[str, Any]:
    base = get_settings()
    settings = base.model_copy(update={"ocr_preprocess": preprocess, "extraction_mode": "never"})
    started = time.perf_counter()
    exact_correct = fuzzy_correct = gt_present = 0
    table_eval = table_exact = 0
    failures: list[dict[str, Any]] = []
    per_doc: list[dict[str, Any]] = []
    for doc in docs:
        path = Path(doc["file"])
        if not path.is_absolute():
            path = REPO_ROOT / path
        try:
            content = parse_document(path, path.suffix.lower(), settings)
            envelopes = extract_document(content, settings)
            data = envelopes[0]["data"] if envelopes else {}
            result = evaluate_extraction(doc, data, [])
            for values in result["fields"].values():
                if not values.get("evaluated"):
                    continue
                gt_present += 1
                exact_correct += int(bool(values.get("exact")))
                fuzzy_correct += int(bool(values.get("fuzzy")))
            line = result["line_items"]
            if line.get("evaluated"):
                table_eval += 1
                table_exact += int(bool(line.get("table_exact")))
            per_doc.append(
                {
                    "doc_id": doc["id"],
                    "variant": doc.get("variant"),
                    "processing_ms": None,
                }
            )
        except Exception as exc:  # noqa: BLE001
            failures.append({"doc_id": doc.get("id"), "error": f"{type(exc).__name__}: {exc}"})
    elapsed = time.perf_counter() - started
    return {
        "preprocess": preprocess,
        "documents": len(docs),
        "completed": len(per_doc),
        "failed": len(failures),
        "failures": failures,
        "seconds": round(elapsed, 2),
        "seconds_per_document": round(elapsed / len(docs), 3) if docs else 0.0,
        "scalar_gt_present": gt_present,
        "scalar_exact_accuracy": round(exact_correct / gt_present, 4) if gt_present else 0.0,
        "scalar_fuzzy_accuracy": round(fuzzy_correct / gt_present, 4) if gt_present else 0.0,
        "line_item_table_evaluated": table_eval,
        "line_item_table_exact_rate": round(table_exact / table_eval, 4) if table_eval else 0.0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        default=str(REPO_ROOT / "eval" / "reports" / "preprocess-ablation.json"),
    )
    parser.add_argument("--count", type=int, default=30)
    args = parser.parse_args(argv)
    if not (SYNTH_DIR / "corpus.json").exists():
        print(
            "ERROR: synthetic corpus missing; run `python -m eval.synth.generate` first",
            file=sys.stderr,
        )
        return 2
    docs = _select_docs(args.count)
    if not docs:
        print("ERROR: no scanned synthetic docs selected", file=sys.stderr)
        return 2
    on = _run_mode(docs, preprocess=True)
    off = _run_mode(docs, preprocess=False)
    formats: dict[str, int] = {}
    for doc in docs:
        suffix = Path(doc["file"]).suffix.lower().lstrip(".") or "unknown"
        formats[suffix] = formats.get(suffix, 0) + 1
    report = {
        "schema": "ledgerlens-preprocess-ablation/1",
        "seed": 42,
        "documents": len(docs),
        "doc_ids": [str(doc["id"]) for doc in docs],
        "formats": dict(sorted(formats.items())),
        "variants": sorted({str(doc.get("variant")) for doc in docs}),
        "modes": {"on": on, "off": off},
        "delta_off_minus_on": {
            "scalar_exact_accuracy": round(
                off["scalar_exact_accuracy"] - on["scalar_exact_accuracy"], 4
            ),
            "scalar_fuzzy_accuracy": round(
                off["scalar_fuzzy_accuracy"] - on["scalar_fuzzy_accuracy"], 4
            ),
            "line_item_table_exact_rate": round(
                off["line_item_table_exact_rate"] - on["line_item_table_exact_rate"], 4
            ),
            "seconds_per_document": round(
                off["seconds_per_document"] - on["seconds_per_document"], 3
            ),
        },
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
