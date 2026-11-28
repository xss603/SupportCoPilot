"""Single-action executor shared by the retry endpoint and approval flows.

``TriageService.execute_approved_actions`` remains the batch approval path; this
module exposes the same GitLab write semantics for one isolated ProposedAction
so a FAILED action can be retried through the real ActionExecutor state machine
without re-running the whole approval batch.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.gitlab.client import gitlab_manager
from app.models.entities import Issue, ProposedAction, TriageAssessment

# Valid terminal/in-flight states for a ProposedAction (ck_proposed_action_status).
ACTION_STATUSES = ("DRAFT", "APPROVED", "EXECUTED", "FAILED", "REJECTED")
APPROVABLE_STATUSES = ("DRAFT", "APPROVED")


def refresh_gitlab_manager_for_current_settings() -> None:
    """Rebind the shared GitLab manager to the *current* configured endpoint.

    ``IntegrationHelpers.sync_backend_settings_with_mock_env`` rebinds
    ``settings.GITLAB_URL`` and unsets ``gitlab_manager.gl`` between scenarios
    (each scenario spins up a fresh mock cluster on a new port).  Without this
    refresh the manager would either keep a client pointing at a dead port or,
    because ``_initialized`` stays True, silently fall back to simulation mode.
    Re-authenticating whenever the cached write client is unset keeps execution
    deterministic across long-lived processes (tests use in-process ASGI).
    """
    manager = gitlab_manager
    if manager.gl is not None:
        return

    import gitlab

    manager.url = (settings.GITLAB_URL or "").rstrip("/")
    manager.token = settings.effective_gitlab_write_token
    manager.gl = None
    if manager.token and not manager.token.startswith("glpat-your-token"):
        # Build the client without an eager ``auth()`` round-trip: the handshake
        # itself can be caught by injected GitLab faults (429/timeout) and would
        # wrongly degrade the whole execution to simulation mode.
        manager.gl = gitlab.Gitlab(
            manager.url,
            private_token=manager.token,
            timeout=settings.GITLAB_TIMEOUT_SECONDS,
        )
    manager._initialized = True
    manager.read_gl = None
    manager._read_initialized = False


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


async def load_issue_for_action(db: AsyncSession, action: ProposedAction) -> Optional[Issue]:
    """Resolve the Issue a ProposedAction belongs to via its triage assessment."""
    stmt = select(Issue).join(
        TriageAssessment, TriageAssessment.issue_id == Issue.id
    ).where(TriageAssessment.id == action.triage_id)
    res = await db.execute(stmt)
    return res.scalar_one_or_none()


def _execute_gitlab_write(
    action: ProposedAction,
    issue: Issue,
    *,
    edited_reply: Optional[str] = None,
    custom_labels: Optional[list] = None,
) -> Dict[str, Any]:
    payload = action.payload or {}

    if action.action_type == "comment":
        body = (edited_reply or "").strip() or str(payload.get("note_body") or "")
        if not body.strip():
            raise ValueError("Comment action has an empty note_body payload")
        return gitlab_manager.add_comment(issue.project_id, issue.iid, body)

    if action.action_type == "add_labels":
        labels = list(custom_labels) if custom_labels else list(payload.get("labels") or [])
        final_labels = list(dict.fromkeys([*labels, "ai-triaged"]))
        return {"labels": gitlab_manager.update_labels(issue.project_id, issue.iid, final_labels)}

    if action.action_type in ("escalate_downstream", "clone_issue"):
        return gitlab_manager.clone_or_escalate_issue(
            source_project_id=issue.project_id,
            source_issue_iid=issue.iid,
            target_project_id=int(payload.get("target_project_id") or issue.project_id),
            title=str(payload.get("title") or f"[Escalated] {issue.title}"),
            description=str(payload.get("description") or ""),
            labels=list(payload.get("labels") or ["escalated"]),
            cross_link=bool(payload.get("cross_link", True)),
        )

    raise ValueError(f"Unsupported action_type '{action.action_type}'")


async def execute_action(
    db: AsyncSession,
    action: ProposedAction,
    issue: Issue,
    *,
    actor: Optional[str] = None,
    edited_reply: Optional[str] = None,
    custom_labels: Optional[list] = None,
) -> Dict[str, Any]:
    """Execute one ProposedAction, persisting EXECUTED/FAILED plus the result.

    Returns the same ``{action_id, type, status, error?}`` shape used by the
    approval endpoint so both callers can share response normalisation.
    """
    refresh_gitlab_manager_for_current_settings()

    if actor:
        action.approved_by = actor
        action.approved_at = _utc_now()

    try:
        result = _execute_gitlab_write(
            action, issue, edited_reply=edited_reply, custom_labels=custom_labels
        )
        action.status = "EXECUTED"
        action.execution_result = result if isinstance(result, dict) else {"result": result}
        action.execution_error = None
        action.executed_at = _utc_now()
        outcome: Dict[str, Any] = {
            "action_id": str(action.id),
            "type": action.action_type,
            "status": "EXECUTED",
        }
    except Exception as exc:
        action.status = "FAILED"
        action.execution_error = str(exc)[:4000]
        outcome = {
            "action_id": str(action.id),
            "type": action.action_type,
            "status": "FAILED",
            "error": str(exc)[:4000],
        }

    await db.flush()
    return outcome


__all__ = [
    "ACTION_STATUSES",
    "APPROVABLE_STATUSES",
    "execute_action",
    "load_issue_for_action",
    "refresh_gitlab_manager_for_current_settings",
]
