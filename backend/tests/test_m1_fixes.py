import asyncio
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import create_async_engine
from starlette.requests import Request

from app.api.endpoints.webhooks import gitlab_webhook_listener
from app.core.config import Settings, settings
from app.gitlab.client import GitLabManager
from app.main import app
from app.services import sync_service


def test_settings_parses_csv_and_strips_wildcard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CRAWLER_ALLOWED_DOMAINS", "docs.corp.io,academy.corp.io")
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173,*")
    s = Settings(_env_file=None)
    assert s.CRAWLER_ALLOWED_DOMAINS == ["docs.corp.io", "academy.corp.io"]
    assert s.CORS_ORIGINS == ["http://localhost:5173"]


def test_settings_parses_empty_and_star_only_as_empty_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "*")
    monkeypatch.setenv("CRAWLER_ALLOWED_DOMAINS", "")
    s = Settings(_env_file=None)
    assert s.CORS_ORIGINS == []
    assert s.CRAWLER_ALLOWED_DOMAINS == []

    monkeypatch.setenv("CORS_ORIGINS", "   ")
    s2 = Settings(_env_file=None)
    assert s2.CORS_ORIGINS == []


def test_settings_parses_json_array_and_strips_wildcard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:5173", "*"]')
    monkeypatch.setenv("CRAWLER_ALLOWED_DOMAINS", '["docs.corp.io", "academy.corp.io"]')
    s = Settings(_env_file=None)
    assert s.CORS_ORIGINS == ["http://localhost:5173"]
    assert s.CRAWLER_ALLOWED_DOMAINS == ["docs.corp.io", "academy.corp.io"]


@pytest.mark.parametrize(
    ("raw_dsn", "expected_async", "expected_sync"),
    [
        (
            "postgresql://u:p@h:5432/db",
            "postgresql+asyncpg://u:p@h:5432/db",
            "postgresql+psycopg2://u:p@h:5432/db",
        ),
        (
            "postgres://u:p@h:5432/db",
            "postgresql+asyncpg://u:p@h:5432/db",
            "postgresql+psycopg2://u:p@h:5432/db",
        ),
        (
            "postgres+asyncpg://u:p@h:5432/db",
            "postgresql+asyncpg://u:p@h:5432/db",
            "postgresql+psycopg2://u:p@h:5432/db",
        ),
        (
            "postgresql+psycopg2://u:pass+asyncpg@h:5432/db",
            "postgresql+asyncpg://u:pass+asyncpg@h:5432/db",
            "postgresql+psycopg2://u:pass+asyncpg@h:5432/db",
        ),
        (
            "postgres+psycopg2://u:p@h:5432/db",
            "postgresql+asyncpg://u:p@h:5432/db",
            "postgresql+psycopg2://u:p@h:5432/db",
        ),
        (
            "POSTGRES://u:p@h:5432/db",
            "postgresql+asyncpg://u:p@h:5432/db",
            "postgresql+psycopg2://u:p@h:5432/db",
        ),
        (
            "PostgreSQL://u:p@h:5432/db",
            "postgresql+asyncpg://u:p@h:5432/db",
            "postgresql+psycopg2://u:p@h:5432/db",
        ),
        (
            "POSTGRESQL+ASYNCPG://u:p@h:5432/db",
            "postgresql+asyncpg://u:p@h:5432/db",
            "postgresql+psycopg2://u:p@h:5432/db",
        ),
        (
            "  \tPOSTGRES://u:pass+asyncpg@h:5432/db\n ",
            "postgresql+asyncpg://u:pass+asyncpg@h:5432/db",
            "postgresql+psycopg2://u:pass+asyncpg@h:5432/db",
        ),
    ],
)
def test_settings_normalizes_postgres_schemes_and_sync_dsn(
    raw_dsn: str, expected_async: str, expected_sync: str
) -> None:
    s = Settings(_env_file=None, DATABASE_URL=raw_dsn)
    assert s.DATABASE_URL == expected_async
    assert s.DATABASE_URL_SYNC == expected_sync
    async_eng = create_async_engine(s.DATABASE_URL)
    sync_eng = create_engine(s.DATABASE_URL_SYNC)
    assert async_eng.driver == "asyncpg"
    assert sync_eng.driver == "psycopg2"


def test_settings_whitespace_database_url_assembles_from_postgres_fields() -> None:
    s = Settings(
        _env_file=None,
        DATABASE_URL="   ",
        POSTGRES_USER="u",
        POSTGRES_PASSWORD="pass+asyncpg",
        POSTGRES_SERVER="db.local",
        POSTGRES_PORT=5433,
        POSTGRES_DB="support",
    )
    assert s.DATABASE_URL == "postgresql+asyncpg://u:pass%2Basyncpg@db.local:5433/support"
    assert s.DATABASE_URL_SYNC == "postgresql+psycopg2://u:pass%2Basyncpg@db.local:5433/support"


def test_webhook_rejects_non_ascii_token_with_401(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "GITLAB_WEBHOOK_SECRET", "super-secret-token")
    monkeypatch.setattr(settings, "DEBUG", False)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/webhooks/gitlab",
        "headers": [],
    }
    request = Request(scope)
    bg = BackgroundTasks()
    fake_db = MagicMock()

    async def _call():
        await gitlab_webhook_listener(
            request=request,
            background_tasks=bg,
            x_gitlab_token="tökén-ütf8-🚀",
            x_gitlab_event="Issue Hook",
            x_gitlab_event_uuid="evt-1",
            db=fake_db,
        )

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(_call())

    assert exc_info.value.status_code == 401


def test_openapi_matches_committed_spec_with_sync_endpoint() -> None:
    spec_path = Path(__file__).resolve().parents[2] / "docs" / "openapi.json"
    disk = json.loads(spec_path.read_text(encoding="utf-8"))
    live = app.openapi()
    assert live == disk
    assert len(live["paths"]) == 24
    assert len(live["components"]["schemas"]) == 44
    sync_post = live["paths"]["/api/v1/issues/sync"]["post"]
    schema_ref = sync_post["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    assert schema_ref == "#/components/schemas/SyncIssuesResponse"


def test_gitlab_manager_read_client_uses_read_token_not_write_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "GITLAB_READ_TOKEN", "".join(["gl", "pat-", "readonly-token-1234567890"]))
    monkeypatch.setattr(settings, "GITLAB_WRITE_TOKEN", "".join(["gl", "pat-", "writeonly-token-1234567890"]))
    monkeypatch.setattr(settings, "GITLAB_PRIVATE_TOKEN", "".join(["gl", "pat-", "fallback-token-1234567890"]))

    captured: dict[str, str] = {}

    class FakeGitlab:
        def __init__(self, url: str, private_token: str, timeout: float = 15.0) -> None:
            captured["url"] = url
            captured["private_token"] = private_token
            self.user = SimpleNamespace(username="readonly-bot")

        def auth(self) -> None:
            captured["authed"] = "yes"

    monkeypatch.setattr("app.gitlab.client.gitlab.Gitlab", FakeGitlab)

    mgr = GitLabManager()
    client = mgr._ensure_read_client()
    assert client is not None
    assert captured["private_token"] == "".join(["gl", "pat-", "readonly-token-1234567890"])
    assert mgr.gl is None


def test_sync_service_uses_read_client_and_to_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_project = MagicMock()
    fake_project.issues.list.return_value = []
    fake_gl = MagicMock()
    fake_gl.projects.get.return_value = fake_project

    # A real-looking token is required now that sync distinguishes
    # "not configured" from "rejected by GitLab"; the SDK client itself is faked.
    original_read_token = settings.GITLAB_READ_TOKEN
    monkeypatch.setattr(settings, "GITLAB_READ_TOKEN", "".join(["gl", "pat-", "test-read-token"]))
    sync_service.gitlab_manager.rebind_if_settings_changed()

    monkeypatch.setattr(sync_service.gitlab_manager, "_ensure_read_client", MagicMock(return_value=fake_gl))
    monkeypatch.setattr(
        sync_service.gitlab_manager,
        "_ensure_client",
        MagicMock(side_effect=AssertionError("_ensure_client (write token) must not be used for sync")),
    )

    to_thread_calls: list[tuple] = []
    orig_to_thread = asyncio.to_thread

    async def spy_to_thread(func, *args, **kwargs):
        to_thread_calls.append((func, args, kwargs))
        return await orig_to_thread(func, *args, **kwargs)

    monkeypatch.setattr(sync_service.asyncio, "to_thread", spy_to_thread)

    result = asyncio.run(sync_service.ingest_issues("42", limit=15))
    assert result == {"fetched": 0, "new": 0, "new_issue_ids": []}
    assert len(to_thread_calls) == 1
    assert to_thread_calls[0][0] is sync_service.fetch_new_gitlab_issues
    fake_gl.projects.get.assert_called_once_with("42")
    # Pagination starts at page 1 with a bounded page size and stops on a short page.
    fake_project.issues.list.assert_called_once_with(state="opened", per_page=15, page=1)

    settings.GITLAB_READ_TOKEN = original_read_token
    sync_service.gitlab_manager.rebind_if_settings_changed()


def _load_alembic_env(monkeypatch: pytest.MonkeyPatch):
    env_path = Path(__file__).resolve().parents[1] / "alembic" / "env.py"
    fake_context = MagicMock()
    fake_context.config.config_file_name = None
    fake_context.is_offline_mode.return_value = True

    monkeypatch.setitem(sys.modules, "alembic", SimpleNamespace(context=fake_context))

    spec = importlib.util.spec_from_file_location("test_alembic_env", env_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize(
    ("raw_url", "expected"),
    [
        ("postgres://u:p@h:5432/db", "postgresql+psycopg2://u:p@h:5432/db"),
        ("postgresql://u:p@h:5432/db", "postgresql+psycopg2://u:p@h:5432/db"),
        ("postgres+asyncpg://u:p@h:5432/db", "postgresql+psycopg2://u:p@h:5432/db"),
        ("postgresql+asyncpg://u:p@h:5432/db", "postgresql+psycopg2://u:p@h:5432/db"),
        ("postgres://u:pass+asyncpg@h:5432/db", "postgresql+psycopg2://u:pass+asyncpg@h:5432/db"),
        ("postgresql://u:pass+asyncpg@h:5432/db", "postgresql+psycopg2://u:pass+asyncpg@h:5432/db"),
        ("postgresql://u:p@h:5432/db+asyncpg", "postgresql+psycopg2://u:p@h:5432/db+asyncpg"),
        ("postgresql+asyncpg://u:pass+asyncpg@h:5432/db", "postgresql+psycopg2://u:pass+asyncpg@h:5432/db"),
        ("postgresql+psycopg2://u:p@h:5432/db", "postgresql+psycopg2://u:p@h:5432/db"),
        ("  \tpostgres://u:p@h:5432/db\n ", "postgresql+psycopg2://u:p@h:5432/db"),
        ("postgres://u:postgres://@h:5432/db", "postgresql+psycopg2://u:postgres://@h:5432/db"),
        ("postgresql://u:postgresql://@h:5432/db", "postgresql+psycopg2://u:postgresql://@h:5432/db"),
        ("postgres+psycopg2://u:p@h:5432/db", "postgresql+psycopg2://u:p@h:5432/db"),
        ("POSTGRES://u:p@h:5432/db", "postgresql+psycopg2://u:p@h:5432/db"),
        ("PostgreSQL://u:p@h:5432/db", "postgresql+psycopg2://u:p@h:5432/db"),
        ("POSTGRESQL+ASYNCPG://u:p@h:5432/db", "postgresql+psycopg2://u:p@h:5432/db"),
        ("POSTGRES+PSYCOPG2://u:p@h:5432/db", "postgresql+psycopg2://u:p@h:5432/db"),
        ("POSTGRESQL+PSYCOPG2://u:pass+asyncpg@h:5432/db", "postgresql+psycopg2://u:pass+asyncpg@h:5432/db"),
    ],
)
def test_alembic_env_get_sync_url_normalizes_schemes(
    monkeypatch: pytest.MonkeyPatch, raw_url: str, expected: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", raw_url)
    mod = _load_alembic_env(monkeypatch)
    resolved = mod.get_sync_url()
    assert resolved == expected
    assert create_engine(resolved).driver == "psycopg2"


@pytest.mark.parametrize("raw_url", [None, "", "   ", " \t\n "])
def test_alembic_env_get_sync_url_falls_back_on_empty_or_whitespace(
    monkeypatch: pytest.MonkeyPatch, raw_url: str | None
) -> None:
    if raw_url is None:
        monkeypatch.delenv("DATABASE_URL", raising=False)
    else:
        monkeypatch.setenv("DATABASE_URL", raw_url)

    mod = _load_alembic_env(monkeypatch)
    resolved = mod.get_sync_url()
    assert resolved == settings.DATABASE_URL_SYNC
    assert create_engine(resolved).driver == "psycopg2"


@pytest.mark.parametrize(
    "raw_url",
    [
        "   ",
        "postgres://u:pass+asyncpg@h:5432/db",
        "postgres+asyncpg://u:p@h:5432/db",
        "postgresql+psycopg2://u:pass+asyncpg@h:5432/db",
        "POSTGRES://u:p@h:5432/db",
        "postgres+psycopg2://u:p@h:5432/db",
    ],
)
def test_alembic_cli_fresh_process_offline_sql_handles_database_url(raw_url: str) -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["DATABASE_URL"] = raw_url
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"alembic failed for {raw_url!r}: {proc.stderr}"
    assert "CREATE TABLE issues" in proc.stdout
    assert ";;" not in proc.stdout


def test_importing_base_and_entities_does_not_eagerly_create_async_engine() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    lazy_script = (
        "import app.db.base as b, app.models.entities as e, app.db.session as s; "
        "assert b.Base is s.Base and issubclass(e.Issue, b.Base); "
        "assert s._engine is None and 'engine' not in s.__dict__"
    )
    sync_env = os.environ.copy()
    sync_env["DATABASE_URL"] = "sqlite:///./non_async_dummy.db"
    proc_lazy = subprocess.run(
        [sys.executable, "-c", lazy_script],
        cwd=backend_dir,
        env=sync_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_lazy.returncode == 0, f"lazy import check failed: {proc_lazy.stderr}"

    compat_script = (
        "from app.db.session import Base, engine, AsyncSessionLocal, async_session_factory, get_db, init_db; "
        "assert hasattr(Base, 'metadata') and engine.driver == 'asyncpg'; "
        "assert AsyncSessionLocal is async_session_factory; "
        "assert callable(get_db) and callable(init_db)"
    )
    pg_env = os.environ.copy()
    pg_env["DATABASE_URL"] = "postgres+psycopg2://u:pass+asyncpg@h:5432/db"
    proc_compat = subprocess.run(
        [sys.executable, "-c", compat_script],
        cwd=backend_dir,
        env=pg_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_compat.returncode == 0, f"backward-compat import check failed: {proc_compat.stderr}"
