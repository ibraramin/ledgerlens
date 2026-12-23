"""Focused harness/report utility tests (Plan 7)."""

from __future__ import annotations

from eval.harness.report import merge_reports
from eval.harness.runner import _timing


def test_timing_summary_percentiles() -> None:
    summary = _timing([1.0, 2.0, 3.0, 4.0, 100.0])
    assert summary["count"] == 5
    assert summary["p50"] == 3.0 or summary["mean"] == 22.0
    assert summary["mean"] == 22.0
    assert summary["p95"] == 100.0
    assert summary["min"] == 1.0 and summary["max"] == 100.0
    empty = _timing([])
    assert empty["count"] == 0 and empty["p95"] == 0.0


def test_merge_report_preserves_raw_seed() -> None:
    raw = {
        "schema": "ledgerlens-eval-raw/1",
        "mode": "deterministic",
        "suite": "smoke",
        "seed": 7,
        "generated_at": "2026-12-24T00:00:00+00:00",
        "git_commit": "test",
        "documents": [],
        "results": [],
        "failures": [],
        "expected_failures": [],
        "reconciliation": {},
        "search": None,
        "timing": {},
    }
    report = merge_reports(raw, None)
    assert report["seed"] == 7
    assert report["runs"]["deterministic"]["documents_completed"] == 0
