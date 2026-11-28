// Offline UI smoke test: boots the built SPA against route-mocked API fixtures.
// Run with: node tests/ui-smoke.mjs   (requires `vite preview` on :5199)
import { chromium } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const BASE = process.env.UI_BASE ?? 'http://127.0.0.1:5199';
const SHOTS = path.resolve('docs/screenshots');

const now = new Date();
const iso = (offsetMinutes = 0) => new Date(now.getTime() + offsetMinutes * 60_000).toISOString();

const issueDetail = {
  id: 'i1',
  gitlab_id: 9001,
  project_id: 101,
  iid: 42,
  title: 'Istio 502 Bad Gateway under PeerAuthentication STRICT',
  description:
    'Requests to `payment-api` fail with **502** after enabling STRICT mTLS.\n\n```\nupstream connect error or disconnect/reset before headers\n```\n\nLeaked token: [REDACTED:gitlab_pat]',
  redaction_applied: true,
  state: 'opened',
  author_username: 'sre-oncall',
  author_name: 'Sam Rivera',
  author_avatar_url: null,
  labels: ['team::networking', 'severity::P1'],
  web_url: 'https://gitlab.example.com/support/app/-/issues/42',
  status: 'pending_approval',
  created_at: iso(-30),
  updated_at: iso(-2),
  triaged_at: iso(-25),
  sla: {
    priority: 'P1',
    target_minutes: 15,
    due_at: iso(6),
    remaining_seconds: 360,
    status: 'at_risk',
    alert_sent: true,
  },
  triage: {
    id: 't1',
    category: 'configuration',
    priority: 'P1',
    component: 'istio-ingress',
    confidence: 0.91,
    rag_max_score: 0.93,
    abstained: false,
    redaction_applied: true,
    summary: 'STRICT PeerAuthentication rejects the legacy sidecar; migrate the workload to PERMISSIVE first.',
    root_cause_analysis: 'The `payment-api` deployment still runs a sidecar version that does not present SPIFFE IDs.',
    draft_reply_markdown:
      'Thanks for the report!\n\n### Diagnosis\n- `PeerAuthentication` is **STRICT** in `payments` namespace\n- `payment-api` sidecar predates SPIFFE support\n\n### Suggested fix\n```bash\nkubectl get peerauthentication -n payments\n```\n\nSee the [runbook](https://docs.example.internal/runbooks/istio-mtls).',
    suggested_labels: ['team::networking', 'ai-triaged', 'istio'],
    cited_docs: [
      {
        title: 'Istio mTLS migration guide',
        url: 'https://docs.example.internal/guides/istio-mtls',
        section: 'PeerAuthentication STRICT',
        excerpt: 'Move workloads to PERMISSIVE before enforcing STRICT to avoid 502s.',
        score: 0.93,
      },
    ],
    diagnostic_runbook: {
      title: 'Istio 502 mTLS diagnostic checklist',
      summary: 'Read-only checks to confirm the STRICT policy mismatch.',
      steps: ['Confirm the PeerAuthentication mode', 'Inspect sidecar version', 'Check ingress gateway logs'],
      commands: [
        {
          label: 'PeerAuth mode',
          command: 'kubectl get peerauthentication -n payments -o yaml',
          language: 'bash',
          description: 'Read-only: prints the policy.',
        },
        {
          label: 'Ingress logs',
          command: 'kubectl logs -n istio-system deploy/istio-ingressgateway --tail=50',
          language: 'bash',
          description: 'Read-only: tail gateway logs.',
        },
      ],
      read_only_verified: true,
    },
    latency_ms: 1840,
    requires_human_approval: true,
    approval_status: 'pending',
    approved_by: null,
    approved_at: null,
    rejection_reason: null,
    created_at: iso(-25),
    proposed_actions: [],
  },
  proposed_actions: [
    {
      id: 'a1',
      action_type: 'comment',
      payload: { note_body: 'draft' },
      is_destructive: false,
      status: 'DRAFT',
      approved_by: null,
      approved_at: null,
      retry_count: 0,
      execution_result: null,
      execution_error: null,
      executed_at: null,
      created_at: iso(-24),
    },
    {
      id: 'a2',
      action_type: 'add_labels',
      payload: { labels: ['ai-triaged', 'istio'] },
      is_destructive: false,
      status: 'DRAFT',
      approved_by: null,
      approved_at: null,
      retry_count: 1,
      execution_result: null,
      execution_error: 'GitLab returned 429 after 2 retries',
      executed_at: null,
      created_at: iso(-24),
    },
    {
      id: 'a3',
      action_type: 'escalate_downstream',
      payload: { target_project_id: 303 },
      is_destructive: true,
      status: 'FAILED',
      approved_by: null,
      approved_at: null,
      retry_count: 2,
      execution_result: null,
      execution_error: 'connect timeout',
      executed_at: null,
      created_at: iso(-24),
    },
  ],
  notes: [
    {
      id: 'n1',
      gitlab_note_id: 1,
      author_username: 'sre-oncall',
      author_name: 'Sam Rivera',
      author_avatar_url: null,
      body: 'Traffic started failing right after the STRICT rollout.',
      is_internal: false,
      is_bot: false,
      created_at: iso(-28),
    },
    {
      id: 'n2',
      gitlab_note_id: 2,
      author_username: 'triage-bot',
      author_name: 'Triage Bot',
      author_avatar_url: null,
      body: 'Diagnosis drafted by the copilot. Awaiting reviewer approval.',
      is_internal: true,
      is_bot: true,
      created_at: iso(-24),
    },
  ],
  duplicates: [
    {
      id: 'd1',
      candidate_issue_id: 'i9',
      candidate_iid: 19,
      candidate_title: 'mTLS STRICT breaks payments ingress',
      candidate_web_url: 'https://gitlab.example.com/support/app/-/issues/19',
      similarity_score: 0.88,
      comparison_notes: 'same component',
    },
  ],
};

const issueList = [
  {
    id: 'i1',
    project_id: 101,
    iid: 42,
    title: issueDetail.title,
    state: 'opened',
    author_username: 'sre-oncall',
    labels: issueDetail.labels,
    web_url: issueDetail.web_url,
    status: 'pending_approval',
    category: 'configuration',
    priority: 'P1',
    component: 'istio-ingress',
    confidence: 0.91,
    abstained: false,
    requires_approval: true,
    sla: issueDetail.sla,
    created_at: issueDetail.created_at,
  },
  {
    id: 'i2',
    project_id: 101,
    iid: 43,
    title: 'Vault PKI certificate rotation fails for staging',
    state: 'opened',
    author_username: 'platform-lead',
    labels: ['team::security'],
    web_url: 'https://gitlab.example.com/support/app/-/issues/43',
    status: 'human_review',
    category: 'access_iam',
    priority: 'P2',
    component: 'vault',
    confidence: 0.42,
    abstained: true,
    requires_approval: true,
    sla: { priority: 'P2', target_minutes: 60, due_at: iso(90), remaining_seconds: 5400, status: 'ok', alert_sent: false },
    created_at: iso(-120),
  },
];

const stats = {
  total_issues_ingested: 128,
  auto_triaged_count: 74,
  pending_approvals_count: 6,
  auto_pilot_percentage: 57.8,
  avg_triage_latency_seconds: 2.4,
  sla_at_risk_count: 1,
  sla_breached_count: 0,
  docs_drift_clusters_count: 3,
  at_risk_issues: [issueList[0]],
  category_distribution: { bug: 41, configuration: 33, access_iam: 22, outage: 12, other: 20 },
  priority_distribution: { P1: 9, P2: 27, P3: 54, P4: 38 },
  recent_activity: [
    { id: 'r1', actor: 'ai:gemini', event: 'triage_completed', entity_type: 'issue', details: { title: issueDetail.title }, timestamp: iso(-5) },
  ],
};

const rules = {
  auto_pilot_confidence_threshold: 0.85,
  duplicate_similarity_threshold: 0.82,
  rag_min_confidence: 0.65,
  enable_auto_execution: false,
  sla_policies: ['P1', 'P2', 'P3', 'P4'].map((priority, index) => ({
    id: `sla-${priority}`,
    priority,
    target_response_minutes: [15, 60, 480, 1440][index],
    target_resolution_minutes: [240, 480, 1440, 4320][index],
    warning_threshold_pct: 80,
    notify_slack: true,
    notify_gitlab_mention: priority === 'P1',
    escalation_mentions: priority === 'P1' ? ['@oncall-sre'] : [],
    updated_at: iso(-60),
  })),
  routing_rules: [
    {
      id: 'r-1',
      name: 'Networking bugs → platform/net',
      category: 'bug',
      component: 'istio-ingress',
      priority: 'P1',
      target_project_id: 303,
      target_project_name: 'platform/networking',
      auto_labels: ['team::networking', 'escalated'],
      is_active: true,
      priority_order: 1,
    },
    {
      id: 'r-2',
      name: 'IAM issues → security/vault',
      category: 'access_iam',
      component: null,
      priority: null,
      target_project_id: 404,
      target_project_name: 'security/vault-automation',
      auto_labels: ['team::security'],
      is_active: true,
      priority_order: 2,
    },
  ],
};

const goldenExamples = [
  {
    id: 'g1',
    issue_id: 'i1',
    triage_id: 't1',
    issue_title: issueDetail.title,
    sanitized_issue_excerpt: '502 from istio ingress…',
    original_category: 'bug',
    final_category: 'configuration',
    original_priority: 'P2',
    final_priority: 'P1',
    original_labels: ['team::networking'],
    final_labels: ['team::networking', 'ai-triaged'],
    original_reply: 'Restart the ingress gateway.',
    edited_reply: 'Migrate to PERMISSIVE before enforcing STRICT, then restart the sidecar.',
    diff_summary: '3 lines changed',
    created_by: 'reviewer',
    created_at: iso(-40),
  },
];

const auditLogs = [
  {
    id: 'e1',
    entity_type: 'issue',
    entity_id: 'i1',
    actor: 'reviewer',
    event: 'triage_approved',
    details: { action_ids: ['a1', 'a2'] },
    ip_address: '10.0.0.4',
    created_at: iso(-3),
  },
  {
    id: 'e2',
    entity_type: 'issue',
    entity_id: 'i2',
    actor: 'ai:gemini',
    event: 'triage_abstained',
    details: { confidence: 0.42 },
    ip_address: null,
    created_at: iso(-20),
  },
];

const crawlRuns = [
  {
    id: 'c1',
    source: 'documentation',
    base_url: 'https://docs.example.internal',
    pages_crawled: 42,
    chunks_indexed: 318,
    status: 'completed',
    error_message: null,
    triggered_by: 'admin',
    started_at: iso(-90),
    finished_at: iso(-88),
  },
];

const chunks = [
  {
    id: 'k1',
    source_type: 'documentation',
    title: 'istio-502 troubleshooting',
    source_url: 'https://docs.example.internal/guides/istio-502',
    section_header: 'Ingress 502',
    content_preview: 'Check PeerAuthentication STRICT and sidecar version before restarting the gateway…',
    created_at: iso(-88),
  },
  {
    id: 'k2',
    source_type: 'academy',
    title: 'vault-pki rotation',
    source_url: 'https://docs.example.internal/academy/vault-pki',
    section_header: 'Rotation',
    content_preview: 'Rotate the PKI mount and reissue the intermediate certificate…',
    created_at: iso(-88),
  },
];

const driftClusters = [
  {
    id: 'd1',
    cluster_label: 'Istio STRICT mTLS migration',
    topic_summary: 'Multiple teams hit 502s while migrating workloads to STRICT PeerAuthentication.',
    issue_count: 7,
    avg_confidence: 0.48,
    sample_issue_ids: ['i1', 'i2'],
    status: 'open',
    generated_doc_title: null,
    generated_doc_draft: null,
    created_at: iso(-300),
    updated_at: iso(-30),
  },
];

// --- Auth fixtures (mirror the real POST /auth/login + GET /auth/me contract) ---
const TOKEN_STORAGE_KEY = 'gitlab_support_auth_token';
const REVIEWER_TOKEN = 'smoke-reviewer-jwt';
const ADMIN_TOKEN = 'smoke-admin-jwt';

const reviewerUser = {
  id: 'usr-reviewer',
  username: 'reviewer',
  full_name: 'Support Reviewer',
  email: 'reviewer@local.dev',
  role: 'reviewer',
};
const adminUser = {
  id: 'usr-admin',
  username: 'admin',
  full_name: 'Platform Admin',
  email: 'admin@local.dev',
  role: 'admin',
};
const loginResponse = (token, user) => ({
  access_token: token,
  token_type: 'bearer',
  expires_in: 3600,
  user,
});
const credentials = {
  reviewer: { username: 'reviewer', password: 'reviewer' },
  admin: { username: 'admin', password: 'admin' },
};

const json = (route, body, status = 200) =>
  route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });


async function main() {
  fs.mkdirSync(SHOTS, { recursive: true });
  const browser = await chromium.launch();
  const context = await browser.newContext({ baseURL: BASE, viewport: { width: 1500, height: 940 } });
  const page = await context.newPage();

  const pageErrors = [];
  const consoleErrors = [];
  page.on('pageerror', (error) => pageErrors.push(`${error.name}: ${error.message}`));
  page.on('console', (message) => {
    if (message.type() === 'error') consoleErrors.push(message.text());
  });

  let approveCalls = 0;
  let saveCalls = 0;
  let generatedDraft = null;
  let invalidLoginAttempts = 0;

  // Auth-session state for the mocked backend. `cookieUser` models the HttpOnly
  // session cookie, `apiLocked` models an expired/revoked session (401 on every
  // protected route, including /auth/me).
  let cookieUser = null;
  let apiLocked = false;

  await page.route('**/api/v1/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const pathname = url.pathname.replace('/api/v1', '');
    const method = request.method();

    const authorization = request.headers().authorization || '';
    const bearer = authorization.startsWith('Bearer ') ? authorization.slice(7) : '';
    const bearerUser =
      bearer === ADMIN_TOKEN ? adminUser : bearer === REVIEWER_TOKEN ? reviewerUser : null;
    const currentUser = apiLocked ? null : bearerUser ?? cookieUser;
    const authorized = currentUser !== null;

    if (pathname === '/auth/login' && method === 'POST') {
      const body = JSON.parse(request.postData() || '{}');
      const match =
        body.username === credentials.admin.username && body.password === credentials.admin.password
          ? adminUser
          : body.username === credentials.reviewer.username &&
              body.password === credentials.reviewer.password
            ? reviewerUser
            : null;
      if (!match) {
        invalidLoginAttempts += 1;
        return json(route, { detail: 'Invalid username or password' }, 401);
      }
      apiLocked = false;
      cookieUser = match;
      return json(route, loginResponse(match.role === 'admin' ? ADMIN_TOKEN : REVIEWER_TOKEN, match));
    }
    if (pathname === '/auth/me') {
      if (!authorized) return json(route, { detail: 'Not authenticated' }, 401);
      return json(route, currentUser);
    }

    // Every other endpoint is protected: no session -> 401, exactly like the
    // real backend (this is what drives the login gate + session-expiry path).
    if (!authorized) return json(route, { detail: 'Not authenticated' }, 401);

    if (pathname === '/stats/events') {
      return route.fulfill({
        status: 200,
        headers: { 'content-type': 'text/event-stream', 'cache-control': 'no-cache' },
        body: 'event: heartbeat\ndata: {}\n\n',
      });
    }
    if (pathname === '/stats') return json(route, stats);
    if (pathname === '/issues' && method === 'GET') return json(route, issueList);
    if (pathname === '/issues/sync') return json(route, { project_id: '101', fetched: 12, new: 3, status: 'queued' });
    if (/^\/issues\/[^/]+$/.test(pathname)) return json(route, issueDetail);
    if (pathname.endsWith('/approve')) {
      approveCalls += 1;
      return json(route, { status: 'success', executed_actions: [{ action_id: 'a1', action_type: 'comment', status: 'EXECUTED' }], golden_example_created: true });
    }
    if (pathname.endsWith('/reject')) return json(route, { status: 'ok', message: 'rejected', issue_id: 'i1' });
    if (pathname.endsWith('/clone')) {
      return json(route, { status: 'queued', target: { id: 9, iid: 77, project_id: 303, title: '[Escalated] 502', web_url: 'https://gitlab.example.com/platform/networking/-/issues/77' } });
    }
    if (pathname.endsWith('/re-triage')) return json(route, { status: 'queued', triage_id: 't2', confidence: 0.9 });
    if (/^\/actions\/.+\/retry$/.test(pathname)) return json(route, { status: 'retried', action: issueDetail.proposed_actions[2] });
    if (pathname === '/rules') {
      if (method === 'PUT') {
        saveCalls += 1;
        return json(route, JSON.parse(request.postData() || '{}'));
      }
      return json(route, rules);
    }
    if (pathname === '/knowledge/chunks') return json(route, chunks);
    if (pathname === '/knowledge/crawl/status') return json(route, crawlRuns);
    if (pathname === '/knowledge/crawl') return json(route, { status: 'queued', message: 'Crawl queued', sync_run_id: 'c2' });
    if (pathname === '/knowledge/playground') {
      const body = JSON.parse(request.postData() || '{}');
      if (String(body.query || '').includes('unknown')) {
        return json(route, { results: [], max_score: 0.31, abstained: true });
      }
      return json(route, {
        results: [
          {
            title: 'istio-502 troubleshooting',
            source_url: 'https://docs.example.internal/guides/istio-502',
            section_header: 'Ingress 502',
            content: 'Check PeerAuthentication STRICT and sidecar version.',
            similarity_score: 0.92,
            source_type: 'documentation',
          },
        ],
        max_score: 0.92,
        abstained: false,
      });
    }
    if (pathname === '/knowledge/drift') {
      const clusters = generatedDraft
        ? [{ ...driftClusters[0], status: 'draft_generated', generated_doc_title: generatedDraft.title, generated_doc_draft: generatedDraft.markdown_draft }]
        : driftClusters;
      return json(route, clusters);
    }
    if (pathname.endsWith('/generate-draft')) {
      generatedDraft = { title: 'Academy: Migrating to STRICT mTLS', markdown_draft: '# Migrating to STRICT mTLS\n\n1. Switch to PERMISSIVE\n2. Upgrade sidecars\n3. Enforce STRICT' };
      return json(route, { cluster_id: 'd1', ...generatedDraft, status: 'draft_generated' });
    }
    if (pathname === '/audit-logs') return json(route, auditLogs);
    if (pathname === '/feedback/golden-examples') return json(route, goldenExamples);
    if (/^\/feedback\/golden-examples\/.+$/.test(pathname) && method === 'DELETE') return json(route, { status: 'deleted', message: 'ok' });
    return json(route, { detail: `unmocked ${method} ${pathname}` }, 404);
  });

  const results = [];
  const waitVisible = async (locator, timeout = 12_000) => {
    try {
      await locator.first().waitFor({ state: 'visible', timeout });
      return true;
    } catch {
      return false;
    }
  };
  const check = (name, condition, extra = '') => {
    results.push({ name, ok: Boolean(condition), extra });
    if (!condition) console.log(`FAIL  ${name} ${extra}`);
  };

  // --- Login gate (auth backend requires a session) -------------------------
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  const gateHeading = page.getByRole('heading', { name: /^Sign in$/i });
  check('login gate shown when unauthenticated', await waitVisible(gateHeading));
  check('username field labelled', (await page.getByLabel(/username/i).count()) === 1);
  check('password field labelled', (await page.getByLabel(/password/i).count()) === 1);
  const signInButton = page.getByRole('button', { name: /sign in|log in|login/i }).first();
  check('sign in button visible', await signInButton.isVisible());
  await page.waitForTimeout(320);
  await page.screenshot({ path: path.join(SHOTS, '00-login-gate.png') });

  // Wrong password -> clear error and stay on the gate (no dev-session fallback).
  await page.getByLabel(/username/i).fill('reviewer');
  await page.getByLabel(/password/i).fill('definitely-wrong');
  await signInButton.click();
  const authAlert = page.getByRole('alert');
  await authAlert.waitFor({ timeout: 8_000 });
  check(
    'invalid credentials error shown',
    /invalid username or password/i.test(await authAlert.innerText()),
    `invalidLogins=${invalidLoginAttempts}`
  );
  check('wrong password does not open cockpit', (await page.getByRole('navigation').count()) === 0);

  // Correct reviewer credentials -> cockpit + <nav>.
  await page.getByLabel(/password/i).fill(credentials.reviewer.password);
  await signInButton.click();
  await page.getByRole('navigation').first().waitFor({ timeout: 15_000 });
  await page.getByRole('heading', { name: /Platform Support Operations Cockpit/i }).waitFor({ timeout: 15_000 });
  check('reviewer login lands in cockpit', true);
  check(
    'reviewer role badge in account menu',
    /reviewer/i.test(await page.getByLabel(/Account and role menu/i).innerText())
  );

  check('SLA AT RISK visible', await page.getByText(/AT RISK/i).first().isVisible());
  check('live event pipeline heading', await page.getByText(/Live Event Pipeline Activity/i).isVisible());
  check('SSE pill present', (await page.getByLabel(/Live stream status/i).count()) === 1);
  await page.waitForTimeout(320);
  await page.screenshot({ path: path.join(SHOTS, '01-command-center.png'), fullPage: false });

  const nav = page.getByRole('navigation').first();

  // Triage
  await nav.getByRole('button', { name: /Triage Queue/i }).click();
  await page.getByRole('button', { name: /All Issues/i }).waitFor();
  await page.getByText(issueDetail.title).first().click();
  await page.getByRole('heading', { name: new RegExp(issueDetail.title) }).waitFor();
  check('workbench heading', true);
  check('cited documentation', await page.getByText(/Cited Documentation/i).first().isVisible());
  check('diagnostic runbook', await page.getByText(/Diagnostic Runbook/i).first().isVisible());
  check('read-only badge', await page.getByText(/Read-only verified/i).first().isVisible());
  check('kubectl command', (await page.getByText(/kubectl get peerauthentication/i).count()) > 0);
  check('duplicate card', await page.getByText(/Potential Duplicate/i).isVisible());
  const xssProbe = await page.evaluate(() => ({
    flag: window.__xss ?? null,
    script: document.querySelectorAll('main script, main iframe, main [onerror], main a[href^="javascript:"]').length,
  }));
  check('markdown XSS inert', xssProbe.flag === null && xssProbe.script === 0, JSON.stringify(xssProbe));
  check('redaction marker visible', (await page.getByText(/\[REDACTED/i).count()) > 0);
  await page.waitForTimeout(320);
  await page.screenshot({ path: path.join(SHOTS, '02-triage-workbench.png') });

  // E focuses composer
  await page.locator('header').first().click({ position: { x: 10, y: 10 } });
  await page.keyboard.press('e');
  const composer = page.getByPlaceholder(/Draft AI resolution reply/i);
  check('E focuses composer', await composer.evaluate((node) => node === document.activeElement));

  // A approves
  await composer.blur();
  await page.keyboard.press('a');
  await page.waitForTimeout(600);
  check('A triggers approve POST', approveCalls > 0, `calls=${approveCalls}`);

  // C opens clone modal (hooks-order regression guard)
  await page.keyboard.press('c');
  await page.getByRole('heading', { name: /Clone \/ Escalate Issue #42/i }).waitFor({ timeout: 5000 });
  check('clone modal opens without crash', true);
  check('routing target select', (await page.getByLabel(/Target Project|Downstream Repo/i).count()) === 1);
  await page.waitForTimeout(320);
  await page.screenshot({ path: path.join(SHOTS, '03-clone-modal.png') });
  await page.keyboard.press('Escape');
  await page.waitForTimeout(300);
  check('escape closes clone modal', (await page.getByRole('heading', { name: /Clone \/ Escalate Issue #42/i }).count()) === 0);

  // Actions tab + retry
  await page.getByRole('tab', { name: /Actions/i }).click();
  check('destructive action badge', await page.getByText(/destructive/i).first().isVisible());
  check('failed action retry button', (await page.getByRole('button', { name: /^Retry$/i }).count()) > 0);

  // Thread tab
  await page.getByRole('tab', { name: /Thread/i }).click();
  check('note thread renders', await page.getByText(/STRICT rollout/i).first().isVisible());
  check('bot badge', await page.getByText(/^bot$/i).first().isVisible());

  // Knowledge
  await nav.getByRole('button', { name: /Docs & Academy/i }).click();
  await page.getByRole('heading', { name: /Knowledge Explorer/i }).waitFor();
  check('crawler status completed', await page.getByText(/completed/i).first().isVisible());
  check('chunk browser', await waitVisible(page.getByText(/istio-502 troubleshooting/i)));
  await page.getByRole('button', { name: /Run Query/i }).click();
  await page.getByText(/Istio mTLS migration guide|istio-502 troubleshooting/i).first().waitFor();
  check('playground results', true);
  await page.waitForTimeout(320);
  await page.screenshot({ path: path.join(SHOTS, '04-knowledge.png') });

  // Drift
  await nav.getByRole('button', { name: /Docs Drift Radar/i }).click();
  await page.getByRole('heading', { name: /Docs Drift Radar/i }).waitFor();
  await page.getByRole('button', { name: /Generate Doc Draft/i }).first().click();
  await page.getByText(/Migrating to STRICT mTLS/i).first().waitFor();
  check('drift draft generated', true);
  await page.waitForTimeout(320);
  await page.screenshot({ path: path.join(SHOTS, '05-docs-drift.png') });

  // Audit
  await nav.getByRole('button', { name: /Audit Log/i }).click();
  await page.getByRole('heading', { name: /Audit Log & Feedback Loop/i }).waitFor();
  check('audit filters', (await page.getByPlaceholder(/Filter actor/i).count()) === 1);
  await page.getByRole('tab', { name: /Golden Examples/i }).click();
  check('golden examples panel', await waitVisible(page.getByText(issueDetail.title)));
  await page.waitForTimeout(320);
  await page.screenshot({ path: path.join(SHOTS, '06-audit-golden.png') });

  // Sign out -> login gate; then sign in as admin so rule writes are enabled.
  await page.getByRole('button', { name: /Account and role menu/i }).click();
  check(
    'role switch hidden for live sessions',
    (await page.getByRole('menuitem', { name: /Switch to .* role/i }).count()) === 0
  );
  await page.getByRole('menuitem', { name: /^Sign out$/i }).click();
  check('sign out returns to login gate', await waitVisible(gateHeading));
  check('nav removed after sign out', (await page.getByRole('navigation').count()) === 0);
  await page.getByLabel(/username/i).fill(credentials.admin.username);
  await page.getByLabel(/password/i).fill(credentials.admin.password);
  await signInButton.click();
  await page.getByRole('navigation').first().waitFor({ timeout: 15_000 });
  check(
    'admin login lands in cockpit',
    /admin/i.test(await page.getByLabel(/Account and role menu/i).innerText())
  );

  // Settings
  await nav.getByRole('button', { name: /Guardrails & Rules/i }).click();
  await page.getByRole('heading', { name: /Rules, SLAs & routing/i }).waitFor();
  const slider = page.getByRole('slider').first();
  const sliderBefore = await slider.inputValue();
  check('threshold slider bound', sliderBefore === '0.85', sliderBefore);
  await slider.fill('0.75');
  check('routing matrix visible', await waitVisible(page.getByText(/Escalation routing matrix/i)));
  await page.getByRole('button', { name: /Save Rules & Guardrails/i }).click();
  await page.waitForTimeout(700);
  check('save persists rules', saveCalls > 0, `calls=${saveCalls}`);
  check('golden section in settings', await waitVisible(page.getByText(issueDetail.title)));
  await page.waitForTimeout(320);
  await page.screenshot({ path: path.join(SHOTS, '07-settings.png') });

  // Light theme smoke
  await page.getByRole('button', { name: /Toggle theme/i }).click();
  check('light theme applies', await page.evaluate(() => document.documentElement.classList.contains('light')));
  await page.waitForTimeout(320);
  await page.screenshot({ path: path.join(SHOTS, '08-settings-light.png') });
  await page.getByRole('button', { name: /Toggle theme/i }).click();

  // Keyboard navigation
  await nav.getByRole('button', { name: /Triage Queue/i }).click();
  await page.locator('header').first().click({ position: { x: 10, y: 10 } });
  const selectedRow = page.locator('main li button[aria-current="true"]');
  const rowBefore = await selectedRow.innerText();
  await page.keyboard.press('j');
  await page.waitForTimeout(500);
  const rowAfter = await selectedRow.innerText();
  check('J navigates queue', rowBefore !== rowAfter, `${rowBefore.split('\n')[0]} -> ${rowAfter.split('\n')[0]}`);

  // --- Session expiry: any 401 returns to the gate (no loops / crashes) -----
  const pageErrorsBeforeExpiry = pageErrors.length;
  apiLocked = true;
  cookieUser = null;
  await page.getByRole('button', { name: /Refresh Data/i }).click();
  check('expired session returns to login gate', await waitVisible(gateHeading, 15_000));
  await page.waitForTimeout(400);
  check('nav removed after session expiry', (await page.getByRole('navigation').count()) === 0);
  check(
    'expired session token cleared',
    (await page.evaluate((key) => window.localStorage.getItem(key), TOKEN_STORAGE_KEY)) === null
  );
  check(
    'no page crash on session expiry',
    pageErrors.length === pageErrorsBeforeExpiry,
    pageErrors.slice(pageErrorsBeforeExpiry).join(' | ')
  );
  await page.waitForTimeout(320);

  // Reload with the revoked session -> bootstrap 401 -> still gated.
  await page.reload({ waitUntil: 'domcontentloaded' });
  check('reload with expired session stays gated', await waitVisible(gateHeading, 15_000));

  // Token-injection path used by the Playwright acceptance helper: a stored
  // Bearer JWT restores the session after reload without the login form.
  apiLocked = false;
  await page.evaluate(
    ({ key, token }) => window.localStorage.setItem(key, token),
    { key: TOKEN_STORAGE_KEY, token: ADMIN_TOKEN }
  );
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.getByRole('navigation').first().waitFor({ timeout: 15_000 });
  check('stored JWT restores session after reload', true);
  check(
    'restored session is admin',
    /admin/i.test(await page.getByLabel(/Account and role menu/i).innerText())
  );

  fs.writeFileSync(
    path.join('docs', 'screenshots', 'smoke-results.json'),
    JSON.stringify({ checks: results, pageErrors, consoleErrors }, null, 2)
  );

  console.log('\n--- RESULTS ---');
  for (const result of results) console.log(`${result.ok ? 'PASS' : 'FAIL'}  ${result.name}${result.extra ? `  (${result.extra})` : ''}`);
  console.log(`\npageErrors: ${pageErrors.length}`);
  pageErrors.forEach((error) => console.log(`  ${error}`));
  const filteredConsole = consoleErrors.filter(
    (text) => !/Failed to load resource|ERR_INCOMPLETE_CHUNKED_ENCODING|status of 401|401 \(Unauthorized\)/i.test(text)
  );
  console.log(`consoleErrors (filtered): ${filteredConsole.length}`);
  filteredConsole.slice(0, 12).forEach((error) => console.log(`  ${error}`));

  await browser.close();
  const failed = results.filter((result) => !result.ok).length + pageErrors.length + filteredConsole.length;
  process.exit(failed > 0 ? 1 : 0);
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
