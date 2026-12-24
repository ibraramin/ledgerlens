"""In-app LLM provider settings: crypto, resolve precedence, admin API flow."""

from __future__ import annotations

import base64
import json
import os
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from ledgerlens.ai import llm_tasks
from ledgerlens.ai.llm import OpenAICompatibleProvider
from ledgerlens.ai.llm_config import (
    config_from_settings,
    decrypt_api_key,
    encrypt_api_key,
    hint_for_key,
    resolve_llm_config,
)
from ledgerlens.config import Settings, get_settings
from ledgerlens.db import get_sessionmaker
from ledgerlens.models import LlmProviderSettings, User
from ledgerlens.security.passwords import hash_password

_B64_KEY = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
_HEX_KEY = os.urandom(32).hex()
_SECRET_KEY = "sk-test-very-secret-ABCD1234"


@pytest.fixture(autouse=True)
def _clean_llm_settings() -> Iterator[None]:
    def _purge() -> None:
        with get_sessionmaker()() as session:
            row = session.get(LlmProviderSettings, 1)
            if row is not None:
                session.delete(row)
                session.commit()

    _purge()
    get_settings.cache_clear()
    try:
        yield
    finally:
        get_settings.cache_clear()
        _purge()


@pytest.fixture
def auth_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("LL_AUTH_DISABLED", "false")
    monkeypatch.setenv("LL_JWT_SECRET", "unit-test-secret-0123456789abcdef")
    get_settings.cache_clear()
    try:
        yield
    finally:
        get_settings.cache_clear()


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)


def _create_user(
    email: str, password: str, *, role: str = "admin"
) -> uuid.UUID:
    with get_sessionmaker()() as session:
        user = User(
            email=email,
            password_hash=hash_password(password),
            display_name="LLM Test",
            role=role,
            is_active=True,
        )
        session.add(user)
        session.commit()
        return user.id


def _login_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _admin_headers(client: TestClient) -> dict[str, str]:
    _create_user("llm-admin@ledgerlens.local", "admin-pass-123", role="admin")
    return _login_headers(client, "llm-admin@ledgerlens.local", "admin-pass-123")


def _user_headers(client: TestClient) -> dict[str, str]:
    _create_user("llm-user@ledgerlens.local", "user-pass-123", role="user")
    return _login_headers(client, "llm-user@ledgerlens.local", "user-pass-123")


def _set_enc_key(monkeypatch: pytest.MonkeyPatch, value: str = _B64_KEY) -> None:
    monkeypatch.setenv("LL_SETTINGS_ENC_KEY", value)
    get_settings.cache_clear()


def _sample_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "base_url": "https://llm.example.com/v1",
        "model": "vendor/model-a",
        "api_style": "chat_completions",
    }
    payload.update(overrides)
    return payload


def test_crypto_roundtrip_and_wrong_key_failure() -> None:
    b64 = _settings(llm_settings_enc_key=_B64_KEY)
    stored = encrypt_api_key(_SECRET_KEY, b64)
    assert _SECRET_KEY not in stored
    assert decrypt_api_key(stored, b64) == _SECRET_KEY

    hex_settings = _settings(llm_settings_enc_key=_HEX_KEY)
    stored_hex = encrypt_api_key(_SECRET_KEY, hex_settings)
    assert decrypt_api_key(stored_hex, hex_settings) == _SECRET_KEY

    wrong = _settings(llm_settings_enc_key=base64.urlsafe_b64encode(os.urandom(32)).decode())
    with pytest.raises(ValueError):
        decrypt_api_key(stored, wrong)
    with pytest.raises(ValueError):
        encrypt_api_key(_SECRET_KEY, _settings(llm_settings_enc_key=""))
    with pytest.raises(ValueError):
        encrypt_api_key(_SECRET_KEY, _settings(llm_settings_enc_key="not-a-valid-key"))
    with pytest.raises(ValueError):
        decrypt_api_key("not-base64!!", b64)

    assert hint_for_key(_SECRET_KEY) == "••••1234"
    assert hint_for_key("abcd") == "••••"


def test_resolve_env_fallback_without_row_or_on_failure() -> None:
    settings = _settings(
        llm_base_url="https://env.example.com/v1",
        llm_model="env-model",
        llm_api_key="env-key-secret",
        llm_api_style="responses",
        llm_extra_headers='{"X-Env":"1"}',
        llm_session_id="env-session",
    )
    cfg = resolve_llm_config(settings)
    assert cfg.source == "env"
    assert cfg.base_url == "https://env.example.com/v1"
    assert cfg.model == "env-model"
    assert cfg.api_key == "env-key-secret"
    assert cfg.api_style == "responses"
    assert cfg.extra_headers == {"X-Env": "1"}
    assert cfg.session_id == "env-session"

    # Broken enc key with an encrypted row falls back to env entirely.
    enc = _settings(llm_settings_enc_key=_B64_KEY)
    with get_sessionmaker()() as session:
        session.add(
            LlmProviderSettings(
                id=1,
                base_url="https://ui.example.com/v1",
                model="ui-model",
                api_style="responses",
                api_key_encrypted=encrypt_api_key(_SECRET_KEY, enc),
                extra_headers=json.dumps({"X-Ui": "1"}),
                session_id="ui-session",
            )
        )
        session.commit()
    broken = _settings(llm_settings_enc_key="", llm_base_url="https://env.example.com/v1")
    fallback = resolve_llm_config(broken)
    assert fallback.source == "env"
    assert fallback.base_url == "https://env.example.com/v1"
    assert fallback.api_key is None

    # DB-unavailable (factory raises) also falls back to env.
    def _boom() -> None:
        raise RuntimeError("db down")

    assert resolve_llm_config(settings, session_factory=_boom).source == "env"


def test_resolve_db_row_override_wins() -> None:
    enc = _settings(llm_settings_enc_key=_B64_KEY)
    with get_sessionmaker()() as session:
        session.add(
            LlmProviderSettings(
                id=1,
                base_url="https://ui.example.com/v1",
                model="ui-model",
                api_style="responses",
                api_key_encrypted=encrypt_api_key(_SECRET_KEY, enc),
                extra_headers=json.dumps({"X-Ui": "1", "X-Bad": ["ignored"]}),
                session_id="ui-session",
            )
        )
        session.commit()
    settings = _settings(
        llm_settings_enc_key=_B64_KEY,
        llm_base_url="https://env.example.com/v1",
        llm_model="env-model",
        llm_api_key="env-key-secret",
    )
    cfg = resolve_llm_config(settings)
    assert cfg.source == "ui"
    assert cfg.base_url == "https://ui.example.com/v1"
    assert cfg.model == "ui-model"
    assert cfg.api_style == "responses"
    assert cfg.api_key == _SECRET_KEY
    assert cfg.extra_headers == {"X-Ui": "1"}
    assert cfg.session_id == "ui-session"

    # Null stored key means no key even when env has one.
    with get_sessionmaker()() as session:
        row = session.get(LlmProviderSettings, 1)
        assert row is not None
        row.api_key_encrypted = None
        session.commit()
    cfg_no_key = resolve_llm_config(settings)
    assert cfg_no_key.source == "ui"
    assert cfg_no_key.api_key is None


def test_env_hint_and_display_no_key_material(
    client: TestClient, auth_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LL_LLM_BASE_URL", "https://env.example.com/v1")
    monkeypatch.setenv("LL_LLM_MODEL", "env-model")
    monkeypatch.setenv("LL_LLM_API_KEY", _SECRET_KEY)
    monkeypatch.setenv("LL_LLM_EXTRA_HEADERS", '{"X-Env":"1"}')
    get_settings.cache_clear()
    headers = _admin_headers(client)
    response = client.get("/api/v1/admin/llm-provider", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "env"
    assert body["model"] == "env-model"
    assert body["endpoint_host"] == "env.example.com"
    assert body["api_key_set"] is True
    assert body["api_key_hint"] == "••••1234"
    assert body["extra_headers_keys"] == ["X-Env"]
    assert body["encryption_configured"] is False
    assert _SECRET_KEY not in response.text


def test_admin_llm_settings_crud_and_system_info(
    client: TestClient, auth_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_enc_key(monkeypatch)
    headers = _admin_headers(client)

    put = client.put(
        "/api/v1/admin/llm-provider",
        headers=headers,
        json=_sample_payload(api_key=_SECRET_KEY, extra_headers={"X-Test": "yes"}),
    )
    assert put.status_code == 200, put.text
    body = put.json()
    assert body["source"] == "ui"
    assert body["api_key_set"] is True
    assert body["api_key_hint"] == "••••1234"
    assert body["extra_headers_keys"] == ["X-Test"]
    assert body["encryption_configured"] is True
    assert _SECRET_KEY not in put.text

    with get_sessionmaker()() as session:
        row = session.get(LlmProviderSettings, 1)
        assert row is not None
        assert row.api_key_encrypted is not None
        assert row.api_key_encrypted != _SECRET_KEY
        assert _SECRET_KEY not in row.api_key_encrypted
        assert row.extra_headers == '{"X-Test": "yes"}'

    get = client.get("/api/v1/admin/llm-provider", headers=headers)
    assert get.status_code == 200
    assert get.json()["api_key_hint"] == "••••1234"
    assert _SECRET_KEY not in get.text

    # Blank api_key keeps the stored key; extra_headers untouched when omitted.
    keep = client.put(
        "/api/v1/admin/llm-provider",
        headers=headers,
        json=_sample_payload(api_key="", model="vendor/model-b"),
    )
    assert keep.status_code == 200, keep.text
    assert keep.json()["api_key_set"] is True
    assert keep.json()["api_key_hint"] == "••••1234"
    assert keep.json()["model"] == "vendor/model-b"
    assert keep.json()["extra_headers_keys"] == ["X-Test"]

    info = client.get("/api/v1/system/info")
    assert info.status_code == 200
    info_body = info.json()
    assert info_body["llm"]["model"] == "vendor/model-b"
    assert info_body["llm"]["endpoint_host"] == "llm.example.com"
    assert info_body["llm"]["api_style"] == "chat_completions"
    assert _SECRET_KEY not in info.text

    # clear_api_key wins over stored key.
    cleared = client.put(
        "/api/v1/admin/llm-provider",
        headers=headers,
        json=_sample_payload(clear_api_key=True),
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["api_key_set"] is False
    assert cleared.json()["api_key_hint"] is None

    # Both together is rejected.
    both = client.put(
        "/api/v1/admin/llm-provider",
        headers=headers,
        json=_sample_payload(api_key=_SECRET_KEY, clear_api_key=True),
    )
    assert both.status_code == 422
    assert both.json()["error"]["code"] == "VALIDATION_ERROR"

    # Session id empty clears; non-empty stores and system/info host reflects style.
    styled = client.put(
        "/api/v1/admin/llm-provider",
        headers=headers,
        json=_sample_payload(api_style="responses", session_id="sess-1"),
    )
    assert styled.status_code == 200, styled.text
    assert styled.json()["session_id_set"] is True
    assert client.get("/api/v1/system/info").json()["llm"]["api_style"] == "responses"
    cleared_session = client.put(
        "/api/v1/admin/llm-provider",
        headers=headers,
        json=_sample_payload(session_id=""),
    )
    assert cleared_session.json()["session_id_set"] is False

    deleted = client.delete("/api/v1/admin/llm-provider", headers=headers)
    assert deleted.status_code == 204
    after = client.get("/api/v1/admin/llm-provider", headers=headers)
    assert after.status_code == 200
    assert after.json()["source"] == "env"
    assert client.get("/api/v1/system/info").json()["llm"]["model"] != "vendor/model-a"


def test_admin_llm_settings_auth_and_validation(
    client: TestClient, auth_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_headers = _user_headers(client)
    assert client.get("/api/v1/admin/llm-provider", headers=user_headers).status_code == 403
    assert (
        client.put(
            "/api/v1/admin/llm-provider", headers=user_headers, json=_sample_payload()
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/admin/llm-provider/test", headers=user_headers, json={}
        ).status_code
        == 403
    )
    assert client.get("/api/v1/admin/llm-provider").status_code == 401

    admin_headers = _admin_headers(client)
    bad_style = client.put(
        "/api/v1/admin/llm-provider",
        headers=admin_headers,
        json=_sample_payload(api_style="bogus"),
    )
    assert bad_style.status_code == 422
    userinfo = client.put(
        "/api/v1/admin/llm-provider",
        headers=admin_headers,
        json=_sample_payload(base_url="https://user:pass@llm.example.com/v1"),
    )
    assert userinfo.status_code == 422
    ftp = client.put(
        "/api/v1/admin/llm-provider",
        headers=admin_headers,
        json=_sample_payload(base_url="ftp://llm.example.com/v1"),
    )
    assert ftp.status_code == 422
    blank_model = client.put(
        "/api/v1/admin/llm-provider",
        headers=admin_headers,
        json=_sample_payload(model="   "),
    )
    assert blank_model.status_code == 422

    # With no enc key configured, storing a key is refused with 503.
    _set_enc_key(monkeypatch, "")
    no_enc = client.put(
        "/api/v1/admin/llm-provider",
        headers=admin_headers,
        json=_sample_payload(api_key=_SECRET_KEY),
    )
    assert no_enc.status_code == 503
    assert no_enc.json()["error"]["code"] == "ENCRYPTION_UNAVAILABLE"
    assert _SECRET_KEY not in no_enc.text
    # Without a key the same save succeeds.
    no_key = client.put(
        "/api/v1/admin/llm-provider",
        headers=admin_headers,
        json=_sample_payload(),
    )
    assert no_key.status_code == 200
    assert no_key.json()["api_key_set"] is False


def test_llm_provider_test_endpoint(
    client: TestClient, auth_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_enc_key(monkeypatch)
    headers = _admin_headers(client)
    assert (
        client.put(
            "/api/v1/admin/llm-provider",
            headers=headers,
            json=_sample_payload(api_key=_SECRET_KEY),
        ).status_code
        == 200
    )

    monkeypatch.setattr(OpenAICompatibleProvider, "health", lambda self, timeout_s=2.0: True)
    ok = client.post(
        "/api/v1/admin/llm-provider/test",
        headers=headers,
        json={"api_key": "sk-override-plaintext-9999"},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["ok"] is True
    assert ok.json()["error"] is None
    assert isinstance(ok.json()["latency_ms"], int)
    assert "sk-override-plaintext-9999" not in ok.text
    assert _SECRET_KEY not in ok.text

    monkeypatch.setattr(OpenAICompatibleProvider, "health", lambda self, timeout_s=2.0: False)
    unreachable = client.post("/api/v1/admin/llm-provider/test", headers=headers, json={})
    assert unreachable.status_code == 200
    assert unreachable.json()["ok"] is False
    assert unreachable.json()["error"] == "llm_unreachable"

    def _boom(self: OpenAICompatibleProvider, timeout_s: float = 2.0) -> bool:
        raise RuntimeError("dial failed for https://user:pw@secret.example/v1")

    monkeypatch.setattr(OpenAICompatibleProvider, "health", _boom)
    failed = client.post("/api/v1/admin/llm-provider/test", headers=headers, json={})
    assert failed.status_code == 200
    assert failed.json()["ok"] is False
    assert failed.json()["error"] == "RuntimeError"
    assert "secret.example" not in failed.text

    bad = client.post(
        "/api/v1/admin/llm-provider/test",
        headers=headers,
        json={"base_url": "https://u:p@llm.example.com/v1"},
    )
    assert bad.status_code == 422
    bad_style = client.post(
        "/api/v1/admin/llm-provider/test",
        headers=headers,
        json={"api_style": "nope"},
    )
    assert bad_style.status_code == 422

    # Blank base URL → llm_disabled.
    client.delete("/api/v1/admin/llm-provider", headers=headers)
    monkeypatch.setenv("LL_LLM_BASE_URL", "")
    get_settings.cache_clear()
    disabled = client.post("/api/v1/admin/llm-provider/test", headers=headers, json={})
    assert disabled.status_code == 200
    assert disabled.json() == {"ok": False, "error": "llm_disabled", "latency_ms": 0}


def test_config_from_settings_maps_blank_key_to_none() -> None:
    cfg = config_from_settings(_settings(llm_api_key="", llm_base_url="https://x.example/v1"))
    assert cfg.api_key is None
    assert cfg.source == "env"


def test_get_llm_provider_shows_env_when_stored_key_cannot_decrypt(
    client: TestClient, auth_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LL_LLM_BASE_URL", "https://env.example.com/v1")
    monkeypatch.setenv("LL_LLM_MODEL", "env-model")
    monkeypatch.delenv("LL_LLM_API_KEY", raising=False)
    _set_enc_key(monkeypatch, _B64_KEY)
    headers = _admin_headers(client)
    put = client.put(
        "/api/v1/admin/llm-provider",
        headers=headers,
        json=_sample_payload(api_key=_SECRET_KEY),
    )
    assert put.status_code == 200, put.text
    assert put.json()["source"] == "ui"

    # Stored ciphertext no longer decrypts with the active key -> GET mirrors
    # resolve_llm_config fallback to env (matching /system/info).
    rotated_key = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    _set_enc_key(monkeypatch, rotated_key)
    get = client.get("/api/v1/admin/llm-provider", headers=headers)
    assert get.status_code == 200, get.text
    body = get.json()
    assert body["source"] == "env"
    assert body["base_url"] == "https://env.example.com/v1"
    assert body["model"] == "env-model"
    assert body["endpoint_host"] == "env.example.com"
    assert body["api_key_set"] is False
    assert body["api_key_hint"] is None
    assert body["extra_headers_keys"] == []
    assert body["session_id_set"] is False
    assert body["encryption_configured"] is True
    assert _SECRET_KEY not in get.text


def test_llm_complete_never_mode_returns_disabled_without_building(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        _env_file=None,
        extraction_mode="never",
        llm_base_url="https://example.com/v1",
        llm_model="m-test",
    )
    monkeypatch.setattr(llm_tasks, "get_settings", lambda: settings)

    def _fail_build(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("build_provider_from_config must not be called")

    monkeypatch.setattr(llm_tasks, "build_provider_from_config", _fail_build)
    result = llm_tasks.llm_complete.run(system="s", user="u", schema={})
    assert result == {
        "ok": False,
        "model": "m-test",
        "data": None,
        "raw_text": None,
        "latency_ms": 0,
        "error": "llm_disabled",
        "usage": {},
        "attempts": 0,
    }
