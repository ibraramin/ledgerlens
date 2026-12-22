#!/usr/bin/env python3
"""Build bounded evaluation dataset subsets for LedgerLens (Plan 2 / ADR-0005).

Downloads fixed, deterministic subsets of four public Hugging Face datasets:

  * CORD-v2 (`naver-clova-ix/cord-v2`, CC-BY-4.0, split `test`)
  * SROIE (`jsdnrs/ICDAR2019-SROIE`, CC-BY-4.0, split `test`)
  * InvoiceOCR-Synth (`alamgirqazi/invoice-ocr-synthetic`, CC-BY-4.0, split `train`)
  * Amazon ConfBench (`amazon/ConfBench`, CC-BY-NC-4.0, split `test`, EVAL-ONLY)

It records license/source/split/checksums in `<repo>/eval/manifest.json`, stores
raw files + per-subset GT metadata under `<repo>/eval/data/<subset>/` (gitignored,
never redistributed), and inspects canonical GT field coverage.

Stdlib only (Python 3.12). Run from anywhere:

    python eval/datasets/build.py --subset all --inspect
    cd apps/api && uv run python ../../eval/datasets/build.py --subset all --inspect
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import math
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_VERSION = "1.0.0"
SEED = 42
REPO_ROOT = Path(__file__).resolve().parents[2]

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

ROWS_API = "https://datasets-server.huggingface.co/rows"
SIZE_API = "https://datasets-server.huggingface.co/size"

CANONICAL_FIELDS = [
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "currency",
    "subtotal",
    "tax",
    "total",
    "line_items",
]

CONFBENCH_RESOLVE_BASE = (
    "https://huggingface.co/datasets/amazon/ConfBench/resolve/main/pdfs/"
)

# Deterministic variant preference for ConfBench degradation variants. Chosen for
# bounded download size (some archetype/custom variants are 10-170 MB each) while
# still giving two distinct degradations per original document.
CONFBENCH_VARIANT_PREFERENCE = [
    "archetype4.pdf",
    "archetype9.pdf",
    "archetype10.pdf",
    "archetype7.pdf",
    "custom21.pdf",
    "custom19.pdf",
    "custom16.pdf",
    "custom18.pdf",
    "custom22.pdf",
    "custom23.pdf",
    "archetype2.pdf",
    "archetype3.pdf",
    "archetype11.pdf",
    "custom12.pdf",
    "custom13.pdf",
    "custom14.pdf",
    "custom20.pdf",
    "custom15.pdf",
    "custom17.pdf",
    "default.pdf",
]

# Per-subset specs. `all_count` is the fixed subset size in normal mode; `smoke_*`
# are the smaller sizes used by `--subset smoke`.
SUBSET_SPECS: dict[str, dict[str, Any]] = {
    "cord": {
        "key": "cord",
        "label": "CORD-v2",
        "repo_id": "naver-clova-ix/cord-v2",
        "license": "CC-BY-4.0",
        "license_note": "not redistributed; raw data gitignored",
        "split": "test",
        "page_size": 50,  # rows API len=100 trips HF server scan limit for CORD
        "all_count": 100,
        "smoke_count": 10,
        "kind": "image",
        "subdir": "",
    },
    "sroie": {
        "key": "sroie",
        "label": "SROIE",
        "repo_id": "jsdnrs/ICDAR2019-SROIE",
        "license": "CC-BY-4.0",
        "license_note": "not redistributed; raw data gitignored",
        "split": "test",
        "page_size": 100,
        "all_count": 100,
        "smoke_count": 10,
        "kind": "image",
        "subdir": "",
    },
    "synth": {
        "key": "synth",
        "label": "InvoiceOCR-Synth",
        "repo_id": "alamgirqazi/invoice-ocr-synthetic",
        "license": "CC-BY-4.0",
        "license_note": "not redistributed; raw data gitignored",
        "split": "train",
        "page_size": 100,
        "all_count": 100,
        "smoke_count": 10,
        "kind": "image",
        "subdir": "",
    },
    "confbench": {
        "key": "confbench",
        "label": "Amazon ConfBench",
        "repo_id": "amazon/ConfBench",
        "license": "CC-BY-NC-4.0",
        "license_note": "eval-only, not redistributed; raw data gitignored",
        "split": "test",
        "page_size": 100,
        "all_count": 25,  # unique original ids (x3 PDFs each = 75 files)
        "smoke_count": 5,
        "kind": "pdf",
        "subdir": "pdfs",
    },
}

MAPPING_NOTES: dict[str, dict[str, str]] = {
    "cord": {
        "_note": (
            "Canonical fields derived only from each row's CORD gt_parse (ground_truth "
            "JSON). Fields absent from CORD GT are reported as present=0 and excluded "
            "from downstream field-accuracy denominators per ADR-0005."
        ),
        "invoice_number": "absent from GT (gt_parse has no invoice number; menu.num is an item code)",
        "invoice_date": "absent from GT (gt_parse has no date field)",
        "supplier_name": "absent from GT (no merchant name in gt_parse)",
        "customer_name": "absent from GT",
        "currency": "absent from GT (no currency code; amount strings may embed symbols but no GT field)",
        "subtotal": "sub_total.subtotal_price",
        "tax": "sub_total.tax_price",
        "total": "total.total_price (absent in rows where total_price is missing)",
        "line_items": "menu (dict for single item or list of item dicts; present when non-empty)",
    },
    "sroie": {
        "_note": (
            "Canonical fields derived from SROIE entity annotations. Fields absent from "
            "SROIE GT are reported as present=0 and excluded from downstream "
            "field-accuracy denominators per ADR-0005."
        ),
        "invoice_number": "absent from GT (entities only: company/date/address/total)",
        "invoice_date": "entities.date",
        "supplier_name": "entities.company",
        "customer_name": "absent from GT",
        "currency": "absent from GT",
        "subtotal": "absent from GT",
        "tax": "absent from GT",
        "total": "entities.total",
        "line_items": "absent from GT (word boxes exist but no structured line items)",
    },
    "synth": {
        "_note": (
            "Canonical fields derived from InvoiceOCR-Synth GT columns; null/'None' "
            "strings treated as absent. Fields absent from GT are excluded from "
            "downstream field-accuracy denominators per ADR-0005."
        ),
        "invoice_number": "invoice_number if present, else document_number",
        "invoice_date": "document_date",
        "supplier_name": "supplier_name",
        "customer_name": "customer_name",
        "currency": "document_currency",
        "subtotal": "document_total_net (net amount before tax)",
        "tax": "document_total_tax",
        "total": "document_total_amount",
        "line_items": "line_items (list of item dicts; present when non-empty)",
    },
    "confbench": {
        "_note": (
            "Coverage computed over the selected unique original documents (variant "
            "PDFs share identical GT). Fields absent from ConfBench json_response GT "
            "are excluded from downstream field-accuracy denominators per ADR-0005."
        ),
        "invoice_number": "absent from GT (no invoice number field)",
        "invoice_date": "absent from GT (LineItems have start/end dates; no document date)",
        "supplier_name": "absent from GT (Agency is an ad agency id, not a canonical supplier_name)",
        "customer_name": "Advertiser (billed party)",
        "currency": "absent from GT",
        "subtotal": "absent from GT (NetAmountDue = GrossTotal - AgencyCommission, not a pre-tax subtotal)",
        "tax": "absent from GT",
        "total": "GrossTotal",
        "line_items": "LineItems (list of dicts; present when non-empty)",
    },
}


class BuildError(RuntimeError):
    """Fatal build error (network failure, bad selection, invalid payload...)."""


# --------------------------------------------------------------------------- #
# Small utilities
# --------------------------------------------------------------------------- #
def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def save_json_atomic(path: Path, obj: Any, indent: int = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=indent, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_json(path: Path) -> Any | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def rel_to_repo(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def sanitize_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._-")


def _has_value(v: Any) -> bool:
    """True when a GT value is present (non-null, non-empty, not 'None')."""
    if v is None:
        return False
    if isinstance(v, str):
        return v.strip() not in ("", "None", "null", "NaN", "nan")
    if isinstance(v, float):
        return not math.isnan(v)
    if isinstance(v, (list, dict, tuple)):
        return len(v) > 0
    return True


def _url_for_log(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


# --------------------------------------------------------------------------- #
# HTTP (polite, sequential, bounded retries with exponential backoff)
# --------------------------------------------------------------------------- #
_RETRYABLE_HTTP = {408, 425, 429, 500, 502, 503, 504}


def _backoff_sleep(attempt: int, max_delay: float = 24.0, retry_after: str | None = None) -> None:
    delay = min(max_delay, 1.5 * (2 ** (attempt - 1)))
    if retry_after:
        try:
            ra = float(retry_after)
            if 0 < ra <= 60:
                delay = max(delay, ra)
        except ValueError:
            pass
    time.sleep(delay)


def http_get_bytes(
    url: str,
    *,
    timeout: float = 90.0,
    attempts: int = 6,
    accept: str = "*/*",
) -> bytes:
    headers = {"User-Agent": USER_AGENT, "Accept": accept}
    last_err: Exception | None = None
    for attempt in range(1, attempts + 1):
        retry_after: str | None = None
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            last_err = e
            retry_after = e.headers.get("Retry-After") if e.headers else None
            if e.code not in _RETRYABLE_HTTP or attempt == attempts:
                raise BuildError(f"HTTP {e.code} for {_url_for_log(url)}") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.IncompleteRead) as e:
            last_err = e
            if attempt == attempts:
                raise BuildError(f"network error for {_url_for_log(url)}: {e}") from e
        except OSError as e:
            last_err = e
            if attempt == attempts:
                raise BuildError(f"socket error for {_url_for_log(url)}: {e}") from e
        print(
            f"  retry {attempt}/{attempts - 1} {_url_for_log(url)}: {last_err}",
            file=sys.stderr,
        )
        _backoff_sleep(attempt, retry_after=retry_after)
    raise BuildError(f"failed to fetch {_url_for_log(url)}: {last_err}")


def api_get_json(url: str) -> Any:
    raw = http_get_bytes(url, timeout=90.0, attempts=5, accept="application/json")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise BuildError(f"invalid JSON from {_url_for_log(url)}: {e}") from e


def _validate_magic(kind: str, path: Path) -> None:
    with path.open("rb") as f:
        head = f.read(16)
    if kind == "pdf":
        ok = head.startswith(b"%PDF")
    elif kind == "image":
        ok = (
            head.startswith(b"\xff\xd8")  # JPEG
            or head.startswith(b"\x89PNG\r\n\x1a\n")  # PNG
            or head[:4] in (b"II*\x00", b"MM\x00*")  # TIFF
            or head[:6] in (b"GIF87a", b"GIF89a")
            or (head[:4] == b"RIFF" and head[8:12] == b"WEBP")
        )
    else:
        ok = True
    if not ok:
        raise BuildError(f"payload for {path.name} is not a valid {kind} (bad magic bytes)")


def download_file(
    url: str,
    dest: Path,
    kind: str,
    *,
    timeout: float = 120.0,
    attempts: int = 6,
) -> tuple[int, str]:
    """Download url to dest atomically. Returns (bytes, sha256)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    last_err: Exception | None = None
    for attempt in range(1, attempts + 1):
        retry_after: str | None = None
        tmp = dest.with_name(dest.name + ".part")
        try:
            req = urllib.request.Request(url, headers=headers)
            h = hashlib.sha256()
            size = 0
            with urllib.request.urlopen(req, timeout=timeout) as resp, tmp.open("wb") as out:
                while True:
                    chunk = resp.read(1 << 16)
                    if not chunk:
                        break
                    out.write(chunk)
                    h.update(chunk)
                    size += len(chunk)
            if size == 0:
                raise BuildError(f"empty response body from {_url_for_log(url)}")
            _validate_magic(kind, tmp)
            os.replace(tmp, dest)
            return size, h.hexdigest()
        except BuildError:
            if tmp.exists():
                tmp.unlink()
            raise
        except urllib.error.HTTPError as e:
            last_err = e
            retry_after = e.headers.get("Retry-After") if e.headers else None
            if tmp.exists():
                tmp.unlink()
            if e.code not in _RETRYABLE_HTTP or attempt == attempts:
                raise BuildError(f"HTTP {e.code} for {_url_for_log(url)}") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.IncompleteRead) as e:
            last_err = e
            if tmp.exists():
                tmp.unlink()
            if attempt == attempts:
                raise BuildError(f"network error for {_url_for_log(url)}: {e}") from e
        except OSError as e:
            last_err = e
            if tmp.exists():
                tmp.unlink()
            if attempt == attempts:
                raise BuildError(f"socket error for {_url_for_log(url)}: {e}") from e
        print(
            f"  retry {attempt}/{attempts - 1} {_url_for_log(url)}: {last_err}",
            file=sys.stderr,
        )
        _backoff_sleep(attempt, retry_after=retry_after)
    raise BuildError(f"failed to download {_url_for_log(url)}: {last_err}")


# --------------------------------------------------------------------------- #
# Hugging Face datasets-server metadata
# --------------------------------------------------------------------------- #
def fetch_split_total_rows(repo_id: str, split: str) -> int:
    url = f"{SIZE_API}?dataset={urllib.parse.quote(repo_id, safe='')}"
    data = api_get_json(url)
    for entry in data.get("size", {}).get("splits", []):
        if entry.get("config") == "default" and entry.get("split") == split:
            n = entry.get("num_rows")
            if isinstance(n, int):
                return n
    raise BuildError(f"split {split!r} not found for dataset {repo_id}")


def _rows_api_url(repo_id: str, split: str, offset: int, length: int) -> str:
    return (
        f"{ROWS_API}?dataset={urllib.parse.quote(repo_id, safe='')}"
        f"&config=default&split={urllib.parse.quote(split)}"
        f"&offset={offset}&length={length}"
    )


def _fetch_rows_chunk(
    repo_id: str, split: str, offset: int, length: int
) -> tuple[list[dict[str, Any]], list[int]]:
    """Fetch a rows-API slice. Returns (rows, unreadable_offsets).

    On HTTP 422 (HF 300 MB parquet scan-size limit) the request is bisected; a
    singleton row that still trips the limit is reported as unreadable.
    """
    url = _rows_api_url(repo_id, split, offset, length)
    try:
        data = api_get_json(url)
    except BuildError as e:
        if "HTTP 422" not in str(e):
            raise
        if length == 1:
            return [], [offset]
        mid = length // 2
        left_rows, left_bad = _fetch_rows_chunk(repo_id, split, offset, mid)
        right_rows, right_bad = _fetch_rows_chunk(repo_id, split, offset + mid, length - mid)
        return left_rows + right_rows, left_bad + right_bad
    batch = data.get("rows", [])
    if len(batch) != length:
        raise BuildError(
            f"rows API for {repo_id} returned {len(batch)} rows at offset "
            f"{offset}, expected {length}"
        )
    return batch, []


def fetch_rows_by_indices(
    spec: dict[str, Any], indices: list[int], total: int
) -> tuple[list[dict[str, Any]], set[int]]:
    """Fetch only the selected row indices (for splits where full pagination hits
    HF's per-request parquet scan-size limit, e.g. InvoiceOCR-Synth).

    Returns (rows_found, unreadable_row_indices).
    """
    repo_id = spec["repo_id"]
    split = spec["split"]
    wanted = set(indices)
    found: dict[int, dict[str, Any]] = {}
    unavailable: set[int] = set()
    idxs = sorted(indices)
    if not idxs:
        return [], set()
    runs: list[tuple[int, int]] = []
    start = prev = idxs[0]
    for i in idxs[1:]:
        if i == prev + 1:
            prev = i
        else:
            runs.append((start, prev))
            start = prev = i
    runs.append((start, prev))
    max_chunk = int(spec.get("index_chunk_size", 5))
    done = 0
    last_print = 0
    for run_start, run_end in runs:
        off = run_start
        while off <= run_end:
            length = min(max_chunk, run_end - off + 1, total - off)
            batch, bad_offsets = _fetch_rows_chunk(repo_id, split, off, length)
            for entry in batch:
                ri = int(entry["row_idx"])
                if ri in wanted:
                    found[ri] = {"row_idx": ri, "row": entry["row"]}
            unavailable.update(bad_offsets)
            off += length
        done += run_end - run_start + 1
        if done - last_print >= 20 or done == len(idxs):
            print(f"  [{spec['key']}] selected rows fetched {done}/{len(idxs)}")
            last_print = done
        time.sleep(0.05)
    missing = sorted(wanted - set(found) - unavailable)
    if missing:
        raise BuildError(f"{spec['key']}: rows API did not return row indices {missing[:5]}")
    return [found[i] for i in sorted(found)], unavailable


def fetch_all_rows(spec: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    repo_id = spec["repo_id"]
    split = spec["split"]
    page_size = int(spec["page_size"])
    total = fetch_split_total_rows(repo_id, split)
    rows: list[dict[str, Any]] = []
    for offset in range(0, total, page_size):
        length = min(page_size, total - offset)
        url = _rows_api_url(repo_id, split, offset, length)
        data = api_get_json(url)
        batch = data.get("rows", [])
        if len(batch) != length:
            raise BuildError(
                f"rows API for {repo_id} returned {len(batch)} rows at offset "
                f"{offset}, expected {length}"
            )
        for entry in batch:
            rows.append({"row_idx": int(entry["row_idx"]), "row": entry["row"]})
        print(f"  [{spec['key']}] metadata {min(offset + length, total)}/{total} rows")
        time.sleep(0.05)
    if len(rows) != total:
        raise BuildError(f"expected {total} rows for {repo_id}/{split}, got {len(rows)}")
    return rows, total


# --------------------------------------------------------------------------- #
# Selection + canonical GT extraction
# --------------------------------------------------------------------------- #
def _seeded_indices(total: int, count: int, seed: int) -> list[int]:
    if count > total:
        raise BuildError(f"requested {count} rows but split only has {total}")
    rng = random.Random(seed)
    return sorted(rng.sample(range(total), count))


def _selection_meta(method: str, total: int, count: int, indices: list[int], seed: int) -> dict[str, Any]:
    return {
        "method": method,
        "seed": seed,
        "population_rows": total,
        "count": count,
        "row_indices_sha256": sha256_bytes(json.dumps(indices).encode("utf-8")),
        "row_indices": indices,
    }


def _select_standard(
    spec: dict[str, Any],
    all_rows: list[dict[str, Any]],
    total: int,
    count: int,
    seed: int,
    selected_indices: list[int] | None = None,
    extra_selection: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    indices = selected_indices if selected_indices is not None else _seeded_indices(total, count, seed)
    by_idx = {r["row_idx"]: r["row"] for r in all_rows}
    key = spec["key"]
    items: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for idx in indices:
        raw = by_idx.get(idx)
        if raw is None:
            raise BuildError(f"{key}: row_idx {idx} missing from metadata")
        image = raw.get("image") or {}
        url = image.get("src")
        if not url:
            raise BuildError(f"{key}: row {idx} has no image.src")
        if key == "cord":
            item_id = f"cord-{idx:03d}"
            filename = f"cord_test_{idx:03d}.jpg"
        elif key == "sroie":
            rk = sanitize_name(str(raw.get("key") or "")) or f"row_{idx:04d}"
            item_id = str(raw.get("key") or f"row-{idx:04d}")
            filename = f"sroie_{rk}.jpg"
        elif key == "synth":
            fn = str(raw.get("file_name") or f"synth_{idx:04d}.png")
            item_id = fn
            filename = sanitize_name(fn) or f"synth_{idx:04d}.png"
            if not Path(filename).suffix:
                filename += ".png"
        else:  # pragma: no cover - defensive
            raise BuildError(f"unexpected subset key {key}")
        if filename in seen_names:
            filename = f"{Path(filename).stem}_{idx:04d}{Path(filename).suffix}"
        seen_names.add(filename)
        items.append(
            {
                "id": item_id,
                "row_idx": idx,
                "filename": filename,
                "url": url,
                "kind": "image",
                "row": raw,
            }
        )
    if extra_selection:
        method = "seeded_random_sample_without_replacement_skip_unreadable"
    else:
        method = "all_rows_in_split" if count == total else "seeded_random_sample_without_replacement"
    selection = _selection_meta(method, total, count, indices, seed)
    selection["algorithm"] = (
        "sorted(random.Random(seed).sample(range(population_rows), count)); "
        "rows fetched from HF datasets-server /rows API"
    )
    if extra_selection:
        selection.update(extra_selection)
    return selection, items


def _select_confbench(
    spec: dict[str, Any], all_rows: list[dict[str, Any]], n_originals: int, seed: int
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    by_id: dict[str, dict[str, Any]] = {}
    variants_by_prefix: dict[str, list[str]] = {}
    for entry in all_rows:
        raw = entry["row"]
        fid = str(raw.get("id") or "")
        if "__" not in fid:
            raise BuildError(f"confbench row id has unexpected format: {fid!r}")
        prefix, variant = fid.rsplit("__", 1)
        by_id[fid] = {"raw": raw, "row_idx": entry["row_idx"]}
        variants_by_prefix.setdefault(prefix, []).append(variant)

    originals = sorted(p for p, vs in variants_by_prefix.items() if "original.pdf" in vs)
    if len(originals) < n_originals:
        raise BuildError(
            f"confbench has {len(originals)} original documents, need {n_originals}"
        )
    chosen_originals = originals[:n_originals]
    items: list[dict[str, Any]] = []
    for prefix in chosen_originals:
        available = set(variants_by_prefix[prefix])
        available.discard("original.pdf")
        ordered: list[str] = [v for v in CONFBENCH_VARIANT_PREFERENCE if v in available]
        for v in sorted(available):
            if v not in ordered:
                ordered.append(v)
        chosen_variants = ordered[:2]
        if len(chosen_variants) != 2:
            raise BuildError(
                f"confbench document {prefix} has fewer than 2 degradation variants"
            )
        for variant in ["original.pdf", *chosen_variants]:
            fid = f"{prefix}__{variant}"
            info = by_id.get(fid)
            if info is None:
                raise BuildError(f"confbench variant row missing from metadata: {fid}")
            items.append(
                {
                    "id": fid,
                    "row_idx": info["row_idx"],
                    "original_id": f"{prefix}__original.pdf",
                    "variant": variant.removesuffix(".pdf"),
                    "filename": f"pdfs/{fid}",
                    "url": CONFBENCH_RESOLVE_BASE + fid,
                    "kind": "pdf",
                    "row": info["raw"],
                }
            )
    items.sort(key=lambda it: it["filename"])
    selection = {
        "method": "first_n_original_ids_sorted_plus_two_degradation_variants",
        "seed": seed,
        "originals_available": len(originals),
        "documents": n_originals,
        "document_ids": [f"{p}__original.pdf" for p in chosen_originals],
        "variant_rule": (
            "For each selected original id, take the first two degradation variants "
            "present for that id prefix following the fixed preference list "
            "confbench_variant_preference (bounded-size choices); the original PDF "
            "plus the 2 variants give 3 PDFs per document."
        ),
        "confbench_variant_preference": CONFBENCH_VARIANT_PREFERENCE,
        "total_pdfs": len(items),
    }
    return selection, items


# --- canonical field extraction ------------------------------------------- #
def _cord_canonical(raw: dict[str, Any]) -> tuple[dict[str, bool], dict[str, Any]]:
    try:
        parsed = json.loads(raw["ground_truth"])
    except (KeyError, TypeError, json.JSONDecodeError) as e:
        raise BuildError(f"cord: bad ground_truth JSON: {e}") from e
    gt = parsed.get("gt_parse") or {}
    sub_total = gt.get("sub_total") if isinstance(gt.get("sub_total"), dict) else {}
    total = gt.get("total") if isinstance(gt.get("total"), dict) else {}
    menu = gt.get("menu")
    canon = {
        "invoice_number": False,
        "invoice_date": False,
        "supplier_name": False,
        "customer_name": False,
        "currency": False,
        "subtotal": _has_value((sub_total or {}).get("subtotal_price")),
        "tax": _has_value((sub_total or {}).get("tax_price")),
        "total": _has_value((total or {}).get("total_price")),
        "line_items": _has_value(menu),
    }
    gt_record = {
        "row_idx": parsed.get("meta", {}).get("image_id") if isinstance(parsed.get("meta"), dict) else None,
        "gt_parse": gt,
        "meta": parsed.get("meta"),
    }
    return canon, gt_record


def _sroie_canonical(raw: dict[str, Any]) -> tuple[dict[str, bool], dict[str, Any]]:
    entities = raw.get("entities") if isinstance(raw.get("entities"), dict) else {}
    canon = {
        "invoice_number": False,
        "invoice_date": _has_value(entities.get("date")),
        "supplier_name": _has_value(entities.get("company")),
        "customer_name": False,
        "currency": False,
        "subtotal": False,
        "tax": False,
        "total": _has_value(entities.get("total")),
        "line_items": False,
    }
    gt_record = {
        "key": raw.get("key"),
        "entities": entities,
        "image_size": raw.get("image_size"),
    }
    return canon, gt_record


def _synth_canonical(raw: dict[str, Any]) -> tuple[dict[str, bool], dict[str, Any]]:
    inv_no = raw.get("invoice_number") if _has_value(raw.get("invoice_number")) else raw.get("document_number")
    canon = {
        "invoice_number": _has_value(inv_no),
        "invoice_date": _has_value(raw.get("document_date")),
        "supplier_name": _has_value(raw.get("supplier_name")),
        "customer_name": _has_value(raw.get("customer_name")),
        "currency": _has_value(raw.get("document_currency")),
        "subtotal": _has_value(raw.get("document_total_net")),
        "tax": _has_value(raw.get("document_total_tax")),
        "total": _has_value(raw.get("document_total_amount")),
        "line_items": _has_value(raw.get("line_items")),
    }
    gt_record = {k: v for k, v in raw.items() if k != "image"}
    image = raw.get("image") if isinstance(raw.get("image"), dict) else {}
    gt_record["image_size"] = {
        "width": image.get("width"),
        "height": image.get("height"),
    }
    return canon, gt_record


def _confbench_canonical(raw: dict[str, Any]) -> tuple[dict[str, bool], dict[str, Any]]:
    gt = raw.get("json_response") if isinstance(raw.get("json_response"), dict) else {}
    canon = {
        "invoice_number": False,
        "invoice_date": False,
        "supplier_name": False,
        "customer_name": _has_value(gt.get("Advertiser")),
        "currency": False,
        "subtotal": False,
        "tax": False,
        "total": _has_value(gt.get("GrossTotal")),
        "line_items": _has_value(gt.get("LineItems")),
    }
    return canon, gt


CANONICAL_FUNCS = {
    "cord": _cord_canonical,
    "sroie": _sroie_canonical,
    "synth": _synth_canonical,
    "confbench": _confbench_canonical,
}


# --------------------------------------------------------------------------- #
# Metadata selection cache
# --------------------------------------------------------------------------- #
def selection_key_for(spec: dict[str, Any], build_mode: str, seed: int) -> str:
    count = spec["smoke_count"] if build_mode == "smoke" else spec["all_count"]
    return (
        f"v1|{spec['key']}|{spec['repo_id']}|{spec['split']}|{build_mode}|"
        f"count={count}|seed={seed}"
    )


def _cached_items_usable(cache: dict[str, Any], sub_dir: Path, force: bool) -> bool:
    if force:
        return False
    items = cache.get("items")
    if not isinstance(items, list) or not items:
        return False
    for it in items:
        if not (sub_dir / it["filename"]).is_file():
            return False
    return True


# --------------------------------------------------------------------------- #
# Build one subset
# --------------------------------------------------------------------------- #
def build_subset(
    spec: dict[str, Any],
    out_root: Path,
    *,
    build_mode: str,
    seed: int,
    force: bool,
) -> dict[str, Any]:
    key = spec["key"]
    sub_dir = out_root / key
    sub_dir.mkdir(parents=True, exist_ok=True)
    sel_key = selection_key_for(spec, build_mode, seed)
    count = spec["smoke_count"] if build_mode == "smoke" else spec["all_count"]

    cache_path = sub_dir / "source_rows.json"
    cache = load_json(cache_path)
    meta: dict[str, Any] | None = None
    if (
        not force
        and isinstance(cache, dict)
        and cache.get("selection_key") == sel_key
        and _cached_items_usable(cache, sub_dir, force)
    ):
        meta = cache
        print(f"[{key}] using cached metadata + existing files (no network for metadata)")
    else:
        # Fresh metadata fetch (also refreshes expiring signed image URLs when
        # some files still need downloading).
        print(f"[{key}] fetching metadata from Hugging Face datasets-server ({spec['repo_id']})", flush=True)
        if key == "synth":
            # Full pagination hits HF's 300 MB parquet scan-size limit on some
            # row groups; fetch only deterministically selected row indices. A
            # singleton row whose parquet row group exceeds the server limit is
            # skipped and replaced by the next row in the seed-42 permutation.
            total = fetch_split_total_rows(spec["repo_id"], spec["split"])
            order = random.Random(seed).sample(range(total), total)
            preferred = sorted(random.Random(seed).sample(range(total), count))
            pool = [i for i in order if i not in set(preferred)]
            pool_pos = 0
            found: dict[int, dict[str, Any]] = {}
            skipped_unreadable: list[int] = []
            pending = list(preferred)
            while len(found) < count:
                rows, unavail = fetch_rows_by_indices(spec, pending, total)
                for r in rows:
                    found[r["row_idx"]] = r
                bad = sorted(set(pending) & unavail)
                skipped_unreadable.extend(bad)
                need = count - len(found)
                if need <= 0:
                    break
                replacements: list[int] = []
                while len(replacements) < need:
                    if pool_pos >= len(pool):
                        raise BuildError(
                            f"synth: not enough readable rows ({len(found)} of {count})"
                        )
                    cand = pool[pool_pos]
                    pool_pos += 1
                    if cand not in found:
                        replacements.append(cand)
                pending = sorted(replacements)
            selected_rows = [found[i] for i in sorted(found)]
            extra_sel: dict[str, Any] = {
                "unreadable_rows_skipped": sorted(skipped_unreadable),
                "replacement_rule": (
                    "Rows whose HF parquet row group exceeds the 300 MB datasets-server "
                    "scan limit are skipped and replaced by the next row from the "
                    "seed-42 permutation random.Random(seed).sample(range(total), total)."
                ),
            }
            if not skipped_unreadable:
                extra_sel = {}
            selection, items = _select_standard(
                spec,
                selected_rows,
                total,
                count,
                seed,
                selected_indices=sorted(found),
                extra_selection=extra_sel or None,
            )
        else:
            all_rows, total = fetch_all_rows(spec)
            if key == "confbench":
                selection, items = _select_confbench(spec, all_rows, count, seed)
            else:
                selection, items = _select_standard(spec, all_rows, total, count, seed)
        meta = {
            "selection_key": sel_key,
            "selection": selection,
            "total_rows": total,
            "items": items,
        }
        save_json_atomic(cache_path, meta)

    items = meta["items"]
    assert isinstance(items, list)

    log_path = sub_dir / "download_log.json"
    old_log = load_json(log_path)
    old_entries: dict[str, dict[str, Any]] = {}
    if isinstance(old_log, dict) and isinstance(old_log.get("entries"), dict):
        old_entries = old_log["entries"]
    # Keep prior entries so files from another subset mode (e.g. smoke then all)
    # remain checksum-verified and are reused instead of re-downloaded.
    new_entries: dict[str, dict[str, Any]] = dict(old_entries)

    file_entries: list[dict[str, Any]] = []
    downloaded = 0
    reused = 0
    total_bytes = 0
    try:
        for i, item in enumerate(items, 1):
            path = sub_dir / item["filename"]
            rel = rel_to_repo(path)
            old = old_entries.get(rel)
            reuse = False
            if not force and path.is_file() and isinstance(old, dict):
                if old.get("sha256") and old.get("bytes") == path.stat().st_size:
                    if sha256_file(path) == old["sha256"]:
                        reuse = True
            if reuse:
                size = path.stat().st_size
                digest = old["sha256"]
                reused += 1
                entry = dict(old)
            else:
                size, digest = download_file(item["url"], path, item["kind"])
                downloaded += 1
                entry = {
                    "id": item["id"],
                    "row_idx": item["row_idx"],
                    "url": _url_for_log(item["url"]),
                    "bytes": size,
                    "sha256": digest,
                    "kind": item["kind"],
                    "downloaded_at": utc_now_iso(),
                }
                if "original_id" in item:
                    entry["original_id"] = item["original_id"]
                    entry["variant"] = item["variant"]
                print(
                    f"  [{key}] {i}/{len(items)} downloaded {item['filename']} ({size} bytes)"
                )
            new_entries[rel] = entry
            total_bytes += size
            file_entry: dict[str, Any] = {
                "path": rel,
                "bytes": size,
                "sha256": digest,
                "kind": item["kind"],
                "id": item["id"],
            }
            file_entries.append(file_entry)
    finally:
        save_json_atomic(
            log_path,
            {
                "subset": key,
                "source": spec["repo_id"],
                "split": spec["split"],
                "updated_at": utc_now_iso(),
                "entries": new_entries,
            },
        )

    print(
        f"[{key}] files ready: {len(items)} total "
        f"(downloaded {downloaded}, reused {reused}), {total_bytes} bytes"
    )

    # --- GT metadata + coverage ------------------------------------------- #
    coverage_counts = {f: 0 for f in CANONICAL_FIELDS}
    gt_doc: dict[str, Any] = {
        "subset": key,
        "source": spec["repo_id"],
        "license": spec["license"],
        "license_note": spec["license_note"],
        "split": spec["split"],
        "selection": meta["selection"],
    }
    if key == "confbench":
        by_original_id: dict[str, Any] = {}
        documents: dict[str, dict[str, Any]] = {}
        canon_func = CANONICAL_FUNCS[key]
        for item in items:
            raw = item["row"]
            canon, gt_obj = canon_func(raw)
            orig = item["original_id"]
            is_new_doc = orig not in by_original_id
            # Prefer the original row's GT dict; variants share identical GT.
            if is_new_doc or item["variant"] == "original":
                by_original_id[orig] = gt_obj
            if is_new_doc:
                for f in CANONICAL_FIELDS:
                    if canon[f]:
                        coverage_counts[f] += 1
            doc = documents.setdefault(
                orig,
                {
                    "original_id": orig,
                    "prefix": orig.removesuffix("__original.pdf"),
                    "files": [],
                },
            )
            doc["files"].append(
                {
                    "id": item["id"],
                    "variant": item["variant"],
                    "row_idx": item["row_idx"],
                    "file": rel_to_repo(sub_dir / item["filename"]),
                }
            )
        doc_count = len(by_original_id)
        gt_doc["by_original_id"] = by_original_id
        gt_doc["documents"] = [documents[orig] for orig in sorted(documents)]
    else:
        rows_out: list[dict[str, Any]] = []
        canon_func = CANONICAL_FUNCS[key]
        for item in items:
            canon, gt_obj = canon_func(item["row"])
            for f in CANONICAL_FIELDS:
                if canon[f]:
                    coverage_counts[f] += 1
            rows_out.append(
                {
                    "id": item["id"],
                    "row_idx": item["row_idx"],
                    "file": rel_to_repo(sub_dir / item["filename"]),
                    "gt": gt_obj,
                }
            )
        doc_count = len(items)
        gt_doc["rows"] = rows_out

    gt_path = sub_dir / "gt.json"
    save_json_atomic(gt_path, gt_doc)

    coverage: dict[str, dict[str, Any]] = {}
    for f in CANONICAL_FIELDS:
        present = coverage_counts[f]
        pct = round(100.0 * present / doc_count, 1) if doc_count else 0.0
        coverage[f] = {"present": present, "total": doc_count, "pct": pct}

    files_sorted = sorted(file_entries, key=lambda e: e["path"])
    result: dict[str, Any] = {
        "label": spec["label"],
        "source": spec["repo_id"],
        "license": spec["license"],
        "license_note": spec["license_note"],
        "split": spec["split"],
        "count": len(files_sorted),
        "documents": doc_count,
        "selection": meta["selection"],
        "files": files_sorted,
        "gt_file": {
            "path": rel_to_repo(gt_path),
            "bytes": gt_path.stat().st_size,
            "sha256": sha256_file(gt_path),
        },
        "download_log": rel_to_repo(log_path),
        "gt_field_coverage": coverage,
        "mapping_notes": MAPPING_NOTES[key],
    }
    return result


# --------------------------------------------------------------------------- #
# Manifest + inspect
# --------------------------------------------------------------------------- #
def build_manifest(
    args_subset: str,
    build_mode: str,
    seed: int,
    results: dict[str, dict[str, Any]],
    out_root: Path,
) -> dict[str, Any]:
    return {
        "schema": "ledgerlens-eval-manifest/1",
        "generated_at": utc_now_iso(),
        "script": "eval/datasets/build.py",
        "script_version": SCRIPT_VERSION,
        "seed": seed,
        "subset_mode": args_subset,
        "build_mode": build_mode,
        "out_dir": rel_to_repo(out_root),
        "canonical_fields": CANONICAL_FIELDS,
        "notes": (
            "Raw dataset files live under eval/data/ (gitignored) and are NOT "
            "redistributed. Amazon ConfBench is CC-BY-NC-4.0 and eval-only. GT "
            "adapters normalize each dataset to canonical fields; fields absent "
            "from a dataset's GT are reported with present=0 and excluded from "
            "that dataset's downstream accuracy denominators per ADR-0005. "
            "Manifest reflects the most recent build.py invocation."
        ),
        "subsets": results,
    }


def print_inspect(results: dict[str, dict[str, Any]]) -> None:
    print("\n=== GT field coverage inspection ===")
    for key, res in results.items():
        print(
            f"\n{res['label']} [{key}] | source: {res['source']} | split: {res['split']} "
            f"| license: {res['license']} ({res['license_note']})"
        )
        total_bytes = sum(f["bytes"] for f in res["files"])
        print(
            f"  files: {len(res['files'])} ({total_bytes / (1024 * 1024):.1f} MB) | "
            f"documents (coverage denominator): {res['documents']} | "
            f"seed: {res['selection'].get('seed')}"
        )
        notes = res["mapping_notes"]
        print(f"  {'canonical_field':<16} {'present/total':>13} {'pct':>7}  note")
        for f in CANONICAL_FIELDS:
            c = res["gt_field_coverage"][f]
            note = notes.get(f, "")
            short = "absent from GT" if note.startswith("absent from GT") else note
            if len(short) > 52:
                short = short[:49] + "..."
            print(
                f"  {f:<16} {c['present']:>6}/{c['total']:<6} {c['pct']:>6.1f}%  {short}"
            )
    print()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Download/inspect bounded LedgerLens evaluation dataset subsets."
    )
    parser.add_argument(
        "--subset",
        choices=["all", "smoke", "cord", "sroie", "synth", "confbench"],
        default="all",
        help="Subset to build (default: all).",
    )
    parser.add_argument(
        "--out-dir",
        default=str(REPO_ROOT / "eval" / "data"),
        help="Raw data output directory (default: <repo>/eval/data; gitignored).",
    )
    parser.add_argument(
        "--manifest",
        default=str(REPO_ROOT / "eval" / "manifest.json"),
        help="Manifest output path (default: <repo>/eval/manifest.json).",
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="Print per-subset canonical GT field coverage table.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Ignore caches and re-download everything.",
    )
    args = parser.parse_args(argv)
    try:
        sys.stdout.reconfigure(line_buffering=True)  # type: ignore[attr-defined]
    except Exception:
        pass

    out_root = Path(args.out_dir).expanduser().resolve()
    manifest_path = Path(args.manifest).expanduser().resolve()

    if args.subset == "all":
        keys = ["cord", "sroie", "synth", "confbench"]
        build_mode = "all"
    elif args.subset == "smoke":
        keys = ["cord", "sroie", "synth", "confbench"]
        build_mode = "smoke"
    else:
        keys = [args.subset]
        build_mode = "all"

    results: dict[str, dict[str, Any]] = {}
    try:
        for key in keys:
            results[key] = build_subset(
                SUBSET_SPECS[key],
                out_root,
                build_mode=build_mode,
                seed=SEED,
                force=args.force,
            )
    except BuildError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        print(
            "ERROR: build failed; manifest was NOT written/updated (no partial success claimed).",
            file=sys.stderr,
        )
        return 1

    manifest = build_manifest(args.subset, build_mode, SEED, results, out_root)
    save_json_atomic(manifest_path, manifest)

    total_files = sum(len(r["files"]) for r in results.values())
    total_bytes = sum(f["bytes"] for r in results.values() for f in r["files"])
    print(
        f"Manifest written: {manifest_path} "
        f"({len(results)} subset(s), {total_files} files, {total_bytes / (1024 * 1024):.1f} MB)"
    )

    if args.inspect:
        print_inspect(results)
    else:
        for key, res in results.items():
            cov = res["gt_field_coverage"]
            present_fields = [
                f"{f}={cov[f]['present']}/{cov[f]['total']}"
                for f in CANONICAL_FIELDS
                if cov[f]["present"] > 0
            ]
            print(f"  {key}: {res['count']} files | coverage: {', '.join(present_fields) or 'none'}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
