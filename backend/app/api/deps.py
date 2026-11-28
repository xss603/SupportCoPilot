"""FastAPI authentication dependencies and the central RBAC enforcement layer.

The permission matrix in ``docs/THREAT_MODEL.md`` (T5) is enforced here in one
place so no router can accidentally stay public:

* ``/healthz``, ``POST /api/v1/auth/login`` and ``POST /api/v1/webhooks/gitlab``
  are the only public entries (the webhook keeps its own constant-time secret).
* Every other ``/api/v1`` route requires a valid JWT (401 otherwise) supplied
  via ``Authorization: Bearer`` **or** the HttpOnly session cookie. ``?token=``
  is explicitly not consulted.
* Reviewer is the baseline role; admin-only mutations are matched by route and,
  for ``POST /knowledge/crawl``, by inspecting ``source_type``/``url`` so local
  runbook re-indexing stays available to reviewers.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from app.core.auth import (
    AuthPrincipal,
    decode_access_token,
    resolve_principal,
)
from app.db.session import engine as db_engine
from app.schemas.common import UserRole

_API_PREFIX = "/api/v1"

# Exact paths (method-agnostic) that never require a platform JWT.
_PUBLIC_PATHS = frozenset(
    {
        "/healthz",
        "/api/v1/auth/login",
        "/api/v1/webhooks/gitlab",
    }
)

# (HTTP method, path regex) combinations that require the admin role.
_ADMIN_ONLY_ROUTES: Tuple[Tuple[str, "re.Pattern[str]"], ...] = (
    ("PUT", re.compile(r"^/api/v1/rules/?$")),
    ("DELETE", re.compile(r"^/api/v1/feedback/golden-examples/[^/]+/?$")),
)

# Source types that trigger an SSRF-guarded external crawl (admin only).
_EXTERNAL_CRAWL_SOURCE_TYPES = frozenset({"documentation", "academy"})


# Registers the HTTPBearer security scheme in the generated OpenAPI document.
bearer_scheme = HTTPBearer(auto_error=False)


def _normalize_path(path: str) -> str:
    return path.rstrip("/") or "/"


def _is_public(path: str) -> bool:
    normalized = _normalize_path(path)
    if normalized in _PUBLIC_PATHS or path in _PUBLIC_PATHS:
        return True
    # Everything outside the versioned API (health/docs/openapi) is not an
    # application endpoint and is left to FastAPI / the docs middleware.
    return not (path == _API_PREFIX or path.startswith(_API_PREFIX + "/"))


def _requires_admin(method: str, path: str) -> bool:
    normalized = _normalize_path(path)
    for route_method, pattern in _ADMIN_ONLY_ROUTES:
        if method == route_method and pattern.match(normalized):
            return True
    return False


def _unauthorized_response() -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={"detail": "Not authenticated"},
        headers={"WWW-Authenticate": "Bearer"},
    )


def _forbidden_response() -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_403_FORBIDDEN,
        content={"detail": "Insufficient permissions"},
    )


_engine_loop: Optional[asyncio.AbstractEventLoop] = None


async def ensure_engine_matches_running_loop() -> None:
    """Recycle the SQLAlchemy pool when the process switches event loops.

    Test harnesses (and some ASGI servers) may run each request/task on a new
    event loop while the module-level engine keeps pooled asyncpg connections
    bound to the previous loop. Disposing the old pool whenever the loop changes
    keeps request handling deterministic without changing production behaviour
    (uvicorn runs a single long-lived loop, so no disposal ever happens there).
    """
    global _engine_loop
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:  # no loop -> nothing to reconcile
        return
    if _engine_loop is loop:
        return
    if _engine_loop is not None:
        try:
            await db_engine.dispose()
        except Exception:
            # Old connections may already belong to a closed loop; the pool has
            # been replaced by dispose() regardless, so continue fail-safe.
            pass
    _engine_loop = loop


def _parse_json_body(body: bytes) -> Optional[Dict[str, Any]]:
    if not body:
        return None
    try:
        parsed = json.loads(body)
    except (ValueError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _crawl_is_external(body: bytes) -> Optional[bool]:
    """Return True/False for a well-formed crawl body, None when unparseable."""
    payload = _parse_json_body(body)
    if payload is None:
        return None
    source_type = str(payload.get("source_type") or "").strip().lower()
    url = payload.get("url")
    return source_type in _EXTERNAL_CRAWL_SOURCE_TYPES or bool(url)


async def _read_request_body(receive: Receive) -> bytes:
    chunks: List[bytes] = []
    while True:
        message = await receive()
        if message["type"] != "http.request":
            break
        chunks.append(message.get("body", b""))
        if not message.get("more_body", False):
            break
    return b"".join(chunks)


def _replay_receive(body: bytes) -> Receive:
    """Rebuild a receive channel so the downstream app can read the buffered body."""
    sent = False

    async def receive() -> Dict[str, Any]:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    return receive


class AuthEnforcementMiddleware:
    """Pure-ASGI RBAC gate applied to every ``/api/v1`` request.

    Implemented as middleware (rather than per-router dependencies) so the
    401/403 policy is fail-closed for routes added later and always runs before
    path/body validation. The external-crawl branch buffers the request body and
    replays it downstream.
    """

    def __init__(self, app: Callable[..., Awaitable[Any]]) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "/")
        method = str(scope.get("method", "GET")).upper()

        if method == "OPTIONS" or _is_public(path):
            await self.app(scope, receive, send)
            return

        await ensure_engine_matches_running_loop()

        connection = _connection_from_scope(scope)
        principal = resolve_principal(connection)
        if principal is None:
            await _unauthorized_response()(scope, receive, send)
            return

        if _requires_admin(method, path):
            if principal.role != "admin":
                await _forbidden_response()(scope, receive, send)
                return

        if method == "POST" and _normalize_path(path) == "/api/v1/knowledge/crawl":
            # Only buffer when a non-admin could otherwise reach an external crawl.
            if principal.role != "admin":
                body = await _read_request_body(receive)
                receive = _replay_receive(body)
                is_external = _crawl_is_external(body)
                if is_external:
                    await _forbidden_response()(scope, receive, send)
                    return
            state = scope.setdefault("state", {})
            state["user"] = principal
            await self.app(scope, receive, send)
            return

        scope.setdefault("state", {})["user"] = principal
        await self.app(scope, receive, send)


def _connection_from_scope(scope: Scope):
    from starlette.requests import HTTPConnection

    return HTTPConnection(scope)


async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> AuthPrincipal:
    """Resolve the authenticated principal (401 when missing/invalid)."""
    principal = getattr(request.state, "user", None)
    if isinstance(principal, AuthPrincipal):
        return principal
    token = credentials.credentials if credentials is not None else None
    principal = decode_access_token(token)
    if principal is None:
        principal = resolve_principal(request)
    if principal is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    request.state.user = principal
    return principal


async def require_reviewer(user: AuthPrincipal = Depends(get_current_user)) -> AuthPrincipal:
    """Baseline authenticated role — both reviewer and admin pass."""
    return user


def require_role(*roles: UserRole) -> Callable[..., Awaitable[AuthPrincipal]]:
    """Dependency factory: 403 unless the caller holds one of ``roles``."""
    allowed = set(roles)

    async def dependency(user: AuthPrincipal = Depends(get_current_user)) -> AuthPrincipal:
        if user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            )
        return user

    return dependency


require_admin = require_role("admin")

__all__ = [
    "AuthEnforcementMiddleware",
    "get_current_user",
    "require_admin",
    "require_reviewer",
    "require_role",
]
