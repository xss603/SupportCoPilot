"""Tier 1 per-feature functional integration tests: Frontend Cockpit & View Contracts (F22-F28)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest

from tests.integration.helpers import (
    FRONTEND_DIR,
    emit_signed_webhook,
    load_openapi_spec,
    load_ts_api,
    load_ts_types,
    login_user,
    open_backend_client,
    wait_for_issue_triaged,
)

SRC_DIR = FRONTEND_DIR / "src"


def _read_frontend_file(rel_path: str) -> str:
    return (FRONTEND_DIR / rel_path).read_text(encoding="utf-8")


def _all_frontend_sources() -> Dict[Path, str]:
    files: Dict[Path, str] = {}
    for ext in ("*.ts", "*.tsx"):
        for path in SRC_DIR.rglob(ext):
            files[path] = path.read_text(encoding="utf-8")
    return files


# =============================================================================
# F22: Operational Cockpit Shell, shadcn/ui, RBAC & Shortcuts
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
def test_f22_dark_mode_shell_and_shadcn_ui_configured() -> None:
    """[T1-F22-01] Dark-mode shell, components.json, and shadcn/ui primitives exist in frontend/."""
    index_html = _read_frontend_file("index.html")
    assert 'class="dark"' in index_html or "class='dark'" in index_html

    tailwind_cfg = _read_frontend_file("tailwind.config.js")
    assert "darkMode" in tailwind_cfg

    comp_json_path = FRONTEND_DIR / "components.json"
    assert comp_json_path.is_file(), "frontend/components.json must exist for shadcn/ui"
    comp_cfg = json.loads(comp_json_path.read_text(encoding="utf-8"))
    assert "aliases" in comp_cfg

    ui_dir = SRC_DIR / "components" / "ui"
    assert ui_dir.is_dir(), "frontend/src/components/ui/ directory must exist"
    ui_files = list(ui_dir.glob("*.tsx"))
    assert len(ui_files) >= 3, f"Expected >= 3 shadcn/ui primitives, found {ui_files}"


@pytest.mark.tier1
@pytest.mark.integration
def test_f22_contexts_auth_sse_toast_exist_and_wired() -> None:
    """[T1-F22-02] AuthContext, SSEContext, and ToastContext exist under frontend/src/contexts/."""
    ctx_dir = SRC_DIR / "contexts"
    assert ctx_dir.is_dir(), "frontend/src/contexts/ must exist"
    for fname in ("AuthContext.tsx", "SSEContext.tsx", "ToastContext.tsx"):
        assert (ctx_dir / fname).is_file(), f"Missing context provider: {fname}"

    boot_text = _read_frontend_file("src/App.tsx") + "\n" + _read_frontend_file("src/main.tsx")
    assert "AuthContext" in boot_text or "AuthProvider" in boot_text
    assert "SSEContext" in boot_text or "SSEProvider" in boot_text
    assert "ToastContext" in boot_text or "ToastProvider" in boot_text


@pytest.mark.tier1
@pytest.mark.integration
def test_f22_auth_flow_uses_login_api_with_role_awareness_and_no_query_token() -> None:
    """[T1-F22-03] Frontend implements login flow, role awareness, credentials: include, and zero ?token= URLs."""
    all_src = "\n".join(_all_frontend_sources().values())
    assert "/auth/login" in all_src
    assert "/auth/me" in all_src
    assert "reviewer" in all_src and "admin" in all_src
    assert "credentials: init.credentials ?? 'include'" in load_ts_api()
    assert "?token=" not in all_src and "&token=" not in all_src


@pytest.mark.tier1
@pytest.mark.integration
def test_f22_sidebar_and_app_expose_all_operational_views() -> None:
    """[T1-F22-04] Sidebar and App.tsx expose all operational cockpit views."""
    sidebar = _read_frontend_file("src/components/Sidebar.tsx")
    app_tsx = _read_frontend_file("src/App.tsx")
    for tab_id in ("command_center", "triage_queue", "knowledge", "drift", "audit", "settings"):
        assert tab_id in sidebar, f"Missing nav tab {tab_id} in Sidebar.tsx"
        assert tab_id in app_tsx, f"Missing view switch {tab_id} in App.tsx"


@pytest.mark.tier1
@pytest.mark.integration
def test_f22_keyboard_shortcuts_wired_and_documented() -> None:
    """[T1-F22-05] Keyboard shortcuts J, K, A, C, E, /, ?, Esc are wired and documented in ShortcutsHelp."""
    combined = (
        _read_frontend_file("src/App.tsx")
        + "\n"
        + _read_frontend_file("src/components/TriageQueue.tsx")
        + "\n"
        + _read_frontend_file("src/components/SplitPaneWorkbench.tsx")
    )
    for key_check in ("'j'", "'k'", "'a'", "'c'", "'e'", "'/'", "'?'", "'Escape'"):
        assert key_check.lower() in combined.lower(), f"Missing keyboard shortcut {key_check}"

    help_tsx = _read_frontend_file("src/components/ShortcutsHelp.tsx")
    for label in ("J / K", "A", "C", "E", "Esc"):
        assert label in help_tsx


# =============================================================================
# F23: Safe Markdown XSS Sanitization
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
def test_f23_package_json_and_markdown_sanitizer_configured() -> None:
    """[T1-F23-01] frontend/package.json includes react-markdown + sanitizer and lib/markdown exists without rehype-raw."""
    pkg = json.loads(_read_frontend_file("package.json"))
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    assert "react-markdown" in deps, "react-markdown must be declared in frontend/package.json"
    assert any(
        san in deps for san in ("rehype-sanitize", "dompurify", "isomorphic-dompurify")
    ), "Markdown sanitizer (rehype-sanitize or dompurify) must be declared in frontend/package.json"

    lib_dir = SRC_DIR / "lib"
    md_files = [p for p in (lib_dir.glob("markdown.*") if lib_dir.is_dir() else [])]
    assert md_files, "frontend/src/lib/markdown.ts(x) must exist"
    md_src = md_files[0].read_text(encoding="utf-8")
    assert "rehype-raw" not in md_src, "rehype-raw must NOT be used"


@pytest.mark.tier1
@pytest.mark.integration
def test_f23_zero_dangerously_set_inner_html_in_frontend_src() -> None:
    """[T1-F23-02] No file in frontend/src/** uses dangerouslySetInnerHTML."""
    for path, content in _all_frontend_sources().items():
        assert "dangerouslySetInnerHTML" not in content, (
            f"Forbidden dangerouslySetInnerHTML found in {path}"
        )


@pytest.mark.tier1
@pytest.mark.integration
def test_f23_workbench_renders_description_notes_and_citations_safely() -> None:
    """[T1-F23-03] SplitPaneWorkbench.tsx uses the safe Markdown renderer for untrusted issue/note/doc text."""
    wb = _read_frontend_file("src/components/SplitPaneWorkbench.tsx")
    assert "markdown" in wb.lower() or "SafeMarkdown" in wb or "ReactMarkdown" in wb
    assert "issue.notes" in wb or ".notes" in wb
    assert "cited_docs" in wb


@pytest.mark.tier1
@pytest.mark.integration
def test_f23_knowledge_and_drift_views_render_markdown_safely() -> None:
    """[T1-F23-04] KnowledgeExplorer.tsx and DocsDriftRadar.tsx use the safe Markdown renderer."""
    ke = _read_frontend_file("src/components/KnowledgeExplorer.tsx")
    dr = _read_frontend_file("src/components/DocsDriftRadar.tsx")
    assert "SafeMarkdown" in ke or "ReactMarkdown" in ke or "lib/markdown" in ke
    assert "SafeMarkdown" in dr or "ReactMarkdown" in dr or "lib/markdown" in dr


@pytest.mark.tier1
@pytest.mark.integration
def test_f23_markdown_sanitizer_enforces_uri_allowlist_and_rel_noopener() -> None:
    """[T1-F23-05] Markdown helper enforces safe URI schemes (http/https/mailto) and rel=noopener noreferrer."""
    lib_dir = SRC_DIR / "lib"
    md_files = [p for p in (lib_dir.glob("markdown.*") if lib_dir.is_dir() else [])]
    assert md_files, "frontend/src/lib/markdown.ts(x) must exist"
    md_src = md_files[0].read_text(encoding="utf-8")
    assert "https" in md_src and "http" in md_src
    assert "noopener" in md_src and "noreferrer" in md_src
    assert "javascript:" in md_src or "sanitize" in md_src.lower()


# =============================================================================
# F24: View 1: Command Center
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
def test_f24_command_center_uses_real_kpis_without_hardcoded_fallbacks() -> None:
    """[T1-F24-01] CommandCenter.tsx displays real DashboardStats KPIs with zero hardcoded fake fallbacks."""
    cc = _read_frontend_file("src/components/CommandCenter.tsx")
    assert "total_issues_ingested" in cc
    assert "auto_pilot_percentage" in cc
    assert "pending_approvals_count" in cc
    assert "avg_triage_latency_seconds" in cc
    assert "|| 1.4" not in cc, "Hardcoded fallback latency '|| 1.4' must be removed"
    assert "{ bug: 4, configuration: 2, access_iam: 1 }" not in cc, (
        "Hardcoded fallback category_distribution must be removed"
    )


@pytest.mark.tier1
@pytest.mark.integration
def test_f24_command_center_renders_sla_countdown_alerts() -> None:
    """[T1-F24-02] CommandCenter.tsx surfaces SLA at-risk / breached countdown alerts."""
    cc = _read_frontend_file("src/components/CommandCenter.tsx")
    assert "at_risk_issues" in cc or "sla_at_risk_count" in cc
    assert "sla_breached_count" in cc or "breached" in cc.lower()


@pytest.mark.tier1
@pytest.mark.integration
def test_f24_command_center_category_and_priority_charts_navigate_with_filter() -> None:
    """[T1-F24-03] CommandCenter.tsx renders category and priority distributions with click-to-filter navigation."""
    cc = _read_frontend_file("src/components/CommandCenter.tsx")
    assert "category_distribution" in cc
    assert "priority_distribution" in cc
    assert "onClick" in cc
    assert "onNavigateToQueue" in cc


@pytest.mark.tier1
@pytest.mark.integration
def test_f24_command_center_subscribes_to_authenticated_sse_pipeline_events() -> None:
    """[T1-F24-04] SSE stream uses withCredentials=true and listens for pipeline_event."""
    sse_combined = _read_frontend_file("src/components/CommandCenter.tsx")
    ctx_sse = SRC_DIR / "contexts" / "SSEContext.tsx"
    if ctx_sse.is_file():
        sse_combined += "\n" + ctx_sse.read_text(encoding="utf-8")
    assert "withCredentials: true" in sse_combined
    assert "pipeline_event" in sse_combined


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f24_backend_stats_contract_matches_ts_dashboard_stats(
    mock_env: Dict[str, str],
) -> None:
    """[T1-F24-05] GET /api/v1/stats response matches frontend DashboardStats TypeScript fields."""
    ts = load_ts_types()
    assert "export interface DashboardStats" in ts
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        resp = await client.get("/api/v1/stats", headers=headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        for key in (
            "total_issues_ingested",
            "auto_triaged_count",
            "pending_approvals_count",
            "auto_pilot_percentage",
            "avg_triage_latency_seconds",
            "sla_at_risk_count",
            "sla_breached_count",
            "docs_drift_clusters_count",
            "at_risk_issues",
            "category_distribution",
            "priority_distribution",
            "recent_activity",
        ):
            assert key in data, f"Missing {key} in /api/v1/stats"
            assert f"{key}:" in ts, f"Missing {key} in frontend/src/types.ts DashboardStats"


# =============================================================================
# F25: View 2: Split-Pane Triage Workbench
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
def test_f25_triage_queue_filters_and_jk_navigation() -> None:
    """[T1-F25-01] TriageQueue.tsx provides status filtering and J/K keyboard navigation."""
    tq = _read_frontend_file("src/components/TriageQueue.tsx")
    assert "onStatusFilterChange" in tq
    assert "pending_approval" in tq and "auto_resolved" in tq and "human_review" in tq
    assert "'j'" in tq.lower() and "'k'" in tq.lower()


@pytest.mark.tier1
@pytest.mark.integration
def test_f25_workbench_renders_notes_sla_and_duplicates() -> None:
    """[T1-F25-02] SplitPaneWorkbench.tsx renders GitLab notes thread, SLA badge, and duplicate cards."""
    wb = _read_frontend_file("src/components/SplitPaneWorkbench.tsx")
    assert "issue.duplicates" in wb
    assert "issue.notes" in wb
    assert "issue.sla" in wb


@pytest.mark.tier1
@pytest.mark.integration
def test_f25_workbench_renders_cited_docs_and_read_only_runbook_box() -> None:
    """[T1-F25-03] SplitPaneWorkbench.tsx renders cited_docs and read-only diagnostic_runbook box."""
    wb = _read_frontend_file("src/components/SplitPaneWorkbench.tsx")
    assert "triage.cited_docs" in wb
    assert "diagnostic_runbook" in wb
    assert "read_only_verified" in wb


@pytest.mark.tier1
@pytest.mark.integration
def test_f25_workbench_composer_supports_edit_approve_reject_retriage_and_retry() -> None:
    """[T1-F25-04] SplitPaneWorkbench.tsx supports draft editing ('E'), approve, reject, re-triage, and action retry."""
    wb = _read_frontend_file("src/components/SplitPaneWorkbench.tsx")
    assert "onApprove" in wb and "onReject" in wb and "onReTriage" in wb
    assert "setDraftReply" in wb
    assert "retry" in wb.lower()
    assert "'e'" in wb.lower()


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f25_issue_detail_api_contract_matches_ts_interface(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F25-05] GET /api/v1/issues/{id} response matches IssueDetail fields in frontend/src/types.ts."""
    ts = load_ts_types()
    assert "export interface IssueDetail" in ts
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=891,
            title="Istio 502 FE contract test",
            description="PeerAuthentication STRICT 502.",
        )
        detail = await wait_for_issue_triaged(client, headers, resp.json()["issue_id"])
        for field in (
            "id",
            "gitlab_id",
            "project_id",
            "iid",
            "title",
            "description",
            "redaction_applied",
            "state",
            "labels",
            "web_url",
            "status",
            "sla",
            "triage",
            "proposed_actions",
            "notes",
            "duplicates",
        ):
            assert field in detail, f"Missing {field} in IssueDetailResponse"
            assert re.search(rf"\b{field}\??:", ts), f"Missing {field} in TS IssueDetail"


# =============================================================================
# F26: View 3: Ticket Cloning & Escalation Modal
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
def test_f26_clone_modal_declares_hooks_before_early_return() -> None:
    """[T1-F26-01] CloneTicketModal.tsx calls all React hooks unconditionally before early return null."""
    modal = _read_frontend_file("src/components/CloneTicketModal.tsx")
    early_idx = modal.find("if (!isOpen")
    assert early_idx != -1, "Expected early return guard in CloneTicketModal.tsx"
    after_early = modal[early_idx:]
    assert not re.search(r"\buse(?:State|Effect|Memo|Callback|Ref)\s*\(", after_early), (
        "React hooks called after conditional return in CloneTicketModal.tsx"
    )


@pytest.mark.tier1
@pytest.mark.integration
def test_f26_clone_modal_supports_target_repo_title_and_context() -> None:
    """[T1-F26-02] CloneTicketModal.tsx exposes target_project_id, new_title, and additional_context inputs."""
    modal = _read_frontend_file("src/components/CloneTicketModal.tsx")
    assert "target_project_id" in modal
    assert "new_title" in modal
    assert "additional_context" in modal


@pytest.mark.tier1
@pytest.mark.integration
def test_f26_clone_modal_supports_inherit_labels_and_cross_link_preview() -> None:
    """[T1-F26-03] CloneTicketModal.tsx exposes inherit_labels and cross_link toggles + backlink preview."""
    modal = _read_frontend_file("src/components/CloneTicketModal.tsx")
    assert "inherit_labels" in modal
    assert "cross_link" in modal


@pytest.mark.tier1
@pytest.mark.integration
def test_f26_app_and_workbench_open_clone_modal_and_submit_api() -> None:
    """[T1-F26-04] App.tsx wires CloneTicketModal to cloneIssue API and C shortcut opens modal."""
    app_tsx = _read_frontend_file("src/App.tsx")
    wb = _read_frontend_file("src/components/SplitPaneWorkbench.tsx")
    assert "<CloneTicketModal" in app_tsx
    assert "cloneIssue(" in app_tsx
    assert "onOpenCloneModal" in wb


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f26_clone_api_client_matches_openapi_and_backend_response(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F26-05] frontend/src/api.ts cloneIssue aligns with openapi.json and live /clone response."""
    api = load_ts_api()
    spec = load_openapi_spec()
    assert "/api/v1/issues/{issue_id}/clone" in spec["paths"]
    assert "`/issues/${issueId}/clone`" in api

    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=892,
            title="Clone contract test",
            description="Needs escalation to project 202.",
        )
        issue_id = resp.json()["issue_id"]
        r_clone = await client.post(
            f"/api/v1/issues/{issue_id}/clone",
            json={"target_project_id": 202, "inherit_labels": True, "cross_link": True},
            headers=headers,
        )
        assert r_clone.status_code == 200, r_clone.text
        data = r_clone.json()
        assert "status" in data
        assert "target" in data or "proposed_action" in data


# =============================================================================
# F27: View 4: Docs Explorer & Docs Drift Radar
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
def test_f27_knowledge_explorer_shows_crawler_sync_status_and_triggers_crawl() -> None:
    """[T1-F27-01] KnowledgeExplorer.tsx integrates fetchCrawlStatus and triggerCrawl."""
    ke = _read_frontend_file("src/components/KnowledgeExplorer.tsx")
    assert "triggerCrawl" in ke
    assert "fetchCrawlStatus" in ke


@pytest.mark.tier1
@pytest.mark.integration
def test_f27_knowledge_explorer_playground_handles_abstained_state() -> None:
    """[T1-F27-02] KnowledgeExplorer.tsx handles RAGPlaygroundResponse.abstained (< 0.65) explicitly."""
    ke = _read_frontend_file("src/components/KnowledgeExplorer.tsx")
    assert "queryRAGPlayground" in ke
    assert "abstained" in ke
    assert "max_score" in ke


@pytest.mark.tier1
@pytest.mark.integration
def test_f27_knowledge_explorer_includes_chunk_browser_with_source_filter() -> None:
    """[T1-F27-03] KnowledgeExplorer.tsx renders Chunk Browser using fetchKnowledgeChunks and source_type filter."""
    ke = _read_frontend_file("src/components/KnowledgeExplorer.tsx")
    assert "fetchKnowledgeChunks" in ke
    assert "source_type" in ke


@pytest.mark.tier1
@pytest.mark.integration
def test_f27_docs_drift_radar_lists_clusters_filters_and_generates_draft() -> None:
    """[T1-F27-04] DocsDriftRadar.tsx uses fetchDocsDriftClusters, status filters, and generateDocDraft."""
    dr = _read_frontend_file("src/components/DocsDriftRadar.tsx")
    assert "fetchDocsDriftClusters" in dr
    assert "generateDocDraft" in dr
    assert "draft_generated" in dr
    assert "Generate Doc Draft" in dr or "Regenerate Draft" in dr


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f27_playground_and_drift_endpoints_match_ts_contracts(
    mock_env: Dict[str, str],
) -> None:
    """[T1-F27-05] Live /knowledge/playground and /knowledge/drift responses match frontend/src/types.ts."""
    ts = load_ts_types()
    assert "export interface RAGPlaygroundResponse" in ts
    assert "export interface DocsDriftCluster" in ts
    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        pg = await client.post(
            "/api/v1/knowledge/playground",
            json={"query": "Istio 502", "top_k": 4},
            headers=headers,
        )
        assert pg.status_code == 200, pg.text
        pg_data = pg.json()
        assert {"results", "max_score", "abstained"}.issubset(pg_data.keys())

        dr = await client.get("/api/v1/knowledge/drift", headers=headers)
        assert dr.status_code == 200, dr.text
        assert isinstance(dr.json(), list)


# =============================================================================
# F28: View 5: Rules, SLAs & Audit Log View
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
def test_f28_settings_view_persists_rules_via_api() -> None:
    """[T1-F28-01] SettingsView.tsx loads and saves rules via fetchRules and updateRules."""
    sv = _read_frontend_file("src/components/SettingsView.tsx")
    assert "fetchRules" in sv
    assert "updateRules" in sv


@pytest.mark.tier1
@pytest.mark.integration
def test_f28_settings_view_renders_thresholds_slas_and_routing_matrix() -> None:
    """[T1-F28-02] SettingsView.tsx binds confidence/duplicate/RAG thresholds, SLA policies, and routing_rules."""
    sv = _read_frontend_file("src/components/SettingsView.tsx")
    assert "auto_pilot_confidence_threshold" in sv
    assert "duplicate_similarity_threshold" in sv
    assert "rag_min_confidence" in sv
    assert "sla_policies" in sv
    assert "routing_rules" in sv


@pytest.mark.tier1
@pytest.mark.integration
def test_f28_settings_view_gates_mutations_to_admin_role() -> None:
    """[T1-F28-03] SettingsView.tsx enforces admin role check for write controls."""
    sv = _read_frontend_file("src/components/SettingsView.tsx")
    assert "admin" in sv
    assert "useAuth" in sv or "role" in sv


@pytest.mark.tier1
@pytest.mark.integration
def test_f28_audit_log_and_golden_examples_viewers_wired() -> None:
    """[T1-F28-04] AuditLogView.tsx and SettingsView.tsx wire fetchAuditLogs, fetchGoldenExamples, deleteGoldenExample."""
    av = _read_frontend_file("src/components/AuditLogView.tsx")
    assert "fetchAuditLogs" in av
    assert "actor" in av and "entity_type" in av
    combined = av + "\n" + _read_frontend_file("src/components/SettingsView.tsx")
    assert "fetchGoldenExamples" in combined
    assert "deleteGoldenExample" in combined


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f28_rules_audit_and_golden_endpoints_match_ts_contracts(
    mock_env: Dict[str, str],
) -> None:
    """[T1-F28-05] Live /rules, /audit-logs, and /feedback/golden-examples match frontend types.ts."""
    ts = load_ts_types()
    for iface in ("PlatformRulesConfig", "AuditLogEntry", "GoldenExample"):
        assert f"export interface {iface}" in ts

    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        r_rules = await client.get("/api/v1/rules", headers=headers)
        assert r_rules.status_code == 200, r_rules.text
        rules_data = r_rules.json()
        for key in (
            "auto_pilot_confidence_threshold",
            "duplicate_similarity_threshold",
            "rag_min_confidence",
            "enable_auto_execution",
            "sla_policies",
            "routing_rules",
        ):
            assert key in rules_data

        r_audit = await client.get("/api/v1/audit-logs", headers=headers)
        assert r_audit.status_code == 200 and isinstance(r_audit.json(), list)

        r_gold = await client.get("/api/v1/feedback/golden-examples", headers=headers)
        assert r_gold.status_code == 200 and isinstance(r_gold.json(), list)
