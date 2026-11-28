import asyncio
import time
from typing import Any, Dict, List, Optional
from sqlalchemy import select
from app.core.config import settings
from app.db.session import async_session_factory
from app.gitlab.client import gitlab_manager
from app.models.entities import Issue
from app.services.triage_service import triage_service

# Small page size so reconciliation traverses every page (GitLab caps at 100).
GITLAB_PAGE_SIZE = 20
MAX_PAGES = 100
MAX_RATE_LIMIT_RETRIES = 5


class GitLabSyncConfigError(RuntimeError):
    """Raised when no usable GitLab token is configured."""


class GitLabSyncAuthError(RuntimeError):
    """Raised when GitLab rejects the configured token."""


def _is_rate_limited(exc: Exception) -> bool:
    return getattr(exc, "response_code", None) == 429


def _retry_on_rate_limit(callable_, *, retries: int = MAX_RATE_LIMIT_RETRIES):
    """Execute a blocking GitLab SDK call, honouring 429 Retry-After backoff."""
    attempt = 0
    while True:
        try:
            return callable_()
        except Exception as exc:  # noqa: BLE001 - re-raised unless it is a 429
            if not _is_rate_limited(exc) or attempt >= retries:
                raise
            wait_seconds = min(2 ** attempt, 10)
            print(
                f"[GitLab sync] rate limited (429); backing off {wait_seconds}s "
                f"(attempt {attempt + 1}/{retries})"
            )
            time.sleep(wait_seconds)
            attempt += 1


def _read_client():
    # Sync entry point: re-bind cached SDK clients when the GitLab URL/token
    # changed (mock cluster restart / config reload), then lazily build the
    # read-only client.  A cached ``read_gl`` that was nulled out is rebuilt
    # instead of failing the sync permanently.
    gitlab_manager.rebind_if_settings_changed()

    read_token = settings.effective_gitlab_read_token
    if not gitlab_manager.token_is_configured(read_token):
        raise GitLabSyncConfigError(
            "No GitLab token is configured for the backend. Set GITLAB_READ_TOKEN "
            "(recommended, scope: read_api) or GITLAB_PRIVATE_TOKEN in .env, then "
            "restart the backend/worker containers (docker compose up -d backend worker)."
        )

    gl = gitlab_manager._ensure_read_client()
    if not gl:
        detail = (gitlab_manager.read_auth_error or "").strip().splitlines()
        reason = detail[0][:240] if detail else "GitLab rejected the token"
        raise GitLabSyncAuthError(
            f"GitLab rejected the configured read token for {settings.GITLAB_URL} "
            f"({reason}). Verify the token is valid, not expired, and has at least "
            "the read_api scope for the target project."
        )
    return gl


def fetch_new_gitlab_issues(project_id: str, limit: int = 50) -> Dict[str, Any]:
    """Fetch open issues from GitLab using the read-only token, paginating all pages."""
    gl = _read_client()
    project = _retry_on_rate_limit(lambda: gl.projects.get(project_id))

    collected: List[Any] = []
    page = 1
    while len(collected) < limit and page <= MAX_PAGES:
        remaining = limit - len(collected)
        per_page = min(GITLAB_PAGE_SIZE, remaining)
        batch = _retry_on_rate_limit(
            lambda p=page, pp=per_page: list(
                project.issues.list(state="opened", per_page=pp, page=p)
            )
        )
        collected.extend(batch)
        if len(batch) < per_page:
            break
        page += 1

    return {"project": project, "issues": collected[:limit]}


async def ingest_issues(project_id: str, limit: int = 50) -> Dict[str, Any]:
    """Pull open issues from GitLab, store unseen ones. Returns new issue ids to triage."""
    data = await asyncio.to_thread(fetch_new_gitlab_issues, project_id, limit)
    project, gl_issues = data["project"], data["issues"]
    new_ids: List[str] = []
    async with async_session_factory() as db:
        for gi in gl_issues:
            labels = gi.labels or []
            # Reconciliation must never re-open or re-triage already processed work.
            if any(str(label).lower() == "ai-triaged" for label in labels):
                continue
            res = await db.execute(
                select(Issue).where(Issue.project_id == project.id, Issue.iid == gi.iid)
            )
            existing = res.scalar_one_or_none()
            if existing is not None:
                # Reconciliation refreshes GitLab-side metadata (title/description/
                # labels/state) without touching triage state or creating duplicates.
                author = gi.author if isinstance(gi.author, dict) else (gi.author or {})
                existing.title = gi.title or existing.title
                existing.description = gi.description
                existing.state = gi.state or existing.state
                existing.labels = labels
                existing.web_url = gi.web_url or existing.web_url
                existing.author_username = (author or {}).get("username") or existing.author_username
                existing.author_name = (author or {}).get("name") or existing.author_name
                await db.commit()
                continue
            author = gi.author if isinstance(gi.author, dict) else (gi.author or {})
            issue = Issue(
                gitlab_id=gi.id,
                project_id=project.id,
                iid=gi.iid,
                title=gi.title,
                description=gi.description,
                state=gi.state,
                author_username=(author or {}).get("username", "unknown"),
                author_name=(author or {}).get("name"),
                labels=labels,
                web_url=gi.web_url,
                status="ingested",
            )
            db.add(issue)
            await db.commit()
            await db.refresh(issue)
            new_ids.append(str(issue.id))
    return {"fetched": len(gl_issues), "new": len(new_ids), "new_issue_ids": new_ids}


async def triage_issues_by_id(issue_ids: List[str]) -> None:
    from uuid import UUID

    for iid in issue_ids:
        try:
            async with async_session_factory() as db:
                res = await db.execute(select(Issue).where(Issue.id == UUID(iid)))
                issue = res.scalar_one_or_none()
                if issue:
                    await triage_service.triage_issue(db, issue)
        except Exception as e:  # keep going on per-issue failures
            print(f"Triage failed for {iid}: {e}")
