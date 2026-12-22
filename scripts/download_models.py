#!/usr/bin/env python3
"""Download local embedding/reranker ONNX models via fastembed into a fixed cache dir.

Called by ``scripts/setup_models.sh`` (idempotent: fastembed reuses cached files).
Prints a JSON summary; exit code 0 when every requested component is available.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

EMBED_PRIMARY = "google/embeddinggemma-300m"
EMBED_FALLBACK = "BAAI/bge-small-en-v1.5"
RERANK_PRIMARY = "BAAI/bge-reranker-base"
RERANK_FALLBACK = "Xenova/ms-marco-MiniLM-L-6-v2"


def _cache_size(path: Path) -> int:
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                continue
    return total


def download_embeddings(cache_dir: Path) -> dict[str, Any]:
    from fastembed import TextEmbedding

    cache_dir.mkdir(parents=True, exist_ok=True)
    try:
        model = TextEmbedding(model_name=EMBED_PRIMARY, cache_dir=str(cache_dir))
        name = EMBED_PRIMARY
    except Exception as exc:  # noqa: BLE001 - fall back to the smaller model
        print(f"primary embedding model failed ({exc}); falling back", file=sys.stderr)
        model = TextEmbedding(model_name=EMBED_FALLBACK, cache_dir=str(cache_dir))
        name = EMBED_FALLBACK
    # fastembed downloads lazily in some versions; force one tiny forward pass.
    vectors = list(model.embed(["ledgerlens model probe"]))
    return {"component": "embed", "model": name, "dim": len(vectors[0]), "cache_dir": str(cache_dir)}


def download_reranker(cache_dir: Path) -> dict[str, Any]:
    from fastembed.rerank.cross_encoder import TextCrossEncoder

    cache_dir.mkdir(parents=True, exist_ok=True)
    try:
        model = TextCrossEncoder(model_name=RERANK_PRIMARY, cache_dir=str(cache_dir))
        name = RERANK_PRIMARY
    except Exception as exc:  # noqa: BLE001 - fall back to the small cross-encoder
        print(f"primary reranker failed ({exc}); falling back", file=sys.stderr)
        model = TextCrossEncoder(model_name=RERANK_FALLBACK, cache_dir=str(cache_dir))
        name = RERANK_FALLBACK
    scores = list(model.rerank("invoice total", ["invoice total due", "unrelated text"]))
    return {
        "component": "rerank",
        "model": name,
        "scores": [round(float(s), 4) for s in scores],
        "cache_dir": str(cache_dir),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", required=True)
    parser.add_argument("--components", default="embed,rerank")
    args = parser.parse_args()
    cache_dir = Path(args.cache_dir).expanduser().resolve()
    wanted = [c.strip() for c in args.components.split(",") if c.strip()]
    results: list[dict[str, Any]] = []
    rc = 0
    for component in wanted:
        try:
            if component == "embed":
                results.append(download_embeddings(cache_dir))
            elif component == "rerank":
                results.append(download_reranker(cache_dir))
            else:
                raise ValueError(f"unknown component {component!r}")
        except Exception as exc:  # noqa: BLE001 - report and keep going
            results.append({"component": component, "error": str(exc)})
            rc = 1
    summary = {
        "cache_dir": str(cache_dir),
        "cache_bytes": _cache_size(cache_dir),
        "results": results,
    }
    print(json.dumps(summary, indent=2))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
