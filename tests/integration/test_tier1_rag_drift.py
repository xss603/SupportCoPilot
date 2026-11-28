"""Tier 1 per-feature functional integration tests: Crawler, Hybrid RAG, Grounding, Runbooks & Docs Drift (F17-F21)."""

from __future__ import annotations

import asyncio
import re
from typing import Any, Dict, List, Optional

import httpx
import pytest

from tests.integration.helpers import (
    emit_signed_webhook,
    login_user,
    open_backend_client,
    set_llm_mode,
    wait_for_issue_triaged,
)


async def _trigger_and_wait_crawl(
    client: httpx.AsyncClient,
    headers: Dict[str, str],
    source_type: str,
    url: Optional[str] = None,
    timeout_s: float = 8.0,
) -> List[Dict[str, Any]]:
    body: Dict[str, Any] = {"source_type": source_type}
    if url is not None:
        body["url"] = url
    resp = await client.post("/api/v1/knowledge/crawl", json=body, headers=headers)
    assert resp.status_code == 202, f"Crawl trigger failed: {resp.status_code} {resp.text}"

    deadline = asyncio.get_event_loop().time() + timeout_s
    runs: List[Dict[str, Any]] = []
    while asyncio.get_event_loop().time() < deadline:
        st = await client.get("/api/v1/knowledge/crawl/status", headers=headers)
        assert st.status_code == 200, st.text
        runs = st.json()
        if runs and runs[0]["status"] in ("completed", "failed"):
            return runs
        await asyncio.sleep(0.15)
    return runs


# =============================================================================
# F17: Docs & Academy SSRF-Hardened Crawler + Sample Corpus
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f17_crawl_mock_docs_populates_chunks_and_sync_run(
    mock_env: Dict[str, str],
) -> None:
    """[T1-F17-01] Admin crawl on mock_docs completes CrawlerSyncRun and populates documentation chunks."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        runs = await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )
        assert runs, "Expected at least one CrawlerSyncRun"
        assert runs[0]["status"] == "completed"
        assert runs[0]["pages_crawled"] >= 1
        assert runs[0]["chunks_indexed"] >= 1

        chunks_resp = await client.get(
            "/api/v1/knowledge/chunks",
            params={"source_type": "documentation"},
            headers=admin_headers,
        )
        assert chunks_resp.status_code == 200
        assert len(chunks_resp.json()) >= 1


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f17_crawl_parses_sitemap_and_indexes_multiple_docs_pages(
    mock_env: Dict[str, str],
    docs_http_client: httpx.Client,
) -> None:
    """[T1-F17-02] Crawler discovers pages via mock_docs /sitemap.xml and indexes multiple HTML/MD guides."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        runs = await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )
        assert runs and runs[0]["status"] == "completed"

        req_log = docs_http_client.get("/_control/requests").json()["requests"]
        paths = {r["path"] for r in req_log}
        assert "/sitemap.xml" in paths or "/" in paths
        assert any(p.startswith("/docs/") for p in paths)

        chunks = (
            await client.get(
                "/api/v1/knowledge/chunks",
                params={"limit": 100},
                headers=admin_headers,
            )
        ).json()
        urls = {c["source_url"] for c in chunks}
        assert len(urls) >= 2


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f17_local_runbooks_and_sample_corpus_index_for_reviewer(
    mock_env: Dict[str, str],
) -> None:
    """[T1-F17-03] Reviewer can trigger local runbooks crawl and index offline sample corpus chunks."""
    async with open_backend_client(mock_env) as client:
        _, rev_headers, _ = await login_user(client, "reviewer")
        runs = await _trigger_and_wait_crawl(client, rev_headers, "runbooks")
        assert runs and runs[0]["status"] == "completed"

        chunks = (
            await client.get(
                "/api/v1/knowledge/chunks",
                params={"source_type": "runbook"},
                headers=rev_headers,
            )
        ).json()
        assert len(chunks) >= 1


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f17_crawler_blocks_disallowed_external_domain(
    mock_env: Dict[str, str],
) -> None:
    """[T1-F17-04] Crawler enforces CRAWLER_ALLOWED_DOMAINS and rejects non-allowlisted external domains."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        disallowed_url = "https://evil-unlisted.example.com/docs"
        resp = await client.post(
            "/api/v1/knowledge/crawl",
            json={"source_type": "documentation", "url": disallowed_url},
            headers=admin_headers,
        )
        if resp.status_code in (400, 403, 422):
            return

        assert resp.status_code == 202, resp.text
        runs = (
            await client.get("/api/v1/knowledge/crawl/status", headers=admin_headers)
        ).json()
        assert runs and runs[0]["status"] == "failed"
        chunks = (
            await client.get("/api/v1/knowledge/chunks", headers=admin_headers)
        ).json()
        assert not any("evil-unlisted.example.com" in c["source_url"] for c in chunks)


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f17_crawler_sync_run_records_metadata_and_actor(
    mock_env: Dict[str, str],
) -> None:
    """[T1-F17-05] GET /api/v1/knowledge/crawl/status returns CrawlerSyncRun metadata and triggered_by."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        runs = await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )
        assert runs
        latest = runs[0]
        assert latest["id"]
        assert latest["source"]
        assert latest["base_url"]
        assert latest["started_at"]
        assert latest["finished_at"] is not None
        assert latest["triggered_by"]


# =============================================================================
# F18: Hybrid pgvector + BM25/FTS Retrieval
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f18_playground_retrieves_indexed_chunks_via_hybrid_search(
    mock_env: Dict[str, str],
) -> None:
    """[T1-F18-01] POST /api/v1/knowledge/playground executes hybrid vector+FTS search over indexed docs."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        pg_resp = await client.post(
            "/api/v1/knowledge/playground",
            json={"query": "PeerAuthentication STRICT 502 delayed connect istio", "top_k": 5},
            headers=admin_headers,
        )
        assert pg_resp.status_code == 200, pg_resp.text
        data = pg_resp.json()
        assert len(data["results"]) >= 1
        assert any("istio" in r["source_url"].lower() or "istio" in r["title"].lower() for r in data["results"])
        assert data["max_score"] > 0.0


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f18_playground_filters_by_source_type(
    mock_env: Dict[str, str],
) -> None:
    """[T1-F18-02] POST /api/v1/knowledge/playground respects source_type filter."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(client, admin_headers, "runbooks")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        pg_resp = await client.post(
            "/api/v1/knowledge/playground",
            json={"query": "Istio 502 mTLS", "top_k": 5, "source_type": "documentation"},
            headers=admin_headers,
        )
        assert pg_resp.status_code == 200, pg_resp.text
        results = pg_resp.json()["results"]
        assert results
        assert all(r["source_type"] == "documentation" for r in results)


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f18_playground_respects_top_k_and_descending_rank(
    mock_env: Dict[str, str],
) -> None:
    """[T1-F18-03] Playground enforces top_k bound and returns scores sorted descending."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        pg_resp = await client.post(
            "/api/v1/knowledge/playground",
            json={"query": "kubernetes pod crashloopbackoff vault pki", "top_k": 3},
            headers=admin_headers,
        )
        assert pg_resp.status_code == 200, pg_resp.text
        results = pg_resp.json()["results"]
        assert 1 <= len(results) <= 3
        scores = [r["similarity_score"] for r in results]
        assert scores == sorted(scores, reverse=True)


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f18_chunks_listing_paginates_and_filters_by_source_type(
    mock_env: Dict[str, str],
) -> None:
    """[T1-F18-04] GET /api/v1/knowledge/chunks supports source_type filter, limit, and offset."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        page1 = (
            await client.get(
                "/api/v1/knowledge/chunks",
                params={"source_type": "documentation", "limit": 2, "offset": 0},
                headers=admin_headers,
            )
        ).json()
        page2 = (
            await client.get(
                "/api/v1/knowledge/chunks",
                params={"source_type": "documentation", "limit": 2, "offset": 2},
                headers=admin_headers,
            )
        ).json()
        assert 1 <= len(page1) <= 2
        if page2:
            ids1 = {c["id"] for c in page1}
            ids2 = {c["id"] for c in page2}
            assert ids1.isdisjoint(ids2)


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f18_triage_attaches_cited_docs_from_hybrid_retrieval(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F18-05] Triage pipeline uses HybridRetriever and attaches cited_docs referencing indexed URLs."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=851,
            title="Istio 502 mTLS PeerAuthentication error",
            description="Gateway returns 502 with delayed connect error 111.",
        )
        detail = await wait_for_issue_triaged(client, admin_headers, resp.json()["issue_id"])
        cited = detail["triage"]["cited_docs"]
        assert len(cited) >= 1
        assert all(c["url"] and c["title"] and 0.0 <= c["score"] <= 1.0 for c in cited)


# =============================================================================
# F19: Strict Citation Grounding & < 0.65 Abstention
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f19_all_cited_doc_urls_exist_in_indexed_doc_chunks(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F19-01] Every URL in triage.cited_docs matches an indexed DocChunk.source_url."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )
        chunks = (
            await client.get(
                "/api/v1/knowledge/chunks", params={"limit": 200}, headers=admin_headers
            )
        ).json()
        valid_urls = {c["source_url"] for c in chunks}
        assert valid_urls

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=861,
            title="Vault PKI TLS certificate renewal failed",
            description="x509 SAN mismatch on vault-agent-init.",
        )
        detail = await wait_for_issue_triaged(client, admin_headers, resp.json()["issue_id"])
        cited = detail["triage"]["cited_docs"]
        assert cited
        assert all(c["url"] in valid_urls for c in cited)


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f19_high_confidence_in_corpus_query_does_not_abstain(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F19-02] In-corpus query with rag_max_score >= 0.65 sets abstained=False and returns grounded citations."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        pg = (
            await client.post(
                "/api/v1/knowledge/playground",
                json={"query": "Istio 502 PeerAuthentication STRICT mTLS", "top_k": 4},
                headers=admin_headers,
            )
        ).json()
        assert pg["max_score"] >= 0.65
        assert pg["abstained"] is False

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=862,
            title="Istio 502 PeerAuthentication STRICT mTLS",
            description="Ingress gateway returns 502 under PeerAuthentication STRICT.",
        )
        detail = await wait_for_issue_triaged(client, admin_headers, resp.json()["issue_id"])
        assert detail["triage"]["abstained"] is False
        assert len(detail["triage"]["cited_docs"]) >= 1


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f19_low_confidence_playground_query_abstains(
    mock_env: Dict[str, str],
) -> None:
    """[T1-F19-03] Out-of-corpus playground query (< 0.65) sets abstained=True."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        pg = (
            await client.post(
                "/api/v1/knowledge/playground",
                json={"query": "__unique_ooc__:quantum_sap_payroll_404", "top_k": 4},
                headers=admin_headers,
            )
        ).json()
        assert pg["max_score"] < 0.65
        assert pg["abstained"] is True


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f19_low_confidence_triage_abstains_and_requires_human_review(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F19-04] Issue with RAG score < 0.65 sets abstained=True, requires_human_approval=True, and does not fabricate citations."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=863,
            title="Quantum ERP __unique_ooc__:abstain_t1",
            description="Proprietary Salesforce SAP payroll module failed.",
        )
        detail = await wait_for_issue_triaged(client, admin_headers, resp.json()["issue_id"])
        triage = detail["triage"]
        assert triage["abstained"] is True
        assert triage["requires_human_approval"] is True
        assert triage["cited_docs"] == []


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f19_ungrounded_hallucinated_urls_stripped_from_citations(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
    llm_http_client: httpx.Client,
) -> None:
    """[T1-F19-05] Citation grounding strips URLs invented by LLM that do not exist in indexed DocChunks."""
    set_llm_mode(
        llm_http_client,
        "normal",
        docs_base_url="https://hallucinated-nonexistent-docs.invalid",
    )
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=864,
            title="Istio 502 hallucinated citation check",
            description="Ingress 502 error under PeerAuthentication.",
        )
        detail = await wait_for_issue_triaged(client, admin_headers, resp.json()["issue_id"])
        for cited in detail["triage"]["cited_docs"]:
            assert "hallucinated-nonexistent-docs.invalid" not in cited["url"]
        assert "hallucinated-nonexistent-docs.invalid" not in detail["triage"]["draft_reply_markdown"]


# =============================================================================
# F20: Auto-Runbook & Read-Only CLI Validator
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f20_istio_triage_attaches_read_only_diagnostic_runbook(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F20-01] Istio 502 issue receives a DiagnosticRunbook with steps, commands, and read_only_verified=True."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=871,
            title="Istio 502 Bad Gateway mTLS ingress",
            description="PeerAuthentication STRICT breaks Envoy upstream connection.",
        )
        detail = await wait_for_issue_triaged(client, admin_headers, resp.json()["issue_id"])
        rb = detail["triage"]["diagnostic_runbook"]
        assert rb is not None
        assert rb["title"]
        assert len(rb["steps"]) >= 1
        assert len(rb["commands"]) >= 1
        assert rb["read_only_verified"] is True


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f20_vault_triage_attaches_read_only_openssl_or_kubectl_commands(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F20-02] Vault PKI issue attaches read-only openssl/kubectl diagnostic commands."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=872,
            title="Vault PKI TLS certificate expired",
            description="x509 tls.crt renewal failed in vault-agent-init.",
        )
        detail = await wait_for_issue_triaged(client, admin_headers, resp.json()["issue_id"])
        rb = detail["triage"]["diagnostic_runbook"]
        assert rb is not None
        assert rb["read_only_verified"] is True
        cmds = " ".join(c["command"] for c in rb["commands"])
        assert any(tool in cmds for tool in ("openssl", "kubectl", "curl", "vault"))


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f20_k8s_triage_attaches_read_only_kubectl_diagnostics(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F20-03] Kubernetes CrashLoopBackOff issue attaches read-only kubectl get/describe/logs/top commands."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=873,
            title="Kubernetes pod CrashLoopBackOff OOMKilled",
            description="Pod restarted with exit code 137.",
        )
        detail = await wait_for_issue_triaged(client, admin_headers, resp.json()["issue_id"])
        rb = detail["triage"]["diagnostic_runbook"]
        assert rb is not None
        assert rb["read_only_verified"] is True
        assert any("kubectl" in c["command"] for c in rb["commands"])


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f20_runbook_commands_contain_no_mutating_or_chained_shell_operators(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F20-04] All generated DiagnosticRunbook commands are free of mutating verbs and shell chaining."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=874,
            title="Istio 502 Ingress Gateway timeout",
            description="Envoy 502 with PeerAuthentication STRICT.",
        )
        detail = await wait_for_issue_triaged(client, admin_headers, resp.json()["issue_id"])
        rb = detail["triage"]["diagnostic_runbook"]
        assert rb is not None and rb["commands"]

        forbidden_tokens = (";", "&&", "||", "|", ">", "<", "$(", "`")
        mutating_re = re.compile(
            r"\b(delete|apply|patch|edit|replace|exec|rm|chmod|chown|kill|drop|truncate)\b",
            re.IGNORECASE,
        )
        for cmd_obj in rb["commands"]:
            cmd = cmd_obj["command"]
            assert not any(tok in cmd for tok in forbidden_tokens), f"Shell chaining in: {cmd}"
            assert not mutating_re.search(cmd), f"Mutating command in: {cmd}"


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f20_abstained_out_of_corpus_issue_emits_no_unsafe_runbook(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F20-05] Abstained out-of-corpus issue returns diagnostic_runbook=None or read_only_verified=True."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=875,
            title="Quantum ERP __unique_ooc__:runbook_skip",
            description="Unknown proprietary billing system error.",
        )
        detail = await wait_for_issue_triaged(client, admin_headers, resp.json()["issue_id"])
        rb = detail["triage"]["diagnostic_runbook"]
        if rb is not None:
            assert rb["read_only_verified"] is True


# =============================================================================
# F21: Docs Drift Radar & One-Click Doc Draft Generator
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f21_low_confidence_issue_creates_open_docs_drift_cluster(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F21-01] Issue with RAG confidence < 0.65 is recorded in GET /api/v1/knowledge/drift."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=881,
            title="Quantum ERP __unique_ooc__:drift_create",
            description="Unknown SAP quantum ERP ledger error.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, admin_headers, issue_id)

        drift = (await client.get("/api/v1/knowledge/drift", headers=admin_headers)).json()
        assert drift
        match = next((c for c in drift if issue_id in c["sample_issue_ids"]), None)
        assert match is not None
        assert match["status"] == "open"
        assert match["issue_count"] >= 1
        assert match["avg_confidence"] < 0.65


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f21_similar_low_confidence_issues_merge_into_single_cluster(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F21-02] Two semantically similar (< 0.65) out-of-corpus issues merge into one DocsDriftCluster."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        _, r1 = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=882,
            title="Quantum ERP __sim__:driftpair:anchor",
            description="Out of corpus quantum ERP failure __sim__:driftpair:anchor",
        )
        id1 = r1.json()["issue_id"]
        await wait_for_issue_triaged(client, admin_headers, id1)

        _, r2 = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=883,
            title="Quantum ERP __sim__:driftpair:0.90",
            description="Out of corpus quantum ERP failure __sim__:driftpair:0.90",
        )
        id2 = r2.json()["issue_id"]
        await wait_for_issue_triaged(client, admin_headers, id2)

        drift = (await client.get("/api/v1/knowledge/drift", headers=admin_headers)).json()
        merged = next(
            (c for c in drift if id1 in c["sample_issue_ids"] and id2 in c["sample_issue_ids"]),
            None,
        )
        assert merged is not None
        assert merged["issue_count"] >= 2


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f21_drift_endpoint_filters_by_status(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F21-03] GET /api/v1/knowledge/drift?status=open filters clusters cleanly."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=884,
            title="Quantum ERP __unique_ooc__:drift_filter",
            description="Out of corpus ERP issue.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, admin_headers, issue_id)

        open_clusters = (
            await client.get(
                "/api/v1/knowledge/drift", params={"status": "open"}, headers=admin_headers
            )
        ).json()
        assert any(issue_id in c["sample_issue_ids"] for c in open_clusters)

        resolved_clusters = (
            await client.get(
                "/api/v1/knowledge/drift",
                params={"status": "resolved"},
                headers=admin_headers,
            )
        ).json()
        assert not any(issue_id in c["sample_issue_ids"] for c in resolved_clusters)


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f21_generate_doc_draft_produces_markdown_and_marks_draft_generated(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F21-04] POST /api/v1/knowledge/drift/{id}/generate-draft outputs Markdown and updates status."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=885,
            title="Quantum ERP __unique_ooc__:drift_draft",
            description="Missing documentation for Quantum ERP connector.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, admin_headers, issue_id)

        clusters = (await client.get("/api/v1/knowledge/drift", headers=admin_headers)).json()
        cluster = next(c for c in clusters if issue_id in c["sample_issue_ids"])

        r_draft = await client.post(
            f"/api/v1/knowledge/drift/{cluster['id']}/generate-draft",
            headers=admin_headers,
        )
        assert r_draft.status_code == 200, r_draft.text
        draft_data = r_draft.json()
        assert draft_data["cluster_id"] == cluster["id"]
        assert draft_data["title"]
        assert "#" in draft_data["markdown_draft"]
        assert draft_data["status"] == "draft_generated"

        updated = (
            await client.get(
                "/api/v1/knowledge/drift",
                params={"status": "draft_generated"},
                headers=admin_headers,
            )
        ).json()
        assert any(c["id"] == cluster["id"] for c in updated)


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f21_generate_doc_draft_synthesizes_from_resolved_thread_notes(
    mock_env: Dict[str, str],
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F21-05] Doc draft generator synthesizes guide content incorporating resolved ticket thread context."""
    async with open_backend_client(mock_env) as client:
        _, admin_headers, _ = await login_user(client, "admin")
        await _trigger_and_wait_crawl(
            client, admin_headers, "documentation", url=mock_env["DOCS_BASE_URL"]
        )

        _, resp = await emit_signed_webhook(
            gitlab_http_client,
            client,
            issue_iid=886,
            title="Quantum ERP __unique_ooc__:drift_thread",
            description="Quantum ERP connector timeout on port 9443.",
        )
        issue_id = resp.json()["issue_id"]
        await wait_for_issue_triaged(client, admin_headers, issue_id)

        await emit_signed_webhook(
            gitlab_http_client,
            client,
            kind="note",
            issue_iid=886,
            note_body="Resolved by increasing quantum_erp_pool_size to 32.",
            author_username="alice.dev",
        )

        clusters = (await client.get("/api/v1/knowledge/drift", headers=admin_headers)).json()
        cluster = next(c for c in clusters if issue_id in c["sample_issue_ids"])
        r_draft = await client.post(
            f"/api/v1/knowledge/drift/{cluster['id']}/generate-draft",
            headers=admin_headers,
        )
        assert r_draft.status_code == 200, r_draft.text
        draft_data = r_draft.json()
        assert draft_data["status"] == "draft_generated"
        assert len(draft_data["markdown_draft"].strip()) > 40
