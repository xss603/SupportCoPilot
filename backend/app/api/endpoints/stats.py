import asyncio
import json
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.db.session import async_session_factory, get_db
from app.models.entities import AuditLog, DocsDriftCluster, Issue, TriageAssessment
from app.schemas.triage import DashboardStatsResponse, IssueListItem, RecentActivityItem
from app.services.sla_service import DEFAULT_POLICIES, evaluate_issue, load_policies

router = APIRouter(prefix="/stats", tags=["Dashboard & Telemetry"])

_SLA_MINUTES_BY_PRIORITY = {
    "P1": settings.SLA_P1_HOURS * 60,
    "P2": settings.SLA_P2_HOURS * 60,
    "P3": settings.SLA_P3_HOURS * 60,
    "P4": settings.SLA_P4_HOURS * 60,
}


def _effective_sla_status(issue: Issue, priority: Optional[str]) -> Optional[Tuple[str, int]]:
    """Derive the live SLA status/remaining seconds for an issue."""
    if issue.sla_status in ("at_risk", "breached"):
        remaining = 0
        if issue.sla_due_at is not None:
            remaining = int((issue.sla_due_at - datetime.now(timezone.utc)).total_seconds())
        return issue.sla_status, remaining
    if issue.sla_due_at is None:
        return None
    prio = priority if priority in _SLA_MINUTES_BY_PRIORITY else "P3"
    target_minutes = _SLA_MINUTES_BY_PRIORITY[prio]
    remaining = int((issue.sla_due_at - datetime.now(timezone.utc)).total_seconds())
    if remaining <= 0:
        return "breached", remaining
    warning_window = int(target_minutes * 60 * (1.0 - settings.SLA_AT_RISK_THRESHOLD_RATIO))
    if remaining <= warning_window:
        return "at_risk", remaining
    return "ok", remaining


async def _load_sla_issues(db: AsyncSession) -> List[Tuple[Issue, Optional[TriageAssessment], str, int]]:
    """Issues carrying an SLA due date, with their latest triage assessment."""
    policies = await load_policies(db)
    stmt = (
        select(Issue)
        .options(selectinload(Issue.triage_assessments))
        .where(or_(Issue.sla_due_at.isnot(None), Issue.sla_status.in_(("at_risk", "breached"))))
        .order_by(Issue.sla_due_at.asc().nulls_last())
        .limit(200)
    )
    result = await db.execute(stmt)
    rows: List[Tuple[Issue, Optional[TriageAssessment], str, int]] = []
    for issue in result.scalars().all():
        latest = issue.triage_assessments[-1] if issue.triage_assessments else None
        priority = (latest.priority if latest else None) or issue.priority
        policy = policies.get(priority or "P3") or DEFAULT_POLICIES["P3"]
        status, remaining = evaluate_issue(issue, policy)
        if status is None:
            continue
        rows.append((issue, latest, status, remaining))
    return rows


@router.get("", response_model=DashboardStatsResponse)
async def get_dashboard_stats(db: AsyncSession = Depends(get_db)):
    """Computes real-time KPI metrics for the Command Center overview."""
    res_total = await db.execute(select(func.count(Issue.id)))
    total_issues = res_total.scalar_one() or 0

    res_auto = await db.execute(select(func.count(Issue.id)).where(Issue.status == "auto_resolved"))
    auto_triaged = res_auto.scalar_one() or 0

    res_pending = await db.execute(select(func.count(Issue.id)).where(Issue.status == "pending_approval"))
    pending_approvals = res_pending.scalar_one() or 0

    sla_rows = await _load_sla_issues(db)
    at_risk_rows = [row for row in sla_rows if row[2] == "at_risk"]
    breached_rows = [row for row in sla_rows if row[2] == "breached"]
    sla_at_risk_count = len(at_risk_rows)
    sla_breached_count = len(breached_rows)

    at_risk_issues: List[IssueListItem] = []
    for issue, latest_triage, status, remaining in (breached_rows + at_risk_rows)[:10]:
        priority = (latest_triage.priority if latest_triage else None) or issue.priority
        at_risk_issues.append(
            IssueListItem(
                id=issue.id,
                project_id=issue.project_id,
                iid=issue.iid,
                title=issue.title,
                state=issue.state,
                author_username=issue.author_username,
                labels=issue.labels or [],
                web_url=issue.web_url,
                status=issue.status,
                category=latest_triage.category if latest_triage else None,
                priority=priority,
                component=latest_triage.component if latest_triage else None,
                confidence=(
                    latest_triage.confidence
                    if latest_triage is not None
                    else None
                ),
                abstained=bool(latest_triage.abstained) if latest_triage else False,
                requires_approval=(
                    bool(latest_triage.requires_human_approval) if latest_triage else False
                ),
                created_at=issue.created_at,
            )
        )

    res_drift = await db.execute(
        select(func.count(DocsDriftCluster.id)).where(DocsDriftCluster.status == "open")
    )
    docs_drift_clusters_count = res_drift.scalar_one() or 0

    res_latency = await db.execute(select(func.avg(TriageAssessment.latency_ms)))
    avg_ms = res_latency.scalar_one()
    avg_latency_s = round(float(avg_ms) / 1000.0, 2) if avg_ms is not None else 0.0

    auto_pilot_pct = round((auto_triaged / total_issues * 100), 1) if total_issues > 0 else 0.0

    cat_stmt = select(TriageAssessment.category, func.count(TriageAssessment.id)).group_by(TriageAssessment.category)
    res_cats = await db.execute(cat_stmt)
    category_dist = {row[0]: row[1] for row in res_cats.all()}

    prio_stmt = select(TriageAssessment.priority, func.count(TriageAssessment.id)).group_by(TriageAssessment.priority)
    res_prios = await db.execute(prio_stmt)
    priority_dist = {row[0]: row[1] for row in res_prios.all()}

    audit_stmt = select(AuditLog).order_by(desc(AuditLog.created_at)).limit(10)
    res_audits = await db.execute(audit_stmt)
    recent_activity = [
        RecentActivityItem(
            id=str(a.id),
            actor=a.actor,
            event=a.event,
            entity_type=a.entity_type,
            entity_id=a.entity_id,
            details=a.details or {},
            timestamp=a.created_at.isoformat(),
        )
        for a in res_audits.scalars().all()
    ]

    return DashboardStatsResponse(
        total_issues_ingested=total_issues,
        auto_triaged_count=auto_triaged,
        pending_approvals_count=pending_approvals,
        auto_pilot_percentage=auto_pilot_pct,
        avg_triage_latency_seconds=avg_latency_s,
        sla_at_risk_count=sla_at_risk_count,
        sla_breached_count=sla_breached_count,
        docs_drift_clusters_count=docs_drift_clusters_count,
        at_risk_issues=at_risk_issues,
        category_distribution=category_dist,
        priority_distribution=priority_dist,
        recent_activity=recent_activity,
    )


@router.get("/events")
async def stream_live_events(cursor: str | None = Query(default=None)):
    """
    Server-Sent Events (SSE) endpoint to push real-time activity and pipeline stage updates.
    """
    async def event_generator():
        last_check_id = cursor
        while True:
            try:
                async with async_session_factory() as db:
                    stmt = select(AuditLog).order_by(desc(AuditLog.created_at), desc(AuditLog.id)).limit(1)
                    res = await db.execute(stmt)
                    latest = res.scalar_one_or_none()

                    if latest and str(latest.id) != last_check_id:
                        last_check_id = str(latest.id)
                        payload = {
                            "id": str(latest.id),
                            "event": latest.event,
                            "actor": latest.actor,
                            "entity_type": latest.entity_type,
                            "entity_id": latest.entity_id,
                            "details": latest.details or {},
                            "timestamp": latest.created_at.isoformat(),
                        }
                        yield f"id: {latest.id}\nevent: pipeline_event\ndata: {json.dumps(payload)}\n\n"
                    else:
                        yield "event: heartbeat\ndata: {}\n\n"
            except Exception:
                yield "event: heartbeat\ndata: {}\n\n"
            await asyncio.sleep(2)

    return StreamingResponse(event_generator(), media_type="text/event-stream")
