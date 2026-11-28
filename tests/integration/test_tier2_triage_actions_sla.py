"""Tier 2 boundary & corner integration tests: Triage, Actions, SLA, Feedback & Rules (F12-F16)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import delete, func, select, update

from tests.integration.helpers import (
    emit_signed_webhook,
    ensure_async_db_loop,
    get_gitlab_state,
    get_live_backend_url,
    get_llm_requests,
    get_slack_alerts,
    login_user,
    open_backend_client,
    wait_for_issue_triaged,
)


# =============================================================================
# F12: Triage Classification & Duplicate Detection (Boundary & Corner Cases)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f12_exact_duplicate_threshold_0819_vs_0820(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F12-01] Cosine 0.819 produces no DuplicateCandidate while cosine 0.820 produces a match."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, r_anchor = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2201,
            title="Anchor issue fixture:dup_anchor",
            description="Calibrated duplicate anchor fixture:dup_anchor.",
        )
        assert r_anchor.status_code == 202, r_anchor.text
        anchor_id = r_anchor.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, anchor_id)

        _, r_below = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2202,
            title="Below threshold fixture:dup_0.819",
            description="Calibrated below boundary fixture:dup_0.819.",
        )
        assert r_below.status_code == 202
        below_id = r_below.json()["issue_id"]
        detail_below = await wait_for_issue_triaged(client, headers, below_id)
        assert not any(
            d["candidate_issue_id"] == anchor_id for d in detail_below["duplicates"]
        ), f"0.819 must NOT match duplicate threshold 0.82: {detail_below['duplicates']}"

        _, r_at = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2203,
            title="At threshold fixture:dup_0.820",
            description="Calibrated at boundary fixture:dup_0.820.",
        )
        assert r_at.status_code == 202
        at_id = r_at.json()["issue_id"]
        detail_at = await wait_for_issue_triaged(client, headers, at_id)
        matches = [d for d in detail_at["duplicates"] if d["candidate_issue_id"] == anchor_id]
        assert len(matches) == 1, f"0.820 must match duplicate threshold 0.82: {detail_at['duplicates']}"
        assert matches[0]["similarity_score"] == pytest.approx(0.82, abs=1e-3)


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f12_retriage_duplicate_detection_is_idempotent(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F12-02] Re-triaging an issue with existing DuplicateCandidate rows succeeds without duplicate pairs."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, r1 = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2204,
            title="Idem anchor __sim__:idem22:anchor",
            description="Idempotent dup anchor __sim__:idem22:anchor",
        )
        id1 = r1.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, id1)

        _, r2 = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2205,
            title="Idem target __sim__:idem22:0.90",
            description="Idempotent dup target __sim__:idem22:0.90",
        )
        id2 = r2.json()["issue_id"]
        d2_first = await wait_for_issue_triaged(client, headers, id2)
        assert len([d for d in d2_first["duplicates"] if d["candidate_issue_id"] == id1]) == 1

        r_re = await client.post(f"/api/v1/issues/{id2}/re-triage", headers=headers)
        assert r_re.status_code == 200, r_re.text
        d2_second = (await client.get(f"/api/v1/issues/{id2}", headers=headers)).json()
        pairs = [d for d in d2_second["duplicates"] if d["candidate_issue_id"] == id1]
        assert len(pairs) == 1


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f12_duplicate_detection_excludes_self_comparison(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F12-03] Re-triaging an issue never matches the issue against itself as a DuplicateCandidate."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2206,
            title="Self exclusion check __sim__:self22:anchor",
            description="Must never link to self __sim__:self22:anchor",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        r_re = await client.post(f"/api/v1/issues/{issue_id}/re-triage", headers=headers)
        assert r_re.status_code == 200
        detail = (await client.get(f"/api/v1/issues/{issue_id}", headers=headers)).json()
        assert all(d["candidate_issue_id"] != issue_id for d in detail["duplicates"])


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f12_empty_and_non_matching_search_filters(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F12-04] Empty/whitespace search filter returns issues cleanly and non-matching search returns []."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2207,
            title="Istio 502 search edge test",
            description="Gateway timeout.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        for empty_q in ("", "   "):
            r_empty = await client.get("/api/v1/issues", params={"search": empty_q}, headers=headers)
            assert r_empty.status_code == 200, r_empty.text
            assert isinstance(r_empty.json(), list)

        r_none = await client.get(
            "/api/v1/issues",
            params={"search": f"definitely_no_match_{uuid4().hex}"},
            headers=headers,
        )
        assert r_none.status_code == 200
        assert r_none.json() == []


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f12_invalid_priority_and_category_rejected_422(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F12-05] Invalid priority ('P9') and invalid category return 422 on approve and sla_status filter."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2208,
            title="Invalid priority validation 2208",
            description="Istio 502 error.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        r_bad_prio = await client.post(
            f"/api/v1/issues/{issue_id}/approve",
            json={"override_priority": "P9"},
            headers=headers,
        )
        assert r_bad_prio.status_code == 422

        r_bad_cat = await client.post(
            f"/api/v1/issues/{issue_id}/approve",
            json={"override_category": "nonexistent_category"},
            headers=headers,
        )
        assert r_bad_cat.status_code == 422

        r_bad_sla = await client.get("/api/v1/issues", params={"sla_status": "critical"}, headers=headers)
        assert r_bad_sla.status_code == 422


# =============================================================================
# F13: ActionExecutor State Machine & Cross-Repo Cloning (Boundary & Corner Cases)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f13_409_conflict_on_executed_to_approved_transition(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F13-01] Re-approving an already EXECUTED action returns 409 Conflict."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2301,
            title="Istio 502 EXECUTED->APPROVED 409 check",
            description="PeerAuthentication STRICT 502.",
        )
        issue_id = resp.json()["issue_id"]
        detail = await wait_for_issue_triaged(client, headers, issue_id)
        action_id = detail["proposed_actions"][0]["id"]

        r_first = await client.post(f"/api/v1/issues/{issue_id}/approve", json={}, headers=headers)
        assert r_first.status_code == 200, r_first.text

        r_second = await client.post(
            f"/api/v1/issues/{issue_id}/approve",
            json={"action_ids": [action_id]},
            headers=headers,
        )
        assert r_second.status_code == 409, f"Expected 409 on EXECUTED->APPROVED, got {r_second.status_code}: {r_second.text}"


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f13_409_conflict_on_rejected_to_executed_transition(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F13-02] Attempting to approve or retry a REJECTED action returns 409 Conflict."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2302,
            title="Vault PKI REJECTED->EXECUTED 409 check",
            description="x509 SAN mismatch.",
        )
        issue_id = resp.json()["issue_id"]
        detail = await wait_for_issue_triaged(client, headers, issue_id)
        action_id = detail["proposed_actions"][0]["id"]

        r_rej = await client.post(
            f"/api/v1/issues/{issue_id}/reject",
            json={"reason": "Rejected by operator"},
            headers=headers,
        )
        assert r_rej.status_code == 200, r_rej.text

        r_retry = await client.post(f"/api/v1/actions/{action_id}/retry", headers=headers)
        assert r_retry.status_code == 409

        r_app = await client.post(
            f"/api/v1/issues/{issue_id}/approve",
            json={"action_ids": [action_id]},
            headers=headers,
        )
        assert r_app.status_code == 409, f"Expected 409 on REJECTED->EXECUTED, got {r_app.status_code}: {r_app.text}"


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f13_409_conflict_on_draft_to_executed_skipping_approval(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F13-03] Attempting to execute/retry a DRAFT action directly without approval returns 409 Conflict."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2303,
            title="Istio 502 DRAFT->EXECUTED 409 check",
            description="Upstream connect error.",
        )
        issue_id = resp.json()["issue_id"]
        detail = await wait_for_issue_triaged(client, headers, issue_id)
        draft_action = next(a for a in detail["proposed_actions"] if a["status"] == "DRAFT")

        r_retry = await client.post(f"/api/v1/actions/{draft_action['id']}/retry", headers=headers)
        assert r_retry.status_code == 409, f"Expected 409 on DRAFT retry, got {r_retry.status_code}: {r_retry.text}"

        after = (await client.get(f"/api/v1/issues/{issue_id}", headers=headers)).json()
        assert all(a["status"] == "DRAFT" for a in after["proposed_actions"])
        gl_notes = get_gitlab_state(gitlab_http_client)["notes"].get("101:2303", [])
        assert gl_notes == []


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f13_partial_failure_across_multi_actions_records_executed_and_failed(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F13-04] Multi-action approval with one failing GitLab call persists partial EXECUTED + FAILED states."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2304,
            title="Request GRANT ALL on production postgres database",
            description="Need DDL schema migration permissions.",
        )
        issue_id = resp.json()["issue_id"]
        detail = await wait_for_issue_triaged(client, headers, issue_id)
        assert len(detail["proposed_actions"]) >= 2

        # Add a queued clone_issue action targeting a non-existent project (999999 -> 404 on execution)
        r_clone_draft = await client.post(
            f"/api/v1/issues/{issue_id}/clone",
            json={
                "target_project_id": 999999,
                "new_title": "Broken target clone",
                "execute_immediately": False,
            },
            headers=headers,
        )
        assert r_clone_draft.status_code == 200, r_clone_draft.text

        r_app = await client.post(f"/api/v1/issues/{issue_id}/approve", json={}, headers=headers)
        assert r_app.status_code in (200, 207), r_app.text

        after = (await client.get(f"/api/v1/issues/{issue_id}", headers=headers)).json()
        statuses = {a["status"] for a in after["proposed_actions"]}
        assert "EXECUTED" in statuses, f"Expected non-failing actions EXECUTED: {after['proposed_actions']}"
        assert "FAILED" in statuses, f"Expected invalid-target action FAILED: {after['proposed_actions']}"


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f13_clone_target_project_404_handled_cleanly(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F13-05] Immediate clone to non-existent target_project_id=999999 returns 404/502 (never 200/500)."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2305,
            title="Clone 404 target check",
            description="Postgres migration request.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        r_clone = await client.post(
            f"/api/v1/issues/{issue_id}/clone",
            json={
                "target_project_id": 999999,
                "new_title": "Should fail cleanly",
                "execute_immediately": True,
            },
            headers=headers,
        )
        assert r_clone.status_code in (400, 404, 422, 502), (
            f"Expected clean 404/502 on missing target project, got {r_clone.status_code}: {r_clone.text}"
        )


# =============================================================================
# F14: SLA P1-P4 Breach Predictor & Pre-Breach Alerter (Boundary & Corner Cases)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f14_sla_remaining_zero_marks_issue_breached(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F14-01] Issue with remaining_seconds <= 0 (sla_due_at == now) reports sla.status='breached'."""
    if get_live_backend_url():
        async with open_backend_client(mock_env) as client:
            _, headers, _ = await login_user(client, "reviewer")
            r = await client.get("/api/v1/issues", params={"sla_status": "breached"}, headers=headers)
            assert r.status_code == 200
        return

    from app.db.session import async_session_factory
    from app.models.entities import Issue
    from app.tasks.worker import check_sla_breaches_task

    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2401,
            title="Istio 502 SLA exact zero boundary",
            description="Gateway 502.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        exact_now = datetime.now(timezone.utc)
        async with async_session_factory() as db:
            await db.execute(
                update(Issue).where(Issue.id == UUID(issue_id)).values(sla_due_at=exact_now)
            )
            await db.commit()

        await check_sla_breaches_task({})
        detail = (await client.get(f"/api/v1/issues/{issue_id}", headers=headers)).json()
        assert detail["sla"]["remaining_seconds"] <= 0
        assert detail["sla"]["status"] == "breached"


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f14_sla_exact_warning_threshold_boundary_at_risk_vs_ok(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F14-02] SLA transitions cleanly from 'ok' above warning window to 'at_risk' at warning threshold."""
    if get_live_backend_url():
        async with open_backend_client(mock_env) as client:
            _, headers, _ = await login_user(client, "reviewer")
            r = await client.get("/api/v1/issues", params={"sla_status": "at_risk"}, headers=headers)
            assert r.status_code == 200
        return

    from app.db.session import async_session_factory
    from app.models.entities import Issue
    from app.tasks.worker import check_sla_breaches_task

    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2402,
            title="Istio 502 SLA warning boundary",
            description="Gateway 502.",
        )
        issue_id = resp.json()["issue_id"]
        d0 = await wait_for_issue_triaged(client, headers, issue_id)
        target_minutes = d0["sla"]["target_minutes"]
        # Default warning_threshold_pct = 75 -> warning window is remaining <= 25% of target
        warning_window_secs = int(target_minutes * 60 * 0.25)

        # Just outside warning window -> ok
        outside_due = datetime.now(timezone.utc) + timedelta(seconds=warning_window_secs + 60)
        async with async_session_factory() as db:
            await db.execute(
                update(Issue).where(Issue.id == UUID(issue_id)).values(sla_due_at=outside_due)
            )
            await db.commit()
        await check_sla_breaches_task({})
        d_ok = (await client.get(f"/api/v1/issues/{issue_id}", headers=headers)).json()
        assert d_ok["sla"]["status"] == "ok"

        # Just inside warning window -> at_risk
        inside_due = datetime.now(timezone.utc) + timedelta(seconds=max(5, warning_window_secs - 5))
        async with async_session_factory() as db:
            await db.execute(
                update(Issue).where(Issue.id == UUID(issue_id)).values(sla_due_at=inside_due)
            )
            await db.commit()
        await check_sla_breaches_task({})
        d_risk = (await client.get(f"/api/v1/issues/{issue_id}", headers=headers)).json()
        assert d_risk["sla"]["status"] == "at_risk"


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f14_closed_issue_excluded_from_sla_breach_alerts(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
    slack_http_client: httpx.Client,
) -> None:
    """[T2-F14-03] Closed issues never emit Slack or GitLab @mention SLA breach alerts."""
    if get_live_backend_url():
        return

    from app.db.session import async_session_factory
    from app.models.entities import Issue
    from app.tasks.worker import check_sla_breaches_task

    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2403,
            action="open",
            title="Closed issue SLA exclusion 2403",
            description="Istio 502 error.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        # Close via webhook and set past sla_due_at
        await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2403,
            action="close",
            title="Closed issue SLA exclusion 2403",
            description="Resolved.",
        )
        past = datetime.now(timezone.utc) - timedelta(hours=2)
        async with async_session_factory() as db:
            await db.execute(
                update(Issue).where(Issue.id == UUID(issue_id)).values(sla_due_at=past, state="closed", status="closed")
            )
            await db.commit()

        await check_sla_breaches_task({})
        assert get_slack_alerts(slack_http_client)["count"] == 0
        assert get_gitlab_state(gitlab_http_client)["notes"].get("101:2403", []) == []


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f14_slack_500_error_handled_gracefully_by_sla_alerter(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
    slack_http_client: httpx.Client,
) -> None:
    """[T2-F14-04] When mock_slack returns HTTP 500, check_sla_breaches_task handles failure without crashing."""
    if get_live_backend_url():
        return

    from app.db.session import async_session_factory
    from app.models.entities import Issue, SLAAlert
    from app.tasks.worker import check_sla_breaches_task

    slack_http_client.post("/_control/toggle-error", json={"enabled": True}).raise_for_status()
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        rules = (await client.get("/api/v1/rules", headers=admin_headers)).json()
        for pol in rules["sla_policies"]:
            pol["notify_slack"] = True
        assert (await client.put("/api/v1/rules", json=rules, headers=admin_headers)).status_code == 200

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2404,
            title="Istio 502 Slack 500 resilience",
            description="Gateway 502.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, admin_headers, issue_id)

        past = datetime.now(timezone.utc) - timedelta(minutes=15)
        async with async_session_factory() as db:
            await db.execute(update(Issue).where(Issue.id == UUID(issue_id)).values(sla_due_at=past))
            await db.commit()

        # Must not raise
        await check_sla_breaches_task({})

        async with async_session_factory() as db:
            alerts = (
                await db.execute(select(SLAAlert).where(SLAAlert.issue_id == UUID(issue_id), SLAAlert.channel == "slack"))
            ).scalars().all()
            assert alerts, "Expected SLAAlert record noting failed Slack delivery"
            assert all(a.delivered is False for a in alerts)


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f14_dynamic_sla_target_override_via_put_rules(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F14-05] Updating SLA target_resolution_minutes via PUT /rules dynamically updates SLA computation."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        rules = (await client.get("/api/v1/rules", headers=admin_headers)).json()
        for pol in rules["sla_policies"]:
            if pol["priority"] == "P1":
                pol["target_resolution_minutes"] = 20
                pol["target_response_minutes"] = 5
                pol["warning_threshold_pct"] = 50
        r_put = await client.put("/api/v1/rules", json=rules, headers=admin_headers)
        assert r_put.status_code == 200, r_put.text

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2405,
            title="Istio 502 dynamic SLA override",
            description="Gateway returning 502 outage.",
        )
        issue_id = resp.json()["issue_id"]
        detail = await wait_for_issue_triaged(client, admin_headers, issue_id)
        assert detail["sla"] is not None
        if detail["sla"]["priority"] == "P1":
            assert detail["sla"]["target_minutes"] == 20


# =============================================================================
# F15: Golden Few-Shot Feedback Diff Loop (Boundary & Corner Cases)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f15_identical_edited_reply_skips_redundant_golden_example(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F15-01] Approving with edited_reply identical to draft_reply_markdown creates no GoldenExample."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        before = (await client.get("/api/v1/feedback/golden-examples", headers=headers)).json()

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2501,
            title="Istio 502 identical reply check",
            description="PeerAuthentication STRICT 502.",
        )
        issue_id = resp.json()["issue_id"]
        detail = await wait_for_issue_triaged(client, headers, issue_id)
        exact_draft = detail["triage"]["draft_reply_markdown"]

        r_app = await client.post(
            f"/api/v1/issues/{issue_id}/approve",
            json={"edited_reply": exact_draft},
            headers=headers,
        )
        assert r_app.status_code == 200, r_app.text
        assert r_app.json()["golden_example_created"] is False

        after = (await client.get("/api/v1/feedback/golden-examples", headers=headers)).json()
        assert len(after) == len(before)
        assert not any(e["issue_id"] == issue_id for e in after)


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f15_empty_or_whitespace_edited_reply_ignored_for_golden_and_comment(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F15-02] Empty or whitespace-only edited_reply does not wipe draft comment or store blank GoldenExample."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2502,
            title="Istio 502 whitespace edit check",
            description="PeerAuthentication STRICT 502.",
        )
        issue_id = resp.json()["issue_id"]
        detail = await wait_for_issue_triaged(client, headers, issue_id)
        draft_text = detail["triage"]["draft_reply_markdown"]

        r_app = await client.post(
            f"/api/v1/issues/{issue_id}/approve",
            json={"edited_reply": "   \n\t  "},
            headers=headers,
        )
        assert r_app.status_code == 200, r_app.text
        assert r_app.json()["golden_example_created"] is False

        examples = (await client.get("/api/v1/feedback/golden-examples", headers=headers)).json()
        assert not any(e["issue_id"] == issue_id for e in examples)

        gl_notes = get_gitlab_state(gitlab_http_client)["notes"].get("101:2502", [])
        assert gl_notes and gl_notes[-1]["body"].strip() != ""
        assert draft_text[:30] in gl_notes[-1]["body"]


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f15_golden_example_injection_capped_at_max_k(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
    llm_http_client: httpx.Client,
) -> None:
    """[T2-F15-03] When >5 similar golden examples exist, LLM prompt injects at most top-k examples (<= 5)."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        markers = [f"GOLDEN_CAP_MARKER_{idx}" for idx in range(6)]
        for idx, marker in enumerate(markers):
            _, wh = await emit_signed_webhook(
                gitlab_http_client,
                client,
                issue_iid=2510 + idx,
                title=f"Istio 502 PeerAuthentication cap #{idx}",
                description="Envoy upstream connect error 111 under PeerAuthentication STRICT.",
            )
            iid_uuid = wh.json()["issue_id"]
            await wait_for_issue_triaged(client, headers, iid_uuid)
            r_app = await client.post(
                f"/api/v1/issues/{iid_uuid}/approve",
                json={"edited_reply": f"{marker}: switch DestinationRule to ISTIO_MUTUAL."},
                headers=headers,
            )
            assert r_app.status_code == 200

        before = len(get_llm_requests(llm_http_client))
        _, r_probe = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2520,
            title="Istio 502 PeerAuthentication probe",
            description="Envoy upstream connect error 111 under PeerAuthentication STRICT.",
        )
        await wait_for_issue_triaged(client, headers, r_probe.json()["issue_id"])

        new_chat = [
            r for r in get_llm_requests(llm_http_client)[before:] if r["endpoint"] == "/v1/chat/completions"
        ]
        assert new_chat
        prompt_text = "\n".join(str(m.get("content", "")) for m in new_chat[-1]["messages"])
        injected_count = sum(1 for marker in markers if marker in prompt_text)
        assert 1 <= injected_count <= 5, f"Expected capped top-k golden injection (1..5), saw {injected_count}"


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f15_delete_unknown_golden_example_returns_404(
    mock_env: Dict[str, str],
) -> None:
    """[T2-F15-04] Admin DELETE /api/v1/feedback/golden-examples/{unknown_uuid} returns 404."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        resp = await client.delete(
            f"/api/v1/feedback/golden-examples/{uuid4()}",
            headers=admin_headers,
        )
        assert resp.status_code == 404


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f15_reviewer_delete_golden_example_returns_403_and_preserves_row(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F15-05] Reviewer DELETE /api/v1/feedback/golden-examples/{id} returns 403 and keeps example."""
    async with open_backend_client(mock_env) as client:
        _, rev_headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2525,
            title="Istio 502 reviewer delete guard",
            description="PeerAuthentication STRICT 502.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, rev_headers, issue_id)
        await client.post(
            f"/api/v1/issues/{issue_id}/approve",
            json={"edited_reply": "Preserve this golden example against reviewer delete."},
            headers=rev_headers,
        )

        examples = (await client.get("/api/v1/feedback/golden-examples", headers=rev_headers)).json()
        target = next(e for e in examples if e["issue_id"] == issue_id)

        r_del = await client.delete(
            f"/api/v1/feedback/golden-examples/{target['id']}",
            headers=rev_headers,
        )
        assert r_del.status_code == 403

        after = (await client.get("/api/v1/feedback/golden-examples", headers=rev_headers)).json()
        assert any(e["id"] == target["id"] for e in after)


# =============================================================================
# F16: Rules, SLAs, Audit Log & SSE Event Stream (Boundary & Corner Cases)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f16_put_rules_rejects_out_of_range_thresholds_and_warning_pct_422(
    mock_env: Dict[str, str],
) -> None:
    """[T2-F16-01] Thresholds < 0 or > 1 and warning_threshold_pct outside 1..99 return 422."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        base_rules = (await client.get("/api/v1/rules", headers=admin_headers)).json()

        for field, bad_val in (
            ("auto_pilot_confidence_threshold", -0.01),
            ("auto_pilot_confidence_threshold", 1.01),
            ("duplicate_similarity_threshold", -0.5),
            ("duplicate_similarity_threshold", 1.2),
            ("rag_min_confidence", -0.1),
            ("rag_min_confidence", 1.5),
        ):
            bad_payload = dict(base_rules)
            bad_payload[field] = bad_val
            resp = await client.put("/api/v1/rules", json=bad_payload, headers=admin_headers)
            assert resp.status_code == 422, f"{field}={bad_val} expected 422, got {resp.status_code}"

        if base_rules["sla_policies"]:
            for bad_pct in (0, 100):
                bad_sla = dict(base_rules)
                bad_sla["sla_policies"] = [dict(p) for p in base_rules["sla_policies"]]
                bad_sla["sla_policies"][0]["warning_threshold_pct"] = bad_pct
                resp = await client.put("/api/v1/rules", json=bad_sla, headers=admin_headers)
                assert resp.status_code == 422, f"warning_threshold_pct={bad_pct} expected 422"


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f16_put_rules_rejects_sla_p1_greater_or_equal_p2_422(
    mock_env: Dict[str, str],
) -> None:
    """[T2-F16-02] SLA policy ordering where P1 target_resolution_minutes >= P2 returns 422."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        rules = (await client.get("/api/v1/rules", headers=admin_headers)).json()
        bad_policies = [
            {
                "priority": "P1",
                "target_response_minutes": 60,
                "target_resolution_minutes": 300,
                "warning_threshold_pct": 75,
                "notify_slack": True,
                "notify_gitlab_mention": False,
                "escalation_mentions": [],
            },
            {
                "priority": "P2",
                "target_response_minutes": 60,
                "target_resolution_minutes": 240,
                "warning_threshold_pct": 75,
                "notify_slack": True,
                "notify_gitlab_mention": False,
                "escalation_mentions": [],
            },
        ]
        bad_rules = {**rules, "sla_policies": bad_policies}
        resp = await client.put("/api/v1/rules", json=bad_rules, headers=admin_headers)
        assert resp.status_code == 422, f"Expected 422 when P1 >= P2, got {resp.status_code}: {resp.text}"


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f16_sse_reconnect_with_last_event_id_avoids_stale_replay(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F16-03] SSE GET /api/v1/stats/events honors Last-Event-ID without replaying older events."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2601,
            title="SSE event E1",
            description="First SSE audit event.",
        )
        await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=2602,
            title="SSE event E2",
            description="Second SSE audit event.",
        )

        logs = (await client.get("/api/v1/audit-logs", params={"limit": 5}, headers=headers)).json()
        assert len(logs) >= 2
        latest_id = logs[0]["id"]
        older_id = logs[1]["id"]

        async with client.stream(
            "GET",
            "/api/v1/stats/events",
            headers={**headers, "Last-Event-ID": older_id},
        ) as resp:
            assert resp.status_code == 200
            buf = ""
            async for chunk in resp.aiter_text():
                buf += chunk
                if "\n\n" in buf:
                    break
            assert older_id not in buf, f"Stale Last-Event-ID {older_id} was replayed: {buf}"

        async with client.stream(
            "GET",
            "/api/v1/stats/events",
            headers={**headers, "Last-Event-ID": latest_id},
        ) as resp2:
            assert resp2.status_code == 200
            buf2 = ""
            async for chunk in resp2.aiter_text():
                buf2 += chunk
                if "\n\n" in buf2:
                    break
            assert "event: heartbeat" in buf2


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f16_empty_db_stats_zero_division_safe(
    mock_env: Dict[str, str],
) -> None:
    """[T2-F16-04] GET /api/v1/stats handles empty issue/triage tables with 0.0 percentages and latency."""
    if not get_live_backend_url():
        from app.db.session import async_session_factory
        from app.models.entities import DocsDriftCluster, Issue

        await ensure_async_db_loop()
        async with async_session_factory() as db:
            await db.execute(delete(Issue))
            await db.execute(delete(DocsDriftCluster))
            await db.commit()

    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        resp = await client.get("/api/v1/stats", headers=headers)
        assert resp.status_code == 200, resp.text
        stats = resp.json()
        assert stats["total_issues_ingested"] == 0
        assert stats["auto_triaged_count"] == 0
        assert stats["pending_approvals_count"] == 0
        assert stats["auto_pilot_percentage"] == 0.0
        assert stats["avg_triage_latency_seconds"] == 0.0
        assert stats["at_risk_issues"] == []


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f16_audit_logs_multi_filter_and_pagination_bounds(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F16-05] GET /api/v1/audit-logs supports combined filters, disjoint pagination, and high offset -> []."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        for idx in range(3):
            await emit_signed_webhook(
                gitlab_http_client,
                client,
                issue_iid=2610 + idx,
                title=f"Audit pagination issue {idx}",
                description="Audit trail pagination test.",
                author_username="alice.filter",
            )

        page0 = (
            await client.get(
                "/api/v1/audit-logs",
                params={
                    "entity_type": "issue",
                    "event": "webhook_received",
                    "actor": "user:alice.filter",
                    "limit": 1,
                    "offset": 0,
                },
                headers=headers,
            )
        ).json()
        page1 = (
            await client.get(
                "/api/v1/audit-logs",
                params={
                    "entity_type": "issue",
                    "event": "webhook_received",
                    "actor": "user:alice.filter",
                    "limit": 1,
                    "offset": 1,
                },
                headers=headers,
            )
        ).json()
        assert len(page0) == 1 and len(page1) == 1
        assert page0[0]["id"] != page1[0]["id"]
        assert page0[0]["actor"] == "user:alice.filter"

        empty_page = (
            await client.get(
                "/api/v1/audit-logs",
                params={"entity_type": "issue", "limit": 10, "offset": 999999},
                headers=headers,
            )
        ).json()
        assert empty_page == []
