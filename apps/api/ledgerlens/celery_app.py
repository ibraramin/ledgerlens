"""Celery application shared by the document, LLM and beat workers (Plan 6)."""

from __future__ import annotations

from celery import Celery

from .config import get_settings

_settings = get_settings()

celery_app = Celery("ledgerlens", broker=_settings.redis_url, backend=_settings.redis_url)
celery_app.conf.update(
    task_always_eager=_settings.celery_eager,
    task_eager_propagates=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_default_queue="doc",
    task_soft_time_limit=int(_settings.document_timeout_s),
    task_time_limit=int(_settings.task_hard_time_limit_s),
    broker_connection_retry_on_startup=True,
    broker_transport_options={
        "visibility_timeout": int(_settings.document_timeout_s) + 300,
    },
    task_routes={
        "ledgerlens.llm_complete": {"queue": _settings.llm_queue_name},
        "ledgerlens.recover_stale_claims": {"queue": "doc"},
        "ledgerlens.gc_orphan_blobs": {"queue": "doc"},
    },
    beat_schedule={
        "recover-stale-claims": {
            "task": "ledgerlens.recover_stale_claims",
            "schedule": float(_settings.recovery_interval_s),
        },
        "gc-orphan-blobs": {
            "task": "ledgerlens.gc_orphan_blobs",
            "schedule": float(max(_settings.recovery_interval_s, 300)),
        },
    },
    timezone="UTC",
)

__all__ = ["celery_app"]
