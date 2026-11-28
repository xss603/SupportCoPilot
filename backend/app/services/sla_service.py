"""SLA policy resolution, breach evaluation and alert dispatch helpers.

Policies live in the ``sla_policies`` table (editable via ``PUT /api/v1/rules``)
with settings-provided defaults used whenever a priority has no stored policy.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.entities import Issue, SLAAlert, SLAPolicy

PRIORITIES = ("P1", "P2", "P3", "P4")

DEFAULT_POLICIES: Dict[str, Dict[str, Any]] = {
    "P1": {
        "target_response_minutes": 15,
        "target_resolution_minutes": max(1, int(settings.SLA_P1_HOURS * 60)),
        "warning_threshold_pct": 75,
        "notify_slack": True,
        "notify_gitlab_mention": True,
        "escalation_mentions": ["@oncall-sre"],
    },
    "P2": {
        "target_response_minutes": 60,
        "target_resolution_minutes": max(1, int(settings.SLA_P2_HOURS * 60)),
        "warning_threshold_pct": 75,
        "notify_slack": True,
        "notify_gitlab_mention": True,
        "escalation_mentions": ["@oncall-sre"],
    },
    "P3": {
        "target_response_minutes": 240,
        "target_resolution_minutes": max(1, int(settings.SLA_P3_HOURS * 60)),
        "warning_threshold_pct": 75,
        "notify_slack": True,
        "notify_gitlab_mention": False,
        "escalation_mentions": [],
    },
    "P4": {
        "target_response_minutes": 480,
        "target_resolution_minutes": max(1, int(settings.SLA_P4_HOURS * 60)),
        "warning_threshold_pct": 75,
        "notify_slack": True,
        "notify_gitlab_mention": False,
        "escalation_mentions": [],
    },
}


def _policy_dict(priority: str, record: Optional[SLAPolicy] = None) -> Dict[str, Any]:
    base = dict(DEFAULT_POLICIES.get(priority, DEFAULT_POLICIES["P3"]))
    if record is not None:
        base.update(
            {
                "target_response_minutes": record.target_response_minutes,
                "target_resolution_minutes": record.target_resolution_minutes,
                "warning_threshold_pct": record.warning_threshold_pct,
                "notify_slack": record.notify_slack,
                "notify_gitlab_mention": record.notify_gitlab_mention,
                "escalation_mentions": list(record.escalation_mentions or []),
                "sla_policy_id": record.id,
            }
        )
    base.setdefault("sla_policy_id", None)
    return base


async def load_policies(db: AsyncSession) -> Dict[str, Dict[str, Any]]:
    """Return the effective policy for every priority (stored rows over defaults)."""
    result = await db.execute(select(SLAPolicy))
    stored = {record.priority: record for record in result.scalars().all()}
    return {priority: _policy_dict(priority, stored.get(priority)) for priority in PRIORITIES}


async def get_policy(db: AsyncSession, priority: Optional[str]) -> Dict[str, Any]:
    prio = priority if priority in DEFAULT_POLICIES else "P3"
    result = await db.execute(select(SLAPolicy).where(SLAPolicy.priority == prio))
    return _policy_dict(prio, result.scalar_one_or_none())


def compute_due_at(now: datetime, policy: Dict[str, Any]) -> datetime:
    minutes = max(1, int(policy.get("target_resolution_minutes") or 60))
    return now + timedelta(minutes=minutes)


def evaluate_issue(
    issue: Issue,
    policy: Dict[str, Any],
    now: Optional[datetime] = None,
) -> Tuple[Optional[str], int]:
    """Return ``(status, remaining_seconds)`` for an issue using its SLA policy."""
    now = now or datetime.now(timezone.utc)
    if issue.sla_due_at is None:
        if issue.sla_status in ("at_risk", "breached"):
            return issue.sla_status, 0
        return None, 0
    remaining = int((issue.sla_due_at - now).total_seconds())
    if remaining <= 0:
        return "breached", remaining
    target_seconds = max(1, int(policy.get("target_resolution_minutes") or 60)) * 60
    warning_pct = int(policy.get("warning_threshold_pct") or 75)
    warning_pct = max(1, min(99, warning_pct))
    warning_window = int(target_seconds * (1.0 - warning_pct / 100.0))
    if remaining <= warning_window:
        return "at_risk", remaining
    return "ok", remaining


def format_alert_message(
    issue: Issue,
    priority: str,
    alert_type: str,
    remaining_seconds: int,
) -> str:
    direction = "BREACHED" if alert_type == "breached" else "AT RISK"
    return (
        f":rotating_light: SLA {direction} — Issue #{issue.iid}: {issue.title} "
        f"(priority {priority}, {remaining_seconds}s remaining)"
    )


async def send_slack_alert(message: str) -> Tuple[bool, Optional[str]]:
    url = settings.SLACK_WEBHOOK_URL
    if not url:
        return False, "SLACK_WEBHOOK_URL not configured"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                url,
                json={"text": message, "unfurl_links": False, "attachments": [{"text": message}]},
                headers={"User-Agent": "GitLabSupportCoPilot-SLA/1.0"},
            )
        if resp.status_code >= 400:
            return False, f"Slack webhook returned {resp.status_code}"
        return True, None
    except Exception as exc:  # pragma: no cover - network failure path
        return False, str(exc)


async def post_gitlab_mention(issue: Issue, message: str, mentions: List[str]) -> Tuple[bool, Optional[str]]:
    mention_text = " ".join(mention for mention in mentions if mention) or "@oncall-sre"
    body = f"{message}\n\n{mention_text} please review this ticket against its SLA."
    try:
        from app.gitlab.client import gitlab_manager

        if not getattr(gitlab_manager, "gl", None):
            gitlab_manager._initialized = False
        await asyncio.to_thread(gitlab_manager.add_comment, issue.project_id, issue.iid, body)
        return True, None
    except Exception as exc:  # pragma: no cover - network failure path
        return False, str(exc)


async def dispatch_sla_alerts(
    db: AsyncSession,
    issues: List[Issue],
    policies: Optional[Dict[str, Dict[str, Any]]] = None,
    *,
    now: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Evaluate issues, persist their SLA status and dispatch deduplicated alerts."""
    now = now or datetime.now(timezone.utc)
    if policies is None:
        policies = await load_policies(db)

    sent: List[Dict[str, Any]] = []
    for issue in issues:
        priority = issue.priority or "P3"
        policy = policies.get(priority) or policies.get("P3") or DEFAULT_POLICIES["P3"]
        status, remaining = evaluate_issue(issue, policy, now=now)
        if status is None:
            continue
        issue.sla_status = status
        if status == "ok":
            continue

        alert_type = "breached" if status == "breached" else "pre_breach"
        message = format_alert_message(issue, priority, alert_type, remaining)
        channels: List[str] = []
        if policy.get("notify_slack"):
            channels.append("slack")
        if policy.get("notify_gitlab_mention"):
            channels.append("gitlab_mention")

        for channel in channels:
            existing_res = await db.execute(
                select(SLAAlert).where(
                    SLAAlert.issue_id == issue.id,
                    SLAAlert.priority == priority,
                    SLAAlert.alert_type == alert_type,
                    SLAAlert.channel == channel,
                )
            )
            if existing_res.scalar_one_or_none() is not None:
                continue

            if channel == "slack":
                delivered, error = await send_slack_alert(message)
                recipient = settings.SLACK_WEBHOOK_URL
            else:
                delivered, error = await post_gitlab_mention(
                    issue, message, list(policy.get("escalation_mentions") or [])
                )
                recipient = ",".join(policy.get("escalation_mentions") or [])

            db.add(
                SLAAlert(
                    issue_id=issue.id,
                    sla_policy_id=policy.get("sla_policy_id"),
                    priority=priority,
                    alert_type=alert_type,
                    channel=channel,
                    recipient=recipient,
                    message=message,
                    delivered=delivered,
                    error_message=error,
                )
            )
            await db.flush()
            sent.append(
                {
                    "issue_id": str(issue.id),
                    "priority": priority,
                    "alert_type": alert_type,
                    "channel": channel,
                    "delivered": delivered,
                }
            )
    await db.commit()
    return sent
