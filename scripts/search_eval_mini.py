#!/usr/bin/env python3
"""Mini labeled search evaluation (MRR keyword vs hybrid) + API latency probe.

Standalone stdlib script so it can run in the smoke without the project venv.
The labeled set lives in eval/search_mini.json and will be expanded in P7.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


def _get(url: str) -> dict[str, Any]:
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - local API
        return json.loads(response.read().decode("utf-8"))


def _search(api: str, query: str, mode: str, *, limit: int = 10) -> tuple[dict[str, Any], float]:
    params = urllib.parse.urlencode({"q": query, "mode": mode, "limit": limit})
    started = time.perf_counter()
    payload = _get(f"{api.rstrip('/')}/api/v1/search?{params}")
    return payload, (time.perf_counter() - started) * 1000


def _reciprocal_rank(payload: dict[str, Any], relevant: set[str]) -> float:
    for index, item in enumerate(payload.get("items", []), start=1):
        filename = (item.get("document") or {}).get("filename")
        if filename in relevant:
            return 1.0 / index
    return 0.0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--queries", default="eval/search_mini.json")
    parser.add_argument("--log", default="/var/tmp/opencode/p4-search-quality.log")
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()

    labeled = json.loads(Path(args.queries).read_text(encoding="utf-8"))
    latency: dict[str, list[float]] = {"keyword": [], "semantic": [], "hybrid": []}
    server_ms: dict[str, list[float]] = {"keyword": [], "semantic": [], "hybrid": []}
    reciprocal: dict[str, list[float]] = {"keyword": [], "hybrid": []}

    # Warm-up once per mode so lazy model loading is not measured in the latency sample.
    for mode in ("keyword", "semantic", "hybrid"):
        _search(args.api, "warmup query", mode)

    for item in labeled:
        relevant = set(item["relevant_filenames"])
        for mode in ("keyword", "hybrid"):
            payload, wall_ms = _search(args.api, item["query"], mode)
            reciprocal[mode].append(_reciprocal_rank(payload, relevant))
            latency[mode].append(wall_ms)
            server_ms[mode].append(float(payload.get("took_ms") or 0.0))
            # Repeat once for a stable latency sample on small corpora.
            for _ in range(max(0, args.repeats - 1)):
                payload, wall_ms = _search(args.api, item["query"], mode)
                latency[mode].append(wall_ms)
                server_ms[mode].append(float(payload.get("took_ms") or 0.0))
        # Semantic latency sample (quality labels are from keyword/hybrid MRR set).
        payload, wall_ms = _search(args.api, item["query"], "semantic")
        latency["semantic"].append(wall_ms)
        server_ms["semantic"].append(float(payload.get("took_ms") or 0.0))
        for _ in range(max(0, args.repeats - 1)):
            payload, wall_ms = _search(args.api, item["query"], "semantic")
            latency["semantic"].append(wall_ms)
            server_ms["semantic"].append(float(payload.get("took_ms") or 0.0))

    def p95(values: list[float]) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        index = min(len(ordered) - 1, max(0, math.ceil(0.95 * len(ordered)) - 1))
        return round(ordered[index], 2)

    summary = {
        "queries": len(labeled),
        "mrr": {
            mode: round(statistics.fmean(values), 4) if values else 0.0
            for mode, values in reciprocal.items()
        },
        "p50_server_ms": {
            mode: round(statistics.median(values), 2) if values else 0.0
            for mode, values in server_ms.items()
        },
        "p95_server_ms": {mode: p95(values) for mode, values in server_ms.items()},
        "p95_wall_ms": {mode: p95(values) for mode, values in latency.items()},
        "samples_per_mode": {mode: len(values) for mode, values in server_ms.items()},
    }
    text = json.dumps(summary, indent=2)
    print(text)
    log_path = Path(args.log)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(text + "\n", encoding="utf-8")
    if summary["mrr"]["keyword"] <= 0.0 or summary["mrr"]["hybrid"] <= 0.0:
        print("ERROR: zero MRR for keyword or hybrid query set", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except urllib.error.URLError as exc:
        print(f"search evaluation failed: {exc}", flush=True)
        raise SystemExit(1) from exc
