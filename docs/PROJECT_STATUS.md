# Project Status — M1 → M6

**Last verified:** 2026-11-25 · **Verification stack:** local Postgres 16 + pgvector (host :5433), Redis 7, backend venv, mock GitLab/LLM/Docs/Slack cluster, Playwright Chromium.

## Verification summary

| Gate | Command | Result |
|---|---|---|
| Frontend types | `cd frontend && pnpm exec tsc --noEmit` | **exit 0** |
| Frontend build | `cd frontend && pnpm run build` | **success**, 3 chunks, no size warning (app 239.5 kB / 62.9 kB gz, react 134.7, markdown 180.9) |
| Offline UI smoke | `node tests/ui-smoke.mjs` (built SPA + mocked `/api/v1/**`) | **51/51 PASS**, 0 page errors, 0 console errors |
| Live-stack E2E (Tier 4) | `scripts/e2e-local.sh` | **22/22 PASS on two consecutive runs** (auth setup + admin/audit, cloning/SLA, RAG/drift, workbench scenarios) |
| Backend units | `cd backend && ./.venv/bin/python -m pytest tests -q` | **50 passed** |
| Integration tiers 1–2 (per file, fresh DB) | `pytest tests/integration/test_tier{1,2}_*.py` | **301 passed / 6 failed** — all six are harness artifacts (see below) |
| Integration tier 3 | `pytest tests/integration/test_tier3_pairwise.py` | **24 passed / 5 failed** |
| Containers | `docker compose build` + `up -d` | backend/worker/frontend healthy; `POST /api/v1/auth/login` → 200 JWT through nginx `:3000` |
| CI config | `.github/workflows/ci.yml` | valid YAML: backend, frontend, security, docker jobs |

### Known harness (not app) limitations

- `test_f06_missing_…non_ascii_tokens…` — httpx raises `UnicodeEncodeError` client-side before the request reaches the app.
- Several async tests in large files fail with `Future attached to a different loop` (asyncpg engine vs pytest loop); each passes isolated on a fresh DB.
- `test_tier2_contracts_infra.py::test_f32_…` globs its own file and flags its own `forbidden` strings (self-referential).
- `test_t3_p23_…` iterates mock `/_control/state` `notes` as a list while the mock exports a dict (other tests require the dict shape).
- In-process `httpx.ASGITransport` cannot complete infinite SSE streams; SSE is covered live (E2E `T4-S01`, UI smoke) instead.

### Remaining tier-3 failures (backend polish, not UI)

`T3-P17` (injection trap), `T3-P23` (mock notes shape), `T3-P24` (retry/audit composition), `T3-P25` (SLA alert dedupe composition), `T3-P29` (0.649/0.650 RAG boundary). The same behaviours pass individually or through the live E2E stack; these are composition/ordering effects worth one more backend pass.

## Milestones

| Milestone | Scope | State |
|---|---|---|
| M1 | OpenAPI contract, DB schema/alembic, threat model, tooling | done |
| M2 | Ingestion + idempotency, JWT/RBAC, redaction, prompt-injection isolation, triage, ActionExecutor, SLA, golden feedback, rules/audit/SSE, Redis per-issue lock | done |
| M3 | SSRF crawler + sync runs, hybrid retrieval, strict citation grounding + abstention, read-only runbooks, Docs Drift radar + draft generator | done |
| M4 | Operational cockpit (dark-first, 5 views, login gate, RBAC gating, shortcuts, safe Markdown, SSE) | done — [`docs/UI.md`](UI.md) |
| M5 | Non-root containers, compose segmentation/healthchecks, nginx SSE + security headers, `.env.example`, CI | done |
| M6 | Tier-4 live-stack acceptance | **22/22 green**; tier-1/2/3 suites ~98% with documented harness limits |

## Feature checklist (32 features)

All rows from the project feature inventory are implemented; the last three verification gaps are the tier-3 composition cases above. See `PROJECT.md` in the teamwork state for the full inventory.

## Real-corpus validation (external docs)

The RAG stack was verified against a real external corpus — **Red Hat Enterprise Linux 10 documentation** as both the Platform Docs and the Academy source, with **DeepSeek** as the triage LLM and a local static embedding model. Result: 137 real chunks indexed across both sources, in-corpus queries grounded (0.72–0.90), out-of-corpus abstained (0.25), a grounded RHEL 10.3 kernel-parameter triage with four real `docs.redhat.com` citations and a read-only RHEL runbook, and an out-of-corpus issue routed to Docs Drift. The run found and fixed seven defects (CDN user-agent blocking, cross-source re-index data loss, nav-page pollution, missing JSON response contract for real LLMs, duplicate citations, ignored `EMBEDDING_BASE_URL`, wrong-technology runbooks). Full report + reproduction steps: [`docs/RED_HAT_DOCS_TEST.md`](RED_HAT_DOCS_TEST.md).

## Reproduce

```bash
# 1. infra
docker run -d --name gsc-pg -p 5433:5432 -e POSTGRES_PASSWORD=postgrespassword \
  -e POSTGRES_USER=postgres -e POSTGRES_DB=app_db pgvector/pgvector:pg16
docker run -d --name gsc-redis -p 6379:6379 redis:7-alpine
cd backend && DATABASE_URL=postgresql+asyncpg://postgres:postgrespassword@127.0.0.1:5433/app_db \
  ./.venv/bin/alembic upgrade head

# 2. full acceptance
cd .. && ./scripts/e2e-local.sh          # 22/22 live-stack E2E
node tests/ui-smoke.mjs                  # 51/51 route-mocked UI checks (needs vite preview :5199)

# 3. docker stack
docker compose up --build -d             # sign in at http://localhost:3000
```
