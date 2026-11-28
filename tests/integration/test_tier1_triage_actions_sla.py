"""Tier 1 per-feature functional integration tests: Triage, Actions, SLA, Feedback & Rules (F12-F16)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict
from uuid import UUID

import httpx
import pytest
from sqlalchemy import update

from tests.integration.helpers import (
    emit_signed_webhook,
    get_gitlab_state,
    get_llm_requests,
    get_slack_alerts,
    login_user,
    open_backend_client,
    set_llm_mode,
    wait_for_issue_triaged,
)


# =============================================================================
# F12: Triage Classification & Duplicate Detection
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f12_triage_classifies_priority_category_component_and_draft_actions(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F12-01] Triage populates category, P1-P4 priority, component, labels, and DRAFT ProposedActions."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=801,
            title="Istio 502 ingress gateway error",
            description="PeerAuthentication STRICT mTLS causes 502 upstream delayed connect.",
        )
        assert resp.status_code == 202, resp.text
        issue_id = resp.json()["issue_id"]
        detail = await wait_for_issue_triaged(client, headers, issue_id)

        triage = detail["triage"]
        assert triage is not None
        assert triage["category"] in (
            "bug",
            "feature_request",
            "configuration",
            "access_iam",
            "outage",
            "other",
        )
        assert triage["priority"] in ("P1", "P2", "P3", "P4")
        assert isinstance(triage["component"], str) and triage["component"]
        assert 0.0 <= triage["confidence"] <= 1.0
        assert isinstance(triage["suggested_labels"], list)
        assert triage["summary"]
        assert triage["draft_reply_markdown"]
        assert detail["proposed_actions"], "Expected DRAFT proposed_actions after triage"
        assert all(a["status"] == "DRAFT" for a in detail["proposed_actions"])


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f12_deterministic_fallback_when_llm_returns_500(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
    llm_http_client: httpx.Client,
) -> None:
    """[T1-F12-02] When mock_llm returns HTTP 500, deterministic fallback completes triage cleanly."""
    set_llm_mode(llm_http_client, "error_500")
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=802,
            title="Kubernetes CrashLoopBackOff during LLM outage",
            description="Pod OOMKilled exit code 137.",
        )
        assert resp.status_code == 202
        detail = await wait_for_issue_triaged(client, headers, resp.json()["issue_id"])
        assert detail["status"] != "ingested"
        assert detail["triage"] is not None
        assert detail["triage"]["priority"] in ("P1", "P2", "P3", "P4")
        assert detail["triage"]["requires_human_approval"] is True


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f12_duplicate_candidate_detected_above_threshold(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F12-03] Second issue at cosine 0.88 creates a DuplicateCandidate linking to the anchor issue."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, r1 = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=803,
            title="Istio 502 anchor __sim__:t1dup:anchor",
            description="PeerAuthentication mTLS 502 error __sim__:t1dup:anchor",
        )
        assert r1.status_code == 202
        id1 = r1.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, id1)

        _, r2 = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=804,
            title="Istio 502 match __sim__:t1dup:0.88",
            description="PeerAuthentication mTLS 502 error __sim__:t1dup:0.88",
        )
        assert r2.status_code == 202
        id2 = r2.json()["issue_id"]
        detail2 = await wait_for_issue_triaged(client, headers, id2)

        dups = detail2["duplicates"]
        assert len(dups) >= 1
        assert any(
            d["candidate_issue_id"] == id1 and d["similarity_score"] >= 0.82
            for d in dups
        )


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f12_list_issues_sql_filters_and_search(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F12-04] GET /api/v1/issues filters accurately by status, category, priority, search, limit, and offset."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, r1 = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=805,
            title="Istio 502 filtermarker_alpha",
            description="Ingress gateway 502 under PeerAuthentication STRICT.",
        )
        id1 = r1.json()["issue_id"]
        d1 = await wait_for_issue_triaged(client, headers, id1)

        _, r2 = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=806,
            title="Vault PKI filtermarker_beta",
            description="x509 TLS certificate lease expired.",
        )
        id2 = r2.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, id2)

        filtered = await client.get(
            "/api/v1/issues",
            params={
                "status": d1["status"],
                "category": d1["triage"]["category"],
                "priority": d1["triage"]["priority"],
                "search": "filtermarker_alpha",
                "limit": 10,
                "offset": 0,
            },
            headers=headers,
        )
        assert filtered.status_code == 200, filtered.text
        items = filtered.json()
        assert len(items) == 1
        assert items[0]["id"] == id1


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f12_retriage_creates_new_assessment_and_updates_detail(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F12-05] POST /api/v1/issues/{id}/re-triage generates a new TriageAssessment."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=807,
            title="K8s pod CrashLoopBackOff re-triage test",
            description="Container OOMKilled exit code 137.",
        )
        issue_id = resp.json()["issue_id"]
        d1 = await wait_for_issue_triaged(client, headers, issue_id)
        first_triage_id = d1["triage"]["id"]

        r_retriage = await client.post(f"/api/v1/issues/{issue_id}/re-triage", headers=headers)
        assert r_retriage.status_code == 200, r_retriage.text
        retriage_data = r_retriage.json()
        assert retriage_data["status"] == "retriaged"
        assert retriage_data["triage_id"] != first_triage_id

        d2 = (await client.get(f"/api/v1/issues/{issue_id}", headers=headers)).json()
        assert d2["triage"]["id"] == retriage_data["triage_id"]


# =============================================================================
# F13: ActionExecutor State Machine & Cross-Repo Cloning
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f13_approve_transitions_draft_to_executed_and_updates_gitlab(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F13-01] POST /api/v1/issues/{id}/approve transitions DRAFT->APPROVED->EXECUTED and writes to GitLab."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=811,
            title="Istio 502 approval test",
            description="Ingress gateway 502 mTLS issue.",
        )
        issue_id = resp.json()["issue_id"]
        detail = await wait_for_issue_triaged(client, headers, issue_id)
        assert all(a["status"] == "DRAFT" for a in detail["proposed_actions"])

        r_app = await client.post(f"/api/v1/issues/{issue_id}/approve", json={}, headers=headers)
        assert r_app.status_code == 200, r_app.text
        app_data = r_app.json()
        assert app_data["executed_actions"]
        assert all(a["status"] == "EXECUTED" for a in app_data["executed_actions"])

        after = (await client.get(f"/api/v1/issues/{issue_id}", headers=headers)).json()
        assert after["triage"]["approval_status"] == "approved"
        assert all(a["status"] == "EXECUTED" for a in after["proposed_actions"])

        gl_state = get_gitlab_state(gitlab_http_client)
        assert len(gl_state["notes"].get("101:811", [])) >= 1
        gl_issue = next(i for i in gl_state["issues"] if i["project_id"] == 101 and i["iid"] == 811)
        assert "ai-triaged" in gl_issue["labels"]
        write_reqs = [
            req for req in gl_state["api_requests"] if req["method"] in ("POST", "PUT")
        ]
        assert write_reqs
        assert all(
            req.get("private_token") == mock_env["GITLAB_WRITE_TOKEN"]
            for req in write_reqs
        )


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f13_reject_transitions_actions_to_rejected(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F13-02] POST /api/v1/issues/{id}/reject JSON {reason} sets REJECTED and human_review."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=812,
            title="Vault PKI reject test",
            description="TLS SAN mismatch.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        r_rej = await client.post(
            f"/api/v1/issues/{issue_id}/reject",
            json={"reason": "Needs manual cluster inspection"},
            headers=headers,
        )
        assert r_rej.status_code == 200, r_rej.text
        assert r_rej.json()["status"] == "rejected"

        after = (await client.get(f"/api/v1/issues/{issue_id}", headers=headers)).json()
        assert after["status"] == "human_review"
        assert after["triage"]["approval_status"] == "rejected"
        assert after["triage"]["rejection_reason"] == "Needs manual cluster inspection"
        assert all(a["status"] == "REJECTED" for a in after["proposed_actions"])


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f13_failed_action_retries_to_executed_on_recovery(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F13-03] GitLab write outage marks action FAILED; POST /actions/{id}/retry transitions FAILED->EXECUTED."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=813,
            title="Istio 502 retry action test",
            description="Gateway timeout.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        # Exhaust retries by forcing persistent 429 during approve
        gitlab_http_client.post(
            "/_control/set-rate-limit", json={"count": 50, "retry_after": 0}
        ).raise_for_status()
        r_app = await client.post(f"/api/v1/issues/{issue_id}/approve", json={}, headers=headers)
        assert r_app.status_code in (200, 207, 502), r_app.text

        detail_failed = (await client.get(f"/api/v1/issues/{issue_id}", headers=headers)).json()
        failed_actions = [a for a in detail_failed["proposed_actions"] if a["status"] == "FAILED"]
        assert failed_actions, f"Expected FAILED action, got {detail_failed['proposed_actions']}"

        # Recover GitLab mock and retry each FAILED action
        gitlab_http_client.post(
            "/_control/set-rate-limit", json={"count": 0, "retry_after": 0}
        ).raise_for_status()
        for act in failed_actions:
            r_retry = await client.post(f"/api/v1/actions/{act['id']}/retry", headers=headers)
            assert r_retry.status_code == 200, r_retry.text
            assert r_retry.json()["action"]["status"] == "EXECUTED"
            assert r_retry.json()["action"]["retry_count"] >= 1


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f13_clone_creates_downstream_issue_and_source_backlink(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F13-04] POST /api/v1/issues/{id}/clone creates target issue and source backlink using WRITE token."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            project_id=101,
            issue_iid=814,
            title="Postgres DDL permission request",
            description="Need schema migration access in prod.",
            labels=["team::data"],
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        r_clone = await client.post(
            f"/api/v1/issues/{issue_id}/clone",
            json={
                "target_project_id": 202,
                "new_title": "[Escalated] Postgres DDL permission",
                "additional_context": "Approved by platform support.",
                "inherit_labels": True,
                "cross_link": True,
                "execute_immediately": True,
            },
            headers=headers,
        )
        assert r_clone.status_code == 200, r_clone.text
        clone_data = r_clone.json()
        assert clone_data["target"] is not None
        assert clone_data["target"]["project_id"] == 202

        gl_state = get_gitlab_state(gitlab_http_client)
        target_issues = [i for i in gl_state["issues"] if i["project_id"] == 202]
        assert any(i["title"] == "[Escalated] Postgres DDL permission" for i in target_issues)
        assert any("team::data" in i["labels"] for i in target_issues)
        source_notes = gl_state["notes"].get("101:814", [])
        assert any("202" in n["body"] or "Escalated" in n["body"] or "Cloned" in n["body"] for n in source_notes)


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f13_destructive_escalation_action_stays_draft_with_flag(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F13-05] Downstream escalation actions have is_destructive=True and remain DRAFT without approval."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=815,
            title="Request GRANT ALL on production postgres database",
            description="Need DDL schema migration permissions.",
        )
        issue_id = resp.json()["issue_id"]
        detail = await wait_for_issue_triaged(client, headers, issue_id)

        destructive = [
            a
            for a in detail["proposed_actions"]
            if a["action_type"] in ("escalate_downstream", "clone_issue")
        ]
        assert destructive, f"Expected escalation action, got {detail['proposed_actions']}"
        assert all(a["is_destructive"] is True for a in destructive)
        assert all(a["status"] == "DRAFT" for a in destructive)

        gl_state = get_gitlab_state(gitlab_http_client)
        assert not any(i["project_id"] == 303 for i in gl_state["issues"])


# =============================================================================
# F14: SLA P1-P4 Breach Predictor & Pre-Breach Alerter
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f14_sla_countdown_populated_on_issue_detail_and_list(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F14-01] Triaged issue computes sla_due_at, remaining_seconds, and ok SLA countdown."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=821,
            title="Istio 502 SLA countdown test",
            description="Gateway returning 502.",
        )
        issue_id = resp.json()["issue_id"]
        detail = await wait_for_issue_triaged(client, headers, issue_id)

        assert detail["sla"] is not None
        assert detail["sla"]["priority"] in ("P1", "P2", "P3", "P4")
        assert detail["sla"]["target_minutes"] > 0
        assert detail["sla"]["remaining_seconds"] > 0
        assert detail["sla"]["status"] == "ok"

        items = (await client.get("/api/v1/issues", headers=headers)).json()
        match = next(i for i in items if i["id"] == issue_id)
        assert match["sla"] is not None
        assert match["sla"]["status"] == "ok"


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f14_sla_marks_issue_at_risk_within_warning_window(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F14-02] Issue aged past warning threshold reports sla.status='at_risk' via API and monitor."""
    from app.db.session import async_session_factory
    from app.models.entities import Issue
    from app.tasks.worker import check_sla_breaches_task

    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=822,
            title="Istio 502 at-risk SLA test",
            description="Gateway returning 502.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        # Age sla_due_at into the final 10% of the P1 SLA window (at_risk, not breached)
        soon = datetime.now(timezone.utc) + timedelta(minutes=3)
        async with async_session_factory() as db:
            await db.execute(
                update(Issue)
                .where(Issue.id == UUID(issue_id))
                .values(sla_due_at=soon)
            )
            await db.commit()

        await check_sla_breaches_task({})
        detail = (await client.get(f"/api/v1/issues/{issue_id}", headers=headers)).json()
        assert detail["sla"]["status"] == "at_risk"
        assert detail["sla"]["remaining_seconds"] > 0


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f14_sla_marks_issue_breached_when_past_due(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F14-03] Issue past sla_due_at reports sla.status='breached' and remaining_seconds <= 0."""
    from app.db.session import async_session_factory
    from app.models.entities import Issue
    from app.tasks.worker import check_sla_breaches_task

    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=823,
            title="K8s outage breached SLA test",
            description="Pod CrashLoopBackOff outage.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        past = datetime.now(timezone.utc) - timedelta(minutes=10)
        async with async_session_factory() as db:
            await db.execute(
                update(Issue)
                .where(Issue.id == UUID(issue_id))
                .values(sla_due_at=past)
            )
            await db.commit()

        await check_sla_breaches_task({})
        detail = (await client.get(f"/api/v1/issues/{issue_id}", headers=headers)).json()
        assert detail["sla"]["status"] == "breached"
        assert detail["sla"]["remaining_seconds"] <= 0


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f14_sla_alerter_dispatches_slack_and_gitlab_mention_alerts(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
    slack_http_client: httpx.Client,
) -> None:
    """[T1-F14-04] SLA breach monitor posts webhook alert to mock_slack and @mention note to mock_gitlab."""
    from app.db.session import async_session_factory
    from app.models.entities import Issue
    from app.tasks.worker import check_sla_breaches_task

    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        # Ensure notify_slack and notify_gitlab_mention are enabled in SLA policy
        rules = (await client.get("/api/v1/rules", headers=admin_headers)).json()
        for pol in rules["sla_policies"]:
            pol["notify_slack"] = True
            pol["notify_gitlab_mention"] = True
            pol["escalation_mentions"] = ["@oncall-sre"]
        assert (await client.put("/api/v1/rules", json=rules, headers=admin_headers)).status_code == 200

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=824,
            title="Istio 502 SLA alert dispatch",
            description="Ingress gateway 502.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, admin_headers, issue_id)

        soon = datetime.now(timezone.utc) + timedelta(minutes=2)
        async with async_session_factory() as db:
            await db.execute(
                update(Issue).where(Issue.id == UUID(issue_id)).values(sla_due_at=soon)
            )
            await db.commit()

        await check_sla_breaches_task({})

        slack_alerts = get_slack_alerts(slack_http_client)
        assert slack_alerts["count"] >= 1
        assert any("824" in str(a["payload"]) or "Istio" in str(a["payload"]) for a in slack_alerts["alerts"])

        gl_notes = get_gitlab_state(gitlab_http_client)["notes"].get("101:824", [])
        assert any("@" in n["body"] for n in gl_notes)


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f14_sla_alerter_deduplicates_repeat_cron_runs(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
    slack_http_client: httpx.Client,
) -> None:
    """[T1-F14-05] Running SLA monitor repeatedly does not emit duplicate alerts for the same issue/window."""
    from app.db.session import async_session_factory
    from app.models.entities import Issue
    from app.tasks.worker import check_sla_breaches_task

    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=825,
            title="Istio 502 SLA dedup test",
            description="Gateway returning 502.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        soon = datetime.now(timezone.utc) + timedelta(minutes=2)
        async with async_session_factory() as db:
            await db.execute(
                update(Issue).where(Issue.id == UUID(issue_id)).values(sla_due_at=soon)
            )
            await db.commit()

        await check_sla_breaches_task({})
        count_after_first = get_slack_alerts(slack_http_client)["count"]
        assert count_after_first >= 1

        await check_sla_breaches_task({})
        count_after_second = get_slack_alerts(slack_http_client)["count"]
        assert count_after_second == count_after_first


# =============================================================================
# F15: Golden Few-Shot Feedback Diff Loop
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f15_approve_edited_reply_persists_golden_example_diff(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F15-01] Approving with edited_reply stores a GoldenExample diff in PostgreSQL."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=831,
            title="Istio 502 golden diff test",
            description="PeerAuthentication STRICT 502.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        edited = "Verified fix: set DestinationRule TLS mode to ISTIO_MUTUAL."
        r_app = await client.post(
            f"/api/v1/issues/{issue_id}/approve",
            json={"edited_reply": edited},
            headers=headers,
        )
        assert r_app.status_code == 200, r_app.text
        assert r_app.json()["golden_example_created"] is True

        examples = (await client.get("/api/v1/feedback/golden-examples", headers=headers)).json()
        match = next((e for e in examples if e["issue_id"] == issue_id), None)
        assert match is not None
        assert match["edited_reply"] == edited
        assert match["original_reply"] is not None
        assert match["diff_summary"]


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f15_category_priority_and_label_overrides_saved(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F15-02] Approving with category/priority/label overrides captures override fields in GoldenExample."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=832,
            title="Vault PKI override feedback test",
            description="x509 cert expired.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        r_app = await client.post(
            f"/api/v1/issues/{issue_id}/approve",
            json={
                "override_category": "outage",
                "override_priority": "P1",
                "custom_labels": ["priority::critical", "team::security"],
            },
            headers=headers,
        )
        assert r_app.status_code == 200, r_app.text
        assert r_app.json()["golden_example_created"] is True

        examples = (await client.get("/api/v1/feedback/golden-examples", headers=headers)).json()
        match = next((e for e in examples if e["issue_id"] == issue_id), None)
        assert match is not None
        assert match["final_category"] == "outage"
        assert match["final_priority"] == "P1"
        assert "priority::critical" in match["final_labels"]


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f15_secrets_in_edited_reply_redacted_in_golden_example(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F15-03] Secrets/PII pasted into edited_reply are redacted before saving GoldenExample."""
    secret_pat = "".join(["gl", "pat-", "GoldenSecretToken987654321"])
    email = "engineer.secret@corp.example.com"
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=833,
            title="Istio 502 secret in edit test",
            description="Gateway 502 error.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        r_app = await client.post(
            f"/api/v1/issues/{issue_id}/approve",
            json={"edited_reply": f"Rotated token {secret_pat}, ping {email}."},
            headers=headers,
        )
        assert r_app.status_code == 200

        examples = (await client.get("/api/v1/feedback/golden-examples", headers=headers)).json()
        match = next(e for e in examples if e["issue_id"] == issue_id)
        assert secret_pat not in match["edited_reply"]
        assert email not in match["edited_reply"]
        assert "[REDACTED:GITLAB_TOKEN]" in match["edited_reply"]
        assert "[REDACTED:EMAIL]" in match["edited_reply"]


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f15_golden_examples_injected_into_subsequent_llm_prompt(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
    llm_http_client: httpx.Client,
) -> None:
    """[T1-F15-04] Top-k golden examples are injected into subsequent LLM triage prompts for similar issues."""
    marker = "GOLDEN_FEW_SHOT_ISTIO_MARKER_42"
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, r1 = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=834,
            title="Istio 502 PeerAuthentication strict failure",
            description="Envoy upstream connect error 111.",
        )
        id1 = r1.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, id1)
        await client.post(
            f"/api/v1/issues/{id1}/approve",
            json={"edited_reply": f"{marker}: verify DestinationRule ISTIO_MUTUAL."},
            headers=headers,
        )

        before_reqs = len(get_llm_requests(llm_http_client))
        _, r2 = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=835,
            title="Istio 502 PeerAuthentication mTLS failure",
            description="Envoy upstream connect error 111 on checkout.",
        )
        await wait_for_issue_triaged(client, headers, r2.json()["issue_id"])

        new_chat_reqs = [
            r
            for r in get_llm_requests(llm_http_client)[before_reqs:]
            if r["endpoint"] == "/v1/chat/completions"
        ]
        assert new_chat_reqs
        joined_msgs = "\n".join(str(m.get("content", "")) for m in new_chat_reqs[-1]["messages"])
        assert marker in joined_msgs


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f15_admin_deletes_golden_example(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F15-05] Admin can DELETE /api/v1/feedback/golden-examples/{id} and remove it from listing."""
    async with open_backend_client(mock_env) as client:
        _, rev_headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=836,
            title="Istio 502 delete golden test",
            description="Gateway 502.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, rev_headers, issue_id)
        await client.post(
            f"/api/v1/issues/{issue_id}/approve",
            json={"edited_reply": "Temporary golden reply to delete."},
            headers=rev_headers,
        )

        examples = (await client.get("/api/v1/feedback/golden-examples", headers=rev_headers)).json()
        target = next(e for e in examples if e["issue_id"] == issue_id)

        _, admin_headers, _ = await login_user(client, "admin")
        r_del = await client.delete(
            f"/api/v1/feedback/golden-examples/{target['id']}",
            headers=admin_headers,
        )
        assert r_del.status_code == 200, r_del.text
        assert r_del.json()["status"] == "deleted"

        after = (await client.get("/api/v1/feedback/golden-examples", headers=admin_headers)).json()
        assert not any(e["id"] == target["id"] for e in after)


# =============================================================================
# F16: Rules, SLAs, Audit Log & SSE Event Stream
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f16_rules_put_persists_thresholds_sla_policies_and_routing_matrix(
    mock_env: Dict[str, str],
) -> None:
    """[T1-F16-01] GET/PUT /api/v1/rules persists thresholds, SLA policies, and routing_rules."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        rules = (await client.get("/api/v1/rules", headers=admin_headers)).json()
        rules["auto_pilot_confidence_threshold"] = 0.91
        rules["duplicate_similarity_threshold"] = 0.84
        rules["rag_min_confidence"] = 0.67
        if rules["sla_policies"]:
            rules["sla_policies"][0]["target_response_minutes"] = 10
        rules["routing_rules"].append(
            {
                "name": "Route Istio Outage",
                "category": "outage",
                "component": "Istio Ingress",
                "priority": "P1",
                "target_project_id": 202,
                "target_project_name": "platform/infra-core",
                "auto_labels": ["escalated", "team::networking"],
                "is_active": True,
                "priority_order": 10,
            }
        )

        r_put = await client.put("/api/v1/rules", json=rules, headers=admin_headers)
        assert r_put.status_code == 200, r_put.text

        fetched = (await client.get("/api/v1/rules", headers=admin_headers)).json()
        assert fetched["auto_pilot_confidence_threshold"] == pytest.approx(0.91)
        assert fetched["duplicate_similarity_threshold"] == pytest.approx(0.84)
        assert fetched["rag_min_confidence"] == pytest.approx(0.67)
        if fetched["sla_policies"]:
            assert fetched["sla_policies"][0]["target_response_minutes"] == 10
        assert any(r["name"] == "Route Istio Outage" and r["target_project_id"] == 202 for r in fetched["routing_rules"])


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f16_audit_logs_supports_filtering_and_pagination(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F16-02] GET /api/v1/audit-logs filters by entity_type, event, actor, limit, and offset."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=841,
            title="Audit log filter test",
            description="Testing audit log query filters.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        r_logs = await client.get(
            "/api/v1/audit-logs",
            params={"entity_type": "issue", "event": "webhook_received", "limit": 20, "offset": 0},
            headers=headers,
        )
        assert r_logs.status_code == 200, r_logs.text
        logs = r_logs.json()
        assert logs
        assert all(l["entity_type"] == "issue" and l["event"] == "webhook_received" for l in logs)
        assert any(l["entity_id"] == issue_id for l in logs)


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f16_stats_computes_real_latency_counts_and_distributions(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F16-03] GET /api/v1/stats reports live ingested counts, real avg latency, and distributions."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=842,
            title="Istio 502 stats latency test",
            description="PeerAuthentication STRICT 502.",
        )
        await wait_for_issue_triaged(client, headers, resp.json()["issue_id"])

        r_stats = await client.get("/api/v1/stats", headers=headers)
        assert r_stats.status_code == 200, r_stats.text
        stats = r_stats.json()
        assert stats["total_issues_ingested"] >= 1
        assert stats["avg_triage_latency_seconds"] >= 0.0
        assert isinstance(stats["category_distribution"], dict) and sum(stats["category_distribution"].values()) >= 1
        assert isinstance(stats["priority_distribution"], dict) and sum(stats["priority_distribution"].values()) >= 1
        assert isinstance(stats["recent_activity"], list)


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f16_sse_events_emits_pipeline_event_with_id_cursor(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F16-04] GET /api/v1/stats/events emits 'event: pipeline_event' with 'id:' and JSON data."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=843,
            title="SSE pipeline_event check",
            description="Ensure audit event exists for SSE stream.",
        )

        async with client.stream("GET", "/api/v1/stats/events", headers=headers) as resp:
            assert resp.status_code == 200
            assert "text/event-stream" in resp.headers.get("content-type", "")
            buffer = ""
            async for chunk in resp.aiter_text():
                buffer += chunk
                if "\n\n" in buffer:
                    break
            assert "id:" in buffer
            assert "event: pipeline_event" in buffer
            assert "data:" in buffer


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f16_sse_events_emits_heartbeat_when_cursor_is_current(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F16-05] Reconnecting with latest cursor and no new events emits 'event: heartbeat'."""
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=844,
            title="SSE heartbeat check",
            description="Seed latest audit event.",
        )
        logs = (await client.get("/api/v1/audit-logs", params={"limit": 1}, headers=headers)).json()
        assert logs
        latest_id = logs[0]["id"]

        async with client.stream(
            "GET",
            "/api/v1/stats/events",
            params={"cursor": latest_id},
            headers={**headers, "Last-Event-ID": latest_id},
        ) as resp:
            assert resp.status_code == 200
            buffer = ""
            async for chunk in resp.aiter_text():
                buffer += chunk
                if "\n\n" in buffer:
                    break
            assert "event: heartbeat" in buffer
