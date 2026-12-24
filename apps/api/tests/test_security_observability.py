"""Plan 6 observability + rate-limit tests: metrics, logging redaction, 429s."""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ledgerlens.config import get_settings
from ledgerlens.db import get_sessionmaker
from ledgerlens.models import User
from ledgerlens.observability.logging_config import (
    configure_logging,
    is_configured,
    redact_processor,
)
from ledgerlens.security.passwords import hash_password


def _clear() -> None:
    get_settings.cache_clear()


def _unique_auth() -> dict[str, str]:
    return {"Authorization": f"Bearer test-{uuid.uuid4().hex}"}


def test_redact_processor_scrubs_keys_and_token_patterns() -> None:
    event = {
        "event": (
            "login failed for Bearer abc.def.ghi with ll_abcd1234_secretvalue "
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijk"
        ),
        "password": "hunter2",
        "Authorization": "Bearer token-here",
        "nested": {"token_hash": "abc", "note": "password=plain-secret"},
        "safe": "kept",
        "llm_api_key": "sk-live-secret",
        "ocr_vlm_api_key": "vlm-live-secret",
        "llm_extra_headers": '{"X-Api-Key":"header-secret"}',
        "llm_session_id": "session-secret",
    }
    cleaned = redact_processor(None, "info", event)
    assert cleaned["password"] == "[REDACTED]"
    assert cleaned["Authorization"] == "[REDACTED]"
    assert cleaned["llm_api_key"] == "[REDACTED]"
    assert cleaned["ocr_vlm_api_key"] == "[REDACTED]"
    assert cleaned["llm_extra_headers"] == "[REDACTED]"
    assert cleaned["llm_session_id"] == "[REDACTED]"
    assert isinstance(cleaned["nested"], dict)
    assert cleaned["nested"]["token_hash"] == "[REDACTED]"
    assert "plain-secret" not in cleaned["nested"]["note"]
    assert "abc.def.ghi" not in cleaned["event"]
    assert "ll_abcd1234_secretvalue" not in cleaned["event"]
    assert "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijk" not in cleaned["event"]
    assert cleaned["safe"] == "kept"


def test_json_request_log_has_request_id_and_no_bearer(
    client: TestClient, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LL_LOG_JSON", "true")
    monkeypatch.setenv("LL_LOG_LEVEL", "INFO")
    _clear()
    configure_logging(force=True)
    try:
        secret_header = "Bearer super.secret.token.value"
        response = client.get(
            "/api/v1/documents",
            headers={"Authorization": secret_header, "X-Request-Id": "req-log-test-123"},
        )
        assert response.status_code == 200
        assert response.headers["x-request-id"] == "req-log-test-123"
        captured = capsys.readouterr().out
        lines = [line for line in captured.splitlines() if '"http_request"' in line]
        assert lines, captured
        record: dict[str, Any] = json.loads(lines[-1])
        assert record["request_id"] == "req-log-test-123"
        assert record["method"] == "GET"
        assert record["path"] == "/api/v1/documents"
        assert record["status"] == 200
        assert isinstance(record["duration_ms"], (int, float))
        assert "super.secret.token.value" not in captured
        assert "Super" not in record["event"]
    finally:
        monkeypatch.delenv("LL_LOG_JSON", raising=False)
        _clear()
        configure_logging(force=True)
        assert is_configured()


def test_structured_logger_redacts_stdio(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LL_LOG_JSON", "true")
    _clear()
    configure_logging(force=True)
    try:
        logging.getLogger("ledgerlens.test").warning(
            "auth header Bearer top.secret.value",
            extra={"password": "nope", "access_token": "tok-123"},
        )
        captured = capsys.readouterr().out
        assert "top.secret.value" not in captured
        assert "tok-123" not in captured
        assert "nope" not in captured
        assert "[REDACTED]" in captured
    finally:
        monkeypatch.delenv("LL_LOG_JSON", raising=False)
        _clear()
        configure_logging(force=True)


def test_metrics_endpoint_open_when_auth_disabled(client: TestClient) -> None:
    assert client.get("/api/v1/documents").status_code == 200
    response = client.get("/metrics")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/plain")
    text = response.text
    assert "ledgerlens_http_requests_total" in text
    assert "ledgerlens_http_request_duration_seconds_bucket" in text
    assert "ledgerlens_jobs" in text
    assert "ledgerlens_documents" in text
    assert 'ledgerlens_jobs{status="queued"}' in text
    assert 'ledgerlens_documents{status="queued"}' in text
    assert "request_id" not in text  # no per-request label explosion / no secrets


def test_metrics_requires_metrics_token_or_principal(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LL_AUTH_DISABLED", "false")
    monkeypatch.setenv("LL_JWT_SECRET", "metrics-test-secret-0123456789abcdef")
    monkeypatch.setenv("LL_METRICS_TOKEN", "metrics-secret-token")
    monkeypatch.setenv("LL_RATE_LIMIT_DISABLED", "true")
    _clear()
    try:
        assert client.get("/metrics").status_code == 401
        wrong = client.get("/metrics", headers={"Authorization": "Bearer nope"})
        assert wrong.status_code == 401
        ok = client.get("/metrics", headers={"Authorization": "Bearer metrics-secret-token"})
        assert ok.status_code == 200
        assert "ledgerlens_http_requests_total" in ok.text
        assert "metrics-secret-token" not in ok.text

        # Without LL_METRICS_TOKEN a real authenticated principal still works.
        monkeypatch.delenv("LL_METRICS_TOKEN")
        _clear()
        with get_sessionmaker()() as session:
            session.add(
                User(
                    email="metrics@ledgerlens.local",
                    password_hash=hash_password("pw-metrics-test"),
                    role="user",
                )
            )
            session.commit()
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "metrics@ledgerlens.local", "password": "pw-metrics-test"},
        )
        assert login.status_code == 200, login.text
        token = login.json()["access_token"]
        assert client.get("/metrics").status_code == 401
        authed = client.get("/metrics", headers={"Authorization": f"Bearer {token}"})
        assert authed.status_code == 200
    finally:
        _clear()


def _rate_env(monkeypatch: pytest.MonkeyPatch, **extra: str) -> None:
    monkeypatch.setenv("LL_RATE_LIMIT_ENABLED", "true")
    for key, value in extra.items():
        monkeypatch.setenv(key, value)
    _clear()


def test_rate_limit_default_bucket_429_and_retry_after(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _rate_env(monkeypatch, LL_RATE_LIMIT_DEFAULT_PER_MIN="3")
    headers = _unique_auth()
    for _ in range(3):
        response = client.get("/api/v1/documents", headers=headers)
        assert response.status_code == 200, response.text
        assert response.headers["x-ratelimit-limit"] == "3"
    blocked = client.get("/api/v1/documents", headers=headers)
    assert blocked.status_code == 429, blocked.text
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"
    assert int(blocked.headers["retry-after"]) >= 1
    assert blocked.headers["x-ratelimit-limit"] == "3"
    assert blocked.headers["x-ratelimit-remaining"] == "0"
    assert blocked.headers["x-request-id"]
    # A different token has its own bucket.
    other = client.get("/api/v1/documents", headers=_unique_auth())
    assert other.status_code == 200


def test_rate_limit_login_and_upload_buckets(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _rate_env(
        monkeypatch,
        LL_RATE_LIMIT_LOGIN_PER_MIN="2",
        LL_RATE_LIMIT_UPLOAD_PER_MIN="2",
        LL_RATE_LIMIT_DEFAULT_PER_MIN="50",
    )
    ip = {"X-Forwarded-For": f"203.0.113.{uuid.uuid4().int % 200 + 1}"}
    for _ in range(2):
        response = client.post(
            "/api/v1/auth/login", json={"email": "x@y.test", "password": "bad"}, headers=ip
        )
        assert response.status_code == 401
    blocked = client.post(
        "/api/v1/auth/login", json={"email": "x@y.test", "password": "bad"}, headers=ip
    )
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"
    # Different forwarded IP is isolated.
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "x@y.test", "password": "bad"},
            headers={"X-Forwarded-For": "198.51.100.77"},
        ).status_code
        == 401
    )

    upload_headers = _unique_auth()
    for _ in range(2):
        response = client.post("/api/v1/documents", headers=upload_headers)
        assert response.status_code != 429
    upload_blocked = client.post("/api/v1/documents", headers=upload_headers)
    assert upload_blocked.status_code == 429
    assert upload_blocked.json()["error"]["code"] == "RATE_LIMITED"
    assert int(upload_blocked.headers["retry-after"]) >= 1


def test_rate_limit_fails_open_when_redis_unreachable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _rate_env(
        monkeypatch,
        LL_RATE_LIMIT_DEFAULT_PER_MIN="1",
        LL_REDIS_URL="redis://127.0.0.1:9/0",
    )
    headers = _unique_auth()
    for _ in range(2):
        response = client.get("/api/v1/documents", headers=headers)
        assert response.status_code == 200, response.text
        assert response.headers["x-ratelimit-limit"] == "1"
    _clear()


def test_login_bucket_ignores_forged_bearer_and_spoofed_xff(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _rate_env(monkeypatch, LL_RATE_LIMIT_LOGIN_PER_MIN="2")
    # Rotating bogus Authorization headers must not create fresh login buckets.
    for index in range(2):
        response = client.post(
            "/api/v1/auth/login",
            json={"email": "x@y.test", "password": "bad"},
            headers={"X-Real-IP": "203.0.113.50", "Authorization": f"Bearer junk-{index}"},
        )
        assert response.status_code == 401
    blocked = client.post(
        "/api/v1/auth/login",
        json={"email": "x@y.test", "password": "bad"},
        headers={"X-Real-IP": "203.0.113.50", "Authorization": "Bearer junk-fresh"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"

    # Spoofing the left-most X-Forwarded-For hop must not evade the limiter either
    # (the right-most hop appended by the trusted proxy / X-Real-IP is the identity).
    for index in range(2):
        response = client.post(
            "/api/v1/auth/login",
            json={"email": "x@y.test", "password": "bad"},
            headers={"X-Forwarded-For": f"10.0.0.{index}, 198.51.100.44"},
        )
        assert response.status_code == 401
    spoofed = client.post(
        "/api/v1/auth/login",
        json={"email": "x@y.test", "password": "bad"},
        headers={"X-Forwarded-For": "10.0.0.99, 198.51.100.44"},
    )
    assert spoofed.status_code == 429


def test_json_responses_are_gzip_compressed(client: TestClient) -> None:
    response = client.get("/api/v1/system/info", headers={"Accept-Encoding": "gzip"})
    assert response.status_code == 200
    assert response.headers.get("content-encoding") == "gzip"
    assert response.json()["auth"]["enabled"] is False
