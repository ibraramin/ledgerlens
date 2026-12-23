#!/usr/bin/env python3
"""Build the static demo snapshot for the LedgerLens web app (Plan 5, ADR-0004).

Exports real backend output into ``apps/web/public/demo/``:

- ``snapshot.json`` in the ``DemoSnapshot`` shape (``apps/web/src/demo/snapshot.ts``)
- ``pages/<doc>-<page>.png`` rendered page images
- ``files/<doc><ext>`` original uploaded files (PDF.js / "Open original file")

Usage:
    python3 scripts/build_demo_snapshot.py --api http://localhost:8000 \
        --out apps/web/public/demo

Only the Python standard library is used (urllib, json, argparse, pathlib).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "apps" / "web" / "public" / "demo"
EVAL_QUERIES = ROOT / "eval" / "search_mini.json"

MAX_FILE_BYTES = 4 * 1024 * 1024  # skip originals larger than 4 MB each
SPREADSHEET_EXTENSIONS = ("csv", "xls", "xlsx")
EXTRA_QUERIES = (
    "invoice",
    "total",
    "office supplies",
    "widget",
    "scan",
    "payment terms",
)


def log(message: str) -> None:
    print(message, flush=True)


API_TOKEN = os.environ.get("LL_API_TOKEN", "")


def _auth_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = dict(extra or {})
    if API_TOKEN:
        headers["Authorization"] = f"Bearer {API_TOKEN}"
    return headers


def http_bytes(url: str, timeout: float) -> bytes:
    request = urllib.request.Request(url, headers=_auth_headers({"Accept": "*/*"}))
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def api_raw(
    base: str,
    path: str,
    *,
    method: str = "GET",
    payload: Any | None = None,
    timeout: float = 60.0,
) -> bytes:
    url = f"{base}{path}"
    data: bytes | None = None
    headers = _auth_headers({"Accept": "application/json"})
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"{method} {path} failed: HTTP {exc.code}: {body}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"{method} {path} failed: {exc.reason}") from None


def api_json(
    base: str,
    path: str,
    *,
    method: str = "GET",
    payload: Any | None = None,
    timeout: float = 60.0,
) -> Any:
    raw = api_raw(base, path, method=method, payload=payload, timeout=timeout)
    return json.loads(raw.decode("utf-8"))


def get_with_query(base: str, path: str, params: dict[str, Any], timeout: float = 60.0) -> Any:
    query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    return api_json(base, f"{path}?{query}", timeout=timeout)


def normalize_query(query: str) -> str:
    return re.sub(r"\s+", " ", query.strip().lower())


def is_spreadsheet(doc: dict[str, Any]) -> bool:
    ext = str(doc.get("extension") or "").lower().lstrip(".")
    return ext in SPREADSHEET_EXTENSIONS or doc.get("doc_type") == "spreadsheet_invoice"


def ensure_clean_output(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in ("pages", "files"):
        target = out_dir / name
        if target.is_dir():
            for child in target.iterdir():
                if child.is_file():
                    child.unlink()
    snapshot_path = out_dir / "snapshot.json"
    if snapshot_path.exists():
        snapshot_path.unlink()


def reconcile_demo(base: str, log_lines: list[str]) -> dict[str, Any]:
    """Run auto-reconcile, guarantee at least one demonstrating reconciliation."""
    auto_result: dict[str, Any] = {"created": 0, "reconciliation_ids": [], "reconciliations": []}
    try:
        auto_result = api_json(
            base, "/api/v1/reconciliations/auto", method="POST", payload={}, timeout=120.0
        )
        log_lines.append(
            f"auto-reconcile: created={auto_result.get('created', 0)}"
        )
    except RuntimeError as exc:  # keep building even if auto-match endpoint fails
        log_lines.append(f"auto-reconcile failed: {exc}")

    existing = get_with_query(base, "/api/v1/reconciliations", {"limit": 100})
    total = int(existing.get("total") or 0)

    if total < 1:
        documents = get_with_query(base, "/api/v1/documents", {"limit": 100}).get("items", [])
        completed = sorted(
            (doc for doc in documents if doc.get("status") == "completed"),
            key=lambda doc: (doc.get("created_at") or "", doc.get("id") or ""),
        )
        if len(completed) < 2:
            raise RuntimeError("need at least 2 completed documents to create a reconciliation")
        spreadsheets = [doc for doc in completed if is_spreadsheet(doc)]
        invoices = [doc for doc in completed if not is_spreadsheet(doc)]
        pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for source in spreadsheets:
            for target in invoices:
                if source["id"] != target["id"]:
                    pairs.append((source, target))
        for index in range(len(completed)):
            for other in range(index + 1, len(completed)):
                pair = (completed[index], completed[other])
                if pair not in pairs:
                    pairs.append(pair)
        chosen: dict[str, Any] | None = None
        for source, target in pairs[:8]:
            try:
                row = api_json(
                    base,
                    "/api/v1/reconciliations",
                    method="POST",
                    payload={
                        "source_document_id": source["id"],
                        "target_document_id": target["id"],
                        "source_record_index": 0,
                        "target_record_index": 0,
                    },
                    timeout=120.0,
                )
            except RuntimeError as exc:
                log_lines.append(f"manual reconcile failed for {source['filename']} vs {target['filename']}: {exc}")
                continue
            log_lines.append(
                "manual reconcile: "
                f"{source['filename']} (source) vs {target['filename']} (target) -> "
                f"status={row.get('status')} score={row.get('score')}"
            )
            chosen = row
            if row.get("status") != "matched":
                break
        if chosen is None:
            raise RuntimeError("could not create a demonstration reconciliation")

    listing = get_with_query(base, "/api/v1/reconciliations", {"limit": 100})
    return {"auto": auto_result, "listing": listing}


def download_assets(
    base: str,
    out_dir: Path,
    details_order: list[str],
    pages_by_doc: dict[str, Any],
    log_lines: list[str],
    *,
    dpi: int,
) -> tuple[dict[str, str], dict[str, dict[str, str]], int, int]:
    files_map: dict[str, str] = {}
    page_images: dict[str, dict[str, str]] = {}
    asset_count = 0
    asset_bytes = 0
    pages_dir = out_dir / "pages"
    files_dir = out_dir / "files"
    pages_dir.mkdir(parents=True, exist_ok=True)
    files_dir.mkdir(parents=True, exist_ok=True)

    for doc_id in details_order:
        pages = pages_by_doc.get(doc_id, {}).get("pages", []) or []
        for page in pages:
            page_no = page.get("page_no")
            if not page.get("has_image") or not isinstance(page_no, int):
                continue
            path = f"/api/v1/documents/{urllib.parse.quote(doc_id)}/pages/{page_no}/image?dpi={dpi}"
            try:
                content = http_bytes(f"{base}{path}", timeout=180.0)
            except Exception as exc:  # noqa: BLE001 - missing render is non-fatal
                log_lines.append(f"page image skipped {doc_id} p{page_no}: {exc}")
                continue
            if not content:
                continue
            relative = f"pages/{doc_id}-{page_no}.png"
            (pages_dir / f"{doc_id}-{page_no}.png").write_bytes(content)
            page_images.setdefault(doc_id, {})[str(page_no)] = relative
            asset_count += 1
            asset_bytes += len(content)

    # Original files (documents: any status; corrupt fixtures still have bytes).
    docs_meta = {doc["id"]: doc for doc in details_order_docs(details_order, base)}
    for doc_id in details_order:
        meta = docs_meta.get(doc_id)
        if meta is None:
            continue
        extension = str(meta.get("extension") or "").strip()
        if extension and not extension.startswith("."):
            extension = f".{extension}"
        size_hint = meta.get("size_bytes")
        if isinstance(size_hint, (int, float)) and size_hint > MAX_FILE_BYTES:
            log_lines.append(f"original skipped {doc_id}: {size_hint} bytes exceeds limit")
            continue
        path = f"/api/v1/documents/{urllib.parse.quote(doc_id)}/file"
        try:
            content = http_bytes(f"{base}{path}", timeout=120.0)
        except Exception as exc:  # noqa: BLE001
            log_lines.append(f"original file skipped {doc_id}: {exc}")
            continue
        if not content:
            continue
        if len(content) > MAX_FILE_BYTES:
            log_lines.append(f"original skipped {doc_id}: {len(content)} bytes exceeds limit")
            continue
        safe_ext = re.sub(r"[^A-Za-z0-9.]", "", extension) or ".bin"
        filename = f"{doc_id}{safe_ext}"
        (files_dir / filename).write_bytes(content)
        files_map[doc_id] = f"files/{filename}"
        asset_count += 1
        asset_bytes += len(content)

    return files_map, page_images, asset_count, asset_bytes


def details_order_docs(order: list[str], base: str) -> list[dict[str, Any]]:
    """Fetch lightweight summaries for the given document ids (order preserved)."""
    listing = get_with_query(base, "/api/v1/documents", {"limit": 100}).get("items", [])
    by_id = {doc["id"]: doc for doc in listing}
    return [by_id[doc_id] for doc_id in order if doc_id in by_id]


def build_presets(base: str, documents: list[dict[str, Any]], log_lines: list[str]) -> dict[str, Any]:
    queries: list[str] = []

    def add(query: str | None) -> None:
        if not query:
            return
        text = str(query).strip()
        if not text:
            return
        normalized = normalize_query(text)
        if normalized and normalized not in {normalize_query(q) for q in queries}:
            queries.append(text)

    for query in EXTRA_QUERIES:
        add(query)
    if EVAL_QUERIES.is_file():
        try:
            for entry in json.loads(EVAL_QUERIES.read_text(encoding="utf-8")):
                if isinstance(entry, dict):
                    add(entry.get("query"))
        except Exception as exc:  # noqa: BLE001
            log_lines.append(f"could not read {EVAL_QUERIES}: {exc}")
    numbers: list[str] = []
    suppliers: list[str] = []
    for doc in sorted(documents, key=lambda d: (d.get("created_at") or "", d.get("id") or "")):
        number = doc.get("invoice_number")
        supplier = doc.get("supplier_name")
        if number and str(number) not in numbers:
            numbers.append(str(number))
        if supplier and str(supplier) not in suppliers:
            suppliers.append(str(supplier))
    for value in numbers[:5]:
        add(value)
    for value in suppliers[:5]:
        add(value)

    # Keep preset building quick: cap at 20 unique queries.
    queries = queries[:20]
    semantic: dict[str, list[Any]] = {}
    hybrid: dict[str, list[Any]] = {}
    for query in queries:
        key = normalize_query(query)
        for mode, bucket in (("semantic", semantic), ("hybrid", hybrid)):
            try:
                response = get_with_query(
                    base,
                    "/api/v1/search",
                    {"q": query, "mode": mode, "limit": 10, "rerank": "false"},
                    timeout=180.0,
                )
                items = response.get("items") if isinstance(response, dict) else []
                bucket[key] = items if isinstance(items, list) else []
                log_lines.append(
                    f"preset[{mode}] {query!r}: items={len(bucket[key])} "
                    f"degraded={bool(response.get('degraded')) if isinstance(response, dict) else '?'} "
                    f"took_ms={response.get('took_ms') if isinstance(response, dict) else '?'}"
                )
            except RuntimeError as exc:
                bucket[key] = []
                log_lines.append(f"preset[{mode}] {query!r} failed: {exc}")
    return {"semantic": semantic, "hybrid": hybrid}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default=os.environ.get("API_BASE", "http://localhost:8000"))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--dpi", type=int, default=100, help="page image render DPI (36-300)")
    parser.add_argument("--timeout", type=float, default=60.0, help="per-request timeout seconds")
    args = parser.parse_args()

    base = args.api.rstrip("/")
    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = (Path.cwd() / out_dir).resolve()
    dpi = max(36, min(300, int(args.dpi)))
    log_lines: list[str] = []

    # 1. Service health -------------------------------------------------------
    health = api_json(base, "/health", timeout=args.timeout)
    ready = api_json(base, "/ready", timeout=args.timeout)
    if health.get("status") != "ok" or ready.get("status") != "ready":
        raise RuntimeError(f"backend not ready: health={health} ready={ready}")
    log(f"== backend ok (version={health.get('version')})")

    # 2. Reconciliation (auto + demonstration pair) ----------------------------
    reconcile = reconcile_demo(base, log_lines)
    for line in log_lines:
        log(f"   {line}")

    # 3. Documents, details, pages, texts, histories ---------------------------
    listing = get_with_query(base, "/api/v1/documents", {"limit": 100})
    documents = sorted(
        listing.get("items", []) or [],
        key=lambda doc: (doc.get("created_at") or "", doc.get("id") or ""),
    )
    details: dict[str, Any] = {}
    pages_by_doc: dict[str, Any] = {}
    texts: dict[str, Any] = {}
    histories: dict[str, Any] = {}
    for index, doc in enumerate(documents, start=1):
        doc_id = doc["id"]
        details[doc_id] = api_json(base, f"/api/v1/documents/{urllib.parse.quote(doc_id)}", timeout=args.timeout)
        pages_by_doc[doc_id] = api_json(base, f"/api/v1/documents/{urllib.parse.quote(doc_id)}/pages", timeout=args.timeout)
        texts[doc_id] = api_json(base, f"/api/v1/documents/{urllib.parse.quote(doc_id)}/text", timeout=args.timeout)
        histories[doc_id] = api_json(base, f"/api/v1/documents/{urllib.parse.quote(doc_id)}/history", timeout=args.timeout)
        if index % 5 == 0 or index == len(documents):
            log(f"== fetched {index}/{len(documents)} document bundles")

    # 4. Assets (page images + original files) --------------------------------
    ensure_clean_output(out_dir)
    doc_order = [doc["id"] for doc in documents]
    files_map, page_images, asset_count, asset_bytes = download_assets(
        base, out_dir, doc_order, pages_by_doc, log_lines, dpi=dpi
    )
    log(f"== downloaded assets: {asset_count} files, {asset_bytes / (1024 * 1024):.2f} MB")

    # 5. Search chunks (one per non-empty page) --------------------------------
    search_chunks: list[dict[str, Any]] = []
    next_chunk_id = 1
    for doc in documents:
        doc_id = doc["id"]
        doc_text = texts.get(doc_id, {}) or {}
        for page in doc_text.get("pages", []) or []:
            text = page.get("text") or ""
            if not text.strip():
                continue
            page_no = int(page.get("page_no") or (len(search_chunks) + 1))
            search_chunks.append(
                {
                    "id": next_chunk_id,
                    "document_id": doc_id,
                    "chunk_index": page_no - 1,
                    "page_no": page_no,
                    "text": text,
                }
            )
            next_chunk_id += 1
    log(f"== search chunks: {len(search_chunks)}")

    # 6. Search presets (semantic + hybrid) ------------------------------------
    search_presets = build_presets(base, documents, log_lines)
    log(
        "== search presets: "
        f"semantic queries={len(search_presets['semantic'])} "
        f"hybrid queries={len(search_presets['hybrid'])}"
    )

    # 7. System info, stats, jobs, reconciliations -----------------------------
    system_info = api_json(base, "/api/v1/system/info", timeout=args.timeout)
    stats_overview = api_json(base, "/api/v1/stats/overview", timeout=args.timeout)
    stats_timeseries = get_with_query(base, "/api/v1/stats/timeseries", {"days": 14}, timeout=args.timeout)
    jobs = get_with_query(base, "/api/v1/jobs", {"limit": 100}, timeout=args.timeout).get("items", []) or []
    reconciliations = reconcile["listing"].get("items", []) or []

    snapshot: dict[str, Any] = {
        "version": 1,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "documents": documents,
        "details": details,
        "pages": pages_by_doc,
        "texts": texts,
        "histories": histories,
        "files": files_map,
        "page_images": page_images,
        "system_info": system_info,
        "stats_overview": stats_overview,
        "stats_timeseries": stats_timeseries,
        "reconciliations": reconciliations,
        "reconciliations_auto": reconcile["auto"],
        "jobs": jobs,
        "search_chunks": search_chunks,
        "search_presets": search_presets,
        "notice": "Static demo snapshot generated from the real LedgerLens backend.",
    }

    snapshot_path = out_dir / "snapshot.json"
    snapshot_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8")

    # 8. Verify the snapshot meets the demo baseline ---------------------------
    by_status: dict[str, int] = {}
    for doc in documents:
        by_status[str(doc.get("status"))] = by_status.get(str(doc.get("status")), 0) + 1
    needs_review = sum(1 for doc in documents if doc.get("needs_review"))
    failed_docs = [doc for doc in documents if doc.get("status") == "failed"]
    semantic_non_empty = sum(1 for items in search_presets["semantic"].values() if items)
    hybrid_non_empty = sum(1 for items in search_presets["hybrid"].values() if items)
    file_count = sum(1 for path in out_dir.rglob("*") if path.is_file())
    total_bytes = sum(path.stat().st_size for path in out_dir.rglob("*") if path.is_file())

    problems: list[str] = []
    if len(documents) < 8:
        problems.append(f"expected at least 8 documents, got {len(documents)}")
    if needs_review < 1:
        problems.append("expected at least one needs_review document")
    if not failed_docs:
        problems.append("expected at least one failed document")
    if len(reconciliations) < 1:
        problems.append("expected at least one reconciliation")
    if semantic_non_empty < 1 or hybrid_non_empty < 1:
        problems.append("search presets are empty")
    if len(page_images) < 1 or len(files_map) < 1:
        problems.append("expected page images and original files")

    log("== snapshot summary")
    log(f"   documents: {len(documents)} statuses={by_status} needs_review={needs_review}")
    log(
        "   failed: "
        + (", ".join(f"{doc.get('filename')}[{doc.get('error_code')}]" for doc in failed_docs) or "none")
    )
    recon_statuses: dict[str, int] = {}
    for row in reconciliations:
        recon_statuses[str(row.get("status"))] = recon_statuses.get(str(row.get("status")), 0) + 1
    log(f"   reconciliations: {len(reconciliations)} statuses={recon_statuses} (auto created={reconcile['auto'].get('created', 0)})")
    log(
        "   presets: "
        f"semantic={len(search_presets['semantic'])} (non-empty {semantic_non_empty}), "
        f"hybrid={len(search_presets['hybrid'])} (non-empty {hybrid_non_empty})"
    )
    log(f"   search_chunks: {len(search_chunks)}")
    log(f"   assets: {asset_count} downloaded (+ snapshot.json) -> pages={sum(len(v) for v in page_images.values())} files={len(files_map)}")
    log(f"   total size: {total_bytes / (1024 * 1024):.2f} MB across {file_count} files")
    log(f"   snapshot.json: {snapshot_path.stat().st_size / 1024:.0f} KB -> {snapshot_path}")
    if total_bytes > 8 * 1024 * 1024:
        log("   WARNING: demo artifacts exceed 8 MB — lower --dpi or drop non-essential files")
    if problems:
        for problem in problems:
            log(f"   PROBLEM: {problem}")
        return 1
    log("DEMO-SNAPSHOT-BUILT OK")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - CLI surface
        print(f"build_demo_snapshot failed: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
