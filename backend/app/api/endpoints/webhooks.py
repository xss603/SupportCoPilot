import hashlib
import hmac
import json
import re
from typing import Any, Dict, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import ensure_engine_matches_running_loop
from app.core.config import settings
from app.db.session import async_session_factory, get_db
from app.gitlab.client import gitlab_manager
from app.models.entities import (
    AuditLog,
    DuplicateCandidate,
    Issue,
    IssueNote,
    SLAAlert,
    WebhookDelivery,
)
from app.schemas.gitlab_webhook import WebhookResponse
from app.services.feedback_service import redact_text
from app.services.llm_client import llm_client
from app.services.triage_service import triage_service

router = APIRouter(prefix="/webhooks", tags=["Webhooks"])

# T4: reject webhook bodies above 1 MiB before handing them to JSON parsing.
MAX_WEBHOOK_BYTES = 1024 * 1024
_ACTIONABLE_ISSUE_ACTIONS = frozenset({"open", "reopen", "update", "close"})
# Notes are the only noteable object this platform ingests.
_SUPPORTED_NOTEABLE_TYPES = frozenset({"Issue"})
_NOTE_BODY_LIMIT = 5000
_HAS_TRAILING_SLASH = re.compile(r"/$")


def _webhook_error(status_code: int, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"detail": detail})


def _webhook_response(
    status_value: str,
    message: str,
    *,
    http_status: int,
    issue_id: Optional[str] = None,
    iid: Optional[int] = None,
    reason: Optional[str] = None,
) -> JSONResponse:
    payload = WebhookResponse(
        status=status_value,  # type: ignore[arg-type]
        message=message,
        issue_id=issue_id,
        iid=iid,
        reason=reason,
    )
    return JSONResponse(status_code=http_status, content=payload.model_dump())


async def run_async_triage(issue_id):
    """Background task to run triage asynchronously without blocking the webhook response."""
    # Triage entry point: bind cached external clients to the current settings
    # (the mock cluster/LLM can be restarted between deliveries).
    gitlab_manager.rebind_if_settings_changed()
    llm_client.rebind_if_settings_changed()
    async with async_session_factory() as db:
        stmt = select(Issue).where(Issue.id == issue_id)
        res = await db.execute(stmt)
        issue = res.scalar_one_or_none()
        if issue:
            try:
                await triage_service.triage_issue(db, issue)
            except Exception as e:
                print(f"Error during async triage for issue {issue_id}: {e}")


async def _find_duplicate_delivery(
    db: AsyncSession,
    event_uuid: Optional[str],
    payload_sha256: str,
) -> bool:
    """True when this delivery was already processed (UUID first, then SHA-256)."""
    if event_uuid:
        res = await db.execute(
            select(WebhookDelivery.id).where(WebhookDelivery.event_uuid == event_uuid).limit(1)
        )
        if res.scalar_one_or_none() is not None:
            return True
        return False
    res = await db.execute(
        select(WebhookDelivery.id)
        .where(WebhookDelivery.payload_sha256 == payload_sha256)
        .limit(1)
    )
    return res.scalar_one_or_none() is not None


async def _record_delivery(
    db: AsyncSession,
    *,
    event_uuid: Optional[str],
    payload_sha256: str,
    object_kind: str,
    project_id: Optional[int],
    issue_iid: Optional[int],
    delivery_status: str = "accepted",
) -> bool:
    """Insert the idempotency row. Returns False when a concurrent replay won the race."""
    delivery = WebhookDelivery(
        event_uuid=event_uuid,
        payload_sha256=payload_sha256,
        object_kind=object_kind,
        project_id=project_id,
        issue_iid=issue_iid,
        status=delivery_status,
    )
    db.add(delivery)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        return False
    return True


def _issue_identity(payload: Dict[str, Any]) -> Dict[str, Any]:
    attrs = payload.get("object_attributes") or {}
    project = payload.get("project") or {}
    author = payload.get("user") or {}
    raw_labels = payload.get("labels") or []
    labels = [
        (label.get("title") if isinstance(label, dict) else str(label))
        for label in raw_labels
        if label is not None
    ]
    return {
        "project_id": project.get("id"),
        "issue_iid": attrs.get("iid"),
        "gitlab_id": attrs.get("id"),
        "action": attrs.get("action"),
        "title": attrs.get("title", ""),
        "description": attrs.get("description", ""),
        "state": attrs.get("state", "opened"),
        "web_url": attrs.get("url", ""),
        "author": author,
        "labels": [label for label in labels if label],
    }


async def _handle_issue_hook(
    db: AsyncSession,
    background_tasks: BackgroundTasks,
    payload: Dict[str, Any],
    *,
    event_uuid: Optional[str],
    gitlab_event: Optional[str],
) -> JSONResponse:
    identity = _issue_identity(payload)
    action = identity["action"]

    if action not in _ACTIONABLE_ISSUE_ACTIONS:
        return _webhook_response(
            "ignored",
            "Non-actionable issue action",
            http_status=200,
            reason=f"Non-actionable issue action: {action}",
        )

    project_id = identity["project_id"]
    issue_iid = identity["issue_iid"]
    if project_id is None or issue_iid is None:
        return _webhook_error(422, "Issue webhook missing project.id or object_attributes.iid")

    author = identity["author"]
    if author.get("username") == settings.GITLAB_BOT_USERNAME:
        return _webhook_response(
            "ignored",
            "Bot-authored event ignored",
            http_status=200,
            reason="Event generated by support bot",
        )

    labels = identity["labels"]
    if action in ("open", "reopen") and any(
        label.lower() == "ai-triaged" for label in labels
    ):
        return _webhook_response(
            "ignored",
            "Already triaged",
            http_status=200,
            reason="Issue already carries ai-triaged label",
        )

    stmt = select(Issue).where(Issue.project_id == project_id, Issue.iid == issue_iid)
    existing_issue = (await db.execute(stmt)).scalar_one_or_none()

    if existing_issue:
        existing_issue.title = identity["title"] or existing_issue.title
        existing_issue.description = identity["description"]
        existing_issue.state = identity["state"]
        existing_issue.labels = labels
        # A re-opened / edited issue is a *new* triage lifecycle: keeping the
        # previous status, priority and SLA deadline would make the cockpit (and
        # any waiter) observe an already-"triaged" issue whose fresh triage is
        # still in flight, and would freeze the SLA clock to a stale policy.
        # Reset the derived state and the alert/dedupe artefacts of the previous
        # lifecycle so the queued re-triage starts from a clean slate.  Closing
        # an issue keeps its terminal lifecycle untouched.
        if action != "close":
            existing_issue.status = "ingested"
            existing_issue.triaged_at = None
            existing_issue.priority = None
            existing_issue.sla_due_at = None
            existing_issue.sla_status = None
            existing_issue.redaction_applied = False
            existing_issue.sanitized_description = None
            await db.execute(
                delete(DuplicateCandidate).where(
                    DuplicateCandidate.issue_id == existing_issue.id
                )
            )
            await db.execute(
                delete(SLAAlert).where(SLAAlert.issue_id == existing_issue.id)
            )
        target_issue = existing_issue
    else:
        target_issue = Issue(
            gitlab_id=identity["gitlab_id"],
            project_id=project_id,
            iid=issue_iid,
            title=identity["title"],
            description=identity["description"],
            state=identity["state"],
            author_username=author.get("username", "unknown"),
            author_name=author.get("name"),
            author_avatar_url=author.get("avatar_url"),
            labels=labels,
            web_url=identity["web_url"],
            status="ingested",
        )
        db.add(target_issue)

    await db.flush()

    audit = AuditLog(
        entity_type="issue",
        entity_id=str(target_issue.id),
        actor=f"user:{author.get('username', 'unknown')}",
        event="webhook_received",
        details={
            "project_id": project_id,
            "iid": issue_iid,
            "title": identity["title"],
            "action": action,
            "event_uuid": event_uuid,
            "gitlab_event": gitlab_event,
        },
    )
    db.add(audit)
    await db.commit()
    await db.refresh(target_issue)

    background_tasks.add_task(run_async_triage, target_issue.id)

    return _webhook_response(
        "accepted",
        "Webhook received and queued for AI triage",
        http_status=202,
        issue_id=str(target_issue.id),
        iid=issue_iid,
    )


async def _handle_note_hook(
    db: AsyncSession,
    payload: Dict[str, Any],
) -> JSONResponse:
    attrs = payload.get("object_attributes") or {}
    noteable_type = attrs.get("noteable_type")
    if noteable_type not in _SUPPORTED_NOTEABLE_TYPES:
        return _webhook_response(
            "ignored",
            "Non-issue note ignored",
            http_status=200,
            reason=f"Unsupported noteable_type: {noteable_type}",
        )

    author = payload.get("user") or {}
    if author.get("username") == settings.GITLAB_BOT_USERNAME:
        return _webhook_response(
            "ignored",
            "Bot-authored event ignored",
            http_status=200,
            reason="Event generated by support bot",
        )

    project_id = (payload.get("project") or {}).get("id")
    issue_payload = payload.get("issue") or {}
    issue_iid = issue_payload.get("iid") or attrs.get("noteable_iid")
    if project_id is None or issue_iid is None:
        return _webhook_error(422, "Note webhook missing project.id or issue iid")

    issue = (
        await db.execute(
            select(Issue).where(Issue.project_id == project_id, Issue.iid == issue_iid)
        )
    ).scalar_one_or_none()
    if issue is None:
        # An unseen note target must never 500; queue nothing and acknowledge.
        return _webhook_response(
            "ignored",
            "Note targets an unknown issue",
            http_status=202,
            reason=f"Unknown issue {project_id}#{issue_iid}",
        )

    note_id = attrs.get("id")
    if note_id is None:
        return _webhook_error(422, "Note webhook missing object_attributes.id")

    existing_note = (
        await db.execute(
            select(IssueNote).where(
                IssueNote.issue_id == issue.id,
                IssueNote.gitlab_note_id == note_id,
            )
        )
    ).scalar_one_or_none()
    if existing_note is not None:
        return _webhook_response(
            "ignored",
            "Note already persisted",
            http_status=200,
            reason=f"Duplicate note id {note_id}",
        )

    # T4: note bodies are human-supplied free text and may carry credentials or
    # PII.  Redact BEFORE persisting so the raw secret never reaches PostgreSQL,
    # embeddings or a subsequent re-triage LLM prompt; truncate after masking so
    # a mask is never cut in half.
    raw_body = str(attrs.get("note") or "")
    body = redact_text(raw_body)[:_NOTE_BODY_LIMIT]
    note = IssueNote(
        issue_id=issue.id,
        gitlab_note_id=note_id,
        author_username=author.get("username", "unknown"),
        author_name=author.get("name"),
        author_avatar_url=author.get("avatar_url"),
        body=body,
        sanitized_body=body,
        is_bot=bool(author.get("username") == settings.GITLAB_BOT_USERNAME),
        is_internal=bool(attrs.get("internal", False)),
    )
    db.add(note)
    db.add(
        AuditLog(
            entity_type="issue",
            entity_id=str(issue.id),
            actor=f"user:{author.get('username', 'unknown')}",
            event="note_received",
            details={"project_id": project_id, "iid": issue_iid, "gitlab_note_id": note_id},
        )
    )
    await db.commit()

    return _webhook_response(
        "accepted",
        "Note webhook persisted",
        http_status=202,
        issue_id=str(issue.id),
        iid=issue_iid,
    )


@router.post("/gitlab", response_model=WebhookResponse, status_code=status.HTTP_202_ACCEPTED)
async def gitlab_webhook_listener(
    request: Request,
    background_tasks: BackgroundTasks,
    x_gitlab_token: Optional[str] = Header(None, alias="X-Gitlab-Token"),
    x_gitlab_event: Optional[str] = Header(None, alias="X-Gitlab-Event"),
    x_gitlab_event_uuid: Optional[str] = Header(None, alias="X-Gitlab-Event-UUID"),
    db: AsyncSession = Depends(get_db),
):
    """
    Receives incoming GitLab Issue & Note webhook events, validates X-Gitlab-Token
    in constant time, enforces idempotency (X-Gitlab-Event-UUID + SHA-256 body
    digest), upserts issues/notes, and queues async triage.
    """
    # Ingestion entry point: re-bind cached external clients to the settings of
    # this request so a restarted mock GitLab/LLM endpoint can never be masked
    # by a stale cached client (cheap identity check, no per-request churn).
    gitlab_manager.rebind_if_settings_changed()
    llm_client.rebind_if_settings_changed()

    expected_secret = settings.GITLAB_WEBHOOK_SECRET or ""
    if not expected_secret or expected_secret == "your-webhook-secret":
        if not settings.DEBUG:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Webhook secret is not configured",
            )
    else:
        if not x_gitlab_token or not hmac.compare_digest(
            x_gitlab_token.encode("utf-8"),
            expected_secret.encode("utf-8"),
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid X-Gitlab-Token header",
            )

    # The webhook route is public, so the RBAC middleware never reconciles the
    # SQLAlchemy pool with the current event loop for it. Do it explicitly before
    # the first query (in-process ASGI test harnesses run each scenario in a loop).
    await ensure_engine_matches_running_loop()

    # Read the raw body once: the SHA-256 fallback idempotency key is byte-exact.
    raw_body = await request.body()
    if len(raw_body) > MAX_WEBHOOK_BYTES:
        return _webhook_error(413, "Webhook payload exceeds 1 MiB limit")
    try:
        payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except (UnicodeDecodeError, ValueError):
        return _webhook_error(422, "Malformed JSON body")
    if not isinstance(payload, dict):
        return _webhook_error(422, "Webhook payload must be a JSON object")

    payload_sha256 = hashlib.sha256(raw_body).hexdigest()
    object_kind = str(payload.get("object_kind") or "")
    project_id = (payload.get("project") or {}).get("id")
    issue_iid = (payload.get("object_attributes") or {}).get("iid") or (
        payload.get("issue") or {}
    ).get("iid")

    if await _find_duplicate_delivery(db, x_gitlab_event_uuid, payload_sha256):
        return _webhook_response(
            "duplicate_ignored",
            "Webhook delivery already processed",
            http_status=200,
            reason="Duplicate X-Gitlab-Event-UUID or identical payload digest",
        )

    if object_kind not in ("issue", "note"):
        return _webhook_response(
            "ignored",
            "Unsupported webhook event kind",
            http_status=200,
            reason=f"Unsupported event kind: {object_kind}",
        )

    recorded = await _record_delivery(
        db,
        event_uuid=x_gitlab_event_uuid,
        payload_sha256=payload_sha256,
        object_kind=object_kind,
        project_id=project_id,
        issue_iid=issue_iid,
    )
    if not recorded:
        # Lost a race with a concurrent identical delivery.
        return _webhook_response(
            "duplicate_ignored",
            "Webhook delivery already processed",
            http_status=200,
            reason="Concurrent duplicate delivery",
        )
    await db.commit()

    if object_kind == "issue":
        return await _handle_issue_hook(
            db,
            background_tasks,
            payload,
            event_uuid=x_gitlab_event_uuid,
            gitlab_event=x_gitlab_event,
        )

    return await _handle_note_hook(db, payload)
