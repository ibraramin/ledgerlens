"""Plan 6 reliability tests: stale claims, GC, retries/timeouts, LLM queue, DB/Redis."""

from __future__ import annotations

import hashlib
import os
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import FIXTURE_PDF
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from ledgerlens import celery_app as celery_module
from ledgerlens.ai import llm as llm_module
from ledgerlens.ai import llm_tasks as llm_tasks_module
from ledgerlens.ai.llm import LlmResult, OpenAICompatibleProvider
from ledgerlens.config import get_settings
from ledgerlens.db import get_engine, get_sessionmaker
from ledgerlens.models import Document, DocumentEvent, DocumentStatus, Job
from ledgerlens.observability.metrics import OCR_PAGES
from ledgerlens.pipeline import tasks as tasks_module
from ledgerlens.pipeline.recovery import gc_orphan_blobs, recover_stale_documents
from ledgerlens.pipeline.tasks import compute_retry_delay, process_document
from ledgerlens.storage import get_blob_store


def _upload(client: TestClient) -> Any:
    return client.post(
        "/api/v1/documents",
        files=[("files", ("sample_invoice.pdf", FIXTURE_PDF.read_bytes(), "application/pdf"))],
    )


def _insert_processing_doc(
    *, age_s: float = 0.0, attempt: int = 1, max_attempts: int = 3
) -> tuple[uuid.UUID, uuid.UUID]:
    stamp = datetime.now(UTC) - timedelta(seconds=age_s)
    with get_sessionmaker()() as session:
        doc = Document(
            sha256=hashlib.sha256(uuid.uuid4().bytes).hexdigest(),
            filename="stale.pdf",
            original_filename="stale.pdf",
            extension=".pdf",
            mime_type="application/pdf",
            size_bytes=10,
            storage_path="blobs/00/missing.pdf",
            status=DocumentStatus.PROCESSING,
            stage="extracting_text",
            progress=42,
            updated_at=stamp,
        )
        session.add(doc)
        session.flush()
        job = Job(
            document_id=doc.id,
            type="process",
            status="running",
            attempt=attempt,
            max_attempts=max_attempts,
            worker="dead-worker",
            queued_at=stamp,
            started_at=stamp,
        )
        session.add(job)
        session.commit()
        return doc.id, job.id


def test_celery_reliability_configuration() -> None:
    settings = get_settings()
    conf = celery_module.celery_app.conf
    assert conf.task_acks_late is True
    assert conf.task_reject_on_worker_lost is True
    assert conf.worker_prefetch_multiplier == 1
    assert conf.worker_send_task_events is True
    assert conf.task_send_sent_event is True
    assert conf.task_soft_time_limit == int(settings.document_timeout_s)
    assert conf.task_time_limit == max(
        settings.task_hard_time_limit_s, int(settings.document_timeout_s) + 60
    )
    assert conf.task_time_limit >= conf.task_soft_time_limit + 60
    assert conf.broker_transport_options["visibility_timeout"] == int(
        settings.document_timeout_s
    ) + 300
    assert conf.task_routes["ledgerlens.llm_complete"]["queue"] == settings.llm_queue_name
    beat = conf.beat_schedule
    assert beat["recover-stale-claims"]["task"] == "ledgerlens.recover_stale_claims"
    assert beat["gc-orphan-blobs"]["task"] == "ledgerlens.gc_orphan_blobs"
    assert beat["recover-stale-claims"]["schedule"] == float(settings.recovery_interval_s)


def test_compute_retry_delay_backoff_and_cap() -> None:
    settings = get_settings()
    first = compute_retry_delay(1, settings)
    assert settings.task_retry_base_s <= first <= settings.task_retry_base_s * 1.25 + 1e-9
    second = compute_retry_delay(2, settings)
    assert settings.task_retry_base_s * 2 <= second <= settings.task_retry_base_s * 2 * 1.25
    assert compute_retry_delay(0, settings) <= settings.task_retry_base_s * 1.25
    capped = compute_retry_delay(20, settings)
    assert settings.task_retry_max_s == capped


def test_stale_claim_requeues_and_ignores_fresh_processing() -> None:
    stale_id, stale_job_id = _insert_processing_doc(age_s=3600)
    fresh_id, fresh_job_id = _insert_processing_doc(age_s=1)
    summary = recover_stale_documents(timeout_s=60, enqueue=False)
    assert summary["requeued"] == [str(stale_id)]
    assert summary["failed"] == []
    with get_sessionmaker()() as session:
        stale = session.get(Document, stale_id)
        assert stale is not None
        assert stale.status == DocumentStatus.QUEUED
        assert stale.stage == "queued"
        assert stale.progress == 0
        stale_job = session.get(Job, stale_job_id)
        assert stale_job is not None
        assert stale_job.status == "queued"
        assert stale_job.attempt == 2
        assert stale_job.started_at is None
        event = session.scalars(
            select(DocumentEvent).where(
                DocumentEvent.document_id == stale_id,
                DocumentEvent.event_type == "document.recovered",
            )
        ).one()
        assert event.detail["reason"] == "stale_claim"
        assert event.detail["previous_stage"] == "extracting_text"
        assert event.detail["attempt"] == 2
        fresh = session.get(Document, fresh_id)
        assert fresh is not None and fresh.status == DocumentStatus.PROCESSING
        fresh_job = session.get(Job, fresh_job_id)
        assert fresh_job is not None and fresh_job.attempt == 1


def test_stale_claim_exhausted_marks_failed_structured() -> None:
    stale_id, stale_job_id = _insert_processing_doc(age_s=3600, attempt=3, max_attempts=3)
    summary = recover_stale_documents(timeout_s=60, enqueue=False)
    assert summary["requeued"] == []
    assert summary["failed"] == [str(stale_id)]
    with get_sessionmaker()() as session:
        doc = session.get(Document, stale_id)
        assert doc is not None
        assert doc.status == DocumentStatus.FAILED
        assert doc.error_code == "STALE_CLAIM"
        assert doc.error_message
        job = session.get(Job, stale_job_id)
        assert job is not None
        assert job.status == "failed"
        assert job.error_code == "STALE_CLAIM"
        event = session.scalars(
            select(DocumentEvent).where(
                DocumentEvent.document_id == stale_id,
                DocumentEvent.event_type == "document.failed",
            )
        ).one()
        assert event.detail["code"] == "STALE_CLAIM"


def test_recovery_requeues_real_document_and_reprocesses(client: TestClient) -> None:
    response = _upload(client)
    assert response.status_code == 202
    doc_id = uuid.UUID(response.json()["documents"][0]["id"])
    old = datetime.now(UTC) - timedelta(hours=2)
    with get_sessionmaker()() as session:
        doc = session.get(Document, doc_id)
        assert doc is not None
        doc.status = DocumentStatus.PROCESSING
        doc.stage = "validating"
        doc.progress = 80
        doc.updated_at = old
        job = session.scalars(select(Job).where(Job.document_id == doc_id)).one()
        job.status = "running"
        job.attempt = 1
        job.started_at = old
        session.commit()
    # enqueue=True in eager mode executes synchronously and must not raise.
    summary = recover_stale_documents(timeout_s=60, enqueue=True)
    assert summary["requeued"] == [str(doc_id)]
    with get_sessionmaker()() as session:
        doc = session.get(Document, doc_id)
        assert doc is not None
        assert doc.status == DocumentStatus.COMPLETED
        job = session.scalars(select(Job).where(Job.document_id == doc_id)).one()
        assert job.status == "succeeded"
        assert job.attempt == 2
        assert job.worker


def test_transient_db_error_requeues_then_completes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise OperationalError("SELECT 1", {}, Exception("db connection lost"))

    with monkeypatch.context() as patch:
        patch.setattr(tasks_module, "parse_document", boom)
        response = _upload(client)
    assert response.status_code == 202
    doc_id = response.json()["documents"][0]["id"]
    detail = client.get(f"/api/v1/documents/{doc_id}").json()
    assert detail["status"] == "queued"
    with get_sessionmaker()() as session:
        doc = session.get(Document, uuid.UUID(doc_id))
        assert doc is not None and doc.status == DocumentStatus.QUEUED
        job = session.scalars(select(Job).where(Job.document_id == doc.id)).one()
        assert job.attempt == 2
        assert job.status == "queued"
        assert job.error_code is None
        event = session.scalars(
            select(DocumentEvent).where(
                DocumentEvent.document_id == doc.id,
                DocumentEvent.event_type == "job.retry_scheduled",
            )
        ).one()
        assert event.detail["attempt"] == 2

    # The next delivery processes the requeued document normally.
    process_document(str(doc_id))
    detail = client.get(f"/api/v1/documents/{doc_id}").json()
    assert detail["status"] == "completed"
    with get_sessionmaker()() as session:
        job = session.scalars(select(Job).where(Job.document_id == uuid.UUID(doc_id))).one()
        assert job.status == "succeeded"
        assert job.attempt == 2


def test_transient_retries_exhausted_fail_structured(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise OperationalError("SELECT 1", {}, Exception("db down"))

    with monkeypatch.context() as patch:
        patch.setattr(tasks_module, "parse_document", boom)
        response = _upload(client)
    doc_id = response.json()["documents"][0]["id"]
    # attempt is now 2; two more transient failures exhaust max_attempts=3.
    with monkeypatch.context() as patch:
        patch.setattr(tasks_module, "parse_document", boom)
        process_document(str(doc_id))
        process_document(str(doc_id))
    detail = client.get(f"/api/v1/documents/{doc_id}").json()
    assert detail["status"] == "failed"
    assert detail["error_code"] == "INTERNAL_ERROR"
    assert "retries exhausted" in detail["error_message"]
    with get_sessionmaker()() as session:
        job = session.scalars(select(Job).where(Job.document_id == uuid.UUID(doc_id))).one()
        assert job.status == "failed"
        assert job.attempt == 3


def test_soft_time_limit_marks_timeout(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from celery.exceptions import SoftTimeLimitExceeded

    def slow(*_args: Any, **_kwargs: Any) -> Any:
        raise SoftTimeLimitExceeded()

    with monkeypatch.context() as patch:
        patch.setattr(tasks_module, "parse_document", slow)
        response = _upload(client)
    doc_id = response.json()["documents"][0]["id"]
    detail = client.get(f"/api/v1/documents/{doc_id}").json()
    assert detail["status"] == "failed"
    assert detail["error_code"] == "TIMEOUT"
    assert "time limit" in detail["error_message"].lower()


def test_gc_orphan_blobs_and_staging_files(client: TestClient) -> None:
    response = _upload(client)
    assert response.status_code == 202
    settings = get_settings()
    root = Path(settings.storage_dir)
    blob_dir = root / "blobs" / "ab"
    blob_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = root / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    old_orphan = blob_dir / ("a" * 64 + ".pdf")
    fresh_orphan = blob_dir / ("b" * 64 + ".pdf")
    old_part = tmp_dir / "old.part"
    fresh_part = tmp_dir / "fresh.part"
    for path in (old_orphan, fresh_orphan, old_part, fresh_part):
        path.write_bytes(b"x")
    old_ts = time.time() - 7200
    for path in (old_orphan, old_part):
        os.utime(path, (old_ts, old_ts))

    summary = gc_orphan_blobs()
    assert summary["removed_blobs"] == 1
    assert summary["removed_temp"] == 1
    assert summary["referenced"] == 1
    assert not old_orphan.exists()
    assert not old_part.exists()
    assert fresh_orphan.exists()
    assert fresh_part.exists()
    with get_sessionmaker()() as session:
        doc = session.scalars(select(Document)).one()
        assert (root / doc.storage_path).is_file()


def test_gc_releases_advisory_lock_on_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A scan error must not leak a session-level advisory lock onto the pool."""
    from sqlalchemy import text

    from ledgerlens.storage import BLOB_GC_LOCK_KEY

    (tmp_path / "blobs").mkdir(parents=True, exist_ok=True)

    def boom(self: Path, pattern: str) -> Any:
        raise RuntimeError("simulated scan failure")

    monkeypatch.setattr(Path, "glob", boom)
    with pytest.raises(RuntimeError):
        gc_orphan_blobs(grace_s=0, storage_dir=tmp_path)
    # The transaction-scoped lock was released by rollback/close: we can take it again
    # immediately (a leaked session lock would block this forever).
    with get_sessionmaker()() as session:
        session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": BLOB_GC_LOCK_KEY})
        session.rollback()


def test_redis_down_reads_degrade_without_failing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LL_REDIS_URL", "redis://127.0.0.1:9/0")
    get_settings.cache_clear()
    try:
        upload = _upload(client)
        assert upload.status_code == 202, upload.text
        doc = upload.json()["documents"][0]
        assert doc["status"] == "completed"
        overview = client.get("/api/v1/stats/overview")
        assert overview.status_code == 200, overview.text
        timeseries = client.get("/api/v1/stats/timeseries?days=7")
        assert timeseries.status_code == 200, timeseries.text
        metrics = client.get("/metrics")
        assert metrics.status_code == 200
    finally:
        get_settings.cache_clear()


def test_llm_queue_dispatch_eager_and_unavailable_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_queue_enabled", True)
    monkeypatch.setattr(settings, "extraction_mode", "always")
    provider = OpenAICompatibleProvider("http://127.0.0.1:9/v1", "qwen-test", max_retries=0)

    class StubQueueProvider:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def _extract_json_local(self, **_kwargs: Any) -> LlmResult:
            return LlmResult(
                ok=True,
                model="qwen-test",
                data={"data": {"total": 1.0}, "field_refs": {}, "warnings": []},
                raw_text="{}",
                latency_ms=7,
                attempts=1,
            )

        def close(self) -> None:
            return None

    monkeypatch.setattr(
        llm_tasks_module,
        "build_provider_from_config",
        lambda *_args, **_kwargs: StubQueueProvider(),
    )
    result = provider.extract_json(
        system="sys", user="usr", schema={"type": "object"}, timeout_s=5.0
    )
    assert result.ok is True
    assert result.data == {"data": {"total": 1.0}, "field_refs": {}, "warnings": []}
    assert result.model == "qwen-test"

    # Broker/worker outage: the call returns a structured failure and never raises.
    def unavailable(*_args: Any, **_kwargs: Any) -> Any:
        raise ConnectionError("broker unreachable")

    monkeypatch.setattr(llm_tasks_module.llm_complete, "apply_async", unavailable)
    failed = provider.extract_json(
        system="sys", user="usr", schema={"type": "object"}, timeout_s=5.0
    )
    assert failed.ok is False
    assert failed.error == "llm_queue_unavailable:ConnectionError"
    assert failed.data is None
    provider.close()


def test_db_pool_and_statement_timeout_from_settings() -> None:
    settings = get_settings()
    engine = get_engine()
    assert engine.pool.size() == settings.db_pool_size
    assert engine.pool._max_overflow == settings.db_max_overflow
    assert engine.pool._timeout == settings.db_pool_timeout_s
    with engine.connect() as conn:
        timeout = conn.exec_driver_sql("SHOW statement_timeout").scalar()
    assert str(timeout) == f"{settings.db_statement_timeout_ms // 1000}s"


def test_ocr_pages_metric_increments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ledgerlens.ai import ocr as ocr_module

    def fake_recognize(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {"text": "INVOICE", "blocks": [], "width": 10, "height": 10, "mean_conf": 0.9}

    monkeypatch.setattr(ocr_module, "_recognize_with_timeout", fake_recognize)
    before = OCR_PAGES._value.get()
    pages = [
        ocr_module.OcrPageInput(page_no=1, png_bytes=b"fake-png", width=10, height=10, dpi=150.0)
    ]
    results = ocr_module.run_ocr_pages(pages, settings=get_settings())
    assert results[1]["text"] == "INVOICE"
    assert OCR_PAGES._value.get() == before + 1
    assert llm_module is not None and get_blob_store() is not None


def test_blob_reuse_refreshes_mtime(tmp_path: Path) -> None:
    from ledgerlens.storage import BlobStore

    store = BlobStore(tmp_path)
    first = store.stage(__import__("io").BytesIO(b"%PDF-1.4 hello"), 1024)
    rel = store.commit(first, ".pdf")
    path = tmp_path / rel
    old = time.time() - 7200
    os.utime(path, (old, old))
    second = store.stage(__import__("io").BytesIO(b"%PDF-1.4 hello"), 1024)
    assert second.sha256 == first.sha256
    rel2 = store.commit(second, ".pdf")
    assert rel2 == rel
    assert path.stat().st_mtime > time.time() - 60
    assert not second.temp_path.exists()
