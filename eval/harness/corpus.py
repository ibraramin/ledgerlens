"""Corpus loading and deterministic hybrid-sample selection."""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

from eval.datasets.adapters import EvalDocument, load_public_documents, verify_public_files
from eval.synth.generate import generate_synthetic_corpus

SMOKE_SUITE = "smoke"
PUBLIC_SUITES = ("cord", "sroie", "synth", "confbench")
SUITES = ("smoke", "public", "synthetic", "all")
SYNTH_DIR = Path("eval/data/synth_suite")
SYNTH_SMOKE_DIR = Path("eval/data/synth_suite_smoke")


def _doc_dict(doc: EvalDocument | Any) -> dict[str, Any]:
    return doc.to_dict() if hasattr(doc, "to_dict") else dict(doc)


def load_corpus(repo_root: Path, suite: str) -> list[dict[str, Any]]:
    """Load a named corpus suite as plain document dicts."""
    if suite not in SUITES:
        raise ValueError(f"unknown suite {suite!r}; choose from {', '.join(SUITES)}")
    docs: list[dict[str, Any]] = []
    if suite in ("smoke", "synthetic", "all"):
        synth_dir = repo_root / (SYNTH_SMOKE_DIR if suite == "smoke" else SYNTH_DIR)
        synth_docs = generate_synthetic_corpus(
            synth_dir, seed=42, smoke=(suite == "smoke")
        )
        # Rebase relative file paths to the repo root.
        for doc in synth_docs:
            item = _doc_dict(doc)
            path = Path(item["file"])
            if not path.is_absolute():
                item["file"] = str((repo_root / path).resolve())
            docs.append(item)
    if suite in ("public", "all"):
        public_docs = load_public_documents(repo_root)
        missing = verify_public_files(repo_root, public_docs)
        if missing:
            raise FileNotFoundError(
                f"missing {len(missing)} public eval files (first: {missing[0]}); "
                "run `python3 eval/datasets/build.py --subset all` first"
            )
        for doc in public_docs:
            item = _doc_dict(doc)
            item["file"] = str((repo_root / item["file"]).resolve())
            docs.append(item)
    return docs


def docs_by_id(docs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(doc["id"]): doc for doc in docs}


def _sample(ids: list[str], count: int, rng: random.Random) -> list[str]:
    ordered = sorted(ids)
    if count >= len(ordered):
        return ordered
    picked = rng.sample(ordered, count)
    return sorted(picked)


def select_hybrid_docs(
    docs: list[dict[str, Any]], seed: int = 42
) -> list[dict[str, Any]]:
    """Pre-registered fixed hybrid subset: 120 public + 60 synthetic docs."""
    rng = random.Random(seed)
    selected_ids: set[str] = set()
    public = [doc for doc in docs if doc.get("subset") in PUBLIC_SUITES]
    by_subset: dict[str, list[dict[str, Any]]] = {
        subset: [doc for doc in public if doc.get("subset") == subset]
        for subset in PUBLIC_SUITES
    }
    for subset in ("cord", "sroie", "synth"):
        selected_ids.update(_sample([str(d["id"]) for d in by_subset[subset]], 30, rng))
    confbench_groups: dict[str, list[str]] = {}
    for doc in by_subset["confbench"]:
        original = str((doc.get("meta") or {}).get("original_id") or doc["id"])
        confbench_groups.setdefault(original, []).append(str(doc["id"]))
    chosen_conf = _sample(list(confbench_groups), 10, rng)
    for original in chosen_conf:
        selected_ids.update(confbench_groups[original])

    synthetic = [doc for doc in docs if doc.get("subset") == "synthetic"]
    core = [
        doc
        for doc in synthetic
        if not doc.get("expected_failure_codes")
        and (doc.get("pair_id") is None or doc.get("pair_role") == "source")
    ]
    digital = [
        doc
        for doc in core
        if doc.get("variant") == "digital"
    ]
    scanned = [
        doc
        for doc in core
        if doc.get("variant") not in ("digital",) and doc.get("kind") != "spreadsheet"
    ]
    injection = [doc for doc in scanned if (doc.get("meta") or {}).get("prompt_injection")]
    injection_ids = {str(d["id"]) for d in injection}
    scanned_pool = [str(d["id"]) for d in scanned if str(d["id"]) not in injection_ids]
    fill_count = max(0, 30 - len(injection_ids))
    fill_scanned = _sample(scanned_pool, fill_count, rng)
    selected_ids.update(injection_ids)
    selected_ids.update(fill_scanned)
    selected_ids.update(_sample([str(d["id"]) for d in digital], 30, rng))
    return [doc for doc in docs if str(doc["id"]) in selected_ids]


def subset_counts(docs: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for doc in docs:
        key = str(doc.get("subset"))
        counts[key] = counts.get(key, 0) + 1
    return counts


CORPUS_FILTER_SUBSETS = ("cord", "sroie", "synth", "confbench", "synthetic")


def parse_corpus_filter(raw: str | None) -> list[str]:
    """Parse a comma-separated ``--corpus`` filter into validated subset names."""
    values = [part.strip().lower() for part in str(raw or "").split(",") if part.strip()]
    invalid = [value for value in values if value not in CORPUS_FILTER_SUBSETS]
    if invalid:
        raise ValueError(
            f"unsupported corpus filter {', '.join(invalid)}; choose from "
            f"{', '.join(CORPUS_FILTER_SUBSETS)}"
        )
    return values


def parse_doc_ids(raw: str | None) -> list[str]:
    """Parse a comma-separated ``--docs`` filter into stable document IDs."""
    return [part.strip() for part in str(raw or "").split(",") if part.strip()]


def _is_scanned_synthetic(doc: dict[str, Any]) -> bool:
    """True for core synthetic scanned/degraded invoices (not digital or spreadsheets)."""
    return (
        not doc.get("expected_failure_codes")
        and doc.get("kind") != "spreadsheet"
        and doc.get("variant") != "digital"
    )


def filter_docs(
    docs: list[dict[str, Any]],
    *,
    corpora: list[str] | None = None,
    scanned_only: bool = False,
    doc_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Apply deterministic post-selection filters, preserving corpus order.

    ``scanned_only`` restricts the synthetic subset to its scanned/degraded invoices
    (non-digital, non-spreadsheet, no expected failure); public datasets are already
    scanned-only and are left unchanged.
    """
    selected = list(docs)
    if corpora:
        wanted = set(corpora)
        selected = [doc for doc in selected if str(doc.get("subset")) in wanted]
    if scanned_only:
        selected = [
            doc
            for doc in selected
            if doc.get("subset") != "synthetic" or _is_scanned_synthetic(doc)
        ]
    if doc_ids:
        wanted_ids = set(doc_ids)
        selected = [doc for doc in selected if str(doc.get("id")) in wanted_ids]
    return selected
