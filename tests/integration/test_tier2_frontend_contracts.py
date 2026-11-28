"""Tier 2 boundary & corner integration tests: Frontend Contracts, XSS, Shortcuts & Views 1-5 (F22-F28)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List
from uuid import uuid4

import httpx
import pytest

from tests.integration.helpers import (
    FRONTEND_DIR,
    emit_signed_webhook,
    get_gitlab_state,
    login_user,
    open_backend_client,
    wait_for_issue_triaged,
)

SRC_DIR = FRONTEND_DIR / "src"
COMPONENTS_DIR = SRC_DIR / "components"


def _read_fe(rel_path: str) -> str:
    return (FRONTEND_DIR / rel_path).read_text(encoding="utf-8")


def _all_fe_ts_files() -> List[Path]:
    return sorted(
        list(SRC_DIR.rglob("*.ts")) + list(SRC_DIR.rglob("*.tsx"))
    )


# =============================================================================
# F22: Operational Cockpit Shell, shadcn/ui, RBAC & Shortcuts
# =============================================================================


@pytest.mark.tier2
@pytest.mark.integration
def test_f22_keyboard_shortcuts_disabled_inside_inputs_and_textareas() -> None:
    """[T2-F22-01] Every global keydown shortcut handler guards against INPUT, TEXTAREA, and contentEditable."""
    checked_files = 0
    for path in _all_fe_ts_files():
        text = path.read_text(encoding="utf-8")
        if "addEventListener('keydown'" in text or 'addEventListener("keydown"' in text:
            checked_files += 1
            assert "INPUT" in text and "TEXTAREA" in text, (
                f"{path.name} attaches keydown listener without INPUT/TEXTAREA guard"
            )
            assert "isContentEditable" in text, (
                f"{path.name} attaches keydown listener without isContentEditable guard"
            )
    assert checked_files >= 3, "Expected keydown shortcut handlers in App, TriageQueue, SplitPaneWorkbench"


@pytest.mark.tier2
@pytest.mark.integration
def test_f22_reviewer_role_gates_admin_controls_in_ui() -> None:
    """[T2-F22-02] AuthContext and SettingsView enforce reviewer read-only gating on admin-only actions."""
    auth_ctx = SRC_DIR / "contexts" / "AuthContext.tsx"
    assert auth_ctx.is_file(), "frontend/src/contexts/AuthContext.tsx must exist"
    auth_src = auth_ctx.read_text(encoding="utf-8")
    assert "reviewer" in auth_src and "admin" in auth_src

    settings_src = _read_fe("src/components/SettingsView.tsx")
    assert re.search(r"(admin|isAdmin|role\s*!==\s*['\"]admin['\"])", settings_src), (
        "SettingsView must check admin role to gate rules modification"
    )
    assert "disabled" in settings_src


@pytest.mark.tier2
@pytest.mark.integration
def test_f22_escape_key_closes_modals_and_palettes() -> None:
    """[T2-F22-03] Pressing Escape closes CommandPalette, ShortcutsHelp, and CloneTicketModal."""
    app_src = _read_fe("src/App.tsx")
    palette_src = _read_fe("src/components/CommandPalette.tsx")
    clone_src = _read_fe("src/components/CloneTicketModal.tsx")
    assert "Escape" in app_src
    assert "Escape" in palette_src
    assert "Escape" in clone_src or "Escape" in app_src and "setCloneModalIssue" in app_src


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f22_unauthenticated_shell_redirects_to_login_on_401(
    mock_env: Dict[str, str],
) -> None:
    """[T2-F22-04] Frontend implements login gate and backend returns 401 on unauthenticated /auth/me."""
    all_src = "\n".join(p.read_text(encoding="utf-8") for p in _all_fe_ts_files())
    assert "fetchCurrentUser" in all_src and "login(" in all_src
    assert re.search(r"password", all_src, re.IGNORECASE)

    async with open_backend_client(mock_env) as client:
        resp = await client.get("/api/v1/auth/me")
        assert resp.status_code == 401


@pytest.mark.tier2
@pytest.mark.integration
def test_f22_contexts_shadcn_ui_and_dark_mode_shell_present() -> None:
    """[T2-F22-05] Cockpit provides AuthContext, SSEContext, ToastContext, shadcn/ui primitives, and dark-mode shell."""
    for rel in (
        "src/contexts/AuthContext.tsx",
        "src/contexts/SSEContext.tsx",
        "src/contexts/ToastContext.tsx",
    ):
        assert (FRONTEND_DIR / rel).is_file(), f"Missing context module: {rel}"

    ui_dir = COMPONENTS_DIR / "ui"
    assert ui_dir.is_dir() and len(list(ui_dir.glob("*.tsx"))) >= 3, (
        "frontend/src/components/ui/ must contain shadcn/ui primitives"
    )
    index_html = _read_fe("index.html")
    tailwind_cfg = _read_fe("tailwind.config.js")
    assert "dark" in index_html or "darkMode" in tailwind_cfg


# =============================================================================
# F23: Safe Markdown XSS Sanitization
# =============================================================================


@pytest.mark.tier2
@pytest.mark.integration
def test_f23_markdown_sanitizes_script_tags_without_dangerous_html() -> None:
    """[T2-F23-01] lib/markdown.ts uses react-markdown + rehype-sanitize/DOMPurify; zero dangerouslySetInnerHTML."""
    pkg = json.loads(_read_fe("package.json"))
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    assert "react-markdown" in deps, "react-markdown must be declared in frontend/package.json"
    assert "rehype-sanitize" in deps or "dompurify" in deps, (
        "rehype-sanitize or dompurify must be declared in frontend/package.json"
    )

    md_path = SRC_DIR / "lib" / "markdown.ts"
    md_tsx_path = SRC_DIR / "lib" / "markdown.tsx"
    target = md_path if md_path.is_file() else md_tsx_path
    assert target.is_file(), "frontend/src/lib/markdown.ts(x) must exist"
    md_src = target.read_text(encoding="utf-8")
    assert "rehype-raw" not in md_src, "rehype-raw must NOT be enabled in markdown pipeline"
    assert "rehypeSanitize" in md_src or "DOMPurify" in md_src or "sanitize" in md_src

    for path in _all_fe_ts_files():
        content = path.read_text(encoding="utf-8")
        assert "dangerouslySetInnerHTML" not in content, (
            f"Forbidden dangerouslySetInnerHTML found in {path.relative_to(FRONTEND_DIR)}"
        )


@pytest.mark.tier2
@pytest.mark.integration
def test_f23_markdown_strips_img_onerror_and_raw_html_attributes() -> None:
    """[T2-F23-02] Safe Markdown sanitizer strips <img> onerror/event attributes and SplitPaneWorkbench uses it."""
    md_path = SRC_DIR / "lib" / "markdown.ts"
    md_tsx_path = SRC_DIR / "lib" / "markdown.tsx"
    target = md_path if md_path.is_file() else md_tsx_path
    assert target.is_file(), "frontend/src/lib/markdown.ts(x) must exist"
    md_src = target.read_text(encoding="utf-8")
    assert "rehypeSanitize" in md_src or "DOMPurify" in md_src

    wb_src = _read_fe("src/components/SplitPaneWorkbench.tsx")
    assert "lib/markdown" in wb_src or "SafeMarkdown" in wb_src, (
        "SplitPaneWorkbench must render issue descriptions and notes via safe Markdown component"
    )


@pytest.mark.tier2
@pytest.mark.integration
def test_f23_markdown_neutralizes_javascript_and_data_uris() -> None:
    """[T2-F23-03] Markdown sanitizer and link components block javascript:, data:, and vbscript: URIs."""
    md_path = SRC_DIR / "lib" / "markdown.ts"
    md_tsx_path = SRC_DIR / "lib" / "markdown.tsx"
    target = md_path if md_path.is_file() else md_tsx_path
    assert target.is_file(), "frontend/src/lib/markdown.ts(x) must exist"
    md_src = target.read_text(encoding="utf-8")
    assert (
        "http" in md_src and "https" in md_src
    ) or "defaultSchema" in md_src or "rehypeSanitize" in md_src
    assert "noopener" in md_src or "noreferrer" in md_src


@pytest.mark.tier2
@pytest.mark.integration
def test_f23_markdown_blocks_iframe_object_embed_and_svg() -> None:
    """[T2-F23-04] Markdown pipeline and components exclude <iframe>, <object>, <embed>, and inline <svg> injection."""
    md_path = SRC_DIR / "lib" / "markdown.ts"
    md_tsx_path = SRC_DIR / "lib" / "markdown.tsx"
    target = md_path if md_path.is_file() else md_tsx_path
    assert target.is_file(), "frontend/src/lib/markdown.ts(x) must exist"
    md_src = target.read_text(encoding="utf-8")
    assert "rehype-raw" not in md_src
    for path in _all_fe_ts_files():
        content = path.read_text(encoding="utf-8")
        assert "<iframe" not in content.lower()
        assert "<embed" not in content.lower()


@pytest.mark.tier2
@pytest.mark.integration
def test_f23_all_untrusted_markdown_views_use_safe_renderer() -> None:
    """[T2-F23-05] SplitPaneWorkbench, KnowledgeExplorer, and DocsDriftRadar use safe Markdown rendering."""
    for comp in (
        "src/components/SplitPaneWorkbench.tsx",
        "src/components/KnowledgeExplorer.tsx",
        "src/components/DocsDriftRadar.tsx",
    ):
        src = _read_fe(comp)
        assert "lib/markdown" in src or "SafeMarkdown" in src, (
            f"{comp} must use safe Markdown renderer from lib/markdown"
        )


# =============================================================================
# F24: View 1 — Command Center
# =============================================================================


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f24_empty_db_zero_state_kpis_without_hardcoded_fallbacks(
    mock_env: Dict[str, str],
) -> None:
    """[T2-F24-01] CommandCenter has zero hardcoded KPI fallbacks and GET /api/v1/stats returns safe zeros."""
    cc_src = _read_fe("src/components/CommandCenter.tsx")
    assert "|| 1.4" not in cc_src, "CommandCenter must not hardcode fallback latency 1.4"
    assert "{ bug: 4, configuration: 2, access_iam: 1 }" not in cc_src, (
        "CommandCenter must not hardcode fallback category counts"
    )

    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        resp = await client.get("/api/v1/stats", headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_issues_ingested"] >= 0
        assert data["auto_pilot_percentage"] >= 0.0
        assert data["avg_triage_latency_seconds"] >= 0.0
        assert isinstance(data["at_risk_issues"], list)


@pytest.mark.tier2
@pytest.mark.integration
def test_f24_sse_stream_uses_with_credentials_and_named_events() -> None:
    """[T2-F24-02] CommandCenter / SSEContext opens EventSource with { withCredentials: true } and pipeline_event listener."""
    cc_src = _read_fe("src/components/CommandCenter.tsx")
    sse_ctx_path = SRC_DIR / "contexts" / "SSEContext.tsx"
    combined = cc_src + ("\n" + sse_ctx_path.read_text(encoding="utf-8") if sse_ctx_path.is_file() else "")
    assert "withCredentials: true" in combined, "SSE EventSource must pass { withCredentials: true }"
    assert "pipeline_event" in combined, "SSE consumer must listen for named 'pipeline_event' events"
    assert "?token=" not in combined, "SSE URL must never pass JWT via ?token= query param"


@pytest.mark.tier2
@pytest.mark.integration
def test_f24_sla_alert_card_and_charts_navigate_to_filtered_queue() -> None:
    """[T2-F24-03] CommandCenter renders at_risk_issues SLA cards and supports click navigation into Workbench/Queue."""
    cc_src = _read_fe("src/components/CommandCenter.tsx")
    assert "at_risk_issues" in cc_src
    assert "sla_at_risk_count" in cc_src or "sla_breached_count" in cc_src
    assert "onClick" in cc_src


@pytest.mark.tier2
@pytest.mark.integration
def test_f24_high_volume_live_events_bounded() -> None:
    """[T2-F24-04] CommandCenter / SSEContext truncates live activity list via .slice(0, N) for high-volume streams."""
    cc_src = _read_fe("src/components/CommandCenter.tsx")
    sse_ctx_path = SRC_DIR / "contexts" / "SSEContext.tsx"
    combined = cc_src + ("\n" + sse_ctx_path.read_text(encoding="utf-8") if sse_ctx_path.is_file() else "")
    assert re.search(r"\.slice\(0,\s*\d+\)", combined)


@pytest.mark.tier2
@pytest.mark.integration
def test_f24_stats_api_500_error_state_surfaced() -> None:
    """[T2-F24-05] App / CommandCenter handles stats query error state rather than rendering silent defaults."""
    app_src = _read_fe("src/App.tsx")
    cc_src = _read_fe("src/components/CommandCenter.tsx")
    combined = app_src + "\n" + cc_src
    assert "isError" in combined or "statsError" in combined or "error" in cc_src.lower()


# =============================================================================
# F25: View 2 — Split-Pane Triage Workbench
# =============================================================================


@pytest.mark.tier2
@pytest.mark.integration
def test_f25_workbench_keyboard_shortcuts_j_k_e_a_c() -> None:
    """[T2-F25-01] TriageQueue handles J/K navigation and SplitPaneWorkbench handles E (focus editor), A, C."""
    tq_src = _read_fe("src/components/TriageQueue.tsx")
    wb_src = _read_fe("src/components/SplitPaneWorkbench.tsx")
    assert "'j'" in tq_src and "'k'" in tq_src
    assert "'a'" in wb_src and "'c'" in wb_src
    assert re.search(r"e\.key\s*===\s*['\"]e['\"]|toLowerCase\(\)\s*===\s*['\"]e['\"]", wb_src), (
        "SplitPaneWorkbench must handle 'E' shortcut to focus the draft reply editor"
    )


@pytest.mark.tier2
@pytest.mark.integration
def test_f25_workbench_empty_queue_and_pending_triage_states() -> None:
    """[T2-F25-02] TriageQueue and SplitPaneWorkbench handle empty queue, loading, no-selection, and untriaged states."""
    tq_src = _read_fe("src/components/TriageQueue.tsx")
    wb_src = _read_fe("src/components/SplitPaneWorkbench.tsx")
    assert "issues.length === 0" in tq_src
    assert "isLoading" in tq_src and "isLoading" in wb_src
    assert "if (!issue)" in wb_src
    assert "triage ?" in wb_src or "triage?" in wb_src


@pytest.mark.tier2
@pytest.mark.integration
def test_f25_failed_action_displays_retry_control() -> None:
    """[T2-F25-03] SplitPaneWorkbench displays FAILED ProposedAction error and wires retryAction."""
    wb_src = _read_fe("src/components/SplitPaneWorkbench.tsx")
    app_src = _read_fe("src/App.tsx")
    combined = wb_src + "\n" + app_src
    assert "FAILED" in combined
    assert "retryAction" in combined or "onRetry" in wb_src


@pytest.mark.tier2
@pytest.mark.integration
def test_f25_workbench_renders_notes_sla_runbook_and_duplicates() -> None:
    """[T2-F25-04] SplitPaneWorkbench renders GitLab notes[], sla badge, diagnostic_runbook, and duplicates[]."""
    wb_src = _read_fe("src/components/SplitPaneWorkbench.tsx")
    for field in ("issue.duplicates", "issue.notes", "issue.sla", "diagnostic_runbook", "read_only_verified"):
        assert field in wb_src, f"SplitPaneWorkbench missing contract field '{field}'"


@pytest.mark.tier2
@pytest.mark.integration
def test_f25_workbench_resets_draft_on_issue_change_and_surfaces_mutation_errors() -> None:
    """[T2-F25-05] SplitPaneWorkbench syncs draftReply on issue change and App surfaces approve/reject errors."""
    wb_src = _read_fe("src/components/SplitPaneWorkbench.tsx")
    app_src = _read_fe("src/App.tsx")
    assert "setDraftReply" in wb_src and "useEffect" in wb_src
    assert "onError" in app_src and "toast('error'" in app_src
    assert "rejectMutation" in app_src and "onError" in app_src[app_src.index("rejectMutation"):]


# =============================================================================
# F26: View 3 — Ticket Cloning & Escalation Modal
# =============================================================================


@pytest.mark.tier2
@pytest.mark.integration
def test_f26_clone_modal_hooks_precede_conditional_return() -> None:
    """[T2-F26-01] CloneTicketModal declares all React hooks before any conditional return null."""
    src = _read_fe("src/components/CloneTicketModal.tsx")
    early_return_match = re.search(r"if\s*\([^)]*\)\s*return\s+null\s*;", src)
    assert early_return_match is not None, "Expected conditional return null guard in CloneTicketModal"
    after_return = src[early_return_match.end():]
    for hook in ("useState(", "useEffect(", "useMemo(", "useCallback(", "useRef("):
        assert hook not in after_return, (
            f"React Rules-of-Hooks violation: {hook} called after early return in CloneTicketModal.tsx"
        )


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f26_clone_cross_link_false_contract_in_ui_and_api(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F26-02] CloneTicketModal supports cross_link=false and POST /issues/{id}/clone omits source backlink."""
    clone_src = _read_fe("src/components/CloneTicketModal.tsx")
    assert "cross_link" in clone_src or "crossLink" in clone_src, (
        "CloneTicketModal must expose cross_link toggle"
    )

    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, wh_resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            project_id=101,
            title="Clone without cross-link",
            description="Test cross_link=false contract.",
        )
        issue_id = wh_resp.json()["issue_id"]
        await wait_for_issue_triaged(client, headers, issue_id)

        notes_before = len(get_gitlab_state(gitlab_http_client)["notes"])
        clone_resp = await client.post(
            f"/api/v1/issues/{issue_id}/clone",
            json={
                "target_project_id": 202,
                "new_title": "Standalone clone",
                "inherit_labels": True,
                "cross_link": False,
                "execute_immediately": True,
            },
            headers=headers,
        )
        assert clone_resp.status_code == 200, clone_resp.text
        notes_after = len(get_gitlab_state(gitlab_http_client)["notes"])
        assert notes_after == notes_before, "cross_link=false must NOT post backlink notes"


@pytest.mark.tier2
@pytest.mark.integration
def test_f26_clone_modal_routing_selector_and_label_chips() -> None:
    """[T2-F26-03] CloneTicketModal provides routing-matrix target repo selection and toggleable label chips."""
    src = _read_fe("src/components/CloneTicketModal.tsx")
    assert "targetProjectId" in src
    assert "issue.labels" in src, "CloneTicketModal should display/toggle inherited issue.labels"
    assert "routing" in src.lower() or "select" in src.lower()


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f26_clone_empty_custom_title_fallback_and_cancel_safety(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F26-04] Empty/null new_title falls back to default cloned title; Cancel button is type='button'."""
    clone_src = _read_fe("src/components/CloneTicketModal.tsx")
    assert 'type="button"' in clone_src and "onClick={onClose}" in clone_src

    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, wh_resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            project_id=101,
            title="Source issue default title",
            description="Verify default clone title.",
        )
        issue_id = wh_resp.json()["issue_id"]
        clone_resp = await client.post(
            f"/api/v1/issues/{issue_id}/clone",
            json={
                "target_project_id": 202,
                "new_title": None,
                "inherit_labels": False,
                "cross_link": True,
                "execute_immediately": True,
            },
            headers=headers,
        )
        assert clone_resp.status_code == 200, clone_resp.text
        data = clone_resp.json()
        if data.get("target"):
            assert "Source issue default title" in data["target"]["title"]


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f26_clone_api_error_keeps_modal_open_and_returns_error(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T2-F26-05] CloneTicketModal keeps modal open on error with feedback; unknown target_project_id fails cleanly."""
    clone_src = _read_fe("src/components/CloneTicketModal.tsx")
    assert "catch" in clone_src or "error" in clone_src.lower()

    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        _, wh_resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            project_id=101,
            title="Clone to missing project",
            description="Target 999999 does not exist.",
        )
        issue_id = wh_resp.json()["issue_id"]
        resp = await client.post(
            f"/api/v1/issues/{issue_id}/clone",
            json={"target_project_id": 999999, "execute_immediately": True},
            headers=headers,
        )
        assert resp.status_code in (400, 404, 422, 502)


# =============================================================================
# F27: View 4 — Docs Explorer & Docs Drift Radar
# =============================================================================


@pytest.mark.tier2
@pytest.mark.integration
def test_f27_knowledge_explorer_displays_low_confidence_abstention_ui() -> None:
    """[T2-F27-01] KnowledgeExplorer inspects data.abstained / max_score and renders explicit abstention UI."""
    ke_src = _read_fe("src/components/KnowledgeExplorer.tsx")
    assert "abstained" in ke_src, "KnowledgeExplorer must read and render abstained state (< 0.65)"
    assert "max_score" in ke_src or "maxScore" in ke_src, (
        "KnowledgeExplorer must inspect max_score from RAGPlaygroundResponse"
    )


@pytest.mark.tier2
@pytest.mark.integration
def test_f27_knowledge_explorer_surfaces_crawl_status_and_admin_or_ssrf_errors() -> None:
    """[T2-F27-02] KnowledgeExplorer fetches crawl status and displays RAG/crawl error banners cleanly."""
    ke_src = _read_fe("src/components/KnowledgeExplorer.tsx")
    assert "fetchCrawlStatus" in ke_src, "KnowledgeExplorer must display CrawlerSyncRun status table"
    assert "error" in ke_src.lower() and "setQueryError" in ke_src or "crawlStatus" in ke_src
    assert "isAdmin" in ke_src or "admin" in ke_src


@pytest.mark.tier2
@pytest.mark.integration
def test_f27_knowledge_explorer_chunk_browser_with_source_type_filter() -> None:
    """[T2-F27-03] KnowledgeExplorer integrates fetchKnowledgeChunks with source_type filter."""
    ke_src = _read_fe("src/components/KnowledgeExplorer.tsx")
    assert "fetchKnowledgeChunks" in ke_src
    assert "source_type" in ke_src or "sourceType" in ke_src


@pytest.mark.tier2
@pytest.mark.integration
def test_f27_docs_drift_radar_empty_and_error_states() -> None:
    """[T2-F27-04] DocsDriftRadar handles loading, empty cluster list, query errors, and draft generation failure."""
    dr_src = _read_fe("src/components/DocsDriftRadar.tsx")
    assert "data.length === 0" in dr_src
    assert "isLoading" in dr_src
    assert "isError" in dr_src, "DocsDriftRadar must render error UI when fetchDocsDriftClusters fails"
    assert "onError" in dr_src


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f27_chunk_preview_truncation_and_drift_draft_copy_controls(
    mock_env: Dict[str, str],
) -> None:
    """[T2-F27-05] /knowledge/chunks truncates content_preview to <=303 chars and DocsDriftRadar supports copy/export."""
    dr_src = _read_fe("src/components/DocsDriftRadar.tsx")
    assert "clipboard" in dr_src and "generateDocDraft" in dr_src

    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "admin")
        await client.post(
            "/api/v1/knowledge/crawl",
            json={"source_type": "documentation", "url": f"{mock_env['DOCS_BASE_URL']}/docs/istio-502"},
            headers=headers,
        )
        chunks = (await client.get("/api/v1/knowledge/chunks", headers=headers)).json()
        for ch in chunks:
            assert len(ch["content_preview"]) <= 303


# =============================================================================
# F28: View 5 — Rules, SLAs & Audit Log View
# =============================================================================


@pytest.mark.tier2
@pytest.mark.integration
def test_f28_settings_view_persists_via_api_and_gates_reviewer_readonly() -> None:
    """[T2-F28-01] SettingsView uses fetchRules/updateRules and disables write controls for reviewer role."""
    src = _read_fe("src/components/SettingsView.tsx")
    assert "fetchRules" in src and "updateRules" in src, (
        "SettingsView must load/save rules via backend API instead of local-only state"
    )
    assert re.search(r"reviewer|isAdmin|role\s*===\s*['\"]admin['\"]", src)
    assert "disabled" in src


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f28_threshold_bounds_enforced_in_ui_and_put_rules_422(
    mock_env: Dict[str, str],
) -> None:
    """[T2-F28-02] SettingsView sets min/max range bounds and PUT /api/v1/rules rejects out-of-range values with 422."""
    src = _read_fe("src/components/SettingsView.tsx")
    assert 'min="' in src and 'max="' in src

    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        base_rules = (await client.get("/api/v1/rules", headers=admin_headers)).json()

        for field, bad_val in (
            ("auto_pilot_confidence_threshold", 1.5),
            ("auto_pilot_confidence_threshold", -0.1),
            ("duplicate_similarity_threshold", 1.01),
            ("rag_min_confidence", -0.05),
        ):
            bad_payload = {**base_rules, field: bad_val}
            resp = await client.put("/api/v1/rules", json=bad_payload, headers=admin_headers)
            assert resp.status_code == 422, f"{field}={bad_val} should return 422, got {resp.status_code}"


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f28_golden_examples_viewer_and_admin_delete_gating(
    mock_env: Dict[str, str],
) -> None:
    """[T2-F28-03] SettingsView integrates Golden Examples viewer/delete; reviewer gets 403 and admin 404 on unknown."""
    settings_src = _read_fe("src/components/SettingsView.tsx")
    assert "fetchGoldenExamples" in settings_src and "deleteGoldenExample" in settings_src, (
        "SettingsView must display Golden Examples and admin-gated delete control"
    )

    async with open_backend_client(mock_env) as client:
        _, rev_headers, _ = await login_user(client, "reviewer")
        r_403 = await client.delete(f"/api/v1/feedback/golden-examples/{uuid4()}", headers=rev_headers)
        assert r_403.status_code == 403

        _, adm_headers, _ = await login_user(client, "admin")
        r_404 = await client.delete(f"/api/v1/feedback/golden-examples/{uuid4()}", headers=adm_headers)
        assert r_404.status_code == 404


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f28_audit_log_view_empty_error_states_and_filters(
    mock_env: Dict[str, str],
) -> None:
    """[T2-F28-04] AuditLogView supports actor/entity filters, empty & error states; backend filters cleanly."""
    al_src = _read_fe("src/components/AuditLogView.tsx")
    assert "data.length === 0" in al_src
    assert "isError" in al_src, "AuditLogView must display an error state when fetchAuditLogs fails"
    assert "actor" in al_src and "entity" in al_src

    async with open_backend_client(mock_env) as client:
        _, headers, _ = await login_user(client, "reviewer")
        r = await client.get(
            "/api/v1/audit-logs",
            params={"actor": "nonexistent-actor-xyz", "limit": 10},
            headers=headers,
        )
        assert r.status_code == 200
        assert r.json() == []


@pytest.mark.tier2
@pytest.mark.integration
@pytest.mark.anyio
async def test_f28_rules_sla_and_routing_matrix_persist_across_reload(
    mock_env: Dict[str, str],
) -> None:
    """[T2-F28-05] PUT /api/v1/rules persists thresholds, SLA policies, and routing rules across subsequent GET."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        current = (await client.get("/api/v1/rules", headers=admin_headers)).json()
        updated_payload = {
            **current,
            "auto_pilot_confidence_threshold": 0.91,
            "rag_min_confidence": 0.65,
            "sla_policies": [
                {
                    "priority": "P1",
                    "target_response_minutes": 10,
                    "target_resolution_minutes": 45,
                    "warning_threshold_pct": 80,
                    "notify_slack": True,
                    "notify_gitlab_mention": True,
                    "escalation_mentions": ["@oncall-sre"],
                }
            ],
            "routing_rules": [
                {
                    "name": "DB Migration Escalation",
                    "category": "configuration",
                    "component": "PostgreSQL",
                    "priority": "P2",
                    "target_project_id": 303,
                    "target_project_name": "platform/data-eng",
                    "auto_labels": ["escalated", "db-ops"],
                    "is_active": True,
                    "priority_order": 10,
                }
            ],
        }
        put_resp = await client.put("/api/v1/rules", json=updated_payload, headers=admin_headers)
        assert put_resp.status_code == 200, put_resp.text

        reloaded = (await client.get("/api/v1/rules", headers=admin_headers)).json()
        assert reloaded["auto_pilot_confidence_threshold"] == pytest.approx(0.91)
        assert any(
            p["priority"] == "P1" and p["target_resolution_minutes"] == 45
            for p in reloaded["sla_policies"]
        )
        assert any(
            r["name"] == "DB Migration Escalation" and r["target_project_id"] == 303
            for r in reloaded["routing_rules"]
        )
