"""Prometheus metrics registry + HTTP instrumentation helpers."""

from __future__ import annotations

import re

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

REGISTRY = CollectorRegistry(auto_describe=True)

REQUEST_COUNT = Counter(
    "ledgerlens_http_requests_total",
    "HTTP requests processed",
    ["method", "route", "status"],
    registry=REGISTRY,
)
REQUEST_DURATION = Histogram(
    "ledgerlens_http_request_duration_seconds",
    "HTTP request latency",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
    registry=REGISTRY,
)
STAGE_DURATION = Histogram(
    "ledgerlens_pipeline_stage_duration_seconds",
    "Pipeline stage wall time",
    ["stage"],
    buckets=(0.01, 0.05, 0.1, 0.5, 1.0, 5.0, 15.0, 60.0, 300.0, 900.0),
    registry=REGISTRY,
)
OCR_PAGES = Counter(
    "ledgerlens_ocr_pages_total",
    "Scanned pages OCR'd",
    registry=REGISTRY,
)
LLM_CALLS = Counter(
    "ledgerlens_llm_calls_total",
    "LLM completion calls by outcome",
    ["outcome"],
    registry=REGISTRY,
)
LLM_DURATION = Histogram(
    "ledgerlens_llm_request_duration_seconds",
    "LLM completion latency",
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 90.0),
    registry=REGISTRY,
)
JOBS_GAUGE = Gauge(
    "ledgerlens_jobs",
    "Jobs by status (queued = queue depth)",
    ["status"],
    registry=REGISTRY,
)
DOCUMENTS_GAUGE = Gauge(
    "ledgerlens_documents",
    "Documents by status",
    ["status"],
    registry=REGISTRY,
)

_UUID_SEGMENT = re.compile(
    r"/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_INT_SEGMENT = re.compile(r"/\d+(?=/|$)")


def normalize_route(path: str) -> str:
    """Bound metric cardinality for unmatched/404 paths."""
    normalized = _UUID_SEGMENT.sub("/{id}", path)
    normalized = _INT_SEGMENT.sub("/{n}", normalized)
    return normalized


def observe_request(method: str, route: str, status: int, duration_s: float) -> None:
    REQUEST_COUNT.labels(method=method, route=route, status=str(status)).inc()
    REQUEST_DURATION.labels(method=method, route=route).observe(max(duration_s, 0.0))


def observe_stage(stage: str, duration_s: float) -> None:
    STAGE_DURATION.labels(stage=stage).observe(max(duration_s, 0.0))


def observe_llm(outcome: str, duration_s: float | None = None) -> None:
    LLM_CALLS.labels(outcome=outcome).inc()
    if duration_s is not None:
        LLM_DURATION.observe(max(duration_s, 0.0))


_JOB_STATUSES = ("queued", "running", "succeeded", "failed")
_DOC_STATUSES = ("queued", "processing", "completed", "failed")


def refresh_queue_gauges(db: Session) -> None:
    """Refresh job/document status gauges from the database (called at scrape)."""
    from ..models import Document, Job

    job_counts = {
        str(status): int(count)
        for status, count in db.execute(
            select(Job.status, func.count()).group_by(Job.status)
        ).all()
    }
    doc_counts = {
        str(status): int(count)
        for status, count in db.execute(
            select(Document.status, func.count()).group_by(Document.status)
        ).all()
    }
    for status in _JOB_STATUSES:
        JOBS_GAUGE.labels(status=status).set(float(job_counts.pop(status, 0)))
    for status, count in job_counts.items():
        JOBS_GAUGE.labels(status=status).set(float(count))
    for status in _DOC_STATUSES:
        DOCUMENTS_GAUGE.labels(status=status).set(float(doc_counts.pop(status, 0)))
    for status, count in doc_counts.items():
        DOCUMENTS_GAUGE.labels(status=status).set(float(count))


def render_metrics(db: Session | None = None) -> bytes:
    if db is not None:
        try:
            refresh_queue_gauges(db)
        except Exception:  # noqa: BLE001 - metrics endpoint must still render
            db.rollback()
    payload: bytes = generate_latest(REGISTRY)
    return payload


__all__ = [
    "CONTENT_TYPE_LATEST",
    "DOCUMENTS_GAUGE",
    "JOBS_GAUGE",
    "LLM_CALLS",
    "LLM_DURATION",
    "OCR_PAGES",
    "REGISTRY",
    "REQUEST_COUNT",
    "REQUEST_DURATION",
    "STAGE_DURATION",
    "normalize_route",
    "observe_llm",
    "observe_request",
    "observe_stage",
    "refresh_queue_gauges",
    "render_metrics",
]
