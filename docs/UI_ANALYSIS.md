# UI Analysis — Operational Cockpit (`/frontend`)

> **Status: historical pre-remediation audit.** The P0/P1 findings below were fixed and the five R5 views were
> implemented in the same session. For the shipped behaviour see [`docs/UI.md`](UI.md); this document is kept as the
> evidence trail that justified the rework.

**Analysed:** 2026-11-25 · **Scope:** `frontend/src/**`, `frontend/*` config, `docs/openapi.json`, `docs/THREAT_MODEL.md`, `tests/e2e/**`
**Method:** full source read (≈2,100 TSX/TS lines), static contract comparison, `tsc --noEmit`, `vite build`, cross-check against R5 (Operational Cockpit), Threat Model T5/T7, and the Tier-4 Playwright suite written by the E2E track.
**Relation to the Gemini teamwork run:** this is the artefact that M4 ("Operational Cockpit UI") is supposed to produce, and the target that the E2E-M4 gate validates. In the current teamwork state M4 is still `PLANNED` (M1 gate is at iteration 4, E2E-M4 gate is awaiting reviewers), so the code below is the pre-M4 generation of the UI — it compiles, but it does **not** satisfy R5.

---

## 1. Executive summary

The frontend is a **single-page, light-mode React prototype** with hand-rolled Tailwind primitives. It builds cleanly and renders the five required areas, but it is a *demo-grade* cockpit, not the production UI the spec and the E2E suite describe.

| Dimension | Verdict |
|---|---|
| Build / types | ✅ `tsc --noEmit` exit 0, `vite build` 1,647 modules, 266 kB JS (76.8 kB gzip) |
| Contract alignment (`types.ts`/`api.ts` ↔ `docs/openapi.json`) | ✅ Strong — 44 schemas, field names match (`triage`, `notes`, `duplicates`, `sla`) |
| R5 layout & aesthetic ("dark-mode-first, Linear/Sentry") | ❌ Light-only; no dark tokens; `shadcn/ui` absent |
| View completeness (5 views) | ⚠️ Shell present for all 5, but 3 of them are partial mocks of the required feature set |
| Keyboard model (`J/K`, `A`, `C`, `E`) | ⚠️ `J/K`, `A`, `C` work; `E` advertised in help but not implemented |
| Safety UX (approval gate) | ❌ **"Approve & Execute" fires every proposed action, including cross-repo clones** |
| Reliability | ❌ Clone modal violates the Rules of Hooks → runtime crash on first open |
| Live pipeline | ❌ SSE listener can never receive the server's named events |
| Security posture | ⚠️ No XSS sink (good) but no sanitized Markdown pipeline (T7 unmet); no login/RBAC; no CSP |
| Accessibility | ❌ 0 `aria-*`/`role` attributes, clickable `div`s, no dialog semantics or focus management |
| Tier-4 E2E readiness | ❌ At least 13 of 16 T4 scenarios are blocked by missing UI surfaces *before* any backend issue |

**Three defects are release-blocking and independent of the backend:**
1. `CloneTicketModal` calls `useState` after an early `return` → React throws on first open.
2. The Command Center SSE feed never fires (`onmessage` vs `event: pipeline_event`) while the header claims "Connected".
3. `SettingsView` fakes persistence ("Settings successfully persisted!") and hardcodes real customer repo IDs; no API call is made.

---

## 2. Evidence

| Check | Result |
|---|---|
| `cd frontend && ./node_modules/.bin/tsc --noEmit` | exit 0 |
| `cd frontend && ./node_modules/.bin/vite build` | exit 0 — 1647 modules, `index-6rbCJPCh.js` 266.07 kB / 76.84 kB gzip |
| `grep -rn "aria-\|role=" frontend/src` | **0 matches** |
| API helpers declared in `frontend/src/api.ts` | 22 (incl. `getStatsEventsUrl`) |
| API helpers actually imported by a view | **12** → 10 are dead code (`login`, `fetchCurrentUser`, `retryAction`, `fetchKnowledgeChunks`, `fetchCrawlStatus`, `fetchRules`, `updateRules`, `fetchGoldenExamples`, `deleteGoldenExample`, `getStatsEventsUrl`) |
| `docs/openapi.json` | 24 paths / 44 schemas; matches the frontend interaction model |
| Backend returns `notes[]` and `triage.diagnostic_runbook` | yes (`backend/app/api/endpoints/issues.py:248,272`; `backend/app/schemas/triage.py:96`) — the UI renders neither |
| `frontend/src/lib/markdown.ts`, `contexts/`, `components/ui/`, `components.json` | **absent** (prescribed by `PROJECT.md`) |
| `frontend/nginx.conf` | absent (M5 item) |
| Docker daemon | unavailable (`docker info` exit 1) → no live-stack screenshots |

**Limits of this analysis:** no running Postgres/Redis and no Docker, so everything below is static analysis plus a successful production build. The clone-modal crash is derived from React's hook rules (deterministic), not from an observed browser session.

---

## 3. Architecture as built

```
main.tsx
 └─ QueryClientProvider (staleTime 5s, no retries config)
    └─ ToastProvider (context in components/Toaster.tsx — not contexts/)
       └─ App.tsx
          ├─ Sidebar        (6 nav entries, badge = pending approvals)
          ├─ Header         (search, "Pull from GitLab", refresh, hardcoded status pill)
          └─ <main> switch on local state `currentTab` (no router)
             ├─ CommandCenter      → /stats + /stats/events (SSE, broken)
             ├─ TriageQueue        → /issues (8 s poll)   ┐
             │  SplitPaneWorkbench → /issues/{id} (poll)  ├ triage view
             │  CloneTicketModal   → /issues/{id}/clone   ┘
             ├─ KnowledgeExplorer  → /knowledge/playground, /knowledge/crawl
             ├─ DocsDriftRadar     → /knowledge/drift, .../generate-draft
             ├─ AuditLogView       → /audit-logs
             └─ SettingsView       → (no API — local state only)
          + CommandPalette (⌘/Ctrl-K), ShortcutsHelp (?)
```

**State model:** all state is component-local (`useState`) inside `App.tsx`; no auth context, no SSE context, no URL routing, no deep-linkable view. TanStack Query is used for server state with fixed polling (`stats` 10 s, `issues` 8 s, `audit` 15 s) — real-time delivery is only attempted on the Command Center.

---

## 4. View-by-view audit against R5

| # | Required view | Built | Gap severity |
|---|---|---|---|
| 1 | **Command Center** — real KPIs, SLA countdown alerts, category/priority charts, live SSE stream | KPIs + category/priority bars + activity list | 🔴 Fake fallback data, dead SSE, no SLA alert cards, charts not clickable |
| 2 | **Split-Pane Workbench** — thread, duplicates, cited docs, runbook box, diff-tracking composer, approval bar | Queue + description + duplicates + citations + textarea + action bar | 🔴 No note thread, no runbook, no SLA badge, no abstention UI, no action states/retry, no diff indicator |
| 3 | **Cloning & Escalation modal** — target selector, inherited labels, template, cross-link preview | Numeric project-ID input, title, notes, inherit checkbox | 🔴 Crashes on open; no routing selector/labels/template/preview |
| 4 | **Docs Explorer + Drift Radar** — crawler status, RAG playground, chunk browser, drift clusters + draft | Playground + drift board | 🟠 No crawler status table, no chunk browser, no abstention UI, no example-issue links |
| 5 | **Rules, SLAs & Audit** — threshold sliders, SLA editor, routing matrix, audit log | Threshold slider (non-persistent) + audit list | 🔴 Settings is a mock; no SLA editor, no routing CRUD, no golden-examples viewer, no admin gating |

### 4.1 Command Center (`components/CommandCenter.tsx`)

* KPI cards read `stats.*` — good — but **fabricate data while loading / when empty**:
  * `avg_triage_latency_seconds || 1.4` (`:118`),
  * category bars fall back to `{ bug: 4, configuration: 2, access_iam: 1 }` (`:183`).
  This directly violates feature #24 ("Real KPIs — no hardcoded fallbacks").
* **The live stream is non-functional.** `new EventSource('/api/v1/stats/events')` (`:27`) only sets `sse.onmessage`. The backend emits named events `event: pipeline_event` and `event: heartbeat` (`backend/app/api/endpoints/stats.py:106-110`); `onmessage` fires only for unnamed/default `message` events, so the handler never runs. The feed therefore always falls back to `stats.recent_activity`.
* `Header.tsx:45-49` renders a static **"SSE Stream: Connected"** pill regardless of socket state — actively misleading in an ops console.
* No `withCredentials`, no `addEventListener('pipeline_event')`, no `Last-Event-ID`/cursor resume, no reconnect/backoff, no heartbeat liveness indicator; `getStatsEventsUrl()` (`api.ts:329`) — written *for* this purpose — is never used.

### 4.2 Triage queue + Workbench (`components/TriageQueue.tsx`, `SplitPaneWorkbench.tsx`)

* `J/K` (plus ↑/↓) navigation is real and correctly suppressed inside inputs (`TriageQueue.tsx:31-53`). `A` approve and `C` clone are bound at `SplitPaneWorkbench.tsx:50-65`.
* **`E` (edit draft) is listed in `ShortcutsHelp.tsx:6` and in the workbench footer is absent from code** — pressing `E` does nothing. The help panel therefore documents a non-existent capability.
* **Data the API already returns is dropped:**
  * `issue.notes` — the GitLab thread (and bot-loop demonstration) is never rendered. The left pane shows only the original description (`:231`).
  * `triage.diagnostic_runbook` — R3's read-only diagnostic checklist/CLI box is not rendered anywhere; `read_only_verified` is never shown.
  * `issue.sla` — no countdown badge, no `at_risk`/`breached` styling; the queue list doesn't show SLA either.
  * `triage.abstained` / `rag_max_score` — the `< 0.65` abstention is invisible; an abstained triage looks like a normal confident one (confidence badge only switches colour at 85%).
  * `triage.proposed_actions` — not listed, no per-action status, no `FAILED` retry button (`retryAction` is dead code).
  * `redaction_applied` — no `[REDACTED]`/masked indicator anywhere.
* The composer has **no diff tracking UI**: the draft is seeded from `draft_reply_markdown` (`:41-47`) and submitted verbatim, so the operator cannot tell whether their edit will produce a golden example; no revert/reset, no character/word delta, no "edited" state.
* `Approve & Execute` (`handleApproveClick`, `:91-99`) sends **only** `edited_reply`. Consequences:
  * `custom_labels`, `override_category`, `override_priority` are never sent (suggested labels are display-only chips that cannot be toggled);
  * **`action_ids` is never sent — and the backend ignores it anyway** (`backend/app/api/endpoints/issues.py:297-303` passes everything to `triage_service.execute_approved_actions`, which loops over *all* actions including `escalate_downstream`, `backend/app/services/triage_service.py:203-238`). One click on Approve can therefore **open/clone tickets in other repositories** without ever visiting the cloning modal. This breaks the "all mutating actions are approval-gated" contract (R2/R5).
  * No confirmation, no "destructive action" warning, no per-action checkbox.
* `Reject` fires immediately with the hard-coded reason `"Rejected by operator"` (`:105`); the E2E suite expects a confirm dialog with an editable reason (`T4-S04`).
* Failure handling is thin: `mutateAsync` rejections are not caught in `handleApproveClick`/`handleRejectClick` (only the mutation's `onError` toast), and clone errors are silently swallowed leaving the modal open.
* Status casing drift leaks into the UI: `triage_service` writes lowercase `executed`/`failed`, while the API surface and `types.ts` use `EXECUTED`/`FAILED`. Any badge rendered from `proposed_actions[].status` would show `executed`.

### 4.3 Clone / Escalation modal (`components/CloneTicketModal.tsx`)

* **P0 crash:** hooks are declared after an early return:
  ```tsx
  if (!isOpen || !issue) return null;        // :23
  const [targetProjectId, ...] = useState()  // :25-29
  ```
  `App.tsx` always renders `<CloneTicketModal … />`; the first render takes the early return (0 hooks), the next render when `cloneModalIssue` is set runs 5 hooks → *"Rendered more hooks than during the previous render"*. Both the `C` shortcut and the "Clone / Escalate" button hit this path.
* Beyond the crash, the modal does not implement R5 view 3: no routing-matrix-backed repository **selector** (raw `type="number"` project-id field), no inherited-label chips, no auto-populated template preview, no bidirectional cross-link preview, no `cross_link` / `execute_immediately` toggles (both exist in `CloneIssueRequest`), no Escape/overlay dismissal, no dialog role/focus trap, no error surface.

### 4.4 Knowledge Explorer (`components/KnowledgeExplorer.tsx`)

* Playground works (`POST /knowledge/playground`) and renders ranked chunks with source links.
* **`RAGPlaygroundResponse.abstained` / `max_score` are ignored** — the exact `< 0.65` abstention behaviour required by R3 and exercised by `T4-S10` has no UI. Zero results renders the generic "Submit a query above" placeholder instead of an abstention explanation.
* No **crawler status table** (`fetchCrawlStatus` unused): crawl feedback is a transient local string (`crawlStatus`), no `CrawlerSyncRun` history, no `pages_crawled`/`chunks_indexed`, no failed-run error display.
* No **chunk browser** (`fetchKnowledgeChunks` unused); no `source_type` filter despite the API supporting it; the "academy" source has no trigger button (only runbooks + documentation).
* Crawl is offered to every role (no admin gate) although `POST /knowledge/crawl` with an external URL is admin-only per the contract.

### 4.5 Docs Drift Radar (`components/DocsDriftRadar.tsx`)

* Cluster list + status filter + generate-draft + copy work and are the most complete view in the app.
* Missing: `sample_issue_ids` drill-down (the "resolved ticket thread" evidence), cluster dismissal/resolution actions, role gating, and any preview of the generated doc as Markdown (rendered as `<pre>`, which is safe but not the "Academy guide draft" experience).
* Confidence bar uses `avg_confidence` directly; correct.

### 4.6 Audit Log (`components/AuditLogView.tsx`)

* Functional read-only list with actor/entity filters, expandable JSON details, 15 s poll. Safe (no `dangerouslySetInnerHTML`).
* Missing the **Golden Examples** half of R5 view 5 (`fetchGoldenExamples`/`deleteGoldenExample` unused): no list, no diff view, no admin-gated delete.
* No pagination/cursor, no date range, no event-type filter, no export; `limit` fixed at 100.

### 4.7 Rules / Settings (`components/SettingsView.tsx`)

* **Entirely client-side mock.** `handleSave` (`:17-21`) flips a local `savedNotice` and shows *"Settings successfully persisted!"* — nothing is persisted, and `fetchRules`/`updateRules` are never called. A reload loses everything (`T4-S13` requires persistence across reload).
* **Hardcoded real customer identifiers** (`:135-151`): `caris4ops/cicd-helm-deploy (79988314)`, `caris4ops/vault-cert-automation (79988306)`. This is both a spec violation ("category-to-project routing matrix") and an information leak of internal repo names into the product UI.
* Missing: P1–P4 **SLA policy editor** (`SLAPolicy` type fully defined but unused), routing-matrix CRUD, duplicate/auto-pilot thresholds bound to API, admin-only enforcement (a `reviewer` sees an enabled "Auto-Pilot Direct Execution" toggle).

---

## 5. Contract & data-layer findings

**Good:** `types.ts` mirrors the OpenAPI schemas closely (spot-checked `IssueListItem`, `IssueDetailResponse`, `TriageAssessmentDetail`, `DashboardStatsResponse` — every property present, correct nullability). `api.ts` centralises auth header injection, `credentials: 'include'`, JSON error normalisation (`ApiError` with `status`/`detail`), and 204 handling.

**Concerns:**

| Finding | Impact |
|---|---|
| 10 of 22 API helpers unused (§2) | Features 5, 27, 28, 16 partially unreachable from the UI |
| SSE consumed via `onmessage` only | Live pipeline dead; no cursor resume although `getStatsEventsUrl(cursor)` exists |
| Auth token in `localStorage` (`api.ts:52`) | Threat Model T7 prefers `HttpOnly` cookie isolation; XSS → token theft (currently mitigated only because no HTML sink exists) |
| No login flow / `AuthContext` | `POST /auth/login` is `501` for now, but the UI has no screen to call it once M2 lands; every admin action is ungated |
| `App.tsx:125-141` builds `paletteItems` in `useMemo` that closes over `pullMutation` declared 16 lines later, with `eslint-disable react-hooks/exhaustive-deps` | Legal only because the callback runs after mount; fragile, masks a missing dependency |
| Fixed polling (8–15 s) with no visibility pause | Wasted requests on hidden tabs; no `staleTime` coordination with SSE |
| Status casing (`executed` vs `EXECUTED`) | UI badges/actions will read inconsistent values once action states are rendered |

---

## 6. Design system & dark mode

* `index.html:2` sets `<html class="dark">` and `body class="… text-zinc-100"`, but **no `dark:` variant exists anywhere** in `src/` and `index.css` hardcodes a light palette (`color-scheme: light`, `#f5f7fb`, `#0f172a`). `tailwind.config.js` defines `darkMode: 'class'` yet only light tokens. The "dark class" is dead weight and the light `text-zinc-100` is overridden — the app is effectively **light-only**, contradicting R5's "dark-mode-first".
* `surface.100` and `surface.200` are both `#ffffff` (`tailwind.config.js:14-15`), so layers are visually indistinguishable; elevation relies on borders/shadows.
* No `components.json`, no `components/ui/*`, no `cn()` helper in `lib/utils.ts` — the "shadcn/ui" pillar of the contract is unimplemented. Everything is bespoke Tailwind, which is why primitives (Button/Dialog/Badge) drift between files (three different dialog shells, two different badge idioms).
* No Tailwind plugin for typography; no design tokens for priority/SLA colours (each component re-declares rose/amber/emerald literals).

---

## 7. Security posture of the UI

| Control | State |
|---|---|
| XSS sinks | ✅ None: zero `dangerouslySetInnerHTML`, all untrusted text rendered as React text nodes |
| Markdown rendering | ❌ Not implemented at all. T7 mandates `react-markdown` + `rehype-sanitize`/`DOMPurify`, a URI-scheme allowlist and `rel="noopener noreferrer"`. Because nothing renders Markdown, XSS is *accidentally* safe, but descriptions/notes are shown as `font-mono whitespace-pre-wrap` and `T4-S15`'s "render inert, show `[REDACTED]`" acceptance cannot pass |
| Link safety | ⚠️ External links use `rel="noreferrer"` (implies `noopener`) — acceptable — but the Header hardcodes `https://gitlab.com` instead of the configured `GITLAB_URL`, and there is no scheme validation for doc URLs (they are plain `<a href>`), so a `javascript:` URL from the corpus would be rendered as a link (modern React blocks `javascript:` in `href` only partially — it does not, unlike attributes; treat as a latent finding) |
| Redaction visibility | ❌ `redaction_applied` never shown; masked content indistinguishable from real content |
| Prompt-injection containment | ⚠️ UI-side irrelevant today (zero tool bindings, no auto-approve), **except** the Approve button's blast radius (§4.2) which lets a single click execute an attacker-influenced clone |
| RBAC | ❌ No role awareness at all; admin-only surfaces (crawl external URL, rules write, golden delete, auto-pilot) are visible to every user |
| CSP / headers | ❌ `frontend/nginx.conf` absent; no CSP, `X-Frame-Options`, `nosniff` (M5) |
| Secrets in UI | ❌ `SettingsView` embeds internal repo names/IDs; `dist/` bundle committed |

---

## 8. Accessibility & operator UX

* **0** `aria-*` or `role` attributes in the entire app.
* 4 clickable `<div>`s (queue rows, palette rows) with no keyboard/role semantics.
* Icon-only buttons (refresh, close, external-link) have no accessible name (`title` only in two places).
* Dialogs (`CloneTicketModal`, `CommandPalette`, `ShortcutsHelp`) have no `role="dialog"`, `aria-modal`, focus trap, or focus restore; `Escape` only closes the palette/help, not the clone modal.
* Keyboard model is split across three independent `window` listeners (`App`, `TriageQueue`, `SplitPaneWorkbench`) with different guards — collisions are likely once more shortcuts land (e.g. `A` fires while the palette is open).
* No error boundary, no route-level loading skeletons (detail pane shows a bare text line), no retry affordance on failed queries, no `aria-live` for toasts (so screen readers miss approve/clone results).
* Empty/loading states are inconsistent: some views show skeletons (`DocsDriftRadar`, `AuditLogView`), others plain centred text (`CommandCenter` details, `TriageQueue`).
* `prefers-reduced-motion` ignored (`animate-pulse`, `animate-in`).

---

## 9. Tier-4 E2E readiness (predicted, before execution)

`tests/e2e/*` was authored from the spec against a running mock cluster (`localhost:5173` SPA + `:8000` API + mocks `:9001-9004`). Mapping to the code above:

| Scenario | UI surface required | Predicted result |
|---|---|---|
| `T4-S01` SSE ingestion | named-event listener | ❌ handler never fires |
| `T4-S02` edit+approve → note | composer + approve | ⚠️ approve works, but no runbook/`kubectl` text it asserts |
| `T4-S03` 429 poller | "Pull from GitLab" | ✅ (button + toast present; backend-dependent) |
| `T4-S04` reject + retry | confirm dialog + Retry button | ❌ neither exists |
| `T4-S05` cloning modal | modal | ❌ **crashes on open** |
| `T4-S06` note thread + bot loop | notes rendering | ❌ `notes[]` never rendered |
| `T4-S07` SLA countdown | SLA badge/list | ❌ no SLA UI |
| `T4-S08` duplicates | duplicate cards | ✅ |
| `T4-S09` crawler + chunk browser | status table + chunk list | ❌ absent |
| `T4-S10` RAG abstention | abstention panel | ❌ absent |
| `T4-S11` drift + draft | drift board | ✅ |
| `T4-S12` injection isolation | plain/safe render | ⚠️ safe by construction, but no visible sanitization evidence |
| `T4-S13` rules/SLA/routing persistence + RBAC | persisted settings + admin gate | ❌ entirely mocked |
| `T4-S14` audit + golden examples | audit + golden tab | ⚠️ audit yes, golden no |
| `T4-S15` redaction + XSS neutralization | `[REDACTED]` + markdown render | ❌ no redaction indicator, no markdown renderer |
| `T4-S16` SSRF trap | crawl error surface | ⚠️ generic error text only |
| `UI-VIEWS` all 5 render | all views | ❌ cloning modal crash fails the run |
| `UI-SHORTCUTS` J/K A C E / Esc | all shortcuts | ❌ `E` missing; Esc inconsistent |

---

## 10. Prioritised remediation plan

### P0 — correctness & safety (do first, small diffs)

| # | Fix | File | Effort |
|---|---|---|---|
| 1 | Move hooks above the early return (or split an inner `<ModalBody>`), reset state on `issue?.id` change | `components/CloneTicketModal.tsx` | S |
| 2 | Read SSE with `addEventListener('pipeline_event')` + `heartbeat`, `withCredentials: true`, `Last-Event-ID` cursor, reconnect state; drive the Header pill from a real connection state; remove the static "Connected" | `components/CommandCenter.tsx`, `components/Header.tsx`, `api.ts` | M |
| 3 | Send `action_ids` (explicit per-action approval) or add a confirmation that lists every side-effect; wire `custom_labels`/overrides; add a destructive-action warning. Requires a 1-line backend change to honour `action_ids` | `components/SplitPaneWorkbench.tsx`, `components/App.tsx`, `backend/.../issues.py` | M |
| 4 | Remove fabricated fallbacks (`1.4`, hardcoded category counts) and show skeletons instead | `components/CommandCenter.tsx` | S |
| 5 | Replace fake settings with `fetchRules`/`updateRules`, drop hardcoded repo IDs, gate writes on `role === 'admin'` | `components/SettingsView.tsx` | M |

### P1 — R5 features required to pass the M4/E2E gate

6. Notes thread + bot badge + redaction indicator in the Workbench left pane.
7. Diagnostic runbook box (steps, commands, `read_only_verified` badge, copy buttons).
8. SLA badge/countdown in queue rows and workbench header (`ok`/`at_risk`/`breached`), `at_risk` cards on the Command Centre.
9. Abstention UI: `< 0.65` banner in workbench + playground, with "route to Docs Drift" hint; `rag_max_score` display.
10. Proposed-actions list with per-action status, `FAILED` + Retry (`retryAction`), reject-with-reason dialog.
11. `E` shortcut (focus composer) and a single keyboard dispatcher; update `ShortcutsHelp` to match reality.
12. Crawler status table + chunk browser + `source_type` filter + academy trigger (`fetchCrawlStatus`, `fetchKnowledgeChunks`).
13. Golden Examples tab in the audit view (`fetchGoldenExamples`, admin-only delete).
14. Routing-matrix selector, inherited-label chips, template preview and cross-link preview in the clone modal (use `RotatingRule` data from `/rules`).
15. Safe Markdown pipeline (`react-markdown` + `rehype-sanitize`, URL allowlist) in `lib/markdown.ts`, used for description, notes, cited excerpts, draft and generated drafts — this is also what makes `T4-S15` pass.

### P2 — design system, dark mode, a11y

16. Add `components/ui/*` + `lib/utils.ts` (`cn`), `components.json`; migrate dialogs/badges/buttons.
17. Implement real dark tokens (`.dark` variable set, `darkMode: 'class'`), flip default to dark, remove the dead `text-zinc-100`.
18. Accessibility pass: `role="dialog"`/`aria-modal`, focus trap/restore, `aria-live` toasts, labels on icon buttons, make queue rows real `button`s, `aria-current` on nav, reduced-motion guards.
19. Login screen + `AuthContext` + route guards (blocked on M2 `/auth/login`).

### Suggested Agent Teams split (mirrors the Gemini teamwork gate)

| Worker | Disjoint write scope | Gate |
|---|---|---|
| **W1 – Safety & data truth** | `CloneTicketModal.tsx`, `CommandCenter.tsx`, `Header.tsx`, `SettingsView.tsx`, `App.tsx` | 2 reviewers + 2 challengers + auditor |
| **W2 – Workbench completeness** | `SplitPaneWorkbench.tsx`, `TriageQueue.tsx`, `lib/markdown.ts` | same gate |
| **W3 – Knowledge & audit surfaces** | `KnowledgeExplorer.tsx`, `AuditLogView.tsx`, `DocsDriftRadar.tsx` | same gate |
| **W4 – Design system & a11y** (after W1–W3 merge) | `components/ui/**`, `index.css`, `tailwind.config.js`, all components' class names | same gate |

Then run the E2E-M4 gate (`tests/e2e`, `PW_START_MOCKS=1`) to confirm `UI-VIEWS` + `UI-SHORTCUTS` + `T4-S01..S16`.

---

## 11. Verification commands

```bash
# types + production build (currently green)
cd frontend && ./node_modules/.bin/tsc --noEmit && ./node_modules/.bin/vite build

# contract parity (currently green: 24 paths / 44 schemas)
cd backend && ./.venv/bin/python -c "import json; from app.main import app; \
  print(len(app.openapi()['paths']), len(app.openapi()['components']['schemas']))"

# UI smoke (needs mocks; docker daemon not required)
cd tests && PW_START_MOCKS=1 npx playwright test e2e/scenarios_cloning_sla.spec.ts -g "UI-VIEWS|UI-SHORTCUTS"

# dead-code re-check after remediation
grep -rn "fetchRules\|fetchCrawlStatus\|fetchKnowledgeChunks\|fetchGoldenExamples\|retryAction" frontend/src --include=*.tsx
```

---

## 12. Bottom line

The UI is a **good-looking prototype with a solid type contract**, and its component decomposition is a reasonable base. But R5 is a *production* cockpit: the current code is missing the entire safety/observability layer (SSE truth, SLA, runbook, notes, abstention, action states, RBAC, markdown sanitisation), contains one guaranteed runtime crash, and has at least one path where a single Approve click performs irreversible cross-repo writes. Treat M4 as **not started** rather than "80% done": the P0 list is hours of work and unblocks the E2E gate; the P1 list is what actually delivers the five required views.
