# Operational Cockpit — UI/UX Guide (`/frontend`)

**Status:** implemented · **Last verified:** 2026-11-25 · **Verification:** `tsc` clean, production build (no size warnings), **51/51** route-mocked Playwright checks with 0 console/page errors ([`smoke-results.json`](screenshots/smoke-results.json)), and the live-stack Playwright acceptance suite **22/22 green on two consecutive runs** against the real FastAPI backend (JWT/RBAC) + mock GitLab/LLM/Docs/Slack cluster — runner: `scripts/e2e-local.sh`.

The cockpit is a dark-first React 18 + Vite SPA for GitLab support engineers. It is keyboard-first, approval-gated, and every destructive GitLab mutation is a deliberate, visible act.

---

## 1. Design language

| Aspect | Implementation |
|---|---|
| Theme | Dark by default; `html.light` opt-in via the header toggle (persisted in `localStorage`), `color-scheme` kept in sync |
| Tokens | Semantic CSS variables (`--bg`, `--panel`, `--elevated`, `--muted`, `--border`, `--fg*`, `--accent`, `--success`, `--warning`, `--danger`, `--info`) exposed through Tailwind (`bg-panel`, `text-fg-muted`, `border-border-strong`, …) |
| Typography | Inter for UI, JetBrains Mono for IDs, scores, commands and timestamps |
| Density | 11–13 px body text, 56 px chrome, 1-px borders, elevation via borders + subtle shadows (Linear/Sentry style) |
| Motion | 150–250 ms fades/scale only; fully disabled under `prefers-reduced-motion` |
| Components | `frontend/src/components/ui/*` — Button, Badge, Card, Dialog, Field/Input/Textarea/Select/Toggle/Slider, Tabs, Skeleton, EmptyState, ErrorState, ProgressBar, Kbd |

Screenshots: route-mocked [`docs/screenshots/`](screenshots) (includes `00-login-gate.png`) and real-stack [`docs/screenshots/live/`](screenshots/live) (Command Center, Workbench, Clone modal, Knowledge, Docs Drift, Audit, Settings dark/light).

---

## 2. Information architecture

Hash routing, deep-linkable and keyboard-accessible:

| Route | View | Purpose |
|---|---|---|
| `#/command_center` | Command Center | KPIs, SLA breach predictor, live SSE pipeline, distributions |
| `#/triage_queue` | Triage Queue | Split-pane workbench (queue ⇄ issue detail) |
| `#/triage_queue/<issueId>` | Workbench (issue selected) | Deep link to a specific ticket |
| `#/knowledge` | Docs & Academy | RAG playground, crawler status, chunk browser, URL crawl |
| `#/drift` | Docs Drift Radar | Low-confidence clusters + Academy draft generator |
| `#/audit` | Audit Log | Immutable audit trail + Golden Examples |
| `#/settings` | Rules & Guardrails | Thresholds, P1–P4 SLA policies, routing matrix, golden examples |

---

## 3. Feature inventory (R5)

### 3.0 Session & sign-in
- The backend now issues real sessions: `POST /api/v1/auth/login` returns an HS256 JWT **and** an `HttpOnly; SameSite=Lax; Path=/api/v1` cookie; `GET /api/v1/auth/me` accepts either the `Authorization: Bearer` header or the cookie.
- Unauthenticated loads render a full-page **LoginGate** (labelled Username/Password, inline credential errors, `role="alert"`). There is no silent bypass while the auth API is reachable.
- A global 401 hook clears the cached session and returns to the gate without redirect loops; signing out also clears the React Query cache.
- The labelled dev session still exists for offline/mocked work, but only when the auth service is genuinely absent (`501`/`404`/network error).
- A `gitlab_support_signed_out` flag suppresses a lingering cookie after an explicit sign-out (the API has no `POST /auth/logout` yet — see limitations).

### 3.1 Command Center
- Five real KPI cards (issues monitored, auto-pilot rate, pending review, SLA exposure, pipeline latency) — **no fabricated fallbacks**; skeletons while loading.
- **SLA breach predictor** board with `AT RISK` / `BREACHED` rows, countdown, priority and a direct jump into the workbench.
- **Live event pipeline**: `EventSource` on `/api/v1/stats/events`, listening to the named `pipeline_event` and `heartbeat` events, `withCredentials: true`, `Last-Event-ID` cursor resume, exponential backoff, and a 30 s heartbeat watchdog.
- Category/priority distributions (clickable) and recent audit activity.

### 3.2 Triage queue + split-pane workbench
- Filter tabs (All / Pending approval / Triaged / Auto-resolved / Human review / Closed), SLA + abstention badges, confidence, component and relative age.
- Left pane: sanitized Markdown description, author metadata, labels, duplicate/similarity cards.
- Right pane tabs:
  - **Diagnosis** — confidence bar, category/priority/component/latency/RAG score, abstention banner (`< 0.65`), RCA, cited Documentation & Academy sources with scores, **read-only diagnostic runbook** with per-command copy, suggested labels as toggles.
  - **Thread** — GitLab notes with bot/internal badges and sanitized Markdown.
  - **Actions** — every `ProposedAction` with status, destructive flag, error text and retry for `FAILED`.
- Composer with edit/preview, dirty indicator (“feeds golden examples”), reset, and **E** to focus.
- Approval bar: **Approve & Execute** only submits the *selected* action ids; a destructive action turns the button red and warns; Reject opens a reason dialog; Clone opens the escalation modal.

### 3.3 Clone / Escalate modal
- Hooks are declared before any early return (the previous crash is gone) and state resets per issue.
- Target selection from the **routing matrix** (`/rules`) or a custom project id, inherited/removable label chips, editable template with original description + AI summary, bidirectional cross-link preview, `execute_immediately` toggle, inline error surface, Escape/overlay close, focus trap and `role="dialog"`.

### 3.4 Docs & Academy explorer
- Always-visible **crawler sync status** table (source, base URL, pages, chunks, status, start time).
- **Live RAG playground** with source filter, top-K, score badge and an explicit **abstention panel** when `max_score < 0.65`.
- **Chunk browser** with source filter and previews.
- **Crawl a specific URL** — admin-only, with the SSRF guardrails explained inline.

### 3.5 Docs Drift Radar
- Status filters, cluster cards with confidence, contributing-ticket deep links, and a generated draft panel with Markdown preview, raw view, copy and download.

### 3.6 Audit & Golden Examples
- Audit tab: actor/entity/event filters, expandable JSON details, load-more pagination, `immutable` badge.
- Golden Examples tab: AI draft vs human edit, category/label deltas, admin-only delete (reviewers see a disabled control).

### 3.7 Rules & Guardrails
- Confidence, duplicate-similarity and RAG-abstain sliders; auto-pilot execution toggle.
- P1–P4 SLA editor (response/resolution minutes, warning %, Slack / GitLab mention, escalation handles).
- Escalation routing matrix (category → target project, auto labels, priority order, active toggle) with add/remove.
- Golden Examples management.
- Dirty-state tracking, Reset, and `PUT /api/v1/rules` persistence with a sticky save bar. Reviewer role is read-only with the save button disabled; explanatory banner shown.

---

## 4. Safety model

| Control | Behaviour |
|---|---|
| Per-action approval | The workbench sends `action_ids`; the backend filters to exactly those actions (`triage_service.filter_actions_by_ids`). Unticked actions — including cross-repo escalations — are never executed. |
| Destructive warning | Selecting an `is_destructive` action recolours the approve button (danger) and prints an inline warning. |
| Reject flow | Reason dialog → `POST …/reject`, issue routed to `human_review`, reason recorded in the audit trail. |
| Abstention | `< 0.65` renders a “withheld” banner and routes to Docs Drift; no invented answer is presented as fact. |
| Runbook safety | Commands are shown with `Read-only verified` (or `Unverified commands` in danger) and are copy-only. |
| Redaction | `masked` badge in the workbench header + `[REDACTED…]` markers rendered inert. |
| XSS | All untrusted text goes through `SafeMarkdown` (`react-markdown` + `remark-gfm` + `rehype-sanitize`, no `rehype-raw`, custom `urlTransform` allowlisting `http(s)`/`mailto`/relative, `rel="noopener noreferrer"`). Zero `dangerouslySetInnerHTML`. Smoke test asserts `<script>`, `onerror` and `javascript:` links produce no DOM nodes and no execution. |
| Authentication | Real HS256 JWT from `POST /auth/login`, mirrored in an `HttpOnly; SameSite=Lax` cookie so `EventSource` and `fetch` authenticate without putting tokens in URLs. The SPA keeps the token in `localStorage` only for programmatic/Bearer use. |
| RBAC | `AuthContext` exposes `role`/`isAdmin`. Crawl, rules writes and golden deletion are admin-only, enforced **server-side** by RBAC middleware/dependencies (`401` unauthenticated, `403` insufficient role) as well as in the UI. |
| Dev session | A clearly labelled local dev session (Reviewer/Admin switch) appears only when the auth service is unreachable (`501`/`404`/network), keeping the cockpit usable offline and against mocked APIs. |

---

## 5. Keyboard model

| Key | Action |
|---|---|
| `⌘/Ctrl + K` | Command palette (views, actions, issues) |
| `/` | Focus global search |
| `1` … `6` | Switch view |
| `J` / `K` | Next / previous issue |
| `A` | Approve selected actions |
| `C` | Clone / escalate |
| `E` | Focus the reply composer |
| `?` | Shortcut help |
| `Esc` | Close dialogs |

Shortcuts are suppressed while a text field is focused (except the palette chord), and dialogs trap `Tab`/`Shift+Tab`, restore focus on close and lock body scroll.

---

## 6. Data layer

- TanStack Query with Polling: `stats` 10 s, `issues` 8 s, issue detail 10 s, audit 15 s, crawl status 10 s, drift 20 s, rules `staleTime: Infinity` (refetched on mount / after save).
- Mutations invalidate `issues`, issue detail and `stats`; approvals surface the executed-action count and whether a golden example was captured.
- All requests are sent with `credentials: 'include'` so the `HttpOnly` session cookie authenticates both `fetch` and the SSE stream; `SSEProvider` owns the single EventSource and closes it when the session disappears.
- `useSSE()` exposes `events`, `connected`, `lastHeartbeatAt`, `error`, `reconnect()`.
- Errors are normalised into `ApiError` and surfaced as toasts with the server detail.

---

## 7. Accessibility

- Every interactive control is a real `<button>`/`<a>`; queue rows are buttons with `aria-current`.
- Dialogs: `role="dialog"`, `aria-modal`, `aria-labelledby`/`aria-describedby`, initial focus (`data-autofocus`), focus trap and restore.
- Toasts: `aria-live="polite"` region; icons have `aria-label`/`aria-hidden`; progress bars expose `role="progressbar"`.
- Nav uses `<nav aria-label="Primary">` with `aria-current="page"`; tabs implement `role="tablist"` with arrow-key navigation.
- Visible focus rings, reduced-motion support, semantic headings.

---

## 8. Local development & verification

```bash
cd frontend
pnpm install
pnpm run dev          # http://localhost:5173 (proxies /api → :8000)

# typecheck + production build
pnpm run build

# offline smoke test (no backend / DB / Docker required):
./node_modules/.bin/vite build
./node_modules/.bin/vite preview --port 5199 --strictPort   # separate shell
cd .. && node tests/ui-smoke.mjs                            # writes docs/screenshots/
```

### Live end-to-end (real backend + mock external services)

```bash
scripts/e2e-local.sh                 # build SPA, start mocks 9101-9104, backend 8124, SPA 5200, run Playwright, stop
scripts/e2e-local.sh --keep          # leave the stack running for interactive checks
scripts/e2e-local.sh --spec workbench  # single spec file
```

This runs `tests/e2e/auth.setup.ts` plus the four scenario specs (workbench, cloning/SLA, RAG/drift, admin/audit) against the **real** FastAPI backend with JWT auth, the mock GitLab/LLM/Docs/Slack cluster, a fresh issue/triage dataset per spec, and the built SPA served through a small API proxy. Logs land in `/tmp/gsc-e2e`.

### Offline route-mocked smoke

`tests/ui-smoke.mjs` boots the built SPA in Chromium, intercepts every `/api/v1/**` call with fixtures, and asserts: all views render, SSE pill, SLA board, cited docs, runbook copy commands, `E` focus, `A` approval POST, clone modal opens (hooks-order regression guard), destructive/retry affordances, note thread, crawler status, chunk browser, RAG results, drift draft, audit filters, golden examples, rules slider + `PUT`, RBAC-gated save, light theme, `J` navigation, and Markdown XSS inertness. It also asserts the login gate, invalid-credential error, sign-out → gate, role switch hidden for live sessions, 401 expiry → gate, and stored-JWT session restore.

---

## 9. Known limitations / next steps

1. **No `POST /auth/logout` endpoint yet**: the `HttpOnly` cookie cannot be revoked from the SPA, so sign-out clears the client token/cache and sets a local suppression flag. A server-side logout should clear the cookie.
2. **Token storage**: the SPA mirrors the JWT in `localStorage` for Bearer calls. The cookie is the primary browser credential; moving fully to cookie-only would require CSRF tokens.
3. **Real SSE in dev**: the endpoint streams a heartbeat every 2 s and `pipeline_event` rows; the header pill reflects actual connection state (it will show “Reconnecting” when the preview server closes the stream, which is expected with a static mock).
4. **Bundle**: `react-markdown`/`remark-gfm` are split into their own chunk (~181 kB / 55 kB gzip); the app chunk is ~224 kB (60 kB gzip). Further code-splitting of views is possible but not needed at this density.
5. `docs/UI_ANALYSIS.md` is the **pre-remediation audit** and is kept for the record; this document describes the shipped state.
