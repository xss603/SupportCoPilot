import { expect, type Locator, test } from '@playwright/test';
import {
  API_BASE_URL,
  MockClusterClient,
  escapeRegExp,
  getApiToken,
  navigateToView,
  useRoleContext,
  waitForTriagedIssueByTitle,
} from './helpers.js';

async function setConfidenceSlider(slider: Locator, targetNumeric: number): Promise<void> {
  const tagName = await slider.evaluate((el) => el.tagName);
  if (tagName === 'INPUT') {
    await slider.fill(String(targetNumeric));
    return;
  }

  // Fallback for ARIA role="slider" (e.g. Radix/shadcn Slider)
  await slider.focus();
  const min = Number((await slider.getAttribute('aria-valuemin')) ?? '0.5');
  const max = Number((await slider.getAttribute('aria-valuemax')) ?? '1');
  const step = Number((await slider.getAttribute('aria-valuestep')) ?? '0.05') || 0.05;
  const clamped = Math.min(max, Math.max(min, targetNumeric));
  for (let i = 0; i < 40; i += 1) {
    const current = Number((await slider.getAttribute('aria-valuenow')) ?? '0');
    if (Math.abs(current - clamped) < step / 2) break;
    await slider.press(current < clamped ? 'ArrowRight' : 'ArrowLeft');
  }
}

async function expectConfidenceSliderValue(slider: Locator, targetNumeric: number): Promise<void> {
  const tagName = await slider.evaluate((el) => el.tagName);
  if (tagName === 'INPUT') {
    await expect
      .poll(async () => Number(await slider.inputValue()))
      .toBeCloseTo(targetNumeric, 2);
    return;
  }
  await expect
    .poll(async () => Number((await slider.getAttribute('aria-valuenow')) ?? 'NaN'))
    .toBeCloseTo(targetNumeric, 2);
}

test.describe('Tier 4 — Rules Persistence, RBAC, Audit Log & Golden Examples', () => {
  test('[T4-S13] Rules, SLAs & Routing Matrix Persistence Across Reload (+ RBAC)', async ({
    browser,
    request,
  }) => {
    const adminToken = await getApiToken(request, 'admin');
    const reviewerToken = await getApiToken(request, 'reviewer');

    const rulesGetRes = await request.get(`${API_BASE_URL}/api/v1/rules`, {
      headers: { Authorization: `Bearer ${adminToken}` },
    });
    expect(rulesGetRes.ok()).toBeTruthy();
    const originalRules = (await rulesGetRes.json()) as {
      auto_pilot_confidence_threshold: number;
      duplicate_similarity_threshold: number;
      rag_min_confidence: number;
      enable_auto_execution: boolean;
      sla_policies: unknown[];
      routing_rules: unknown[];
    };

    const targetThreshold =
      Math.abs(originalRules.auto_pilot_confidence_threshold - 0.75) < 0.01 ? 0.8 : 0.75;
    const ruleName = `[T4-S13] DB Escalation ${Date.now()}`;

    const { context: adminCtx, page: adminPage, monitor: adminMonitor } =
      await useRoleContext(browser, 'admin');
    try {
      await navigateToView(adminPage, 'settings');

      const slider = adminPage.getByRole('slider').first();
      await expect(slider).toBeVisible();
      await setConfidenceSlider(slider, targetThreshold);

      // Update P1 SLA target unconditionally (create P1 policy via UI if none exists yet)
      const slaSection = adminPage
        .locator('section')
        .filter({ has: adminPage.getByRole('heading', { name: /P1–P4 SLA policies|SLA policies/i }) })
        .first();
      await expect(slaSection).toBeVisible();
      const p1Input = slaSection.getByLabel(/P1.*Target response|P1.*minutes|P1 Target/i).first();
      if (!(await p1Input.isVisible({ timeout: 1000 }).catch(() => false))) {
        await slaSection.getByRole('button', { name: /Add policy/i }).click();
      }
      await expect(p1Input).toBeVisible();
      await p1Input.fill('45');

      // Add & edit a category-to-project routing matrix rule
      const routingSection = adminPage
        .locator('section')
        .filter({ has: adminPage.getByRole('heading', { name: /Escalation routing matrix/i }) })
        .first();
      await expect(routingSection).toBeVisible();
      await routingSection.getByRole('button', { name: /Add rule/i }).click();
      const ruleNameInput = routingSection.getByLabel(/Rule name/i).last();
      const ruleCategorySelect = routingSection.getByLabel(/Category/i).last();
      const ruleProjectInput = routingSection.getByLabel(/Target project ID/i).last();
      await expect(ruleNameInput).toBeVisible();
      await ruleNameInput.fill(ruleName);
      await ruleCategorySelect.selectOption('configuration');
      await ruleProjectInput.fill('303');

      const saveBtn = adminPage.getByRole('button', { name: /Save Rules & Guardrails/i });
      await expect(saveBtn).toBeEnabled();
      const savePromise = adminPage.waitForResponse(
        (res) =>
          res.url().includes('/api/v1/rules') && res.request().method() === 'PUT'
      );
      await saveBtn.click();
      const saveRes = await savePromise;
      expect(saveRes.status()).toBe(200);
      const savedJson = (await saveRes.json()) as {
        auto_pilot_confidence_threshold: number;
        sla_policies: Array<{ priority: string; target_response_minutes: number }>;
        routing_rules: Array<{ name: string; target_project_id: number; category?: string | null }>;
      };
      expect(savedJson.auto_pilot_confidence_threshold).toBeCloseTo(targetThreshold, 2);
      expect(
        savedJson.sla_policies.some(
          (p) => p.priority === 'P1' && p.target_response_minutes === 45
        )
      ).toBe(true);
      expect(
        savedJson.routing_rules.some(
          (r) => r.name === ruleName && r.target_project_id === 303 && r.category === 'configuration'
        )
      ).toBe(true);

      // Reload browser and confirm threshold slider, P1 SLA minutes, and routing rule persisted
      await adminPage.reload({ waitUntil: 'domcontentloaded' });
      await expect(adminPage.getByRole('navigation').first()).toBeVisible({ timeout: 15_000 });
      await navigateToView(adminPage, 'settings');

      await expectConfidenceSliderValue(adminPage.getByRole('slider').first(), targetThreshold);

      const reloadedSlaSection = adminPage
        .locator('section')
        .filter({ has: adminPage.getByRole('heading', { name: /P1–P4 SLA policies|SLA policies/i }) })
        .first();
      const reloadedP1Input = reloadedSlaSection
        .getByLabel(/P1.*Target response|P1.*minutes|P1 Target/i)
        .first();
      await expect(reloadedP1Input).toBeVisible();
      await expect(reloadedP1Input).toHaveValue('45');

      const reloadedRoutingSection = adminPage
        .locator('section')
        .filter({ has: adminPage.getByRole('heading', { name: /Escalation routing matrix/i }) })
        .first();
      const persistedRuleCard = reloadedRoutingSection
        .locator('div.rounded-lg')
        .filter({ hasText: ruleName })
        .first();
      await expect(persistedRuleCard).toBeVisible();
      await expect(persistedRuleCard.getByLabel(/Rule name/i)).toHaveValue(ruleName);
      await expect(persistedRuleCard.getByLabel(/Target project ID/i)).toHaveValue('303');
      await expect(persistedRuleCard.getByLabel(/Category/i)).toHaveValue('configuration');

      adminMonitor.assertNoRuntimeErrors();
    } finally {
      await adminCtx.close();
      await request.put(`${API_BASE_URL}/api/v1/rules`, {
        headers: { Authorization: `Bearer ${adminToken}` },
        data: originalRules,
      });
    }

    // Reviewer RBAC verification: UI read-only/disabled controls + API 403 Forbidden
    const { context: revCtx, page: revPage, monitor: revMonitor } =
      await useRoleContext(browser, 'reviewer');
    try {
      await navigateToView(revPage, 'settings');
      await expect(
        revPage.getByText(/reviewer\s*—\s*read only|Rule writes require the admin role/i).first()
      ).toBeVisible();
      const revSaveBtn = revPage.getByRole('button', { name: /Save Rules & Guardrails/i });
      await expect(revSaveBtn).toBeVisible();
      await expect(revSaveBtn).toBeDisabled();
      await expect(revPage.getByRole('slider').first()).toBeDisabled();

      const forbiddenPut = await request.put(`${API_BASE_URL}/api/v1/rules`, {
        headers: { Authorization: `Bearer ${reviewerToken}` },
        data: originalRules,
      });
      expect(forbiddenPut.status()).toBe(403);

      revMonitor.assertNoRuntimeErrors();
    } finally {
      await revCtx.close();
    }
  });

  test('[T4-S14] Immutable Audit Log & Golden Examples Management', async ({
    browser,
    request,
  }) => {
    const mocks = new MockClusterClient(request);
    await mocks.resetAll(true);
    const adminToken = await getApiToken(request, 'admin');
    const reviewerToken = await getApiToken(request, 'reviewer');

    // Create a golden example & audit events by ingesting and approving with edit
    const runId = Date.now();
    const issueTitle = `[T4-S14] Audit & Golden management ${runId}`;
    await mocks.emitWebhook({
      kind: 'issue',
      projectId: 101,
      action: 'open',
      title: issueTitle,
      description: 'Vault PKI TLS certificate expired on payment-api.',
    });
    const triaged = await waitForTriagedIssueByTitle(request, adminToken, issueTitle);

    const detailRes = await request.get(`${API_BASE_URL}/api/v1/issues/${triaged.id}`, {
      headers: { Authorization: `Bearer ${adminToken}` },
    });
    expect(detailRes.ok()).toBeTruthy();
    const issueDetail = (await detailRes.json()) as { triage?: { id: string } | null };
    const triageId = issueDetail.triage?.id;

    const approveRes = await request.post(
      `${API_BASE_URL}/api/v1/issues/${triaged.id}/approve`,
      {
        headers: { Authorization: `Bearer ${reviewerToken}` },
        data: {
          edited_reply: `Edited golden reply for audit & deletion ${runId}`,
        },
      }
    );
    expect(approveRes.ok()).toBeTruthy();

    const goldenListRes = await request.get(
      `${API_BASE_URL}/api/v1/feedback/golden-examples?limit=25`,
      {
        headers: { Authorization: `Bearer ${adminToken}` },
      }
    );
    expect(goldenListRes.ok()).toBeTruthy();
    const goldenList = (await goldenListRes.json()) as Array<{
      id: string;
      issue_title: string;
    }>;
    const targetGolden = goldenList.find((g) => g.issue_title.includes(issueTitle));
    expect(targetGolden).toBeDefined();

    // Reviewer cannot delete a golden example (403 Forbidden)
    const reviewerDeleteRes = await request.delete(
      `${API_BASE_URL}/api/v1/feedback/golden-examples/${targetGolden!.id}`,
      {
        headers: { Authorization: `Bearer ${reviewerToken}` },
      }
    );
    expect(reviewerDeleteRes.status()).toBe(403);

    const { context, page, monitor } = await useRoleContext(browser, 'admin');
    try {
      // Check Audit Log entries tied specifically to triaged.id / issueTitle / approval event
      await navigateToView(page, 'audit');
      const actorFilter = page.getByPlaceholder(/Filter actor/i);
      const entityFilter = page.getByPlaceholder(/Filter entity type/i);
      await expect(actorFilter).toBeVisible();
      await expect(entityFilter).toBeVisible();

      // Exercise both actorFilter and entityFilter for the approval event
      await actorFilter.fill('reviewer');
      await entityFilter.fill('action');
      const approvalRow = page
        .locator('main tbody tr')
        .filter({ hasText: /action_approved_and_executed/i })
        .filter({
          hasText: triageId ? new RegExp(escapeRegExp(triageId), 'i') : /user:reviewer/i,
        })
        .first();
      await expect(approvalRow).toBeVisible({ timeout: 10_000 });

      // Exercise entityFilter='issue' to locate the webhook_received row for triaged.id & issueTitle
      await actorFilter.fill('');
      await entityFilter.fill('issue');
      const issueAuditRow = page
        .locator('main tbody tr')
        .filter({ hasText: new RegExp(escapeRegExp(triaged.id), 'i') })
        .filter({ hasText: /webhook_received/i })
        .first();
      await expect(issueAuditRow).toBeVisible({ timeout: 10_000 });
      await issueAuditRow.click();
      await expect(
        page.locator('main pre').filter({ hasText: issueTitle }).first()
      ).toBeVisible();
      await entityFilter.fill('');

      // Check Golden Examples viewer and admin deletion
      await navigateToView(page, 'settings');
      const goldenTab = page.getByRole('button', { name: /Golden Examples/i });
      if (await goldenTab.isVisible({ timeout: 1500 }).catch(() => false)) {
        await goldenTab.click();
      }
      const goldenSection = page
        .locator('main section')
        .filter({ has: page.getByRole('heading', { name: /Golden Examples/i }) })
        .first();
      await expect(goldenSection.getByText(issueTitle)).toBeVisible({ timeout: 10_000 });

      const goldenRow = goldenSection
        .locator('div.rounded-lg, tr, li')
        .filter({ hasText: issueTitle })
        .filter({ has: page.getByRole('button', { name: /^Delete$/i }) })
        .first();
      const deletePromise = page.waitForResponse(
        (res) =>
          res.url().includes(`/api/v1/feedback/golden-examples/${targetGolden!.id}`) &&
          res.request().method() === 'DELETE'
      );
      await goldenRow.getByRole('button', { name: /^Delete$/i }).click();
      const deleteRes = await deletePromise;
      expect(deleteRes.status()).toBe(200);

      await expect(goldenSection.getByText(issueTitle)).toHaveCount(0);

      monitor.assertNoRuntimeErrors();
    } finally {
      await context.close();
    }
  });
});
