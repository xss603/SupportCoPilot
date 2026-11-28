"""Unit tests for Milestone M2 authentication & RBAC primitives.

These tests deliberately avoid the database: they exercise the credential store,
JWT issuing/validation and the API-level 401/403 enforcement matrix only.
"""

from __future__ import annotations

import asyncio
import contextlib
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

import httpx
import jwt as pyjwt
import pytest
from starlette.requests import HTTPConnection

from app.api.deps import _crawl_is_external, _requires_admin
from app.core.auth import (
    build_user_store,
    cookie_secure_flag,
    decode_access_token,
    get_user_store,
)
from app.core.config import settings
from app.main import app

pytestmark = pytest.mark.anyio


async def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    )


async def _login(client: httpx.AsyncClient, username: str, password: str) -> httpx.Response:
    return await client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
    )


def test_credential_store_hashes_passwords_with_bcrypt() -> None:
    store = get_user_store()
    reviewer = store["reviewer"]
    admin = store["admin"]
    assert reviewer.role == "reviewer" and admin.role == "admin"
    assert reviewer.password_hashes and admin.password_hashes
    for record in (reviewer, admin):
        for hashed in record.password_hashes:
            assert isinstance(hashed, bytes)
            assert hashed.startswith(b"$2")
            # The plaintext credential never appears in the stored hash material.
            assert b"reviewer" not in hashed
    # hashes are regenerated with fresh salts on rebuild
    rebuilt = build_user_store()
    assert rebuilt["reviewer"].password_hashes != reviewer.password_hashes


def test_credential_store_honours_environment_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "AUTH_REVIEWER_USERNAME", "qa-bot")
    monkeypatch.setattr(settings, "AUTH_REVIEWER_PASSWORD", "s3cret-review")
    monkeypatch.setattr(settings, "AUTH_REVIEWER_PASSWORD_ALT", None)
    from app.core.auth import authenticate_user, reset_user_store

    reset_user_store()
    try:
        store = get_user_store()
        assert "qa-bot" in store
        assert authenticate_user("qa-bot", "s3cret-review") is not None
        assert authenticate_user("qa-bot", "reviewer") is None
    finally:
        monkeypatch.undo()
        reset_user_store()


async def test_login_returns_jwt_and_httponly_lax_cookie() -> None:
    async with await _client() as client:
        resp = await _login(client, "reviewer", "reviewer")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["token_type"] == "bearer"
        assert body["expires_in"] > 0
        assert body["user"]["role"] == "reviewer"
        assert body["user"]["username"] == "reviewer"
        assert set(body["user"]) >= {"id", "username", "role"}

        token = body["access_token"]
        claims = pyjwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=["HS256"],
            options={"require": ["exp", "sub"]},
        )
        assert claims["role"] == "reviewer"
        assert claims["sub"] == body["user"]["id"]
        assert claims["exp"] > datetime.now(timezone.utc).timestamp()

        cookie_header = resp.headers.get("set-cookie", "")
        assert settings.AUTH_SESSION_COOKIE in cookie_header
        assert "HttpOnly" in cookie_header
        assert "SameSite=lax" in cookie_header or "SameSite=Lax" in cookie_header
        assert "Path=/api/v1" in cookie_header
        assert token in client.cookies.get(settings.AUTH_SESSION_COOKIE)


async def test_login_rejects_bad_credentials_and_unknown_user() -> None:
    async with await _client() as client:
        assert (await _login(client, "reviewer", "definitely-wrong")).status_code == 401
        assert (await _login(client, "nobody", "whatever")).status_code == 401
        assert (await _login(client, "", "")).status_code == 401


async def test_auth_me_accepts_bearer_and_cookie() -> None:
    async with await _client() as client:
        resp = await _login(client, "admin", "admin")
        token = resp.json()["access_token"]
        by_bearer = await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
        )
        assert by_bearer.status_code == 200
        assert by_bearer.json()["role"] == "admin"

    async with await _client() as client:
        await _login(client, "admin", "admin")
        client.headers.pop("Authorization", None)
        by_cookie = await client.get("/api/v1/auth/me")
        assert by_cookie.status_code == 200
        assert by_cookie.json()["username"] == "admin"


async def test_auth_me_rejects_missing_tampered_and_expired_tokens() -> None:
    async with await _client() as client:
        assert (await client.get("/api/v1/auth/me")).status_code == 401

        token = (await _login(client, "reviewer", "reviewer")).json()["access_token"]
        client.cookies.clear()
        tampered = token[:-4] + ("AAAA" if token[-4:] != "AAAA" else "BBBB")
        r_tampered = await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {tampered}"}
        )
        assert r_tampered.status_code == 401

        expired = pyjwt.encode(
            {
                "sub": "usr-reviewer",
                "username": "reviewer",
                "role": "reviewer",
                "exp": int((datetime.now(timezone.utc) - timedelta(minutes=10)).timestamp()),
            },
            settings.JWT_SECRET,
            algorithm="HS256",
        )
        r_expired = await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"}
        )
        assert r_expired.status_code == 401

        r_bad_scheme = await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Basic {token}"}
        )
        assert r_bad_scheme.status_code == 401


async def test_query_param_token_is_never_accepted() -> None:
    async with await _client() as client:
        token = (await _login(client, "reviewer", "reviewer")).json()["access_token"]

    async with await _client() as client:
        for path in ("/api/v1/auth/me", "/api/v1/issues", "/api/v1/stats/events"):
            resp = await client.get(path, params={"token": token})
            assert resp.status_code == 401, f"{path}?token=... must be rejected"


async def test_unauthenticated_protected_routes_return_401() -> None:
    async with await _client() as client:
        for path in (
            "/api/v1/issues",
            "/api/v1/rules",
            "/api/v1/audit-logs",
            "/api/v1/stats",
            "/api/v1/feedback/golden-examples",
            "/api/v1/knowledge/chunks",
            "/api/v1/knowledge/crawl/status",
            "/api/v1/knowledge/drift",
        ):
            assert (await client.get(path)).status_code == 401, path

        for path, body in (
            ("/api/v1/issues/sync", {}),
            ("/api/v1/knowledge/playground", {"query": "Istio"}),
            ("/api/v1/knowledge/crawl", {"source_type": "runbooks"}),
        ):
            assert (await client.post(path, json=body)).status_code == 401, path


async def test_reviewer_gets_403_on_admin_only_routes() -> None:
    async with await _client() as client:
        login = (await _login(client, "reviewer", "reviewer")).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        client.cookies.clear()

        rules = {"auto_pilot_confidence_threshold": 0.85}
        assert (await client.put("/api/v1/rules", json=rules, headers=headers)).status_code == 403
        assert (
            await client.delete(
                "/api/v1/feedback/golden-examples/11111111-1111-1111-1111-111111111111",
                headers=headers,
            )
        ).status_code == 403
        for body in (
            {"source_type": "documentation"},
            {"source_type": "academy"},
            {"source_type": "runbooks", "url": "https://docs.example.com/x"},
        ):
            resp = await client.post("/api/v1/knowledge/crawl", json=body, headers=headers)
            assert resp.status_code == 403, f"external crawl {body} must be 403"


def test_admin_route_matching_covers_full_matrix() -> None:
    assert _requires_admin("PUT", "/api/v1/rules")
    assert _requires_admin("PUT", "/api/v1/rules/")
    assert _requires_admin("DELETE", "/api/v1/feedback/golden-examples/abc")
    assert not _requires_admin("PUT", "/api/v1/feedback/golden-examples/abc")
    assert not _requires_admin("DELETE", "/api/v1/rules")
    assert not _requires_admin("GET", "/api/v1/rules")
    assert not _requires_admin("POST", "/api/v1/issues/1/approve")

    assert _crawl_is_external(b'{"source_type": "documentation"}') is True
    assert _crawl_is_external(b'{"source_type": "academy"}') is True
    assert _crawl_is_external(b'{"source_type": "runbooks", "url": "https://x"}') is True
    assert _crawl_is_external(b'{"source_type": "runbooks"}') is False
    assert _crawl_is_external(b"not-json") is None


def test_cookie_secure_flag_auto_detection() -> None:
    http_local = HTTPConnection(
        {"type": "http", "scheme": "http", "headers": [(b"host", b"localhost:8000")], "path": "/"}
    )
    https_remote = HTTPConnection(
        {
            "type": "http",
            "scheme": "https",
            "headers": [(b"host", b"api.example.com")],
            "path": "/",
        }
    )
    forwarded_https = HTTPConnection(
        {
            "type": "http",
            "scheme": "http",
            "headers": [(b"host", b"localhost:8000"), (b"x-forwarded-proto", b"https")],
            "path": "/",
        }
    )
    assert cookie_secure_flag(http_local) is False
    assert cookie_secure_flag(https_remote) is True
    assert cookie_secure_flag(forwarded_https) is True


def test_decode_access_token_rejects_alg_none_and_garbage() -> None:
    none_token = pyjwt.encode(
        {"sub": "usr-reviewer", "role": "reviewer", "exp": 9999999999},
        key="",
        algorithm="none",
    )
    assert decode_access_token(none_token) is None
    assert decode_access_token("not-a-jwt") is None
    assert decode_access_token(None) is None
    assert decode_access_token("a.b.c") is None


async def test_healthz_and_login_remain_public() -> None:
    async with await _client() as client:
        assert (await client.get("/healthz")).status_code == 200
        resp = await client.post(
            "/api/v1/auth/login",
            json={"username": "reviewer", "password": "reviewer", "extra": "ignored"},
        )
        assert resp.status_code == 200


async def test_sse_endpoint_requires_auth_and_streams_authenticated_events() -> None:
    """GET /stats/events is 401 anonymously and streams SSE for a valid cookie/JWT.

    httpx's ASGITransport buffers whole responses (so it cannot represent an
    infinite SSE stream); we therefore drive the ASGI app directly and stop after
    the first server-sent event.
    """
    async with await _client() as client:
        anon = await client.get("/api/v1/stats/events")
        assert anon.status_code == 401
        login = (await _login(client, "reviewer", "reviewer")).json()

    async def _receive() -> Dict[str, Any]:
        if not getattr(_receive, "sent", False):
            _receive.sent = True  # type: ignore[attr-defined]
            return {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.Event().wait()  # keep the stream open until we cancel
        return {"type": "http.disconnect"}

    messages: list = []

    async def _send(message: Dict[str, Any]) -> None:
        messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/v1/stats/events",
        "raw_path": b"/api/v1/stats/events",
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"testserver"),
            (b"authorization", f"Bearer {login['access_token']}".encode()),
            (b"accept", b"text/event-stream"),
        ],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }

    task = asyncio.create_task(app(scope, _receive, _send))
    try:
        async with asyncio.timeout(5):
            while not any(m.get("body", b"").strip() for m in messages if m["type"] == "http.response.body"):
                await asyncio.sleep(0.05)
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task

    start = next(m for m in messages if m["type"] == "http.response.start")
    headers = {k.lower(): v for k, v in start["headers"]}
    assert start["status"] == 200
    assert b"text/event-stream" in headers[b"content-type"]
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    assert b"event:" in body or b"data:" in body
