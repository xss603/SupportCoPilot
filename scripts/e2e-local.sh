#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# Local end-to-end stack + Playwright acceptance runner for GitLabSupportCoPilot.
#
# Brings up the REAL local stack (no Docker required for the app itself):
#   * mock GitLab / LLM / Docs / Slack cluster ... 127.0.0.1:9101..9104
#   * FastAPI backend (uvicorn) .................. 127.0.0.1:8124
#   * built React SPA + /api proxy ............... 127.0.0.1:5200
# then runs the opaque acceptance suite per spec file with a clean data slate.
#
# Usage:
#   scripts/e2e-local.sh            # run everything, stop the stack on exit
#   scripts/e2e-local.sh --keep     # leave the stack running for manual poking
#   scripts/e2e-local.sh --spec scenarios_cloning_sla   # one spec (repeatable)
#
# Requirements (already present in this repo checkout):
#   * Postgres+pgvector on 127.0.0.1:5433, db app_db_e2e migrated (`alembic upgrade head`)
#   * Redis on 127.0.0.1:6379
#   * backend/.venv (FastAPI/uvicorn), frontend deps + pnpm, tests/node_modules/.bin/playwright
#
# Notes:
#   * `vite preview` does not apply `server.proxy`, so this script serves the
#     built SPA through scripts/preview-proxy.mjs (static files + /api -> 8124),
#     mirroring frontend/nginx.conf.
#   * Each spec gets fresh issue/triage/audit/feedback/chunk rows (schema and
#     SLA/rules seeds are preserved) plus a freshly crawled docs corpus. The
#     backend is restarted per spec so its lazily-initialised GitLab client
#     re-authenticates against the mock cluster.
#   * Logs land in $LOG_DIR (default: /tmp/gsc-e2e).
# ---------------------------------------------------------------------------
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="${LOG_DIR:-/tmp/gsc-e2e}"
KEEP=0
SPECS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --keep) KEEP=1 ;;
    --spec) shift; SPECS+=("$1") ;;
    -h|--help) sed -n '2,40p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
  shift
done
if [ ${#SPECS[@]} -eq 0 ]; then
  SPECS=(scenarios_admin_audit scenarios_cloning_sla scenarios_rag_drift scenarios_workbench)
fi

DB_URL="postgresql+asyncpg://postgres:postgrespassword@127.0.0.1:5433/app_db_e2e"
PSQL=(psql -h 127.0.0.1 -p 5433 -U postgres -d app_db_e2e)
export PGPASSWORD=postgrespassword
PY="$ROOT/backend/.venv/bin/python"
PW="$ROOT/tests/node_modules/.bin/playwright"
mkdir -p "$LOG_DIR"

PIDS=()
cleanup() {
  if [ "$KEEP" = "1" ]; then
    echo "[e2e] --keep set: leaving stack running (uvicorn 8124, mocks 9101-9104, SPA 5200)."
    exit 0
  fi
  echo "[e2e] stopping stack…"
  for pid in "${PIDS[@]:-}"; do
    [ -n "$pid" ] && kill "$pid" 2>/dev/null
  done
  pkill -f "tests.mocks.mock_runner" 2>/dev/null
  pkill -f "uvicorn app.main:app --host 127.0.0.1 --port 8124" 2>/dev/null
  pkill -f "preview-proxy.mjs" 2>/dev/null
  wait 2>/dev/null
  echo "[e2e] stack stopped."
}
trap cleanup EXIT INT TERM

wait_http() { # url, label
  for _ in $(seq 1 60); do
    if curl -fsS -o /dev/null "$1" 2>/dev/null; then return 0; fi
    sleep 0.5
  done
  echo "[e2e] ERROR: $2 did not become ready ($1)" >&2
  return 1
}

start_mocks() {
  echo "[e2e] starting mock cluster on 9101-9104…"
  (cd "$ROOT" && "$PY" -m tests.mocks.mock_runner --host 127.0.0.1 \
    --gitlab-port 9101 --llm-port 9102 --docs-port 9103 --slack-port 9104) \
    > "$LOG_DIR/mocks.log" 2>&1 &
  PIDS+=($!)
  wait_http "http://127.0.0.1:9101/healthz" "mock gitlab"
}

start_backend() {
  echo "[e2e] starting backend on 8124…"
  pkill -f "uvicorn app.main:app --host 127.0.0.1 --port 8124" 2>/dev/null
  sleep 0.5
  (cd "$ROOT/backend" && \
    DATABASE_URL="$DB_URL" \
    REDIS_URL=redis://127.0.0.1:6379/0 \
    GITLAB_URL=http://127.0.0.1:9101 \
    GITLAB_READ_TOKEN=glpat-mock-read-token \
    GITLAB_WRITE_TOKEN=glpat-mock-write-token \
    GITLAB_PRIVATE_TOKEN=glpat-mock-private-token \
    GITLAB_WEBHOOK_SECRET=mock-webhook-secret-xyz \
    GITLAB_BOT_USERNAME=platform-support-bot \
    GITLAB_DEFAULT_PROJECT_ID=101 \
    LLM_BASE_URL=http://127.0.0.1:9102/v1 LLM_API_KEY=sk-mock-llm-key \
    EMBEDDING_BASE_URL=http://127.0.0.1:9102/v1 EMBEDDING_API_KEY=sk-mock-llm-key \
    DOCS_BASE_URL=http://127.0.0.1:9103 \
    ACADEMY_BASE_URL=http://127.0.0.1:9103/academy \
    CRAWLER_ALLOWED_DOMAINS=127.0.0.1,localhost \
    SLACK_WEBHOOK_URL=http://127.0.0.1:9104/webhook \
    MATTERMOST_WEBHOOK_URL=http://127.0.0.1:9104/webhook \
    BACKEND_BASE_URL=http://127.0.0.1:8124 \
    GITLAB_POLL_INTERVAL_SECONDS=1 \
    ./.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8124) \
    > "$LOG_DIR/backend.log" 2>&1 &
  PIDS+=($!)
  wait_http "http://127.0.0.1:8124/docs" "backend"
}

start_frontend() {
  echo "[e2e] building SPA + starting 5200 preview edge…"
  (cd "$ROOT/frontend" && pnpm exec tsc --noEmit && pnpm run build) > "$LOG_DIR/frontend-build.log" 2>&1 || {
    echo "[e2e] ERROR: frontend build failed (see $LOG_DIR/frontend-build.log)" >&2; exit 1; }
  (cd "$ROOT" && node scripts/preview-proxy.mjs "$ROOT/frontend/dist" 5200 http://127.0.0.1:8124) \
    > "$LOG_DIR/preview.log" 2>&1 &
  PIDS+=($!)
  wait_http "http://127.0.0.1:5200/" "frontend preview"
}

reset_data() {
  # Fresh issue/triage/audit/feedback/crawl rows; keep schema, SLA + rules seeds.
  "${PSQL[@]}" -q -c "TRUNCATE audit_logs, crawler_sync_runs, doc_chunks, docs_drift_clusters,
      duplicate_candidates, golden_examples, issue_notes, issues, proposed_actions,
      sla_alerts, triage_assessments, webhook_deliveries RESTART IDENTITY CASCADE;" >/dev/null
}

seed_docs() {
  # Index the mock docs corpus so triage citations are grounded.
  local tok
  tok=$(curl -fsS -X POST http://127.0.0.1:8124/api/v1/auth/login \
      -H 'Content-Type: application/json' \
      -d '{"username":"admin","password":"admin-password"}' | "$PY" -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
  curl -fsS -X POST http://127.0.0.1:8124/api/v1/knowledge/crawl \
    -H "Authorization: Bearer $tok" -H 'Content-Type: application/json' \
    -d '{"source_type":"documentation","url":"http://127.0.0.1:9103"}' >/dev/null
  for _ in $(seq 1 30); do
    local n
    n=$("${PSQL[@]}" -tAc "select count(*) from doc_chunks")
    [ "${n:-0}" -gt 0 ] && return 0
    sleep 0.5
  done
  echo "[e2e] WARN: docs crawl did not index chunks in time" >&2
}

run_spec() {
  local spec="$1"
  echo "[e2e] === $spec ==="
  reset_data
  seed_docs
  (cd "$ROOT/tests" && \
    BASE_URL=http://127.0.0.1:5200 \
    API_BASE_URL=http://127.0.0.1:8124 \
    MOCK_GITLAB_URL=http://127.0.0.1:9101 \
    MOCK_LLM_URL=http://127.0.0.1:9102 \
    MOCK_DOCS_URL=http://127.0.0.1:9103 \
    MOCK_SLACK_URL=http://127.0.0.1:9104 \
    GITLAB_WEBHOOK_SECRET=mock-webhook-secret-xyz \
    "$PW" test "e2e/${spec}.spec.ts" --reporter=list) \
    > "$LOG_DIR/${spec}.log" 2>&1
  local rc=$?
  grep -E "✓ |✘ |[0-9]+ (passed|failed)" "$LOG_DIR/${spec}.log" | tail -20
  echo "[e2e] ${spec} exit=$rc (log: $LOG_DIR/${spec}.log)"
  return 0
}

echo "[e2e] repo: $ROOT  logs: $LOG_DIR"
start_mocks
start_backend
start_frontend
for spec in "${SPECS[@]}"; do
  start_backend   # fresh process per spec: re-auths the lazy GitLab client
  run_spec "$spec"
done
echo "[e2e] done."
