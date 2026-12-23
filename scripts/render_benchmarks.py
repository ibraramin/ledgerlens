#!/usr/bin/env python
"""Merge bench artifacts into eval/reports/perf-*.json and render docs/BENCHMARKS.md.

``--check`` re-renders from the report and compares to the committed doc so the
numbers in docs/BENCHMARKS.md cannot drift from the measured artifacts.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"BENCH VALIDATION FAILED: {message}")


def merge(api_report: dict[str, Any], ingest_rows: list[dict[str, Any]]) -> dict[str, Any]:
    environment = next((row for row in ingest_rows if row.get("benchmark") == "environment"), None)
    _require(environment is not None, "ingest jsonl missing environment row")
    ocr = {row["benchmark"]: row for row in ingest_rows if str(row.get("benchmark", "")).startswith("ocr_pages_")}
    digital_parse = next((row for row in ingest_rows if row.get("benchmark") == "digital_1000_pages"), None)
    _require("ocr_pages_warm_pool" in ocr, "missing warm OCR benchmark row")
    _require("ocr_pages_cold_pool" in ocr, "missing cold OCR benchmark row")
    _require(digital_parse is not None, "missing digital_1000_pages pipeline row")
    _require("reads" in api_report and "digital_1000_api" in api_report, "api report incomplete")
    for label in ("documents_list", "document_detail", "search_keyword", "search_hybrid"):
        _require(label in api_report["reads"], f"api reads missing {label}")
    _require(api_report["reads"]["documents_list"]["errors"] == 0, "read benchmark errors")
    _require(api_report["reads"]["search_keyword"]["errors"] == 0, "search benchmark errors")
    _require(api_report["upload_ack"]["errors"] == 0, "upload ack errors")
    _require(api_report["digital_1000_api"]["pages"] == 1000, "1000-page benchmark page count")
    _require(float(api_report["digital_1000_api"]["wall_seconds"]) > 0, "1000-page wall time")
    _require(float(ocr["ocr_pages_warm_pool"]["pages_per_second"]) > 0, "OCR throughput missing")
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "measured_at": api_report.get("generated_at"),
        "environment": environment,
        "ocr": {
            "warm_pool_pages_per_second": ocr["ocr_pages_warm_pool"]["pages_per_second"],
            "warm_pool_seconds": ocr["ocr_pages_warm_pool"]["seconds"],
            "warm_pool_pages": ocr["ocr_pages_warm_pool"]["pages"],
            "warm_pool_runs": ocr["ocr_pages_warm_pool"].get("runs", 1),
            "warm_pool_runs_seconds": ocr["ocr_pages_warm_pool"].get("runs_seconds", []),
            "warm_pool_runs_pages_per_second": ocr["ocr_pages_warm_pool"].get(
                "runs_pages_per_second", []
            ),
            "warm_pool_min_pages_per_second": ocr["ocr_pages_warm_pool"].get(
                "min_pages_per_second"
            ),
            "warm_pool_max_pages_per_second": ocr["ocr_pages_warm_pool"].get(
                "max_pages_per_second"
            ),
            "cold_pool_pages_per_second": ocr["ocr_pages_cold_pool"]["pages_per_second"],
            "cold_pool_seconds": ocr["ocr_pages_cold_pool"]["seconds"],
            "workers": ocr["ocr_pages_warm_pool"]["workers"],
            "worker_threads": ocr["ocr_pages_warm_pool"]["worker_threads"],
        },
        "digital_1000_pipeline": digital_parse,
        "digital_1000_api": api_report["digital_1000_api"],
        "batch_200": api_report.get("batch_200"),
        "memory": {"pipeline_peak_rss_mb": environment.get("peak_rss_mb")},
        "api_reads": api_report["reads"],
        "upload_ack": api_report["upload_ack"],
        "api_config": {
            "concurrency": api_report.get("concurrency"),
            "requests_per_endpoint": api_report.get("requests_per_endpoint"),
            "api_base": api_report.get("api_base"),
        },
    }


def render(report: dict[str, Any]) -> str:
    env = report["environment"]
    ocr = report["ocr"]
    pipe = report["digital_1000_pipeline"]
    api_1k = report["digital_1000_api"]
    reads = report["api_reads"]
    ack = report["upload_ack"]
    lines = [
        "# BENCHMARKS — measured performance (Plans 6–7)",
        "",
        f"- Measured: **{report.get('measured_at') or report['generated_at']}**",
        f"- Machine: {env.get('cpu_count')} logical CPUs, {env.get('machine')}, "
        f"Python {env.get('python')}",
        f"- OCR: engine `{env.get('ocr_engine')}` · workers {env.get('ocr_workers')}",
        f"- API load: concurrency {report['api_config']['concurrency']}, "
        f"{report['api_config']['requests_per_endpoint']} requests per endpoint, "
        f"base `{report['api_config']['api_base']}`",
        "- Reproduce: `bash scripts/bench.sh` (writes `eval/reports/perf-*.json` and "
        "re-renders this file)",
        "",
        "All values below come from the committed JSON artifact written by the same run; "
        "`scripts/render_benchmarks.py --report <perf.json> --doc docs/BENCHMARKS.md --check` "
        "fails if this document drifts from that artifact.",
        "",
        "## Throughput & latency",
        "",
        "| Benchmark | Measured | Notes |",
        "|---|---|---|",
        f"| OCR pages/s (warm pool) | **{ocr['warm_pool_pages_per_second']} pages/s** | "
        f"median of {ocr.get('warm_pool_runs', 1)} runs, {ocr['warm_pool_pages']} scanned pages "
        f"per run; {ocr['workers']} workers × {ocr['worker_threads']} threads; range "
        f"{ocr.get('warm_pool_min_pages_per_second', 'n/a')}–"
        f"{ocr.get('warm_pool_max_pages_per_second', 'n/a')} pages/s |",
        f"| OCR pages/s (cold pool) | {ocr['cold_pool_pages_per_second']} pages/s | "
        f"model load included ({ocr['cold_pool_seconds']} s) |",
        f"| 1,000-page digital PDF (pipeline, in-process) | {pipe['parse_seconds']} s parse / "
        f"{pipe['parse_and_extract_seconds']} s parse+extract | "
        f"{pipe['pages_per_second']} pages/s parse, {pipe['pdf_mb']} MB PDF |",
        f"| 1,000-page digital PDF (API end-to-end, extraction=never) | "
        f"**{api_1k['wall_seconds']} s** | median of {len(api_1k.get('runs', [api_1k]))} runs "
        f"(range {api_1k.get('min_wall_seconds', api_1k['wall_seconds'])}–"
        f"{api_1k.get('max_wall_seconds', api_1k['wall_seconds'])} s); upload ack "
        f"{api_1k['upload_ack_ms']} ms + queue + parse/extract/validate/index; "
        f"{api_1k['pages_per_second']} pages/s; worker processing_ms={api_1k['processing_ms']} |",
        f"| API GET `/api/v1/documents` p95 | **{reads['documents_list']['p95_ms']} ms** | "
        f"p50 {reads['documents_list']['p50_ms']} ms, {reads['documents_list']['count']} reqs, "
        f"{reads['documents_list']['errors']} errors |",
        f"| API GET `/api/v1/documents/{{id}}` p95 | "
        f"**{reads['document_detail']['p95_ms']} ms** | "
        f"p50 {reads['document_detail']['p50_ms']} ms |",
        f"| API GET `/api/v1/stats/overview` p95 | **{reads['stats_overview']['p95_ms']} ms** | "
        f"p50 {reads['stats_overview']['p50_ms']} ms (cache TTL 0 in bench) |",
        f"| Search keyword p95 | **{reads['search_keyword']['p95_ms']} ms** | "
        f"p50 {reads['search_keyword']['p50_ms']} ms |",
        f"| Search semantic p95 | **{reads['search_semantic']['p95_ms']} ms** | "
        f"p50 {reads['search_semantic']['p50_ms']} ms (hash fallback embeddings in bench compose) |",
        f"| Search hybrid p95 | **{reads['search_hybrid']['p95_ms']} ms** | "
        f"p50 {reads['search_hybrid']['p50_ms']} ms (hybrid = keyword + semantic, no rerank) |",
        f"| Upload acknowledgement p95 | **{ack['p95_ms']} ms** | "
        f"p50 {ack['p50_ms']} ms, {ack['count']} duplicate re-uploads |",
    ]
    batch = report.get("batch_200")
    if batch:
        lines.append(
            f"| 200-doc mixed batch (API, extraction=never) | "
            f"**{batch['completed']}/{batch['documents']} completed in {batch['wall_seconds']} s** | "
            f"{batch['docs_per_second']} docs/s; {batch['failed']} failed, "
            f"{len(batch.get('upload_errors', []))} upload errors; 100 CSV + 100 one-page PDFs |"
        )
    peak = (report.get("memory") or {}).get("pipeline_peak_rss_mb")
    if peak is not None:
        lines.append(
            f"| In-process pipeline peak RSS | {peak} MB | `scripts/bench_ingest.py` process "
            "(`ru_maxrss`), includes RapidOCR/PyMuPDF/ONNX runtime |"
        )
    lines += [
        "",
        "## Environment & method",
        "",
        "- **Stack:** `deploy/docker-compose.yml` (Postgres/ParadeDB + Redis + FastAPI API + "
        "Celery doc worker), `LL_EXTRACTION_MODE=never`, `LL_EMBEDDINGS_PROVIDER=hash`, "
        "`LL_RERANKER_PROVIDER=lexical`, `LL_STATS_CACHE_TTL_S=0`; auth enabled (local API token).",
        "- **API reads/search:** `scripts/bench_api.py` fires concurrent authenticated requests "
        "at the API container on 127.0.0.1:8000 and reports p50/p95/p99 from wall-clock latency.",
        "- **1,000-page API run:** generated by repeating the sample invoice fixture 1,000 times "
        "(`scripts/bench_api.py`), uploaded fresh, wall time measured from POST until the "
        "document reaches `completed`.",
        "- **OCR / in-process parse:** `scripts/bench_ingest.py` (RapidOCR CPU process pool, "
        "PyMuPDF text layer); warm OCR is a median of 3 repeats (range shown in the table).",
        "- **API repeats:** the 1,000-page digital API run is repeated 3 times on distinct PDF "
        "bytes; the median run is shown with the observed range.",
        "- **Batch:** `scripts/bench_api.py` uploads 200 unique mixed documents (100 CSV + 100 "
        "one-page PDFs) and waits for all to reach a terminal state.",
        "",
        "## Notes / targets (from docs/NORTH-STAR.md)",
        "",
        f"- Goal: 1,000-page digital end-to-end ≤ 60 s → measured **{api_1k['wall_seconds']} s**.",
        f"- Goal: OCR ≥ 2 pages/s on CPU → measured **{ocr['warm_pool_pages_per_second']} pages/s**.",
        f"- Goal: API read p95 < 150 ms → measured documents list "
        f"**{reads['documents_list']['p95_ms']} ms**; search p95 < 300 ms → keyword "
        f"**{reads['search_keyword']['p95_ms']} ms**, hybrid **{reads['search_hybrid']['p95_ms']} ms**.",
        f"- Goal: upload ack < 250 ms → measured p95 **{ack['p95_ms']} ms**.",
        "- Hardware here is a 16-core CPU / RTX 3050 4 GB laptop; numbers are reproducible with "
        "`bash scripts/bench.sh` on the same box (GPU not used in this run).",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-report", help="JSON written by scripts/bench_api.py")
    parser.add_argument("--ingest-jsonl", help="stdout of scripts/bench_ingest.py")
    parser.add_argument("--report", help="existing merged eval/reports/perf-*.json to verify/render")
    parser.add_argument("--out-report", help="merged eval/reports/perf-*.json path")
    parser.add_argument("--doc", help="docs/BENCHMARKS.md path")
    parser.add_argument("--check", action="store_true", help="verify --doc matches the report")
    args = parser.parse_args()

    if args.report:
        report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    else:
        if not args.api_report or not args.ingest_jsonl:
            parser.error("provide --report OR both --api-report and --ingest-jsonl")
        api_report = json.loads(Path(args.api_report).read_text(encoding="utf-8"))
        ingest_rows = _load_jsonl(Path(args.ingest_jsonl))
        report = merge(api_report, ingest_rows)
    markdown = render(report)

    if args.out_report:
        out = Path(args.out_report)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {out}")
    if args.doc:
        doc = Path(args.doc)
        if args.check:
            current = doc.read_text(encoding="utf-8") if doc.exists() else ""
            if current != markdown:
                print("BENCH VALIDATION FAILED: docs/BENCHMARKS.md is stale", file=sys.stderr)
                return 1
            print(f"verified {doc} matches the report")
        else:
            doc.parent.mkdir(parents=True, exist_ok=True)
            doc.write_text(markdown, encoding="utf-8")
            print(f"rendered {doc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
