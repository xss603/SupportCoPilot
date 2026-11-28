import { expect, test } from '@playwright/test';
import {
  API_BASE_URL,
  MockClusterClient,
  escapeRegExp,
  getApiToken,
  navigateToView,
  selectIssueInQueue,
  useRoleContext,
  waitForTriagedIssueByTitle,
} from './helpers.js';

test.describe('Tier 4 — Poller Recovery, Cloning Modal, SLA Alerts & UI Shell', () => {
  test('[T4-S03] Reconciliation Poller Recovery After GitLab 429 & Timeout', async ({
    browser,
    request,
  }) => {
    test.setTimeout(90_000);
    const mocks = new MockClusterClient(request);
    await mocks.resetAll(true);
    const reviewerToken = await getApiToken(request, 'reviewer');

    const runId = Date.now();
    // Seed 55 open issues (60 total with 5 defaults) so multi-page pagination (page >= 2)
    // is genuinely exercised even at per_page=50.
    for (let idx = 1; idx <= 55; idx += 1) {
      await mocks.seedGitLabIssue(
        101,
        `[T4-S03] Paginated Istio issue #${idx} ${runId}`,
        '502 Bad Gateway from Istio Ingress PeerAuthentication STRICT.',
        ['team::networking']
      );
    }

    // Inject 429 Retry-After fault on GitLab API
    await mocks.setGitLabRateLimit(1, 1);

    const { context, page, monitor } = await useRoleContext(browser, 'reviewer');
    try {
      await navigateToView(page, 'triage_queue');

      const syncPromise = page.waitForResponse(
        (res) =>
          res.url().includes('/api/v1/issues/sync') &&
          res.request().method() === 'POST',
        { timeout: 45_000 }
      );
      await page.getByRole('button', { name: /Pull from GitLab/i }).click();
      const syncRes = await syncPromise;
      expect(syncRes.ok()).toBeTruthy();

      // Pull with limit=100 so all 55+5 seeded issues are covered beyond default limit=50
      const fullSyncRes = await request.post(
        `${API_BASE_URL}/api/v1/issues/sync?limit=100`,
        { headers: { Authorization: `Bearer ${reviewerToken}` } }
      );
      expect(fullSyncRes.ok()).toBeTruthy();

      // Verify mock_gitlab experienced the 429 and genuinely traversed page >= 2
      const glState = await mocks.getGitLabState();
      expect(glState.rate_limit.remaining_429).toBe(0);
      const listCalls = glState.api_requests.filter(
        (r) => r.method === 'GET' && r.path.endsWith('/issues')
      );
      expect(
        listCalls.some((r) => Number(r.query.page ?? '1') >= 2),
        `Expected paginated GitLab issues.list call with page >= 2, got: ${JSON.stringify(listCalls)}`
      ).toBe(true);

      // Verify all 55 seeded issues were ingested without duplicates
      await expect
        .poll(async () => {
          const listRes = await request.get(
            `${API_BASE_URL}/api/v1/issues?search=${encodeURIComponent(`[T4-S03] Paginated Istio issue`)}&limit=100`,
            { headers: { Authorization: `Bearer ${reviewerToken}` } }
          );
          if (!listRes.ok()) return 0;
          const items = (await listRes.json()) as Array<{ title: string }>;
          return items.filter((i) => i.title.includes(String(runId))).length;
        })
        .toBe(55);

      monitor.assertNoRuntimeErrors();
    } finally {
      await context.close();
    }
  });

  test('[T4-S05] Cross-Repo Ticket Cloning & Escalation Modal', async ({
    browser,
    request,
  }) => {
    const mocks = new MockClusterClient(request);
    await mocks.resetAll(true);
    const reviewerToken = await getApiToken(request, 'reviewer');

    const runId = Date.now();
    const issueTitle = `[T4-S05] PostgreSQL GRANT ALL migration ${runId}`;
    const emitted = await mocks.emitWebhook({
      kind: 'issue',
      projectId: 101,
      action: 'open',
      title: issueTitle,
      description:
        'Need elevated DDL schema migration permissions on production analytics postgres database.',
      labels: ['team::data', 'type::configuration'],
    });
    expect(emitted.status_code).toBe(202);
    const sourceIssue = await waitForTriagedIssueByTitle(
      request,
      reviewerToken,
      issueTitle
    );

    // Inspect routing rules to check if a matching rule exists for this issue's category
    const rulesRes = await request.get(`${API_BASE_URL}/api/v1/rules`, {
      headers: { Authorization: `Bearer ${reviewerToken}` },
    });
    expect(rulesRes.ok()).toBeTruthy();
    const rulesConfig = (await rulesRes.json()) as {
      routing_rules: Array<{
        is_active: boolean;
        category?: string | null;
        target_project_id: number;
      }>;
    };
    const matchingRule = rulesConfig.routing_rules.find(
      (r) =>
        r.is_active &&
        (!r.category || r.category === sourceIssue.category)
    );

    const { context, page, monitor } = await useRoleContext(browser, 'reviewer');
    try {
      await navigateToView(page, 'triage_queue');
      await selectIssueInQueue(page, issueTitle);

      // Press 'C' shortcut to open Clone / Escalate modal
      await page.locator('header').first().click({ position: { x: 10, y: 10 } });
      await page.keyboard.press('c');

      const modalHeading = page.getByRole('heading', {
        name: new RegExp(`Clone / Escalate Issue #${sourceIssue.iid}`, 'i'),
      });
      await expect(modalHeading).toBeVisible();

      // Verify routing-matrix preselection when applicable, then target project 303 (platform/data-eng)
      const projectSelect = page.getByLabel(/Target Project|Downstream Repo/i);
      const projectNumberInput = page.getByPlaceholder(/86868711/i);
      if (await projectSelect.isVisible().catch(() => false)) {
        const tag = await projectSelect.evaluate((el) => el.tagName);
        if (tag === 'SELECT') {
          if (matchingRule) {
            const currentVal = await projectSelect.inputValue();
            if (currentVal && currentVal !== String(sourceIssue.project_id)) {
              expect(currentVal).toBe(String(matchingRule.target_project_id));
            }
          }
          await projectSelect.selectOption('303');
        } else {
          if (matchingRule) {
            const currentVal = await projectSelect.inputValue();
            if (currentVal && currentVal !== String(sourceIssue.project_id)) {
              expect(currentVal).toBe(String(matchingRule.target_project_id));
            }
          }
          await projectSelect.fill('303');
        }
      } else {
        await projectNumberInput.fill('303');
      }

      const notesBox = page.getByPlaceholder(/namespace, logs, or triage instructions/i);
      await notesBox.fill(`Escalated DB migration verification ${runId}`);

      const inheritCheckbox = page.getByLabel(/Inherit labels/i);
      await expect(inheritCheckbox).toBeChecked();
      await expect(
        page.getByText(/bidirectional link|cross-?link|backlink/i).first()
      ).toBeVisible();

      const clonePromise = page.waitForResponse(
        (res) =>
          res.url().includes(`/api/v1/issues/${sourceIssue.id}/clone`) &&
          res.request().method() === 'POST'
      );
      await page.getByRole('button', { name: /Create Escalated Issue/i }).click();
      const cloneRes = await clonePromise;
      expect(cloneRes.status()).toBe(200);
      const cloneJson = (await cloneRes.json()) as {
        status: string;
        target?: { project_id: number; iid: number } | null;
        proposed_action?: { id: string; status: string } | null;
      };
      expect(['cloned', 'queued_for_approval']).toContain(cloneJson.status);
      await expect(modalHeading).toBeHidden();

      // If CloneIssueRequest.execute_immediately=false queued a DRAFT action, approve it
      if (cloneJson.status === 'queued_for_approval') {
        expect(cloneJson.proposed_action?.status).toBe('DRAFT');
        expect(cloneJson.proposed_action?.id).toBeTruthy();
        const approveDraftRes = await request.post(
          `${API_BASE_URL}/api/v1/issues/${sourceIssue.id}/approve`,
          {
            headers: { Authorization: `Bearer ${reviewerToken}` },
            data: { action_ids: [cloneJson.proposed_action!.id] },
          }
        );
        expect(approveDraftRes.ok()).toBeTruthy();
      } else {
        expect(cloneJson.target?.project_id).toBe(303);
      }

      // Verify target project 303 received cloned issue with inherited labels and source got backlink
      let clonedIssue: Record<string, unknown> | undefined;
      await expect
        .poll(async () => {
          const state = await mocks.getGitLabState();
          const cloned = state.issues.find(
            (i) => i.project_id === 303 && String(i.title).includes(issueTitle)
          );
          const srcNotes = state.notes[`101:${sourceIssue.iid}`] ?? [];
          const hasBacklink = srcNotes.some((n) =>
            String(n.body).toLowerCase().includes('303') ||
            String(n.body).toLowerCase().includes('escalat') ||
            String(n.body).toLowerCase().includes('cloned')
          );
          if (cloned && hasBacklink) {
            clonedIssue = cloned;
            return true;
          }
          return false;
        })
        .toBe(true);

      const clonedLabels = (clonedIssue?.labels as string[] | undefined) ?? [];
      expect(clonedLabels).toContain('team::data');
      expect(clonedLabels).toContain('type::configuration');

      monitor.assertNoRuntimeErrors();
    } finally {
      await context.close();
    }
  });

  test('[T4-S07] SLA Breach Predictor Alerting (Slack + GitLab @mention + UI Countdown)', async ({
    browser,
    request,
  }) => {
    test.setTimeout(120_000);
    const mocks = new MockClusterClient(request);
    await mocks.resetAll(true);
    const adminToken = await getApiToken(request, 'admin');

    // Fetch existing rules so we can restore them cleanly afterwards
    const rulesGetRes = await request.get(`${API_BASE_URL}/api/v1/rules`, {
      headers: { Authorization: `Bearer ${adminToken}` },
    });
    expect(rulesGetRes.ok()).toBeTruthy();
    const originalRules = (await rulesGetRes.json()) as {
      auto_pilot_confidence_threshold: number;
      duplicate_similarity_threshold: number;
      rag_min_confidence: number;
      enable_auto_execution: boolean;
      sla_policies: Array<{
        priority: string;
        target_response_minutes: number;
        target_resolution_minutes: number;
        warning_threshold_pct: number;
        notify_slack: boolean;
        notify_gitlab_mention: boolean;
        escalation_mentions: string[];
      }>;
      routing_rules: unknown[];
    };

    try {
      // Configure tight P1 SLA warning threshold so newly ingested P1 immediately enters AT RISK
      const p1Override = {
        priority: 'P1',
        target_response_minutes: 1,
        target_resolution_minutes: 1,
        warning_threshold_pct: 1,
        notify_slack: true,
        notify_gitlab_mention: true,
        escalation_mentions: ['@oncall-sre'],
      };
      const hasP1Policy = originalRules.sla_policies.some((p) => p.priority === 'P1');
      const updatedPolicies = hasP1Policy
        ? originalRules.sla_policies.map((p) =>
            p.priority === 'P1' ? { ...p, ...p1Override } : p
          )
        : [...originalRules.sla_policies, p1Override];
      const putRes = await request.put(`${API_BASE_URL}/api/v1/rules`, {
        headers: { Authorization: `Bearer ${adminToken}` },
        data: { ...originalRules, sla_policies: updatedPolicies },
      });
      expect(putRes.ok()).toBeTruthy();

      const runId = Date.now();
      const issueTitle = `[T4-S07] Critical P1 Vault outage ${runId}`;
      const emitted = await mocks.emitWebhook({
        kind: 'issue',
        projectId: 101,
        action: 'open',
        title: issueTitle,
        description: 'Vault PKI TLS certificate expired on payment-api causing P1 outage.',
        labels: ['severity::P1', 'team::security'],
      });
      expect(emitted.status_code).toBe(202);
      const p1Issue = await waitForTriagedIssueByTitle(request, adminToken, issueTitle);

      // Poll until SLA monitor sends Slack alert & GitLab @mention
      await expect
        .poll(
          async () => {
            const slack = await mocks.getSlackAlerts();
            const glState = await mocks.getGitLabState();
            const notes = glState.notes[`101:${p1Issue.iid}`] ?? [];
            const hasSlackAlert = slack.alerts.some((a) =>
              JSON.stringify(a.payload).includes(String(p1Issue.iid)) ||
              JSON.stringify(a.payload).includes(issueTitle)
            );
            const hasMention = notes.some((n) => String(n.body).includes('@'));
            return hasSlackAlert && hasMention;
          },
          { timeout: 75_000, intervals: [1500, 2500] }
        )
        .toBe(true);

      const { context, page, monitor } = await useRoleContext(browser, 'reviewer');
      try {
        await navigateToView(page, 'command_center');
        const slaSection = page
          .locator('section')
          .filter({ has: page.getByRole('heading', { name: /SLA breach predictor/i }) })
          .first();
        await expect(slaSection).toBeVisible({ timeout: 15_000 });
        const slaRow = slaSection
          .locator('tbody tr')
          .filter({
            hasText: new RegExp(`#${p1Issue.iid}\\b|${escapeRegExp(issueTitle)}`, 'i'),
          })
          .first();
        await expect(slaRow).toBeVisible({ timeout: 15_000 });
        await expect(slaRow.getByText(/\b(AT RISK|BREACHED)\b/i)).toBeVisible();
        monitor.assertNoRuntimeErrors();
      } finally {
        await context.close();
      }
    } finally {
      await request.put(`${API_BASE_URL}/api/v1/rules`, {
        headers: { Authorization: `Bearer ${adminToken}` },
        data: originalRules,
      });
    }
  });

  test('[UI-VIEWS] All 5 Operational Cockpit Views Render Without Runtime Errors', async ({
    browser,
    request,
  }) => {
    const mocks = new MockClusterClient(request);
    await mocks.resetAll(true);

    const { context, page, monitor } = await useRoleContext(browser, 'admin');
    try {
      // View 1: Command Center
      await navigateToView(page, 'command_center');
      await expect(page.getByText(/Total Issues Monitored/i)).toBeVisible();
      await expect(page.getByText(/Live Event Pipeline Activity/i)).toBeVisible();

      // View 2: Split-Pane Triage Workbench
      await navigateToView(page, 'triage_queue');
      await expect(page.getByRole('button', { name: /All Issues/i })).toBeVisible();

      // View 3: Ticket Cloning & Escalation Modal (ensure at least one issue exists independently)
      let firstRow = page
        .locator('main div.cursor-pointer, main button')
        .filter({ hasText: /#\d+/ })
        .first();
      if (!(await firstRow.isVisible({ timeout: 2000 }).catch(() => false))) {
        const seedTitle = `[UI-VIEWS] Sample issue ${Date.now()}`;
        await mocks.emitWebhook({
          kind: 'issue',
          projectId: 101,
          action: 'open',
          title: seedTitle,
          description: '502 Bad Gateway from Istio Ingress.',
        });
        const adminToken = await getApiToken(request, 'admin');
        await waitForTriagedIssueByTitle(request, adminToken, seedTitle);
        await page.getByRole('button', { name: /Refresh Data/i }).click();
        firstRow = page
          .locator('main div.cursor-pointer, main button')
          .filter({ hasText: /#\d+/ })
          .first();
      }
      await expect(firstRow).toBeVisible({ timeout: 10_000 });
      await firstRow.click();
      const cloneBtn = page.getByRole('button', { name: /Clone \/ Escalate/i });
      await expect(cloneBtn).toBeVisible({ timeout: 10_000 });
      await cloneBtn.click();
      const cloneModalHeading = page.getByRole('heading', {
        name: /Clone \/ Escalate Issue #/i,
      });
      await expect(cloneModalHeading).toBeVisible();
      await page.keyboard.press('Escape');
      await expect(cloneModalHeading).toBeHidden();

      // View 4: Docs & Academy Explorer + Docs Drift Radar
      await navigateToView(page, 'knowledge');
      await expect(page.getByRole('heading', { name: /Live RAG Retrieval Playground/i })).toBeVisible();
      await navigateToView(page, 'drift');
      await expect(page.getByRole('heading', { name: /Docs Drift Radar/i })).toBeVisible();

      // View 5: Guardrails & Rules + Audit Log
      await navigateToView(page, 'settings');
      await expect(page.getByRole('button', { name: /Save Rules & Guardrails/i })).toBeVisible();
      await navigateToView(page, 'audit');
      await expect(page.getByPlaceholder(/Filter actor/i)).toBeVisible();

      monitor.assertNoRuntimeErrors();
    } finally {
      await context.close();
    }
  });

  test('[UI-SHORTCUTS] Keyboard Shortcuts (J/K, A, C, E, /, Esc) and Input Suppression', async ({
    browser,
    request,
  }) => {
    const mocks = new MockClusterClient(request);
    await mocks.resetAll(true);
    const reviewerToken = await getApiToken(request, 'reviewer');

    const runId = Date.now();
    await mocks.emitWebhook({
      kind: 'issue',
      projectId: 101,
      action: 'open',
      title: `[UI-SHORTCUTS-1] First shortcut issue ${runId}`,
      description: '502 Bad Gateway from Istio Ingress.',
    });
    await mocks.emitWebhook({
      kind: 'issue',
      projectId: 101,
      action: 'open',
      title: `[UI-SHORTCUTS-2] Second shortcut issue ${runId}`,
      description: 'Kubernetes pod CrashLoopBackOff OOMKilled exit code 137.',
    });
    await waitForTriagedIssueByTitle(request, reviewerToken, `[UI-SHORTCUTS-1]`);
    await waitForTriagedIssueByTitle(request, reviewerToken, `[UI-SHORTCUTS-2]`);

    const { context, page, monitor } = await useRoleContext(browser, 'reviewer');
    let approveTriggeredDuringInput = false;
    page.on('request', (req) => {
      if (req.url().includes('/approve') && req.method() === 'POST') {
        approveTriggeredDuringInput = true;
      }
    });
    try {
      await navigateToView(page, 'triage_queue');

      // '/' focuses #global-search
      await page.locator('header').first().click({ position: { x: 10, y: 10 } });
      await page.keyboard.press('/');
      const searchInput = page.locator('#global-search');
      await expect(searchInput).toBeFocused();

      // Typing shortcut keys inside <input> must NOT fire modal or approve actions
      await searchInput.pressSequentially('jkace');
      await expect(searchInput).toHaveValue('jkace');
      await expect(
        page.getByRole('heading', { name: /Clone \/ Escalate Issue #/i })
      ).toHaveCount(0);
      expect(approveTriggeredDuringInput).toBe(false);
      await searchInput.fill('');
      await searchInput.blur();

      // J/K move selection between queue issues (GET /api/v1/issues orders created_at DESC:
      // [UI-SHORTCUTS-2] is index 0, [UI-SHORTCUTS-1] is index 1)
      await selectIssueInQueue(page, `[UI-SHORTCUTS-2]`);
      await expect(page.locator('main h2').first()).toContainText('[UI-SHORTCUTS-2]');
      await page.locator('header').first().click({ position: { x: 10, y: 10 } });
      await page.keyboard.press('j');
      await expect(page.locator('main h2').first()).toContainText('[UI-SHORTCUTS-1]');
      await page.keyboard.press('k');
      await expect(page.locator('main h2').first()).toContainText('[UI-SHORTCUTS-2]');

      // 'E' focuses editable draft textarea
      await page.keyboard.press('e');
      const composer = page.getByPlaceholder(/Draft AI resolution reply/i);
      await expect(composer).toBeFocused();

      // Typing 'a', 'c', 'j', 'k', '/' inside <textarea> must NOT open clone modal, focus search, or approve
      await composer.pressSequentially(' acjk/');
      await expect(
        page.getByRole('heading', { name: /Clone \/ Escalate Issue #/i })
      ).toHaveCount(0);
      expect(approveTriggeredDuringInput).toBe(false);
      await expect(composer).toBeFocused();
      await composer.blur();

      // 'C' outside inputs opens Clone modal, and 'Escape' closes it
      await page.keyboard.press('c');
      const modalHeading = page.getByRole('heading', { name: /Clone \/ Escalate Issue #/i });
      await expect(modalHeading).toBeVisible();
      await page.keyboard.press('Escape');
      await expect(modalHeading).toBeHidden();

      monitor.assertNoRuntimeErrors();
    } finally {
      await context.close();
    }
  });
});
