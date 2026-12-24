"""Harness-only cloud vision probe: image-direct extraction against an OpenAI-compatible API.

Bypasses the production pipeline entirely (no API server, no OCR): for each selected
document it renders/prepares page 1 as an image, sends one multimodal request using the
same extraction system prompt and JSON schema as the app, parses the JSON response and
scores it with the existing harness metrics. Output mirrors the ``ledgerlens-eval-raw/1``
shape so the existing report/merge path can consume it.

Configuration comes from ``LL_LLM_BASE_URL``, ``LL_LLM_MODEL``, ``LL_LLM_API_KEY``,
``LL_LLM_EXTRA_HEADERS`` (JSON object) and ``LL_LLM_SESSION_ID``. Preflight errors name
missing variables only and never print values; the output carries the endpoint host only.

Invocation::

    python -m eval.harness.vision_probe --suite all --hybrid-sample --corpus sroie \
        --api-style chat_completions --out /tmp/vision-raw.json

A sys.path bootstrap below adds ``apps/api`` (and the repo root) so ``ledgerlens`` and
``eval`` import cleanly when run as a module from the repo root or from ``apps/api`` tests.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import json
import os
import platform
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

_REPO_ROOT_GUESS = Path(__file__).resolve().parents[2]
_API_ROOT = _REPO_ROOT_GUESS / "apps" / "api"
for _candidate in (_REPO_ROOT_GUESS, _API_ROOT):
    if str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from eval.harness.corpus import (  # noqa: E402
    SUITES,
    filter_docs,
    load_corpus,
    parse_corpus_filter,
    parse_doc_ids,
    select_hybrid_docs,
)
from eval.harness.metrics import aggregate_results, evaluate_extraction  # noqa: E402
from eval.harness.runner import _git_commit, _timing  # noqa: E402
from ledgerlens.ai.llm import _extract_responses_text, parse_llm_json  # noqa: E402
from ledgerlens.ai.schema import (  # noqa: E402
    INVOICE_JSON_SCHEMA,
    INVOICE_JSON_SCHEMA_RESPONSES,
)

SCHEMA_NAME = "invoice_extraction"
MAX_TOKENS = 2048
DEFAULT_SESSION_ID = "ledgerlens-vision-probe"
PROMPT_FILE = _API_ROOT / "ledgerlens" / "ai" / "prompts" / "extract_invoice.v1_system.md"
INSTRUCTION = (
    "Extract the invoice fields from the attached document image as JSON, following the "
    "system instructions and the provided schema."
)

_IMAGE_MEDIA = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}
_API_STYLES = ("chat_completions", "responses")
_ENV_NAMES = (
    ("base_url", "LL_LLM_BASE_URL"),
    ("model", "LL_LLM_MODEL"),
    ("api_key", "LL_LLM_API_KEY"),
)


@dataclass(frozen=True)
class ProbeConfig:
    base_url: str
    model: str
    api_key: str
    api_style: str = "chat_completions"
    extra_headers: dict[str, str] | None = None
    session_id: str = DEFAULT_SESSION_ID
    timeout_s: float = 120.0
    dpi: int = 150

    @property
    def endpoint_host(self) -> str:
        try:
            return urlsplit(self.base_url.strip()).hostname or ""
        except ValueError:
            return ""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def parse_extra_headers(raw: str | None) -> dict[str, str]:
    """Validate ``LL_LLM_EXTRA_HEADERS`` strictly; errors never echo the value."""
    if not raw or not str(raw).strip():
        return {}
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise ValueError("LL_LLM_EXTRA_HEADERS must be a JSON object (value not shown)") from exc
    if not isinstance(parsed, dict):
        raise ValueError("LL_LLM_EXTRA_HEADERS must be a JSON object (value not shown)")
    headers: dict[str, str] = {}
    for key, value in parsed.items():
        if not isinstance(key, str):
            raise ValueError("LL_LLM_EXTRA_HEADERS must be a JSON object (value not shown)")
        name = key.strip()
        if not name or "\r" in name or "\n" in name:
            raise ValueError("LL_LLM_EXTRA_HEADERS has an invalid header name (value not shown)")
        if not isinstance(value, (str, int, float, bool)):
            raise ValueError("LL_LLM_EXTRA_HEADERS values must be scalars (value not shown)")
        text = str(value)
        if "\r" in text or "\n" in text:
            raise ValueError("LL_LLM_EXTRA_HEADERS has an invalid header value (value not shown)")
        headers[name] = text
    return headers


def load_probe_config(
    environ: dict[str, str] | os._Environ[str] | None = None,
    *,
    api_style: str = "chat_completions",
    timeout_s: float = 120.0,
    dpi: int = 150,
) -> tuple[ProbeConfig | None, str | None]:
    """Build probe config from env; return ``(None, error_message)`` on preflight failure."""
    env = os.environ if environ is None else environ
    missing = [name for _attr, name in _ENV_NAMES if not str(env.get(name) or "").strip()]
    if missing:
        return None, (
            f"ERROR: vision probe requires {', '.join(missing)} "
            "(export from a gitignored local env file; never echo the key)"
        )
    base_url = str(env.get("LL_LLM_BASE_URL") or "").strip()
    if not base_url.startswith(("http://", "https://")):
        return None, "ERROR: LL_LLM_BASE_URL must start with http:// or https:// (value not shown)"
    if api_style not in _API_STYLES:
        return None, "ERROR: --api-style must be chat_completions or responses (value not shown)"
    try:
        extra_headers = parse_extra_headers(env.get("LL_LLM_EXTRA_HEADERS"))
    except ValueError as exc:
        return None, f"ERROR: {exc}"
    session_id = str(env.get("LL_LLM_SESSION_ID") or "").strip() or DEFAULT_SESSION_ID
    return (
        ProbeConfig(
            base_url=base_url.rstrip("/"),
            model=str(env.get("LL_LLM_MODEL") or "").strip(),
            api_key=str(env.get("LL_LLM_API_KEY") or "").strip(),
            api_style=api_style,
            extra_headers=extra_headers,
            session_id=session_id,
            timeout_s=float(timeout_s),
            dpi=int(dpi),
        ),
        None,
    )


def build_headers(config: ProbeConfig) -> httpx.Headers:
    headers = httpx.Headers(
        {
            "Content-Type": "application/json",
            "User-Agent": "ledgerlens-vision-probe",
            "x-session-id": config.session_id,
        }
    )
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"
    for name, value in (config.extra_headers or {}).items():
        headers[name] = value
    return headers


def load_system_prompt() -> str:
    return PROMPT_FILE.read_text(encoding="utf-8")


def _data_uri(image_bytes: bytes, media_type: str) -> str:
    encoded = base64.b64encode(image_bytes).decode("ascii")
    return f"data:{media_type};base64,{encoded}"


def prepare_page_one(path: Path, dpi: int) -> tuple[bytes, str]:
    """Return page-1 image bytes + media type: image files read directly, others rendered."""
    media_type = _IMAGE_MEDIA.get(path.suffix.lower())
    if media_type is not None:
        return path.read_bytes(), media_type
    try:
        import pymupdf
    except ImportError:  # pragma: no cover - older PyMuPDF installs
        import fitz as pymupdf  # type: ignore[no-redef]
    doc = pymupdf.open(str(path))
    try:
        if doc.needs_pass:
            raise ValueError("PDF is password protected")
        if doc.page_count < 1:
            raise ValueError("PDF has no pages")
        page = doc.load_page(0)
        scale = float(dpi) / 72.0
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        return pixmap.tobytes("png"), "image/png"
    finally:
        doc.close()


def build_request(
    config: ProbeConfig,
    *,
    image_bytes: bytes,
    media_type: str,
    system_prompt: str,
    instruction: str = INSTRUCTION,
) -> tuple[str, dict[str, Any]]:
    """Build ``(endpoint_path, payload)`` for the configured API style."""
    data_uri = _data_uri(image_bytes, media_type)
    if config.api_style == "responses":
        payload: dict[str, Any] = {
            "model": config.model,
            "instructions": system_prompt,
            "input": [
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": instruction},
                        {"type": "input_image", "image_url": data_uri},
                    ],
                }
            ],
            "temperature": 0,
            "max_output_tokens": MAX_TOKENS,
            "stream": False,
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": SCHEMA_NAME,
                    "schema": INVOICE_JSON_SCHEMA_RESPONSES,
                    "strict": True,
                }
            },
        }
        return "/responses", payload
    payload = {
        "model": config.model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": instruction},
                    {"type": "image_url", "image_url": {"url": data_uri}},
                ],
            },
        ],
        "temperature": 0,
        "max_tokens": MAX_TOKENS,
        "stream": False,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": SCHEMA_NAME, "schema": INVOICE_JSON_SCHEMA, "strict": True},
        },
    }
    return "/chat/completions", payload


def _chat_content(body: Any) -> str:
    if not isinstance(body, dict):
        raise ValueError("response body is not an object")
    content = body["choices"][0]["message"]["content"]
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            entry.get("text")
            for entry in content
            if isinstance(entry, dict) and isinstance(entry.get("text"), str)
        ]
        if parts:
            return "".join(parts)
    raise ValueError("content is not a string")


def parse_response_body(api_style: str, body: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Extract and parse the JSON object from a chat_completions or responses body."""
    try:
        content = _extract_responses_text(body) if api_style == "responses" else _chat_content(body)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        return None, f"bad_response:{type(exc).__name__}"
    if not content:
        return None, "empty_content"
    parsed = parse_llm_json(content)
    if parsed is None:
        return None, "invalid_json"
    return parsed, None


def _extraction_data(parsed: dict[str, Any]) -> dict[str, Any]:
    inner = parsed.get("data")
    return inner if isinstance(inner, dict) else parsed


def _failure(
    doc: dict[str, Any],
    config: ProbeConfig,
    *,
    phase: str,
    error_code: str,
    http_status: int | None = None,
    parse_error: str | None = None,
    latency_s: float | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    return {
        "doc_id": str(doc.get("id")),
        "subset": doc.get("subset"),
        "success": False,
        "phase": phase,
        "error_code": error_code,
        "http_status": http_status,
        "parse_error": parse_error,
        "latency_s": latency_s,
        "model": model or config.model,
        "api_style": config.api_style,
        "expected_failure": False,
    }


def probe_documents(
    docs: list[dict[str, Any]],
    config: ProbeConfig,
    *,
    transport: httpx.BaseTransport | None = None,
    system_prompt: str | None = None,
) -> dict[str, Any]:
    """Run the image-direct probe over ``docs``; never raises for a single document."""
    started_run = time.perf_counter()
    prompt = load_system_prompt() if system_prompt is None else system_prompt
    results: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    latencies_ms: list[float] = []

    with httpx.Client(
        headers=build_headers(config),
        timeout=httpx.Timeout(config.timeout_s, connect=min(10.0, config.timeout_s)),
        transport=transport,
    ) as client:
        for doc in docs:
            doc_path = Path(str(doc.get("file") or ""))
            try:
                image_bytes, media_type = prepare_page_one(doc_path, config.dpi)
            except Exception as exc:  # noqa: BLE001 - per-doc failures must not abort the run
                failures.append(
                    _failure(
                        doc,
                        config,
                        phase="render",
                        error_code="IMAGE_ERROR",
                        parse_error=f"{type(exc).__name__}",
                    )
                )
                continue

            endpoint_path, payload = build_request(
                config,
                image_bytes=image_bytes,
                media_type=media_type,
                system_prompt=prompt,
            )
            started = time.perf_counter()
            try:
                response = client.post(config.base_url + endpoint_path, json=payload)
            except httpx.TimeoutException as exc:
                latency_s = round(time.perf_counter() - started, 3)
                failures.append(
                    _failure(
                        doc,
                        config,
                        phase="request",
                        error_code="TIMEOUT",
                        parse_error=type(exc).__name__,
                        latency_s=latency_s,
                    )
                )
                continue
            except Exception as exc:  # noqa: BLE001 - transport errors are recorded, not raised
                latency_s = round(time.perf_counter() - started, 3)
                failures.append(
                    _failure(
                        doc,
                        config,
                        phase="request",
                        error_code=f"REQUEST_ERROR:{type(exc).__name__}",
                        parse_error=type(exc).__name__,
                        latency_s=latency_s,
                    )
                )
                continue
            latency_s = round(time.perf_counter() - started, 3)
            latencies_ms.append(latency_s * 1000.0)
            if response.status_code != 200:
                failures.append(
                    _failure(
                        doc,
                        config,
                        phase="request",
                        error_code=f"HTTP_{response.status_code}",
                        http_status=response.status_code,
                        latency_s=latency_s,
                    )
                )
                continue
            try:
                body = response.json()
            except ValueError:
                failures.append(
                    _failure(
                        doc,
                        config,
                        phase="parse",
                        error_code="BAD_RESPONSE_BODY",
                        http_status=response.status_code,
                        parse_error="invalid_json_body",
                        latency_s=latency_s,
                    )
                )
                continue
            response_model = (
                str(body.get("model") or config.model) if isinstance(body, dict) else config.model
            )
            parsed, parse_error = parse_response_body(config.api_style, body)
            if parsed is None:
                failures.append(
                    _failure(
                        doc,
                        config,
                        phase="parse",
                        error_code="PARSE_ERROR",
                        http_status=response.status_code,
                        parse_error=parse_error,
                        latency_s=latency_s,
                        model=response_model,
                    )
                )
                continue
            try:
                result = evaluate_extraction(doc, _extraction_data(parsed), [])
            except Exception as exc:  # noqa: BLE001 - scoring failures are recorded, not raised
                failures.append(
                    _failure(
                        doc,
                        config,
                        phase="score",
                        error_code="SCORE_ERROR",
                        http_status=response.status_code,
                        parse_error=type(exc).__name__,
                        latency_s=latency_s,
                        model=response_model,
                    )
                )
                continue
            result["status"] = "completed"
            result["success"] = True
            result["http_status"] = response.status_code
            result["parse_error"] = None
            result["latency_s"] = latency_s
            result["model"] = response_model
            result["api_style"] = config.api_style
            result["error_code"] = None
            results.append(result)

    docs_by_id = {str(doc.get("id")): doc for doc in docs}
    metrics = aggregate_results(docs_by_id, results, reconciliation={}, failures=failures)
    total_wall_s = time.perf_counter() - started_run
    return {
        "results": results,
        "failures": failures,
        "metrics": metrics,
        "timing": {
            "run_wall_seconds": round(total_wall_s, 2),
            "documents_total": len(docs),
            "documents_completed": len(results),
            "documents_failed": len(failures),
            "latency_ms": _timing(latencies_ms),
        },
    }


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, indent=2, default=str) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m eval.harness.vision_probe",
        description="Image-direct cloud vision probe (harness-only, production untouched).",
    )
    parser.add_argument("--suite", choices=SUITES, default="all")
    parser.add_argument("--hybrid-sample", action="store_true")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--corpus", default=None)
    parser.add_argument("--docs", default=None)
    parser.add_argument("--scanned-only", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--api-style", choices=_API_STYLES, default="chat_completions")
    parser.add_argument("--label", default="vision-direct")
    parser.add_argument("--out", required=True)
    parser.add_argument("--timeout-s", type=float, default=120.0)
    parser.add_argument("--dpi", type=int, default=150)
    parser.add_argument("--repo-root", default=".")
    return parser


def _select_documents(
    repo_root: Path, args: argparse.Namespace
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    docs = load_corpus(repo_root, args.suite)
    if args.hybrid_sample:
        docs = select_hybrid_docs(docs, seed=args.seed)
    filters: dict[str, Any] = {}
    corpora = parse_corpus_filter(args.corpus) if args.corpus else []
    doc_ids = parse_doc_ids(args.docs) if args.docs else []
    if corpora:
        filters["corpus"] = corpora
    if args.scanned_only:
        filters["scanned_only"] = True
    if doc_ids:
        filters["docs"] = doc_ids
    if filters:
        docs = filter_docs(
            docs,
            corpora=corpora or None,
            scanned_only=bool(args.scanned_only),
            doc_ids=doc_ids or None,
        )
        if not docs:
            raise ValueError(
                f"selection filters matched 0 documents ({json.dumps(filters, sort_keys=True)})"
            )
    if args.limit:
        filters["limit"] = args.limit
        docs = docs[: args.limit]
    return docs, filters


def main(
    argv: list[str] | None = None,
    *,
    transport: httpx.BaseTransport | None = None,
    environ: dict[str, str] | os._Environ[str] | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    config, error = load_probe_config(
        environ,
        api_style=args.api_style,
        timeout_s=args.timeout_s,
        dpi=args.dpi,
    )
    if config is None:
        print(error, file=sys.stderr)
        return 2
    repo_root = Path(args.repo_root).resolve()
    try:
        docs, filters = _select_documents(repo_root, args)
    except (ValueError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    run = probe_documents(docs, config, transport=transport)
    counts = {
        "documents": len(docs),
        "completed": len(run["results"]),
        "failed": len(run["failures"]),
    }
    raw: dict[str, Any] = {
        "schema": "ledgerlens-eval-raw/1",
        "generated_at": _now_iso(),
        "mode": "vision_direct",
        "label": args.label,
        "model": config.model,
        "api_style": config.api_style,
        "endpoint_host": config.endpoint_host,
        "suite": args.suite,
        "seed": args.seed,
        "git_commit": _git_commit(repo_root),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "api_style": config.api_style,
            "endpoint_host": config.endpoint_host,
            "dpi": config.dpi,
            "timeout_s": config.timeout_s,
        },
        "hybrid_sample": bool(args.hybrid_sample),
        "filters": filters,
        "counts": counts,
        "documents": docs,
        "results": run["results"],
        "failures": run["failures"],
        "expected_failures": [],
        "reconciliation": {},
        "search": None,
        "metrics": run["metrics"],
        "timing": run["timing"],
        "batch_ids": {},
    }
    out = Path(args.out)
    write_json_atomic(out, raw)
    print(
        f"VISION PROBE mode=vision_direct style={config.api_style} "
        f"model={config.model} host={config.endpoint_host} docs={counts['documents']} "
        f"completed={counts['completed']} failures={counts['failed']} -> {out}",
        flush=True,
    )
    if run["failures"]:
        print(
            f"ERROR: {len(run['failures'])} document failures; see {out}",
            file=sys.stderr,
        )
        return 1
    print("VISION PROBE OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

__all__ = [
    "ProbeConfig",
    "build_headers",
    "build_parser",
    "build_request",
    "load_probe_config",
    "load_system_prompt",
    "main",
    "parse_response_body",
    "prepare_page_one",
    "probe_documents",
    "write_json_atomic",
]
