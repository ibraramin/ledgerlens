"""API-driven evaluation runner: uploads corpus docs, polls terminal states, evaluates."""

from __future__ import annotations

import contextlib
import json
import math
import mimetypes
import os
import platform
import statistics
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from eval.datasets.adapters import CANONICAL_FIELDS, SCALAR_FIELDS
from eval.harness.metrics import evaluate_extraction, reconciliation_metrics


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _pct(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(pct * len(ordered)) - 1))
    return round(ordered[index], 2)


def _timing(values: list[float]) -> dict[str, float | int]:
    if not values:
        return {"count": 0, "p50": 0.0, "p95": 0.0, "mean": 0.0, "min": 0.0, "max": 0.0}
    return {
        "count": len(values),
        "p50": round(statistics.median(values), 2),
        "p95": _pct(values, 0.95),
        "mean": round(statistics.fmean(values), 2),
        "min": round(min(values), 2),
        "max": round(max(values), 2),
    }


def _error_payload(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except Exception:  # noqa: BLE001
        payload = {}
    error = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(error, dict):
        return error
    return {"code": f"HTTP_{response.status_code}", "message": response.text[:200]}


def _git_commit(repo_root: Path) -> str:
    try:
        return subprocess.check_output(
            ["git", "-C", str(repo_root), "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except Exception:  # noqa: BLE001
        return "unknown"


def _login(api: str, email: str, password: str) -> str:
    with httpx.Client(base_url=api, timeout=30.0) as client:
        response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
        response.raise_for_status()
        token = response.json().get("access_token")
        if not token:
            raise RuntimeError("login response had no access_token")
        return str(token)


class EvalApi:
    def __init__(self, api: str, token: str, *, timeout_s: float = 120.0) -> None:
        self.api = api.rstrip("/")
        self.client = httpx.Client(
            base_url=self.api,
            headers={"Authorization": f"Bearer {token}"},
            timeout=httpx.Timeout(timeout_s, connect=15.0),
        )

    def close(self) -> None:
        self.client.close()

    def ready(self) -> dict[str, Any]:
        response = self.client.get("/ready")
        response.raise_for_status()
        return response.json()

    def upload(
        self, path: Path, batch_name: str, *, filename: str | None = None
    ) -> tuple[int, dict[str, Any], float]:
        content = path.read_bytes()
        upload_name = filename or path.name
        mime = mimetypes.guess_type(upload_name)[0] or "application/octet-stream"
        started = time.perf_counter()
        response = self.client.post(
            "/api/v1/documents",
            files={"files": (upload_name, content, mime)},
            data={"batch_name": batch_name},
        )
        latency_ms = (time.perf_counter() - started) * 1000.0
        try:
            payload = response.json()
        except Exception:  # noqa: BLE001
            payload = {}
        return response.status_code, payload, latency_ms

    def status(self, doc_id: str) -> dict[str, Any]:
        response = self.client.get(f"/api/v1/documents/{doc_id}/status")
        response.raise_for_status()
        return response.json()

    def detail(self, doc_id: str) -> dict[str, Any]:
        response = self.client.get(f"/api/v1/documents/{doc_id}")
        response.raise_for_status()
        return response.json()

    def history(self, doc_id: str) -> dict[str, Any]:
        response = self.client.get(f"/api/v1/documents/{doc_id}/history")
        response.raise_for_status()
        return response.json()

    def wait_terminal(self, doc_id: str, timeout_s: float, poll_s: float = 0.5) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_s
        last: dict[str, Any] = {}
        while time.monotonic() < deadline:
            try:
                last = self.status(doc_id)
            except httpx.HTTPError:
                time.sleep(poll_s)
                continue
            if last.get("status") in ("completed", "failed"):
                return last
            time.sleep(poll_s)
        raise TimeoutError(f"document {doc_id} did not finish within {timeout_s}s (last={last})")

    def reconcile(self, source_doc: str, target_doc: str) -> dict[str, Any]:
        response = self.client.post(
            "/api/v1/reconciliations",
            json={
                "source_document_id": source_doc,
                "target_document_id": target_doc,
                "source_record_index": 0,
                "target_record_index": 0,
            },
        )
        response.raise_for_status()
        return response.json()

    def search(
        self,
        query: str,
        mode: str,
        *,
        rerank: bool = False,
        limit: int = 10,
        batch_id: str | None = None,
    ) -> tuple[dict[str, Any], float]:
        params: dict[str, Any] = {"q": query, "mode": mode, "limit": limit}
        if rerank:
            params["rerank"] = "true"
        if batch_id:
            params["batch_id"] = batch_id
        started = time.perf_counter()
        response = self.client.get("/api/v1/search", params=params)
        wall_ms = (time.perf_counter() - started) * 1000.0
        response.raise_for_status()
        return response.json(), wall_ms


def _stage_timings(history: dict[str, Any]) -> dict[str, float]:
    """Approximate per-stage milliseconds from audit event timestamps."""
    events = history.get("events") or []
    marks: dict[str, datetime] = {}
    for event in events:
        event_type = str(event.get("event_type") or "")
        at = event.get("at")
        if not at:
            continue
        try:
            when = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        except ValueError:
            continue
        if event_type == "document.uploaded" and "upload" not in marks:
            marks["upload"] = when
        elif event_type == "stage.extracting_text" and "parse_start" not in marks:
            marks["parse_start"] = when
        elif event_type == "stage.extracting_fields" and "extract_start" not in marks:
            marks["extract_start"] = when
        elif event_type == "stage.validating" and "validate_start" not in marks:
            marks["validate_start"] = when
        elif event_type == "stage.indexing" and "index_start" not in marks:
            marks["index_start"] = when
        elif event_type == "document.completed":
            marks["done"] = when
    out: dict[str, float] = {}
    pairs = (
        ("parse", "parse_start", "extract_start"),
        ("extract", "extract_start", "validate_start"),
        ("validate", "validate_start", "index_start"),
        ("index", "index_start", "done"),
    )
    for label, start, end in pairs:
        if start in marks and end in marks:
            out[f"{label}_ms"] = round((marks[end] - marks[start]).total_seconds() * 1000, 2)
    if "upload" in marks and "parse_start" in marks:
        out["queue_ms"] = round((marks["parse_start"] - marks["upload"]).total_seconds() * 1000, 2)
    return out


def _search_metrics(
    api: EvalApi,
    queries: list[dict[str, Any]],
    batch_id: str | None,
    modes: list[tuple[str, str, bool]],
) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for label, mode, rerank in modes:
        # Warm lazy model loading so latency is not dominated by the first request.
        with contextlib.suppress(Exception):
            api.search("warmup invoice", mode, rerank=rerank, limit=5, batch_id=batch_id)
        rr_sum = 0.0
        ndcg_sum = 0.0
        wall_times: list[float] = []
        server_times: list[float] = []
        errors = 0
        per_query: list[dict[str, Any]] = []
        for item in queries:
            relevant = {str(name) for name in item.get("relevant_filenames", [])}
            try:
                payload, wall_ms = api.search(
                    str(item["query"]), mode, rerank=rerank, limit=10, batch_id=batch_id
                )
            except Exception as exc:  # noqa: BLE001
                errors += 1
                per_query.append({"query": item["query"], "error": str(exc)})
                continue
            wall_times.append(wall_ms)
            server_times.append(float(payload.get("took_ms") or 0.0))
            ranked = [
                str(((hit.get("document") or {}).get("filename")) or "")
                for hit in payload.get("items") or []
            ]
            first_rank = next(
                (idx for idx, name in enumerate(ranked, start=1) if name in relevant), None
            )
            rr = 1.0 / first_rank if first_rank else 0.0
            dcg = sum(
                1.0 / math.log2(idx + 1)
                for idx, name in enumerate(ranked[:10], start=1)
                if name in relevant
            )
            ideal_hits = min(len(relevant), 10)
            idcg = sum(1.0 / math.log2(idx + 1) for idx in range(1, ideal_hits + 1))
            ndcg = dcg / idcg if idcg else 0.0
            rr_sum += rr
            ndcg_sum += ndcg
            per_query.append(
                {
                    "query": item["query"],
                    "first_relevant_rank": first_rank,
                    "mrr": round(rr, 4),
                    "ndcg@10": round(ndcg, 4),
                }
            )
        count = len(wall_times)
        results[label] = {
            "mode": mode,
            "rerank": rerank,
            "queries": len(queries),
            "errors": errors,
            "mrr": round(rr_sum / count, 4) if count else 0.0,
            "ndcg@10": round(ndcg_sum / count, 4) if count else 0.0,
            "wall_ms": _timing(wall_times),
            "server_ms": _timing(server_times),
            "per_query": per_query,
        }
    return results


def run_eval(
    *,
    repo_root: Path,
    docs: list[dict[str, Any]],
    api_base: str,
    token: str,
    token_label: str = "provided",
    mode: str = "deterministic",
    suite: str = "all",
    seed: int = 42,
    batch_prefix: str = "eval",
    document_timeout_s: float = 600.0,
    wait_workers: int = 16,
    search_queries_path: Path | None = None,
    include_history: bool = True,
    ready_token_email: str | None = None,
    ready_token_password: str | None = None,
) -> dict[str, Any]:
    started_run = time.perf_counter()
    api = EvalApi(api_base, token)
    try:
        ready = api.ready()
        env = {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
            "api_base": api_base,
            "path_template": "token",
            "auth_token_label": token_label,
        }
        docs_by_id = {str(doc["id"]): doc for doc in docs}
        upload_ms_by_doc: dict[str, float] = {}
        doc_uuid_by_id: dict[str, str] = {}
        eval_by_uuid: dict[str, dict[str, Any]] = {}
        batch_ids: dict[str, str] = {}
        _ = ready
        _ = (ready_token_email, ready_token_password)

        # Upload sequentially (fast; CPU/OCR work happens in workers), collecting failures.
        early_failures: list[dict[str, Any]] = []
        expected_failures: list[dict[str, Any]] = []
        batch_by_subset: dict[str, str] = {}
        for doc in docs:
            doc_id = str(doc["id"])
            subset = str(doc.get("subset") or "unknown")
            batch_name = f"{batch_prefix}-{subset}"
            batch_by_subset[subset] = batch_name
            expected_codes = [str(code) for code in doc.get("expected_failure_codes") or []]
            path = Path(doc["file"])
            try:
                code, payload, upload_ms = api.upload(
                    path, batch_name, filename=str(doc.get("filename") or path.name)
                )
            except Exception as exc:  # noqa: BLE001
                early_failures.append(
                    {
                        "doc_id": doc_id,
                        "subset": subset,
                        "phase": "upload",
                        "error_code": "UPLOAD_EXCEPTION",
                        "message": str(exc),
                        "expected_failure": False,
                    }
                )
                continue
            if code >= 400:
                error = payload.get("error") if isinstance(payload, dict) else None
                if not isinstance(error, dict):
                    error = {
                        "code": f"HTTP_{code}",
                        "message": json.dumps(payload)[:300] if payload else f"HTTP {code}",
                    }
                error_code = str(error.get("code") or f"HTTP_{code}")
                record = {
                    "doc_id": doc_id,
                    "subset": subset,
                    "phase": "upload",
                    "status_code": code,
                    "error_code": error_code,
                    "message": error.get("message"),
                    "expected_codes": expected_codes,
                }
                if expected_codes and error_code in expected_codes:
                    expected_failures.append({**record, "ok": True})
                else:
                    early_failures.append({**record, "expected_failure": False})
                continue
            documents = payload.get("documents") or []
            duplicates = payload.get("duplicates") or []
            if not documents and duplicates:
                documents = duplicates
            if not documents:
                early_failures.append(
                    {
                        "doc_id": doc_id,
                        "subset": subset,
                        "phase": "upload",
                        "error_code": "NO_DOCUMENT_IN_RESPONSE",
                        "message": json.dumps(payload)[:300],
                        "expected_failure": False,
                    }
                )
                continue
            summary = documents[0]
            doc_uuid = str(summary["id"])
            doc_uuid_by_id[doc_id] = doc_uuid
            eval_by_uuid[doc_uuid] = doc
            upload_ms_by_doc[doc_id] = upload_ms
            if summary.get("batch_id") and subset not in batch_ids:
                batch_ids[subset] = str(summary["batch_id"])

        terminal: dict[str, dict[str, Any]] = {}
        max_workers = max(1, min(wait_workers, len(eval_by_uuid) or 1))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {
                pool.submit(api.wait_terminal, uuid, document_timeout_s): uuid
                for uuid in eval_by_uuid
            }
            for future in as_completed(futures):
                uuid = futures[future]
                try:
                    terminal[uuid] = future.result()
                except Exception as exc:  # noqa: BLE001
                    terminal[uuid] = {
                        "status": "failed",
                        "error_code": "EVAL_TIMEOUT",
                        "error_message": str(exc),
                    }

        results: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = [*early_failures]
        process_wall_ms: list[float] = []
        processing_ms: list[float] = []
        upload_latencies: list[float] = []
        stage_accum: dict[str, list[float]] = {}
        completed_ids: set[str] = set()

        for doc_id, doc_uuid in doc_uuid_by_id.items():
            doc = docs_by_id[doc_id]
            subset = str(doc.get("subset") or "unknown")
            status = terminal.get(doc_uuid) or {}
            upload_latencies.append(upload_ms_by_doc.get(doc_id, 0.0))
            expected_codes = [str(code) for code in doc.get("expected_failure_codes") or []]
            if status.get("status") != "completed":
                error_code = str(status.get("error_code") or "UNKNOWN")
                record = {
                    "doc_id": doc_id,
                    "subset": subset,
                    "phase": "processing",
                    "error_code": error_code,
                    "message": status.get("error_message"),
                    "expected_codes": expected_codes,
                }
                if expected_codes and error_code in expected_codes:
                    expected_failures.append({**record, "ok": True})
                else:
                    failures.append({**record, "expected_failure": False})
                continue
            if expected_codes:
                # Expected failure document unexpectedly completed.
                failures.append(
                    {
                        "doc_id": doc_id,
                        "subset": subset,
                        "phase": "processing",
                        "error_code": "UNEXPECTED_SUCCESS",
                        "message": f"expected one of {expected_codes}",
                        "expected_codes": expected_codes,
                        "expected_failure": False,
                    }
                )
                continue

            try:
                detail = api.detail(doc_uuid)
            except Exception as exc:  # noqa: BLE001
                failures.append(
                    {
                        "doc_id": doc_id,
                        "subset": subset,
                        "phase": "detail",
                        "error_code": "DETAIL_FETCH_FAILED",
                        "message": str(exc),
                        "expected_failure": False,
                    }
                )
                continue
            extraction = detail.get("extraction")
            if extraction is None:
                records = detail.get("records") or []
                extraction = (records[0] or {}).get("extraction") if records else None
            data = (extraction or {}).get("data") if isinstance(extraction, dict) else None
            findings = detail.get("findings") or []
            result = evaluate_extraction(doc, data, findings)
            result["status"] = "completed"
            result["upload_ms"] = round(upload_ms_by_doc.get(doc_id, 0.0), 2)
            result["processing_ms"] = detail.get("processing_ms")
            result["provider"] = (
                (extraction or {}).get("provider") if isinstance(extraction, dict) else None
            )
            result["model"] = (
                (extraction or {}).get("model") if isinstance(extraction, dict) else None
            )
            result["prompt_version"] = (
                (extraction or {}).get("prompt_version") if isinstance(extraction, dict) else None
            )
            result["error_code"] = None
            if detail.get("error_code"):
                result["error_code"] = detail.get("error_code")
            results.append(result)
            completed_ids.add(doc_id)
            if detail.get("processing_ms") is not None:
                processing_ms.append(float(detail["processing_ms"]))
            created = detail.get("created_at")
            completed = detail.get("completed_at")
            if created and completed:
                try:
                    created_dt = datetime.fromisoformat(str(created).replace("Z", "+00:00"))
                    completed_dt = datetime.fromisoformat(str(completed).replace("Z", "+00:00"))
                    process_wall_ms.append((completed_dt - created_dt).total_seconds() * 1000)
                except ValueError:
                    pass
            if include_history:
                try:
                    stage = _stage_timings(api.history(doc_uuid))
                    for key, value in stage.items():
                        stage_accum.setdefault(key, []).append(float(value))
                    result["stages_ms"] = stage
                except Exception:  # noqa: BLE001
                    pass

        # Paired reconciliation over completed source/target docs in this pass.
        pair_groups: dict[str, dict[str, str]] = {}
        pair_expected: dict[str, bool] = {}
        for doc_id, doc_uuid in doc_uuid_by_id.items():
            if doc_id not in completed_ids:
                continue
            doc = docs_by_id[doc_id]
            pair_id = doc.get("pair_id")
            if not pair_id:
                continue
            role = doc.get("pair_role")
            if role:
                pair_groups.setdefault(str(pair_id), {})[str(role)] = doc_uuid
                if doc.get("pair_expected_mismatch") is not None:
                    pair_expected[str(pair_id)] = bool(doc.get("pair_expected_mismatch"))
        pair_rows: list[dict[str, Any]] = []
        pair_errors: list[dict[str, Any]] = []
        for pair_id, roles in sorted(pair_groups.items()):
            if "source" not in roles or "target" not in roles:
                continue
            try:
                response = api.reconcile(roles["source"], roles["target"])
            except Exception as exc:  # noqa: BLE001
                pair_errors.append({"pair_id": pair_id, "error": str(exc)})
                continue
            pair_rows.append(
                {
                    "pair_id": pair_id,
                    "status": response.get("status"),
                    "score": response.get("score"),
                    "expected_mismatch": pair_expected.get(pair_id, False),
                }
            )
        reconciliation = reconciliation_metrics(pair_rows)
        reconciliation["errors"] = pair_errors

        search: dict[str, Any] | None = None
        if search_queries_path is not None and search_queries_path.exists():
            query_payload = json.loads(search_queries_path.read_text(encoding="utf-8"))
            try:
                query_label = str(search_queries_path.resolve().relative_to(repo_root.resolve()))
            except ValueError:
                query_label = str(search_queries_path)
            queries = (
                query_payload.get("queries")
                if isinstance(query_payload, dict)
                else query_payload
            )
            synthetic_batch = batch_ids.get("synthetic")
            search = {
                "query_file": query_label,
                "batch_id": synthetic_batch,
                "modes": _search_metrics(
                    api,
                    queries or [],
                    synthetic_batch,
                    [
                        ("keyword", "keyword", False),
                        ("semantic", "semantic", False),
                        ("hybrid", "hybrid", False),
                        ("hybrid_rerank", "hybrid", True),
                    ],
                ),
            }

        total_wall_s = time.perf_counter() - started_run
        timing = {
            "run_wall_seconds": round(total_wall_s, 2),
            "documents_total": len(docs),
            "documents_uploaded": len(doc_uuid_by_id),
            "documents_completed": len(results),
            "documents_expected_failures": len(expected_failures),
            "documents_failed": len(failures),
            "upload_ms": _timing(upload_latencies),
            "processing_ms": _timing(processing_ms),
            "process_wall_ms": _timing(process_wall_ms),
            "stages_ms": {key: _timing(values) for key, values in sorted(stage_accum.items())},
        }
        return {
            "schema": "ledgerlens-eval-raw/1",
            "generated_at": _now_iso(),
            "mode": mode,
            "suite": suite,
            "seed": seed,
            "git_commit": _git_commit(repo_root),
            "environment": env,
            "documents": docs,
            "results": results,
            "failures": failures,
            "expected_failures": expected_failures,
            "reconciliation": reconciliation,
            "search": search,
            "timing": timing,
            "batch_ids": batch_ids,
        }
    finally:
        api.close()


__all__ = [
    "CANONICAL_FIELDS",
    "SCALAR_FIELDS",
    "EvalApi",
    "run_eval",
    "_login",
]
