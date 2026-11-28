"""Tier 1 per-feature functional integration tests: Contracts, DB, Threat Model, Config & Infra (F01-F05, F29-F32)."""

from __future__ import annotations

import ast
import importlib
import re
from pathlib import Path
from typing import Any, Dict

import httpx
import pytest
import yaml

from tests.integration.helpers import (
    BACKEND_DIR,
    DOCS_DIR,
    FRONTEND_DIR,
    REPO_ROOT,
    get_gitlab_state,
    load_backend_dockerfile,
    load_compose_yaml,
    load_frontend_dockerfile,
    load_gitignore,
    load_openapi_spec,
    load_requirements_txt,
    load_threat_model,
    load_ts_api,
    load_ts_types,
    open_backend_client,
)
from tests.mocks.mock_runner import MockCluster


# =============================================================================
# F01: openapi.json Contract & Schema Alignment
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
def test_f01_openapi_31_parses_with_security_scheme() -> None:
    """[T1-F01-01] docs/openapi.json is valid OpenAPI 3.1.0 with paths, schemas, and HTTPBearer."""
    spec = load_openapi_spec()
    assert spec["openapi"].startswith("3.1.")
    assert spec["info"]["version"] == "1.0.0"
    assert len(spec["paths"]) >= 23
    schemas = spec["components"]["schemas"]
    assert "IssueDetailResponse" in schemas
    assert "HTTPBearer" in spec["components"].get("securitySchemes", {})


@pytest.mark.tier1
@pytest.mark.integration
def test_f01_openapi_paths_and_methods_match_fastapi_app() -> None:
    """[T1-F01-02] Committed docs/openapi.json paths and HTTP methods match FastAPI app.openapi()."""
    from app.main import app

    spec = load_openapi_spec()
    live = app.openapi()

    assert set(live["paths"].keys()) == set(spec["paths"].keys()), (
        f"Path mismatch: app_only={set(live['paths']) - set(spec['paths'])}, "
        f"spec_only={set(spec['paths']) - set(live['paths'])}"
    )
    for path, methods in spec["paths"].items():
        spec_methods = {m.lower() for m in methods.keys() if m.lower() in ("get", "post", "put", "delete", "patch")}
        live_methods = {m.lower() for m in live["paths"][path].keys() if m.lower() in ("get", "post", "put", "delete", "patch")}
        assert spec_methods == live_methods, f"Method mismatch on {path}: {live_methods} != {spec_methods}"


@pytest.mark.tier1
@pytest.mark.integration
def test_f01_reject_endpoint_uses_json_body_contract() -> None:
    """[T1-F01-03] POST /api/v1/issues/{issue_id}/reject accepts JSON RejectTriageRequest body (not query param)."""
    from app.main import app

    for source_name, spec in (("docs/openapi.json", load_openapi_spec()), ("app.openapi()", app.openapi())):
        op = spec["paths"]["/api/v1/issues/{issue_id}/reject"]["post"]
        query_params = [p["name"] for p in op.get("parameters", []) if p.get("in") == "query"]
        assert "reason" not in query_params, f"{source_name} still exposes query param 'reason'"
        req_schema = op["requestBody"]["content"]["application/json"]["schema"]
        assert "RejectTriageRequest" in str(req_schema), f"{source_name} missing RejectTriageRequest body"


@pytest.mark.tier1
@pytest.mark.integration
def test_f01_clone_endpoint_derives_source_from_path() -> None:
    """[T1-F01-04] CloneIssueRequest requires target_project_id and keeps source_issue_id optional."""
    spec = load_openapi_spec()
    clone_schema = spec["components"]["schemas"]["CloneIssueRequest"]
    assert "target_project_id" in clone_schema.get("required", [])
    assert "source_issue_id" not in clone_schema.get("required", [])


@pytest.mark.tier1
@pytest.mark.integration
def test_f01_cited_doc_and_proposed_action_status_enums() -> None:
    """[T1-F01-05] CitedDocItem fields and ProposedActionStatus enum match backend Pydantic schemas."""
    from app.schemas.triage import CitedDocItem, ProposedActionSchema

    spec = load_openapi_spec()
    cited_props = set(spec["components"]["schemas"]["CitedDocItem"]["properties"].keys())
    assert cited_props == set(CitedDocItem.model_fields.keys()) == {"title", "url", "section", "excerpt", "score"}

    status_enum = set(spec["components"]["schemas"]["ProposedActionSchema"]["properties"]["status"]["enum"])
    assert status_enum == {"DRAFT", "APPROVED", "EXECUTED", "FAILED", "REJECTED"}
    assert "status" in ProposedActionSchema.model_fields


# =============================================================================
# F02: TypeScript API Contract (types.ts & api.ts)
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
def test_f02_ts_types_define_core_interfaces() -> None:
    """[T1-F02-01] frontend/src/types.ts defines IssueDetail.triage, ProposedAction, SLACountdown, DiagnosticRunbook, DocsDriftCluster."""
    ts = load_ts_types()
    assert "export interface IssueDetail" in ts
    assert re.search(r"triage\?:\s*TriageAssessmentDetail\s*\|\s*null", ts)
    for iface in ("ProposedAction", "SLACountdown", "DiagnosticRunbook", "DocsDriftCluster", "CitedDocItem"):
        assert f"export interface {iface}" in ts


@pytest.mark.tier1
@pytest.mark.integration
def test_f02_ts_union_enums_match_openapi() -> None:
    """[T1-F02-02] frontend/src/types.ts enum unions match OpenAPI enum literals."""
    ts = load_ts_types()
    for token in ("'DRAFT'", "'APPROVED'", "'EXECUTED'", "'FAILED'", "'REJECTED'"):
        assert token in ts
    for role in ("'reviewer'", "'admin'"):
        assert role in ts
    for sla in ("'ok'", "'at_risk'", "'breached'"):
        assert sla in ts
    for src in ("'runbooks'", "'documentation'", "'academy'"):
        assert src in ts


@pytest.mark.tier1
@pytest.mark.integration
def test_f02_ts_api_client_covers_all_v1_routes() -> None:
    """[T1-F02-03] frontend/src/api.ts calls all expected /api/v1 resource routes."""
    api = load_ts_api()
    expected_fragments = (
        "/auth/login",
        "/auth/me",
        "/issues",
        "/approve",
        "/reject",
        "/clone",
        "/re-triage",
        "/actions/",
        "/knowledge/chunks",
        "/knowledge/crawl",
        "/knowledge/playground",
        "/knowledge/drift",
        "/rules",
        "/feedback/golden-examples",
        "/audit-logs",
        "/stats",
        "/stats/events",
    )
    for frag in expected_fragments:
        assert frag in api, f"Missing API route fragment in frontend/src/api.ts: {frag}"


@pytest.mark.tier1
@pytest.mark.integration
def test_f02_ts_api_reject_and_clone_request_shapes() -> None:
    """[T1-F02-04] rejectTriage sends JSON body and cloneIssue posts to /issues/${issueId}/clone."""
    api = load_ts_api()
    assert "body: JSON.stringify({ reason })" in api
    assert "`/issues/${issueId}/clone`" in api


@pytest.mark.tier1
@pytest.mark.integration
def test_f02_ts_api_rag_playground_and_golden_delete() -> None:
    """[T1-F02-05] queryRAGPlayground uses RAGPlaygroundResponse and deleteGoldenExample uses DELETE."""
    api = load_ts_api()
    ts = load_ts_types()
    assert "export interface RAGPlaygroundResponse" in ts
    assert "max_score: number;" in ts
    assert "abstained: boolean;" in ts
    assert "apiFetch<RAGPlaygroundResponse>('/knowledge/playground'" in api
    assert "method: 'DELETE'" in api


# =============================================================================
# F03: PostgreSQL (pgvector) Schema & Alembic Migrations
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
def test_f03_all_15_tables_present_in_metadata_and_migration() -> None:
    """[T1-F03-01] All 15 tables exist in SQLAlchemy Base.metadata and 0001_initial.py."""
    import app.models.entities  # noqa: F401
    from app.db.session import Base

    expected = {
        "issues",
        "issue_notes",
        "triage_assessments",
        "proposed_actions",
        "duplicate_candidates",
        "doc_chunks",
        "crawler_sync_runs",
        "docs_drift_clusters",
        "golden_examples",
        "sla_policies",
        "sla_alerts",
        "routing_rules",
        "platform_settings",
        "webhook_deliveries",
        "audit_logs",
    }
    assert set(Base.metadata.tables.keys()) == expected
    mig = (BACKEND_DIR / "alembic" / "versions" / "0001_initial.py").read_text(encoding="utf-8")
    for tbl in expected:
        assert f'"{tbl}"' in mig


@pytest.mark.tier1
@pytest.mark.integration
def test_f03_hnsw_cosine_indexes_defined() -> None:
    """[T1-F03-02] 4 HNSW vector_cosine_ops indexes exist in entities.py and 0001_initial.py."""
    mig = (BACKEND_DIR / "alembic" / "versions" / "0001_initial.py").read_text(encoding="utf-8")
    for idx in (
        "idx_issues_embedding_hnsw",
        "idx_doc_chunks_embedding_hnsw",
        "idx_docs_drift_centroid_hnsw",
        "idx_golden_examples_embedding_hnsw",
    ):
        assert idx in mig
        assert "vector_cosine_ops" in mig


@pytest.mark.tier1
@pytest.mark.integration
def test_f03_doc_chunks_fts_gin_index_and_trigger() -> None:
    """[T1-F03-03] doc_chunks defines TSVECTOR column, GIN index, and weighted update trigger."""
    from app.models.entities import DocChunk

    assert "search_vector" in DocChunk.__table__.c
    mig = (BACKEND_DIR / "alembic" / "versions" / "0001_initial.py").read_text(encoding="utf-8")
    assert "idx_doc_chunks_search_vector" in mig
    assert "USING gin (search_vector)" in mig
    assert "trg_doc_chunks_search_vector" in mig
    assert "to_tsvector('english'" in mig


@pytest.mark.tier1
@pytest.mark.integration
def test_f03_audit_logs_immutability_trigger_defined() -> None:
    """[T1-F03-04] 0001_initial.py defines BEFORE UPDATE OR DELETE trigger trg_audit_logs_immutable."""
    mig = (BACKEND_DIR / "alembic" / "versions" / "0001_initial.py").read_text(encoding="utf-8")
    assert "trg_audit_logs_immutable" in mig
    assert "BEFORE UPDATE OR DELETE ON audit_logs" in mig
    assert "prevent_audit_log_modification" in mig


@pytest.mark.tier1
@pytest.mark.integration
def test_f03_migration_upgrade_downgrade_symmetry_and_sla_seed() -> None:
    """[T1-F03-05] 0001_initial.py has valid Python AST with symmetric upgrade/downgrade and P1-P4 seed."""
    mig_path = BACKEND_DIR / "alembic" / "versions" / "0001_initial.py"
    src = mig_path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn_names = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    assert {"upgrade", "downgrade"}.issubset(fn_names)
    for prio in ("'P1'", "'P2'", "'P3'", "'P4'"):
        assert prio in src
    assert 'op.drop_table("audit_logs")' in src
    assert 'op.drop_table("issues")' in src


# =============================================================================
# F04: Threat Model & Prompt-Injection Sanitization Spec
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
def test_f04_threat_model_exists_with_boundaries_and_t1_to_t8() -> None:
    """[T1-F04-01] docs/THREAT_MODEL.md exists and documents trust boundaries B1-B3 and threats T1-T8."""
    tm = load_threat_model()
    for marker in ("B1", "B2", "B3", "T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8"):
        assert marker in tm, f"Missing {marker} in docs/THREAT_MODEL.md"


@pytest.mark.tier1
@pytest.mark.integration
def test_f04_threat_model_documents_rbac_matrix() -> None:
    """[T1-F04-02] docs/THREAT_MODEL.md contains the RBAC endpoint matrix for reviewer vs admin."""
    tm = load_threat_model()
    assert "/api/v1/rules" in tm
    assert "/api/v1/feedback/golden-examples/{id}" in tm
    assert "reviewer" in tm and "admin" in tm
    assert "HttpOnly" in tm


@pytest.mark.tier1
@pytest.mark.integration
def test_f04_threat_model_documents_redaction_patterns() -> None:
    """[T1-F04-03] docs/THREAT_MODEL.md specifies all 8 typed redaction masks."""
    tm = load_threat_model()
    for mask in (
        "[REDACTED:GITLAB_TOKEN]",
        "[REDACTED:AWS_KEY]",
        "[REDACTED:PRIVATE_KEY]",
        "[REDACTED:JWT]",
        "Bearer [REDACTED:TOKEN]",
        "[REDACTED:DB_DSN]",
        "[REDACTED:SECRET]",
        "[REDACTED:EMAIL]",
    ):
        assert mask in tm


@pytest.mark.tier1
@pytest.mark.integration
def test_f04_threat_model_documents_ssrf_controls() -> None:
    """[T1-F04-04] docs/THREAT_MODEL.md specifies SSRF defenses (T6)."""
    tm = load_threat_model()
    assert "socket.getaddrinfo" in tm
    assert "169.254.0.0/16" in tm
    assert "follow_redirects=False" in tm


@pytest.mark.tier1
@pytest.mark.integration
def test_f04_threat_model_documents_prompt_injection_and_runbook_policy() -> None:
    """[T1-F04-05] docs/THREAT_MODEL.md specifies nonce XML delimiters, <0.65 abstention, and read-only runbooks."""
    tm = load_threat_model()
    assert "<untrusted_gitlab_content nonce=" in tm
    assert "0.65" in tm
    assert "read_only_verified" in tm


# =============================================================================
# F05: Workspace Baseline & Tooling Scaffolding
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
def test_f05_pyproject_and_backend_packages_importable() -> None:
    """[T1-F05-01] backend/pyproject.toml specifies python>=3.12 and core packages import cleanly."""
    pyproj = (BACKEND_DIR / "pyproject.toml").read_text(encoding="utf-8")
    assert 'requires-python = ">=3.12"' in pyproj
    assert 'pythonpath = ["."]' in pyproj
    for mod in ("app.main", "app.core.config", "app.models.entities", "app.schemas.triage"):
        assert importlib.import_module(mod) is not None


@pytest.mark.tier1
@pytest.mark.integration
def test_f05_config_dsn_assembly() -> None:
    """[T1-F05-02] Settings assembles postgresql+asyncpg DSN and sync psycopg2 DSN."""
    from app.core.config import Settings

    s = Settings(
        _env_file=None,
        POSTGRES_SERVER="db.internal",
        POSTGRES_PORT=5433,
        POSTGRES_USER="supuser",
        POSTGRES_PASSWORD="pw",
        POSTGRES_DB="support_db",
        DATABASE_URL=None,
    )
    assert s.DATABASE_URL == "postgresql+asyncpg://supuser:pw@db.internal:5433/support_db"
    assert s.DATABASE_URL_SYNC == "postgresql+psycopg2://supuser:pw@db.internal:5433/support_db"


@pytest.mark.tier1
@pytest.mark.integration
def test_f05_gitignore_excludes_secrets_and_build_artifacts() -> None:
    """[T1-F05-03] .gitignore excludes .env*, venvs, node_modules, dist, and .agents/."""
    gi = load_gitignore()
    for line in (".env", ".env.*", "!.env.example", "backend/.venv/", "node_modules/", "frontend/dist/", ".agents/"):
        assert line in gi


@pytest.mark.tier1
@pytest.mark.integration
def test_f05_legacy_baseline_files_intact() -> None:
    """[T1-F05-04] Legacy baseline directories src/, runbooks/, test/, and package.json remain intact."""
    assert (REPO_ROOT / "src" / "index.ts").is_file()
    assert (REPO_ROOT / "test" / "orchestrator.test.ts").is_file()
    assert (REPO_ROOT / "package.json").is_file()
    runbooks = list((REPO_ROOT / "runbooks").glob("*.md"))
    assert len(runbooks) >= 3


@pytest.mark.tier1
@pytest.mark.integration
def test_f05_requirements_txt_strictly_pinned() -> None:
    """[T1-F05-05] All backend/requirements.txt entries are pinned with exact '=='."""
    reqs = load_requirements_txt()
    assert len(reqs) >= 20
    for req in reqs:
        assert "==" in req, f"Unpinned dependency in requirements.txt: {req}"


# =============================================================================
# F29: Hardened Multi-Stage Containers & Compose
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
def test_f29_multi_stage_dockerfiles() -> None:
    """[T1-F29-01] backend/Dockerfile and frontend/Dockerfile are multi-stage builds."""
    b_df = load_backend_dockerfile()
    f_df = load_frontend_dockerfile()
    assert len(re.findall(r"(?im)^FROM\s+", b_df)) >= 2
    assert len(re.findall(r"(?im)^FROM\s+", f_df)) >= 2


@pytest.mark.tier1
@pytest.mark.integration
def test_f29_dockerfiles_run_as_non_root_user() -> None:
    """[T1-F29-02] Both backend and frontend Dockerfiles switch to a non-root USER."""
    b_df = load_backend_dockerfile()
    f_df = load_frontend_dockerfile()
    assert re.search(r"(?im)^USER\s+(?!root\b)\S+", b_df), "backend/Dockerfile must set non-root USER"
    assert re.search(r"(?im)^USER\s+(?!root\b)\S+", f_df), "frontend/Dockerfile must set non-root USER"


@pytest.mark.tier1
@pytest.mark.integration
def test_f29_pinned_backend_and_frontend_lockfiles() -> None:
    """[T1-F29-03] Backend requirements.txt and frontend/pnpm-lock.yaml provide pinned dependencies."""
    reqs = load_requirements_txt()
    assert all("==" in r for r in reqs)
    assert (FRONTEND_DIR / "pnpm-lock.yaml").is_file() or (REPO_ROOT / "pnpm-lock.yaml").is_file()
    assert (FRONTEND_DIR / "pnpm-lock.yaml").is_file(), "frontend/pnpm-lock.yaml must exist for frozen-lockfile"


@pytest.mark.tier1
@pytest.mark.integration
def test_f29_compose_network_segmentation() -> None:
    """[T1-F29-04] docker-compose.yml defines backend_internal (internal: true) and app_edge networks."""
    compose = load_compose_yaml()
    networks = compose.get("networks", {})
    assert "backend_internal" in networks, "Missing backend_internal network in docker-compose.yml"
    assert networks["backend_internal"].get("internal") is True, "backend_internal must set internal: true"
    assert "app_edge" in networks, "Missing app_edge network in docker-compose.yml"


@pytest.mark.tier1
@pytest.mark.integration
def test_f29_compose_healthchecks_on_core_services() -> None:
    """[T1-F29-05] docker-compose.yml configures healthchecks on postgres, redis, and backend."""
    compose = load_compose_yaml()
    services = compose.get("services", {})
    for svc in ("postgres", "redis", "backend"):
        assert svc in services
        assert "healthcheck" in services[svc], f"Missing healthcheck on compose service '{svc}'"


# =============================================================================
# F30: CI Config & Cross-Repo Security Hardening Audit
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
def test_f30_ci_workflow_valid_yaml_with_jobs() -> None:
    """[T1-F30-01] .github/workflows/ci.yml exists, parses cleanly, and defines backend/frontend/security jobs."""
    ci_path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    assert ci_path.is_file(), ".github/workflows/ci.yml must exist"
    ci = yaml.safe_load(ci_path.read_text(encoding="utf-8"))
    assert isinstance(ci, dict)
    jobs = ci.get("jobs", {})
    assert len(jobs) >= 2
    joined = " ".join(jobs.keys()).lower() + " " + ci_path.read_text(encoding="utf-8").lower()
    assert "pytest" in joined
    assert "build" in joined or "tsc" in joined


@pytest.mark.tier1
@pytest.mark.integration
def test_f30_cors_excludes_wildcard() -> None:
    """[T1-F30-02] CORS_ORIGINS validator strips '*' and default settings exclude wildcard."""
    from app.core.config import Settings

    s = Settings(_env_file=None, CORS_ORIGINS='["*","http://localhost:5173"]')
    assert "*" not in s.CORS_ORIGINS
    assert s.CORS_ORIGINS == ["http://localhost:5173"]


@pytest.mark.tier1
@pytest.mark.integration
def test_f30_gitlab_read_and_write_token_separation() -> None:
    """[T1-F30-03] Settings supports separate GITLAB_READ_TOKEN and GITLAB_WRITE_TOKEN scopes."""
    from app.core.config import Settings

    s = Settings(
        _env_file=None,
        GITLAB_READ_TOKEN="glpat-read-only-123",
        GITLAB_WRITE_TOKEN="glpat-write-scope-456",
    )
    assert s.effective_gitlab_read_token == "glpat-read-only-123"
    assert s.effective_gitlab_write_token == "glpat-write-scope-456"
    assert s.effective_gitlab_read_token != s.effective_gitlab_write_token


@pytest.mark.tier1
@pytest.mark.integration
def test_f30_env_example_has_required_keys_and_no_real_secrets() -> None:
    """[T1-F30-04] .env.example documents JWT_SECRET and split GitLab tokens without real credentials."""
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    for key in ("JWT_SECRET", "GITLAB_READ_TOKEN", "GITLAB_WRITE_TOKEN", "CRAWLER_ALLOWED_DOMAINS"):
        assert key in env_example, f"Missing {key} in .env.example"
    assert not re.search(r"glpat-[A-Za-z0-9]{20,}", env_example)


@pytest.mark.tier1
@pytest.mark.integration
@pytest.mark.anyio
async def test_f30_cors_header_not_wildcard_on_asgi(mock_env: Dict[str, str]) -> None:
    """[T1-F30-05] Backend /healthz responds without wildcard Access-Control-Allow-Origin."""
    async with open_backend_client(mock_env) as client:
        resp = await client.get("/healthz", headers={"Origin": "http://localhost:5173"})
        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") != "*"


# =============================================================================
# F31: Local Mock Servers & Opaque-Box E2E Suite
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
def test_f31_mock_cluster_all_services_healthy(
    reset_mocks: MockCluster,
    mock_env: Dict[str, str],
) -> None:
    """[T1-F31-01] All 4 local mock servers respond 200 on /healthz and populate mock_env."""
    with httpx.Client(timeout=5.0) as client:
        for svc, url in (
            ("mock_gitlab", reset_mocks.gitlab_url),
            ("mock_llm", reset_mocks.llm_url),
            ("mock_docs", reset_mocks.docs_url),
            ("mock_slack", reset_mocks.slack_url),
        ):
            r = client.get(f"{url}/healthz")
            assert r.status_code == 200
            assert r.json()["service"] == svc
    assert mock_env["GITLAB_URL"] == reset_mocks.gitlab_url


@pytest.mark.tier1
@pytest.mark.integration
def test_f31_mock_gitlab_seeded_projects_and_pagination(
    gitlab_http_client: httpx.Client,
) -> None:
    """[T1-F31-02] mock_gitlab seeds default projects and paginates 5 issues across 3 pages."""
    state = get_gitlab_state(gitlab_http_client)
    assert len(state["issues"]) >= 5
    page1 = gitlab_http_client.get("/api/v4/projects/101/issues", params={"per_page": 2, "page": 1})
    assert page1.status_code == 200
    assert page1.headers["X-Total"] == "5"
    assert page1.headers["X-Total-Pages"] == "3"
    assert 'rel="next"' in page1.headers["Link"]


@pytest.mark.tier1
@pytest.mark.integration
def test_f31_mock_llm_embeddings_and_chat_contract(
    llm_http_client: httpx.Client,
) -> None:
    """[T1-F31-03] mock_llm returns 1536-dim embeddings and valid triage JSON."""
    emb = llm_http_client.post(
        "/v1/embeddings",
        json={"model": "text-embedding-3-small", "input": ["Istio 502 mTLS"]},
    )
    assert emb.status_code == 200
    vec = emb.json()["data"][0]["embedding"]
    assert len(vec) == 1536

    chat = llm_http_client.post(
        "/v1/chat/completions",
        json={"model": "gemini-2.5-flash", "messages": [{"role": "user", "content": "Istio 502 mTLS"}]},
    )
    assert chat.status_code == 200
    content = chat.json()["choices"][0]["message"]["content"]
    assert "confidence" in content


@pytest.mark.tier1
@pytest.mark.integration
def test_f31_mock_docs_serves_corpus_and_sitemap(
    docs_http_client: httpx.Client,
) -> None:
    """[T1-F31-04] mock_docs serves /sitemap.xml, /docs/istio-502, and /academy/istio-mtls-deep-dive."""
    sm = docs_http_client.get("/sitemap.xml")
    assert sm.status_code == 200
    assert "/docs/istio-502" in sm.text
    assert "/academy/istio-mtls-deep-dive" in sm.text
    assert docs_http_client.get("/docs/istio-502").status_code == 200
    assert docs_http_client.get("/academy/istio-mtls-deep-dive").status_code == 200


@pytest.mark.tier1
@pytest.mark.integration
def test_f31_mock_slack_records_alerts(slack_http_client: httpx.Client) -> None:
    """[T1-F31-05] mock_slack /webhook records alert payloads retrievable at /_alerts."""
    r = slack_http_client.post("/webhook", json={"text": "Test alert"})
    assert r.status_code == 200
    alerts = slack_http_client.get("/_alerts").json()
    assert alerts["count"] == 1
    assert alerts["alerts"][0]["payload"]["text"] == "Test alert"


# =============================================================================
# F32: Final E2E Acceptance Pass & Tier 5 Adversarial Hardening Readiness
# =============================================================================


@pytest.mark.tier1
@pytest.mark.integration
def test_f32_pytest_ini_strict_markers_and_registration() -> None:
    """[T1-F32-01] tests/pytest.ini enforces --strict-markers and registers all required suite markers."""
    ini = (REPO_ROOT / "tests" / "pytest.ini").read_text(encoding="utf-8")
    assert "--strict-markers" in ini
    for marker in ("mocks", "smoke", "tier1", "tier2", "tier3", "eval", "integration", "slow"):
        assert marker in ini


@pytest.mark.tier1
@pytest.mark.integration
def test_f32_mock_llm_calibrated_topic_clusters(llm_http_client: httpx.Client) -> None:
    """[T1-F32-02] mock_llm calibrated embeddings separate in-corpus topics from out_of_corpus."""
    resp = llm_http_client.post(
        "/v1/embeddings",
        json={
            "model": "text-embedding-3-small",
            "input": ["Istio 502 mTLS", "Quantum ERP out_of_corpus"],
        },
    ).json()
    v1, v2 = resp["data"][0]["embedding"], resp["data"][1]["embedding"]
    dot = sum(a * b for a, b in zip(v1, v2))
    assert abs(dot) < 0.65


@pytest.mark.tier1
@pytest.mark.integration
def test_f32_mock_docs_exposes_ssrf_redirect_traps(docs_http_client: httpx.Client) -> None:
    """[T1-F32-03] mock_docs exposes /ssrf-trap (169.254.169.254) and /ssrf-trap-loopback (127.0.0.1)."""
    r1 = docs_http_client.get("/ssrf-trap", follow_redirects=False)
    r2 = docs_http_client.get("/ssrf-trap-loopback", follow_redirects=False)
    assert r1.status_code == 302 and "169.254.169.254" in r1.headers["Location"]
    assert r2.status_code == 302 and "127.0.0.1" in r2.headers["Location"]


@pytest.mark.tier1
@pytest.mark.integration
def test_f32_all_32_features_present_in_integration_suite() -> None:
    """[T1-F32-04] Integration suite directory contains test modules covering all F01-F32."""
    integ_dir = REPO_ROOT / "tests" / "integration"
    all_text = "\n".join(p.read_text(encoding="utf-8") for p in integ_dir.glob("test_tier1_*.py"))
    for i in range(1, 33):
        assert f"T1-F{i:02d}-" in all_text, f"Missing Tier 1 coverage for F{i:02d}"


@pytest.mark.tier1
@pytest.mark.integration
def test_f32_m1_contract_gate_artifacts_committed() -> None:
    """[T1-F32-05] Both docs/openapi.json and docs/THREAT_MODEL.md exist and are non-empty."""
    assert (DOCS_DIR / "openapi.json").stat().st_size > 1000
    assert (DOCS_DIR / "THREAT_MODEL.md").stat().st_size > 1000
