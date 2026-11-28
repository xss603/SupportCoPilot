"""Shared opaque-box integration helpers for E2E-M3 (Tiers 1-3).

Strictly avoids importing internal business logic to mock/patch it, avoids
hardcoding absolute workspace paths, and avoids unavailable dependencies
(jsonschema, numpy, tests.eval).
"""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

import httpx
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"


def get_live_backend_url() -> Optional[str]:
    url = os.getenv("API_BASE_URL") or os.getenv("TEST_BACKEND_URL")
    return url.rstrip("/") if url else None


def load_openapi_spec() -> Dict[str, Any]:
    return json.loads((DOCS_DIR / "openapi.json").read_text(encoding="utf-8"))


def load_threat_model() -> str:
    return (DOCS_DIR / "THREAT_MODEL.md").read_text(encoding="utf-8")


def load_ts_types() -> str:
    return (FRONTEND_DIR / "src" / "types.ts").read_text(encoding="utf-8")


def load_ts_api() -> str:
    return (FRONTEND_DIR / "src" / "api.ts").read_text(encoding="utf-8")


def load_compose_yaml() -> Dict[str, Any]:
    return yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))


def load_backend_dockerfile() -> str:
    return (BACKEND_DIR / "Dockerfile").read_text(encoding="utf-8")


def load_frontend_dockerfile() -> str:
    return (FRONTEND_DIR / "Dockerfile").read_text(encoding="utf-8")


def load_gitignore() -> str:
    return (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")


def load_requirements_txt() -> List[str]:
    raw = (BACKEND_DIR / "requirements.txt").read_text(encoding="utf-8")
    return [
        line.strip()
        for line in raw.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def sync_backend_settings_with_mock_env(mock_env: Dict[str, str]) -> None:
    """Synchronize the in-process FastAPI settings & endpoint URLs with mock_env."""
    from app.core.config import settings

    settings.GITLAB_URL = mock_env["GITLAB_URL"]
    settings.GITLAB_READ_TOKEN = mock_env["GITLAB_READ_TOKEN"]
    settings.GITLAB_WRITE_TOKEN = mock_env["GITLAB_WRITE_TOKEN"]
    settings.GITLAB_PRIVATE_TOKEN = mock_env["GITLAB_PRIVATE_TOKEN"]
    settings.GITLAB_WEBHOOK_SECRET = mock_env["GITLAB_WEBHOOK_SECRET"]
    settings.GITLAB_BOT_USERNAME = mock_env["GITLAB_BOT_USERNAME"]
    settings.GITLAB_DEFAULT_PROJECT_ID = mock_env["GITLAB_DEFAULT_PROJECT_ID"]
    settings.LLM_BASE_URL = mock_env["LLM_BASE_URL"]
    settings.LLM_API_KEY = mock_env["LLM_API_KEY"]
    settings.EMBEDDING_BASE_URL = mock_env["LLM_BASE_URL"]
    settings.EMBEDDING_API_KEY = mock_env["LLM_API_KEY"]
    settings.DOCS_BASE_URL = mock_env["DOCS_BASE_URL"]
    settings.ACADEMY_BASE_URL = mock_env["ACADEMY_BASE_URL"]
    settings.CRAWLER_ALLOWED_DOMAINS = [
        d.strip()
        for d in mock_env["CRAWLER_ALLOWED_DOMAINS"].split(",")
        if d.strip()
    ]
    settings.SLACK_WEBHOOK_URL = mock_env["SLACK_WEBHOOK_URL"]
    settings.MATTERMOST_WEBHOOK_URL = mock_env["MATTERMOST_WEBHOOK_URL"]

    # Sync already-instantiated endpoint clients if they cache URLs in __init__
    try:
        from app.gitlab import client as gitlab_mod

        gm = getattr(gitlab_mod, "gitlab_manager", None)
        if gm is not None:
            for attr in ("url", "gitlab_url"):
                if hasattr(gm, attr):
                    setattr(gm, attr, mock_env["GITLAB_URL"])
            if hasattr(gm, "gl"):
                gm.gl = None
            if hasattr(gm, "read_gl"):
                gm.read_gl = None
            if hasattr(gm, "write_gl"):
                gm.write_gl = None
    except Exception:
        pass

    try:
        from app.services import llm_client as llm_mod

        lc = getattr(llm_mod, "llm_client", None)
        if lc is not None:
            if hasattr(lc, "base_url"):
                lc.base_url = mock_env["LLM_BASE_URL"]
            if hasattr(lc, "api_key"):
                lc.api_key = mock_env["LLM_API_KEY"]
            if hasattr(lc, "client") and lc.client is not None:
                import openai

                lc.client = openai.AsyncOpenAI(
                    api_key=mock_env["LLM_API_KEY"],
                    base_url=mock_env["LLM_BASE_URL"],
                    timeout=settings.LLM_TIMEOUT_SECONDS,
                )
    except Exception:
        pass

    try:
        from app.rag import embeddings as emb_mod

        es = getattr(emb_mod, "embedding_service", None)
        if es is not None:
            if hasattr(es, "base_url"):
                es.base_url = mock_env["LLM_BASE_URL"]
            if hasattr(es, "api_key"):
                es.api_key = mock_env["LLM_API_KEY"]
            if hasattr(es, "client") and es.client is not None:
                import openai

                es.client = openai.AsyncOpenAI(
                    api_key=mock_env["LLM_API_KEY"],
                    base_url=mock_env["LLM_BASE_URL"],
                    timeout=30.0,
                )
    except Exception:
        pass


async def ensure_async_db_loop() -> None:
    """Dispose stale SQLAlchemy pool connections if the pytest event loop changed."""
    try:
        from app.api.deps import ensure_engine_matches_running_loop

        await ensure_engine_matches_running_loop()
    except ImportError:
        pass


@asynccontextmanager
async def open_backend_client(
    mock_env: Optional[Dict[str, str]] = None,
) -> AsyncIterator[httpx.AsyncClient]:
    """Yield an AsyncClient targeting live API_BASE_URL or in-process ASGI app."""
    live_url = get_live_backend_url()
    if live_url:
        async with httpx.AsyncClient(base_url=live_url, timeout=20.0) as client:
            yield client
        return

    if mock_env is not None:
        sync_backend_settings_with_mock_env(mock_env)

    await ensure_async_db_loop()
    from app.main import app

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        timeout=20.0,
    ) as client:
        yield client


def get_credentials_for_role(role: str) -> Tuple[str, str]:
    if role == "admin":
        return (
            os.getenv("TEST_ADMIN_USERNAME", "admin"),
            os.getenv("TEST_ADMIN_PASSWORD", "admin"),
        )
    return (
        os.getenv("TEST_REVIEWER_USERNAME", "reviewer"),
        os.getenv("TEST_REVIEWER_PASSWORD", "reviewer"),
    )


async def login_user(
    client: httpx.AsyncClient,
    role: str = "reviewer",
    *,
    use_cookie_only: bool = False,
) -> Tuple[str, Dict[str, str], Dict[str, Any]]:
    """Authenticate via POST /api/v1/auth/login and return (token, headers, payload)."""
    username, password = get_credentials_for_role(role)
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
    )
    assert resp.status_code == 200, f"Login failed for {role}: {resp.status_code} {resp.text}"
    data = resp.json()
    token = data.get("access_token")
    assert token, f"Missing access_token in login response: {data}"
    assert data.get("user", {}).get("role") == role, (
        f"Expected role={role}, got {data.get('user')}"
    )
    headers = {} if use_cookie_only else {"Authorization": f"Bearer {token}"}
    return token, headers, data


async def emit_signed_webhook(
    gitlab_client: httpx.Client,
    backend_client: httpx.AsyncClient,
    *,
    secret: str = "mock-webhook-secret-xyz",
    kind: str = "issue",
    project_id: int = 101,
    issue_iid: Optional[int] = None,
    action: str = "open",
    title: Optional[str] = None,
    description: Optional[str] = None,
    note_body: Optional[str] = None,
    author_username: Optional[str] = None,
    labels: Optional[List[str]] = None,
    event_uuid: Optional[str] = None,
    upsert_in_store: Optional[bool] = None,
) -> Tuple[Dict[str, Any], httpx.Response]:
    """Generate a signed GitLab webhook via mock_gitlab (deliver=False) and POST to backend."""
    # Guard against clobbering seeded issues on update/close/reopen when title is omitted.
    if upsert_in_store is None:
        upsert_in_store = not (
            kind == "issue" and action in ("update", "close", "reopen") and title is None
        )

    req_body: Dict[str, Any] = {
        "kind": kind,
        "target_url": "http://testserver/api/v1/webhooks/gitlab",
        "secret": secret,
        "project_id": project_id,
        "action": action,
        "upsert_in_store": upsert_in_store,
        "deliver": False,
    }
    if issue_iid is not None:
        req_body["issue_iid"] = issue_iid
    if title is not None:
        req_body["title"] = title
    if description is not None:
        req_body["description"] = description
    if note_body is not None:
        req_body["note_body"] = note_body
    if author_username is not None:
        req_body["author_username"] = author_username
    if labels is not None:
        req_body["labels"] = labels
    if event_uuid is not None:
        req_body["event_uuid"] = event_uuid

    emit_resp = gitlab_client.post("/_control/emit-webhook", json=req_body)
    emit_resp.raise_for_status()
    emit_data = emit_resp.json()

    headers = {
        "X-Gitlab-Token": emit_data["headers"]["X-Gitlab-Token"],
        "X-Gitlab-Event": emit_data["headers"]["X-Gitlab-Event"],
        "X-Gitlab-Event-UUID": emit_data["headers"]["X-Gitlab-Event-UUID"],
        "Content-Type": "application/json",
    }
    raw_bytes = json.dumps(emit_data["payload"]).encode("utf-8")
    webhook_resp = await backend_client.post(
        "/api/v1/webhooks/gitlab",
        content=raw_bytes,
        headers=headers,
    )
    return emit_data, webhook_resp


def set_llm_mode(
    llm_client: httpx.Client,
    mode: str,
    docs_base_url: Optional[str] = None,
) -> Dict[str, Any]:
    body: Dict[str, Any] = {"mode": mode}
    if docs_base_url is not None:
        body["docs_base_url"] = docs_base_url
    resp = llm_client.post("/_control/set-mode", json=body)
    resp.raise_for_status()
    return resp.json()


def get_llm_requests(llm_client: httpx.Client) -> List[Dict[str, Any]]:
    resp = llm_client.get("/_control/requests")
    resp.raise_for_status()
    return resp.json().get("requests", [])


def get_gitlab_state(gitlab_client: httpx.Client) -> Dict[str, Any]:
    resp = gitlab_client.get("/_control/state")
    resp.raise_for_status()
    return resp.json()


def get_slack_alerts(slack_client: httpx.Client) -> Dict[str, Any]:
    resp = slack_client.get("/_alerts")
    resp.raise_for_status()
    return resp.json()


async def wait_for_issue_triaged(
    backend_client: httpx.AsyncClient,
    headers: Dict[str, str],
    issue_id: str,
    timeout_s: float = 5.0,
) -> Dict[str, Any]:
    """Poll issue detail until triage is populated, or invoke in-process worker task if needed."""
    deadline = asyncio.get_event_loop().time() + timeout_s
    last_detail: Dict[str, Any] = {}
    while asyncio.get_event_loop().time() < deadline:
        resp = await backend_client.get(f"/api/v1/issues/{issue_id}", headers=headers)
        assert resp.status_code == 200, f"GET issue detail failed: {resp.status_code} {resp.text}"
        last_detail = resp.json()
        if last_detail.get("triage") is not None and last_detail.get("status") != "ingested":
            return last_detail
        await asyncio.sleep(0.15)

    # If in-process ASGI mode (no background ARQ worker daemon running), invoke worker task directly.
    if not get_live_backend_url():
        from app.tasks.worker import process_issue_task

        await process_issue_task({}, str(issue_id))
        resp = await backend_client.get(f"/api/v1/issues/{issue_id}", headers=headers)
        assert resp.status_code == 200, f"GET issue detail failed: {resp.status_code} {resp.text}"
        last_detail = resp.json()
    return last_detail
