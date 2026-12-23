#!/usr/bin/env python
"""Plan 2 ingestion benchmark: OCR throughput (page-parallel CPU) + 1,000-page digital parse.

Run from ``apps/api`` with ``uv run python ../../scripts/bench_ingest.py``.
Prints one JSON line per measurement; record the results in docs/evidence/p2/VERIFICATION.md.
"""

from __future__ import annotations

import json
import os
import platform
import resource
import statistics
import sys
import time
from pathlib import Path

import pymupdf

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from ledgerlens.ai.ocr import (  # noqa: E402
    OcrPageInput,
    recognize_page,
    reset_ocr_engine,
    run_ocr_pages,
    shutdown_ocr_pool,
)
from ledgerlens.config import Settings, get_settings  # noqa: E402
from ledgerlens.pipeline.ingest import extract_document, parse_document  # noqa: E402

FIXTURE_DIR = REPO_ROOT / "apps" / "api" / "tests" / "fixtures"
FIXTURE_PDF = FIXTURE_DIR / "sample_invoice.pdf"
FIXTURE_SCANNED_PNG = FIXTURE_DIR / "scanned_invoice.png"
OCR_PAGES = 8
DIGITAL_PAGES = 1000


def _ocr_bench(settings: Settings) -> list[dict[str, object]]:
    png = FIXTURE_SCANNED_PNG.read_bytes()
    pages = [
        OcrPageInput(page_no=index + 1, png_bytes=png, width=1275, height=1650, dpi=150.0)
        for index in range(OCR_PAGES)
    ]
    # Warm the in-process engine once (model load) before timing; no cache is passed.
    reset_ocr_engine()
    recognize_page(png, dpi_hint=150.0, settings=settings)
    rows: list[dict[str, object]] = []
    cold_started = time.perf_counter()
    cold_results = run_ocr_pages(pages, settings=settings)
    cold_elapsed = time.perf_counter() - cold_started
    assert len(cold_results) == OCR_PAGES
    assert all("INV-2026-0042" in cold_results[page_no]["text"] for page_no in cold_results)
    rows.append(
        {
            "benchmark": "ocr_pages_cold_pool",
            "pages": OCR_PAGES,
            "workers": settings.ocr_workers,
            "worker_threads": settings.ocr_worker_threads,
            "seconds": round(cold_elapsed, 3),
            "pages_per_second": round(OCR_PAGES / cold_elapsed, 3),
            "runs": 1,
        }
    )
    repeats = max(1, int(os.environ.get("BENCH_OCR_REPEATS", "3")))
    warm_elapsed: list[float] = []
    warm_pps: list[float] = []
    for _ in range(repeats):
        started = time.perf_counter()
        results = run_ocr_pages(pages, settings=settings)
        elapsed = time.perf_counter() - started
        assert len(results) == OCR_PAGES
        assert all("INV-2026-0042" in results[page_no]["text"] for page_no in results)
        warm_elapsed.append(elapsed)
        warm_pps.append(OCR_PAGES / elapsed)
    rows.append(
        {
            "benchmark": "ocr_pages_warm_pool",
            "pages": OCR_PAGES,
            "workers": settings.ocr_workers,
            "worker_threads": settings.ocr_worker_threads,
            "seconds": round(statistics.median(warm_elapsed), 3),
            "pages_per_second": round(statistics.median(warm_pps), 3),
            "runs": repeats,
            "runs_seconds": [round(value, 3) for value in warm_elapsed],
            "runs_pages_per_second": [round(value, 3) for value in warm_pps],
            "min_pages_per_second": round(min(warm_pps), 3),
            "max_pages_per_second": round(max(warm_pps), 3),
        }
    )
    shutdown_ocr_pool()
    return rows


def _digital_bench(settings: Settings) -> dict[str, object]:
    merged = pymupdf.open()
    with pymupdf.open(str(FIXTURE_PDF)) as source:
        for _ in range(DIGITAL_PAGES):
            merged.insert_pdf(source)
    pdf_path = Path("/var/tmp/opencode/p2-bench-1000.pdf")
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    merged.save(str(pdf_path), deflate=True)
    merged.close()
    size_mb = round(pdf_path.stat().st_size / (1024 * 1024), 2)

    start = time.perf_counter()
    content = parse_document(pdf_path, ".pdf", settings)
    parse_seconds = time.perf_counter() - start
    envelopes = extract_document(content, settings)
    total_seconds = time.perf_counter() - start
    assert content.page_count == DIGITAL_PAGES
    assert envelopes[0]["data"]["total"] == 1320.0
    return {
        "benchmark": "digital_1000_pages",
        "pages": DIGITAL_PAGES,
        "pdf_mb": size_mb,
        "parse_seconds": round(parse_seconds, 3),
        "parse_and_extract_seconds": round(total_seconds, 3),
        "pages_per_second": round(DIGITAL_PAGES / parse_seconds, 1),
    }


def main() -> None:
    settings = get_settings()
    ocr_rows = _ocr_bench(settings)
    digital_row = _digital_bench(settings)
    self_peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    child_peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024.0
    print(
        json.dumps(
            {
                "benchmark": "environment",
                "python": platform.python_version(),
                "machine": platform.machine(),
                "cpu_count": os.cpu_count(),
                "ocr_engine": settings.ocr_engine,
                "ocr_workers": settings.ocr_workers,
                "ocr_worker_threads": settings.ocr_worker_threads,
                "peak_rss_mb": round(max(self_peak, child_peak), 1),
            }
        )
    )
    for row in ocr_rows:
        print(json.dumps(row))
    print(json.dumps(digital_row))


if __name__ == "__main__":
    main()
