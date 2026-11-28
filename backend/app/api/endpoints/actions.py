from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_reviewer
from app.core.auth import AuthPrincipal
from app.db.session import get_db
from app.models.entities import AuditLog, ProposedAction
from app.schemas.triage import ActionExecutionResponse, ProposedActionSchema
from app.services.action_executor import (
    execute_action,
    load_issue_for_action,
    refresh_gitlab_manager_for_current_settings,
)

router = APIRouter(prefix="/actions", tags=["Actions"])


@router.post("/{action_id}/retry", response_model=ActionExecutionResponse)
async def retry_failed_action(
    action_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: AuthPrincipal = Depends(require_reviewer),
):
    """Retry a FAILED ProposedAction through the real ActionExecutor state machine.

    The transient "pending_retry" state is not a valid DB status (the
    ``ck_proposed_action_status`` constraint only allows
    DRAFT/APPROVED/EXECUTED/FAILED/REJECTED), so the action row moves directly
    FAILED -> EXECUTED / FAILED and the response reports the outcome.
    """
    stmt = select(ProposedAction).where(ProposedAction.id == action_id)
    res = await db.execute(stmt)
    action = res.scalar_one_or_none()
    if not action:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposed action not found")

    if action.status != "FAILED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot retry action in status '{action.status}'; expected 'FAILED'",
        )

    issue = await load_issue_for_action(db, action)
    if issue is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Issue for proposed action not found",
        )

    actor = f"user:{user.username}"
    action.retry_count = int(action.retry_count or 0) + 1
    outcome = await execute_action(db, action, issue, actor=actor)

    db.add(
        AuditLog(
            entity_type="action",
            entity_id=str(action.id),
            actor=actor,
            event="action_retried",
            details={
                "triage_id": str(action.triage_id),
                "issue_id": str(issue.id),
                "retry_count": action.retry_count,
                "result": outcome.get("status"),
                "error": outcome.get("error"),
            },
        )
    )
    await db.commit()
    await db.refresh(action)

    refresh_gitlab_manager_for_current_settings()

    return ActionExecutionResponse(
        status="executed" if outcome.get("status") == "EXECUTED" else "failed",
        action=ProposedActionSchema.model_validate(action),
    )
