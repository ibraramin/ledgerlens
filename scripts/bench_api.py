#!/usr/bin/env python
"""Plan 6 API benchmark against a running compose stack (authenticated).

Measures: read endpoint p50/p95 under concurrency, search p95 (keyword/semantic/hybrid),
upload acknowledgement p95 (duplicate), and the 1,000-page digital PDF end-to-end wall time.
Writes a JSON artifact under eval/reports/ via scripts/bench.sh.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pymupdf

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_PDF = REPO_ROOT / "apps" / "api" / "tests" / "fixtures" / "sample_invoice.pdf"
STORM_PDF = Path("/var/tmp/opencode/p6-bench-1000.pdf")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    index = max(0, min(len(sorted_values) - 1, math.ceil(pct / 100.0 * len(sorted_values)) - 1))
    return round(sorted_values[index], 2)


def summarize(latencies_ms: list[float], errors: int) -> dict[str, Any]:
    ordered = sorted(latencies_ms)
    return {
        "count": len(ordered),
        "errors": errors,
        "p50_ms": percentile(ordered, 50),
        "p95_ms": percentile(ordered, 95),
        "p99_ms": percentile(ordered, 99),
        "mean_ms": round(sum(ordered) / len(ordered), 2) if ordered else 0.0,
        "min_ms": round(ordered[0], 2) if ordered else 0.0,
        "max_ms": round(ordered[-1], 2) if ordered else 0.0,
    }


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _request_storm(
    base: str, token: str, path: str, *, concurrency: int, total: int
) -> dict[str, Any]:
    per_worker = max(1, total // concurrency)

    def worker() -> tuple[list[float], int]:
        latencies: list[float] = []
        errors = 0
        with httpx.Client(base_url=base, timeout=60.0) as client:
            for _ in range(per_worker):
                started = time.perf_counter()
                response = client.get(path, headers=_auth(token))
                latencies.append((time.perf_counter() - started) * 1000.0)
                if response.status_code >= 400:
                    errors += 1
        return latencies, errors

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        results = list(pool.map(lambda _i: worker(), range(concurrency)))
    latencies = [value for lat, _errors in results for value in lat]
    errors = sum(err for _lat, err in results)
    summary = summarize(latencies, errors)
    summary["path"] = path
    summary["concurrency"] = concurrency
    return summary


def _upload(
    base: str,
    token: str,
    path: Path,
    name: str,
    *,
    mime: str = "application/pdf",
    batch_name: str = "plan6-bench",
) -> tuple[int, float, dict[str, Any]]:
    started = time.perf_counter()
    with httpx.Client(base_url=base, timeout=180.0) as client:
        with open(path, "rb") as handle:
            response = client.post(
                "/api/v1/documents",
                headers=_auth(token),
                files=[("files", (name, handle, mime))],
                data={"batch_name": batch_name},
            )
    latency_ms = (time.perf_counter() - started) * 1000.0
    body: dict[str, Any] = {}
    try:
        body = response.json()
    except Exception:  # noqa: BLE001
        body = {}
    return response.status_code, latency_ms, body


def _wait_terminal(base: str, token: str, doc_id: str, timeout_s: float) -> dict[str, Any]:
    deadline = time.time() + timeout_s
    with httpx.Client(base_url=base, timeout=30.0) as client:
        while time.time() < deadline:
            response = client.get(f"/api/v1/documents/{doc_id}/status", headers=_auth(token))
            response.raise_for_status()
            status = response.json()
            if status.get("status") in ("completed", "failed"):
                return status
            time.sleep(0.25)
    raise RuntimeError(f"document {doc_id} did not reach a terminal state in {timeout_s}s")


def _build_1000_page_pdf(run_index: int = 0) -> Path:
    STORM_PDF.parent.mkdir(parents=True, exist_ok=True)
    merged = pymupdf.open()
    with pymupdf.open(str(FIXTURE_PDF)) as source:
        for _ in range(1000):
            merged.insert_pdf(source)
    merged.set_metadata(
        {
            "title": f"LedgerLens 1000-page bench run {run_index}",
            "producer": "ledgerlens-bench",
        }
    )
    merged.save(str(STORM_PDF), deflate=True)
    merged.close()
    return STORM_PDF


def _build_batch_docs(out_dir: Path, count: int = 200) -> list[tuple[Path, str]]:
    """200 unique small mixed docs (100 CSV + 100 one-page PDFs) for batch stress."""
    out_dir.mkdir(parents=True, exist_ok=True)
    files: list[tuple[Path, str]] = []
    dense = count // 2
    for index in range(count - dense):
        path = out_dir / f"batch_{index:03d}.csv"
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(
            [
                "Invoice Number",
                "Invoice Date",
                "Supplier Name",
                "Currency",
                "Subtotal",
                "Tax",
                "Total",
            ]
        )
        writer.writerow(
            [
                f"BENCH-CSV-{index:04d}",
                "2026-04-01",
                f"Bench Supplier {index}",
                "USD",
                "100.00",
                "10.00",
                "110.00",
            ]
        )
        path.write_text(buffer.getvalue(), encoding="utf-8")
        files.append((path, "text/csv"))
    for index in range(dense):
        path = out_dir / f"batch_pdf_{index:03d}.pdf"
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        lines = [
            "INVOICE",
            f"Invoice No: BENCH-PDF-{index:04d}",
            "Invoice Date: 2026-04-01",
            f"Supplier: Bench PDF Supplier {index}",
            "Customer: Batch Customer",
            "Currency: USD",
            "Subtotal: 100.00",
            "Tax: 10.00",
            "Total: 110.00",
        ]
        y = 100
        for line in lines:
            page.insert_text((48, y), line, fontsize=10.5, fontname="helv")
            y += 20
        doc.save(str(path), deflate=True)
        doc.close()
        files.append((path, "application/pdf"))
    return files


def _batch_benchmark(
    base: str, token: str, *, docs_count: int = 200, timeout_s: float = 300.0
) -> dict[str, Any]:
    out_dir = Path("/var/tmp/opencode/p7-bench-batch")
    files = _build_batch_docs(out_dir, docs_count)
    batch_name = f"plan7-batch-{int(time.time())}"
    started = time.perf_counter()
    doc_ids: list[str] = []
    upload_errors: list[dict[str, Any]] = []
    upload_ms: list[float] = []
    for path, mime in files:
        code, latency, body = _upload(
            base, token, path, path.name, mime=mime, batch_name=batch_name
        )
        upload_ms.append(latency)
        documents = body.get("documents") or body.get("duplicates") or []
        if code not in (200, 202) or not documents:
            upload_errors.append({"file": path.name, "code": code, "body": str(body)[:120]})
            continue
        doc_ids.append(str(documents[0]["id"]))
    terminal: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=16) as pool:
        futures = {
            pool.submit(_wait_terminal, base, token, doc_id, timeout_s): doc_id
            for doc_id in doc_ids
        }
        for future, doc_id in futures.items():
            try:
                terminal[doc_id] = future.result()
            except Exception as exc:  # noqa: BLE001
                terminal[doc_id] = {"status": "failed", "error_code": "TIMEOUT", "error_message": str(exc)}
    wall_s = time.perf_counter() - started
    completed = sum(1 for status in terminal.values() if status.get("status") == "completed")
    failed = [
        {"doc_id": doc_id, "status": status.get("status"), "error_code": status.get("error_code")}
        for doc_id, status in terminal.items()
        if status.get("status") != "completed"
    ]
    return {
        "documents": len(files),
        "uploaded": len(doc_ids),
        "completed": completed,
        "failed": len(failed),
        "upload_errors": upload_errors,
        "failures": failed[:20],
        "wall_seconds": round(wall_s, 2),
        "docs_per_second": round(completed / wall_s, 2) if wall_s > 0 else 0.0,
        "upload_ms": summarize(upload_ms, len(upload_errors)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default=os.environ.get("API_BASE", "http://127.0.0.1:8000"))
    parser.add_argument("--token", required=True, help="JWT access token (or LL_API_TOKEN)")
    parser.add_argument("--out", required=True, help="JSON output path")
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--total", type=int, default=64)
    parser.add_argument("--pages", type=int, default=1000)
    parser.add_argument("--page-timeout", type=float, default=300.0)
    parser.add_argument("--pages-runs", type=int, default=3)
    parser.add_argument("--batch-docs", type=int, default=200)
    args = parser.parse_args()

    base = args.api.rstrip("/")
    with httpx.Client(base_url=base, timeout=30.0) as client:
        ready = client.get("/ready")
        ready.raise_for_status()

    # 1. Seed one completed document for detail/search benchmarks.
    code, _ack_ms, upload_body = _upload(base, args.token, FIXTURE_PDF, "bench_sample.pdf")
    if code not in (200, 202):
        raise RuntimeError(f"seed upload failed: HTTP {code}: {upload_body}")
    documents = upload_body.get("documents") or upload_body.get("duplicates") or []
    if not documents:
        raise RuntimeError(f"seed upload returned no document: {upload_body}")
    doc_id = str(documents[0]["id"])
    status = _wait_terminal(base, args.token, doc_id, 90.0)
    if status.get("status") != "completed":
        raise RuntimeError(f"seed document did not complete: {status}")

    # 2. Concurrent read/search storms (p50/p95).
    reads: dict[str, Any] = {}
    for label, path in (
        ("documents_list", "/api/v1/documents?limit=20"),
        ("document_detail", f"/api/v1/documents/{doc_id}"),
        ("stats_overview", "/api/v1/stats/overview"),
        ("search_keyword", "/api/v1/search?q=invoice&mode=keyword"),
        ("search_semantic", "/api/v1/search?q=invoice&mode=semantic"),
        ("search_hybrid", "/api/v1/search?q=invoice&mode=hybrid"),
    ):
        reads[label] = _request_storm(
            base, args.token, path, concurrency=args.concurrency, total=args.total
        )
        print(
            f"  {label}: p50={reads[label]['p50_ms']}ms p95={reads[label]['p95_ms']}ms "
            f"errors={reads[label]['errors']}",
            flush=True,
        )

    # 3. Upload acknowledgement (duplicate re-upload, sequential).
    ack_latencies: list[float] = []
    ack_errors = 0
    for _ in range(30):
        code, latency_ms, _body = _upload(base, args.token, FIXTURE_PDF, "bench_sample.pdf")
        ack_latencies.append(latency_ms)
        if code >= 400:
            ack_errors += 1
    upload_ack = summarize(ack_latencies, ack_errors)

    # 4. 1,000-page digital PDF end-to-end via the API (repeated for spread).
    storm_runs: list[dict[str, Any]] = []
    for run_index in range(max(1, args.pages_runs)):
        storm_path = _build_1000_page_pdf(run_index)
        storm_mb = round(storm_path.stat().st_size / (1024 * 1024), 2)
        started = time.perf_counter()
        code, upload_ms, upload_body = _upload(
            base,
            args.token,
            storm_path,
            f"bench_1000_pages_{run_index}.pdf",
            batch_name="plan7-pages-bench",
        )
        if code not in (200, 202):
            raise RuntimeError(f"1000-page upload failed: HTTP {code}: {upload_body}")
        documents = upload_body.get("documents") or upload_body.get("duplicates") or []
        if not documents:
            raise RuntimeError(f"1000-page upload returned no document: {upload_body}")
        storm_id = str(documents[0]["id"])
        storm_status = _wait_terminal(base, args.token, storm_id, args.page_timeout)
        wall_s = time.perf_counter() - started
        with httpx.Client(base_url=base, timeout=30.0) as client:
            detail = client.get(f"/api/v1/documents/{storm_id}", headers=_auth(args.token)).json()
        if storm_status.get("status") != "completed":
            raise RuntimeError(
                f"1000-page document failed: {detail.get('error_code')} {detail.get('error_message')}"
            )
        pages = int(detail.get("page_count") or 0)
        if pages != args.pages:
            raise RuntimeError(f"expected {args.pages} pages, got {pages}")
        storm_runs.append(
            {
                "run": run_index + 1,
                "pages": pages,
                "pdf_mb": storm_mb,
                "upload_ack_ms": round(upload_ms, 2),
                "wall_seconds": round(wall_s, 2),
                "processing_ms": detail.get("processing_ms"),
                "pages_per_second": round(pages / wall_s, 1) if wall_s > 0 else 0.0,
                "status": storm_status.get("status"),
                "provider": (detail.get("extraction") or {}).get("provider"),
            }
        )
        print(
            f"  1000-page run {run_index + 1}/{args.pages_runs}: {wall_s:.2f}s, "
            f"{pages / wall_s if wall_s > 0 else 0:.1f} pages/s",
            flush=True,
        )
    median_run = dict(
        sorted(storm_runs, key=lambda item: float(item["wall_seconds"]))[len(storm_runs) // 2]
    )
    median_run["runs"] = storm_runs
    median_run["median_wall_seconds"] = round(
        statistics.median(float(run["wall_seconds"]) for run in storm_runs), 2
    )
    median_run["min_wall_seconds"] = min(float(run["wall_seconds"]) for run in storm_runs)
    median_run["max_wall_seconds"] = max(float(run["wall_seconds"]) for run in storm_runs)

    # 5. 200-doc mixed batch (100 CSV + 100 one-page PDF): success/throughput.
    batch = _batch_benchmark(base, args.token, docs_count=args.batch_docs)
    print(
        f"  batch {batch['completed']}/{batch['documents']} completed in "
        f"{batch['wall_seconds']}s ({batch['docs_per_second']} docs/s), "
        f"failed={batch['failed']}",
        flush=True,
    )

    report = {
        "generated_at": _now(),
        "api_base": base,
        "concurrency": args.concurrency,
        "requests_per_endpoint": args.total,
        "reads": reads,
        "upload_ack": upload_ack,
        "digital_1000_api": median_run,
        "batch_200": batch,
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
