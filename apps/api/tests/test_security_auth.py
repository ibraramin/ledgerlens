"""Plan 6 security suite: auth matrix, JWT lifecycle, API tokens, docs gate."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from ledgerlens.config import get_settings
from ledgerlens.db import get_sessionmaker
from ledgerlens.models import ApiToken, User
from ledgerlens.security.passwords import hash_password, verify_password
from ledgerlens.security.seed import seed_admin
from ledgerlens.security.tokens import claim_refresh_jti


@pytest.fixture
def auth_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("LL_AUTH_DISABLED", "false")
    monkeypatch.setenv("LL_JWT_SECRET", "unit-test-secret-0123456789abcdef")
    monkeypatch.setenv("LL_RATE_LIMIT_DISABLED", "true")
    get_settings.cache_clear()
    try:
        yield
    finally:
        get_settings.cache_clear()


def _create_user(
    email: str = "admin@ledgerlens.local",
    password: str = "correct horse battery staple",
    *,
    role: str = "admin",
    active: bool = True,
) -> uuid.UUID:
    with get_sessionmaker()() as session:
        user = User(
            email=email,
            password_hash=hash_password(password),
            display_name="Test Admin",
            role=role,
            is_active=active,
        )
        session.add(user)
        session.commit()
        return user.id


def _login(
    client: TestClient,
    email: str = "admin@ledgerlens.local",
    password: str = "correct horse battery staple",
) -> dict[str, Any]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_argon2id_password_hashing() -> None:
    digest = hash_password("s3cret-pass")
    assert digest.startswith("$argon2id$")
    assert verify_password(digest, "s3cret-pass") is True
    assert verify_password(digest, "wrong") is False
    assert verify_password("not-a-hash", "s3cret-pass") is False


def test_unauthenticated_matrix_is_401_envelope(client: TestClient, auth_on: None) -> None:
    doc_id = uuid.uuid4()
    job_id = uuid.uuid4()
    requests: list[tuple[str, str, dict[str, Any]]] = [
        ("GET", "/api/v1/documents", {}),
        ("GET", f"/api/v1/documents/{doc_id}", {}),
        ("GET", f"/api/v1/documents/{doc_id}/status", {}),
        ("GET", f"/api/v1/documents/{doc_id}/pages", {}),
        ("GET", f"/api/v1/documents/{doc_id}/text", {}),
        ("GET", f"/api/v1/documents/{doc_id}/file", {}),
        ("GET", f"/api/v1/documents/{doc_id}/pages/1/image", {}),
        ("GET", f"/api/v1/documents/{doc_id}/history", {}),
        ("DELETE", f"/api/v1/documents/{doc_id}", {}),
        ("POST", "/api/v1/documents", {}),
        ("GET", "/api/v1/search?q=invoice", {}),
        ("GET", "/api/v1/reconciliations", {}),
        ("POST", "/api/v1/reconciliations/auto", {}),
        ("POST", "/api/v1/export", {"json": {"format": "csv", "filters": {}}}),
        ("GET", "/api/v1/jobs", {}),
        ("GET", f"/api/v1/jobs/{job_id}", {}),
        ("POST", "/api/v1/jobs/reprocess-failed", {}),
        ("GET", "/api/v1/stats/overview", {}),
        ("GET", "/api/v1/stats/timeseries?days=7", {}),
        ("GET", "/api/v1/events/stream", {}),
        ("GET", "/api/v1/tokens", {}),
        ("POST", "/api/v1/tokens", {"json": {"name": "nope"}}),
        ("DELETE", f"/api/v1/tokens/{uuid.uuid4()}", {}),
        ("GET", "/api/v1/auth/me", {}),
        ("POST", "/api/v1/auth/logout", {"json": {}}),
        ("GET", "/metrics", {}),
        ("GET", "/docs", {}),
        ("GET", "/openapi.json", {}),
    ]
    for method, path, kwargs in requests:
        response = client.request(method, path, **kwargs)
        assert response.status_code == 401, (method, path, response.status_code, response.text)
        body = response.json()
        assert body["error"]["code"] == "UNAUTHENTICATED", (method, path, body)
        assert body["error"]["request_id"]
        assert response.headers.get("www-authenticate") == "Bearer"
        assert "Traceback" not in response.text


def test_public_endpoints_stay_open_when_auth_enabled(client: TestClient, auth_on: None) -> None:
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    info = client.get("/api/v1/system/info")
    assert info.status_code == 200, info.text
    assert info.json()["auth"]["enabled"] is True
    # Explicit invalid token on a public endpoint is ignored (no data exposure).
    assert client.get("/health", headers=_bearer("garbage")).status_code == 200
    # Login endpoint answers with credential errors, not the auth gate.
    bad = client.post("/api/v1/auth/login", json={"email": "nobody@x.test", "password": "x"})
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "INVALID_CREDENTIALS"


def test_login_me_and_invalid_credentials(client: TestClient, auth_on: None) -> None:
    user_id = _create_user()
    pair = _login(client)
    assert pair["token_type"] == "bearer"
    assert pair["expires_in"] == get_settings().access_token_ttl_s
    assert pair["refresh_expires_in"] == get_settings().refresh_token_ttl_s
    assert pair["user"] == {
        "id": str(user_id),
        "email": "admin@ledgerlens.local",
        "display_name": "Test Admin",
        "role": "admin",
    }
    me = client.get("/api/v1/auth/me", headers=_bearer(pair["access_token"]))
    assert me.status_code == 200, me.text
    assert me.json()["email"] == "admin@ledgerlens.local"
    # Data endpoints accept the JWT.
    assert client.get("/api/v1/documents", headers=_bearer(pair["access_token"])).status_code == 200

    wrong = client.post(
        "/api/v1/auth/login", json={"email": "admin@ledgerlens.local", "password": "wrong"}
    )
    assert wrong.status_code == 401
    assert wrong.json()["error"]["code"] == "INVALID_CREDENTIALS"
    # Email is case-insensitive and trimmed.
    again = client.post(
        "/api/v1/auth/login",
        json={"email": "  ADMIN@ledgerlens.local ", "password": "correct horse battery staple"},
    )
    assert again.status_code == 200


def test_inactive_user_and_bad_tokens_rejected(client: TestClient, auth_on: None) -> None:
    _create_user(email="inactive@ledgerlens.local", password="pw-inactive", active=False)
    response = client.post(
        "/api/v1/auth/login", json={"email": "inactive@ledgerlens.local", "password": "pw-inactive"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"
    for token in ("not-a-jwt", "a.b.c", "ll_deadbeef_secret"):
        blocked = client.get("/api/v1/documents", headers=_bearer(token))
        assert blocked.status_code == 401
        assert blocked.json()["error"]["code"] == "UNAUTHENTICATED"


def test_refresh_rotation_and_reuse_rejected(client: TestClient, auth_on: None) -> None:
    _create_user()
    pair = _login(client)
    refreshed = client.post("/api/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    assert refreshed.status_code == 200, refreshed.text
    new_pair = refreshed.json()
    assert new_pair["refresh_token"] != pair["refresh_token"]
    assert new_pair["access_token"] != pair["access_token"]
    # Replaying the rotated refresh token must fail.
    replay = client.post("/api/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "INVALID_TOKEN"
    # The new access token works; an access token cannot be used as a refresh token.
    me_after = client.get("/api/v1/auth/me", headers=_bearer(new_pair["access_token"]))
    assert me_after.status_code == 200
    as_refresh = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": new_pair["access_token"]}
    )
    assert as_refresh.status_code == 401


def test_logout_revokes_access_and_refresh(client: TestClient, auth_on: None) -> None:
    _create_user()
    pair = _login(client)
    out = client.post(
        "/api/v1/auth/logout",
        headers=_bearer(pair["access_token"]),
        json={"refresh_token": pair["refresh_token"]},
    )
    assert out.status_code == 204, out.text
    assert client.get("/api/v1/auth/me", headers=_bearer(pair["access_token"])).status_code == 401
    refresh_after = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]}
    )
    assert refresh_after.status_code == 401
    # A fresh login still works.
    fresh = _login(client)
    fresh_me = client.get("/api/v1/auth/me", headers=_bearer(fresh["access_token"]))
    assert fresh_me.status_code == 200


def test_api_token_lifecycle_and_hashing(client: TestClient, auth_on: None) -> None:
    user_id = _create_user()
    pair = _login(client)
    headers = _bearer(pair["access_token"])

    created = client.post("/api/v1/tokens", headers=headers, json={"name": "CI import"})
    assert created.status_code == 201, created.text
    token_body = created.json()
    plaintext = token_body["token"]
    assert plaintext.startswith("ll_")
    assert token_body["prefix"] == plaintext[: len(token_body["prefix"])]
    assert token_body["scopes"] == ["read", "write"]
    assert token_body["name"] == "CI import"

    with get_sessionmaker()() as session:
        row = session.scalars(select(ApiToken).where(ApiToken.user_id == user_id)).one()
        assert row.token_hash == hashlib.sha256(plaintext.encode()).hexdigest()
        assert plaintext not in row.token_hash
        assert row.prefix == token_body["prefix"]
        assert row.token_hash != plaintext

    listing = client.get("/api/v1/tokens", headers=headers)
    assert listing.status_code == 200
    listed = listing.json()["tokens"]
    assert len(listed) == 1
    assert "token" not in listed[0]
    assert "token_hash" not in listed[0]
    assert listed[0]["prefix"] == token_body["prefix"]

    # The plaintext token authenticates data endpoints.
    token_headers = _bearer(plaintext)
    docs = client.get("/api/v1/documents", headers=token_headers)
    assert docs.status_code == 200, docs.text
    me = client.get("/api/v1/auth/me", headers=token_headers)
    assert me.status_code == 200
    assert me.json()["email"] == "admin@ledgerlens.local"
    with get_sessionmaker()() as session:
        row = session.scalars(select(ApiToken).where(ApiToken.user_id == user_id)).one()
        assert row.last_used_at is not None

    # Revoke → token immediately stops working; revoke is idempotent; unknown id is 404.
    token_id = token_body["id"]
    assert client.delete(f"/api/v1/tokens/{token_id}", headers=headers).status_code == 204
    assert client.get("/api/v1/documents", headers=token_headers).status_code == 401
    assert client.delete(f"/api/v1/tokens/{token_id}", headers=headers).status_code == 204
    missing = client.delete(f"/api/v1/tokens/{uuid.uuid4()}", headers=headers)
    assert missing.status_code == 404
    listed_after = client.get("/api/v1/tokens", headers=headers).json()["tokens"]
    assert listed_after[0]["revoked_at"] is not None


def test_api_token_validation_expiry_and_ownership(client: TestClient, auth_on: None) -> None:
    _create_user()
    other_id = _create_user(email="other@ledgerlens.local", role="user")
    pair = _login(client)
    headers = _bearer(pair["access_token"])

    # Blank name and unknown scope are rejected.
    assert client.post("/api/v1/tokens", headers=headers, json={"name": "   "}).status_code == 422
    bad_scope = client.post(
        "/api/v1/tokens", headers=headers, json={"name": "x", "scopes": ["root"]}
    )
    assert bad_scope.status_code == 422
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    expired_req = client.post(
        "/api/v1/tokens", headers=headers, json={"name": "x", "expires_at": past}
    )
    assert expired_req.status_code == 422

    # Expired token row is refused even though the hash matches.
    created = client.post("/api/v1/tokens", headers=headers, json={"name": "short"}).json()
    with get_sessionmaker()() as session:
        row = session.get(ApiToken, uuid.UUID(created["id"]))
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()
    assert client.get("/api/v1/documents", headers=_bearer(created["token"])).status_code == 401

    # Another user's token cannot be listed or revoked.
    other_token = ApiToken(
        user_id=other_id,
        name="other",
        prefix="ll_other",
        token_hash=hashlib.sha256(b"other-secret").hexdigest(),
        scopes=["read"],
    )
    with get_sessionmaker()() as session:
        session.add(other_token)
        session.commit()
        other_token_id = other_token.id
    assert client.delete(f"/api/v1/tokens/{other_token_id}", headers=headers).status_code == 404
    visible = client.get("/api/v1/tokens", headers=headers).json()["tokens"]
    assert all(item["id"] != str(other_token_id) for item in visible)


def test_auth_disabled_bypass_allows_anonymous(client: TestClient) -> None:
    # Default test settings: LL_AUTH_DISABLED=true in conftest.
    assert client.get("/api/v1/documents").status_code == 200
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "anonymous@ledgerlens.local"
    info = client.get("/api/v1/system/info")
    assert info.json()["auth"] == {
        "enabled": False,
        "note": "auth disabled by LL_AUTH_DISABLED",
    }


def test_refresh_claim_is_atomic_single_use() -> None:
    from datetime import UTC, datetime, timedelta

    jti = uuid.uuid4().hex
    expires = datetime.now(UTC) + timedelta(minutes=5)
    assert claim_refresh_jti(jti, expires) is True  # first use claims the jti
    assert claim_refresh_jti(jti, expires) is False  # concurrent/second use is rejected
    assert claim_refresh_jti(uuid.uuid4().hex, datetime.now(UTC) - timedelta(seconds=1)) is False


def test_seed_admin_rotates_password_and_restores_role(
    client: TestClient, auth_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LL_ADMIN_EMAIL", "root@ledgerlens.local")
    monkeypatch.setenv("LL_ADMIN_PASSWORD", "first-admin-pass")
    get_settings.cache_clear()
    assert seed_admin() is True
    assert seed_admin() is False  # idempotent
    first = client.post(
        "/api/v1/auth/login",
        json={"email": "root@ledgerlens.local", "password": "first-admin-pass"},
    )
    assert first.status_code == 200, first.text

    # Simulate an existing account that was demoted/deactivated, then rotate the env password.
    with get_sessionmaker()() as session:
        user = session.scalars(select(User).where(User.email == "root@ledgerlens.local")).one()
        user.role = "user"
        user.is_active = False
        session.commit()
    monkeypatch.setenv("LL_ADMIN_PASSWORD", "second-admin-pass-rotated")
    get_settings.cache_clear()
    assert seed_admin() is False
    with get_sessionmaker()() as session:
        user = session.scalars(select(User).where(User.email == "root@ledgerlens.local")).one()
        assert user.role == "admin" and user.is_active is True
        assert verify_password(user.password_hash, "second-admin-pass-rotated") is True
        assert verify_password(user.password_hash, "first-admin-pass") is False
    old = client.post(
        "/api/v1/auth/login",
        json={"email": "root@ledgerlens.local", "password": "first-admin-pass"},
    )
    assert old.status_code == 401
    new = client.post(
        "/api/v1/auth/login",
        json={"email": "root@ledgerlens.local", "password": "second-admin-pass-rotated"},
    )
    assert new.status_code == 200, new.text


def test_admin_stats_requires_admin_role(client: TestClient, auth_on: None) -> None:
    _create_user(email="root@ledgerlens.local", password="admin-pass-123", role="admin")
    _create_user(email="analyst@ledgerlens.local", password="user-pass-123", role="user")
    admin = _login(client, "root@ledgerlens.local", "admin-pass-123")
    analyst = _login(client, "analyst@ledgerlens.local", "user-pass-123")
    ok = client.get("/api/v1/admin/stats", headers=_bearer(admin["access_token"]))
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["users"] == 2
    assert body["api_tokens"] == 0
    assert isinstance(body["documents_by_status"], dict)
    assert isinstance(body["jobs_by_status"], dict)
    forbidden = client.get("/api/v1/admin/stats", headers=_bearer(analyst["access_token"]))
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "FORBIDDEN"
    assert client.get("/api/v1/admin/stats").status_code == 401


def test_api_token_scopes_are_enforced(client: TestClient, auth_on: None) -> None:
    _create_user()
    pair = _login(client)
    session_headers = _bearer(pair["access_token"])

    read_created = client.post(
        "/api/v1/tokens",
        headers=session_headers,
        json={"name": "read only", "scopes": ["read"]},
    )
    assert read_created.status_code == 201, read_created.text
    read_headers = _bearer(read_created.json()["token"])
    assert client.get("/api/v1/documents", headers=read_headers).status_code == 200
    assert client.get("/api/v1/admin/stats", headers=read_headers).status_code == 200
    denied_write = client.post(
        "/api/v1/documents",
        headers=read_headers,
        files=[("files", ("x.pdf", b"%PDF-1.4", "application/pdf"))],
    )
    assert denied_write.status_code == 403
    assert denied_write.json()["error"]["code"] == "FORBIDDEN"
    assert "write" in denied_write.json()["error"]["message"]
    revoke_attempt = client.delete(
        f"/api/v1/tokens/{read_created.json()['id']}", headers=read_headers
    )
    assert revoke_attempt.status_code == 403

    write_created = client.post(
        "/api/v1/tokens",
        headers=session_headers,
        json={"name": "write only", "scopes": ["write"]},
    )
    assert write_created.status_code == 201
    write_headers = _bearer(write_created.json()["token"])
    denied_read = client.get("/api/v1/documents", headers=write_headers)
    assert denied_read.status_code == 403
    assert "read" in denied_read.json()["error"]["message"]
    # API tokens can never manage tokens (prevents read-scope escalation to full access).
    denied_mint = client.post(
        "/api/v1/tokens",
        headers=write_headers,
        json={"name": "escalate", "scopes": ["read", "write"]},
    )
    assert denied_mint.status_code == 403
    assert client.get("/api/v1/tokens", headers=write_headers).status_code == 403
