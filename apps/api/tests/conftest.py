from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

_TMP_STORAGE = tempfile.mkdtemp(prefix="ledgerlens-test-")
_DB_PASSWORD = os.environ.get("POSTGRES_PASSWORD", "ledgerlens")
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    f"postgresql+psycopg://ledgerlens:{_DB_PASSWORD}@localhost:5433/ledgerlens_test",
)


def _ensure_test_db() -> None:
    import psycopg

    url = TEST_DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")
    server_url, dbname = url.rsplit("/", 1)
    with psycopg.connect(f"{server_url}/postgres", autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (dbname,)
        ).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{dbname}"')


_ensure_test_db()
os.environ["LL_DATABASE_URL"] = TEST_DATABASE_URL
os.environ["LL_STORAGE_DIR"] = _TMP_STORAGE
os.environ["LL_CELERY_EAGER"] = "true"
# Tests exercise the deterministic tier by default (no live LLM needed); fusion tests
# override the mode/provider explicitly.
os.environ.setdefault("LL_EXTRACTION_MODE", "never")
os.environ.setdefault("LL_LLM_BASE_URL", "http://127.0.0.1:9/v1")
os.environ["LL_REDIS_URL"] = os.environ.get("TEST_REDIS_URL", "redis://localhost:6380/15")
# Keep eager pipeline tests single-process; page-parallel OCR is covered by test_ocr.py.
os.environ.setdefault("LL_OCR_WORKERS", "1")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from ledgerlens.config import get_settings  # noqa: E402

get_settings.cache_clear()

from ledgerlens import models  # noqa: E402, F401  (register tables on Base.metadata)
from ledgerlens.db import Base, get_engine, reset_engine  # noqa: E402

reset_engine()
engine = get_engine()
Base.metadata.drop_all(engine)
Base.metadata.create_all(engine)

from ledgerlens.main import app  # noqa: E402

FIXTURES_DIR = Path(__file__).parent / "fixtures"
HOSTILE_DIR = FIXTURES_DIR / "hostile"
FIXTURE_PDF = FIXTURES_DIR / "sample_invoice.pdf"
FIXTURE_SLIP = FIXTURES_DIR / "incomplete_slip.pdf"
FIXTURE_MULTI_PAGE_PDF = FIXTURES_DIR / "multi_page.pdf"
FIXTURE_SCANNED_PDF = FIXTURES_DIR / "scanned_invoice.pdf"
FIXTURE_SCANNED_PNG = FIXTURES_DIR / "scanned_invoice.png"
FIXTURE_SCANNED_JPG = FIXTURES_DIR / "scanned_invoice.jpg"
FIXTURE_SCANNED_TIFF = FIXTURES_DIR / "multi_page_scanned.tiff"
FIXTURE_EXIF_JPG = FIXTURES_DIR / "exif_rotated.jpg"
FIXTURE_XLSX = FIXTURES_DIR / "invoice_two_sheet.xlsx"
FIXTURE_XLS = FIXTURES_DIR / "invoice_table.xls"
FIXTURE_FLAT_CSV = FIXTURES_DIR / "flat_invoices.csv"
FIXTURE_KV_CSV = FIXTURES_DIR / "invoice_kv_table.csv"


@pytest.fixture(scope="session")
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _clean_state() -> Iterator[None]:
    yield
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE TABLE validation_findings, invoice_records, extraction_versions, "
                "document_events, jobs, documents RESTART IDENTITY CASCADE"
            )
        )
    shutil.rmtree(_TMP_STORAGE, ignore_errors=True)
    os.makedirs(_TMP_STORAGE, exist_ok=True)
