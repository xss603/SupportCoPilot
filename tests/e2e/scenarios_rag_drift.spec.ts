import { expect, test } from '@playwright/test';
import {
  API_BASE_URL,
  MOCK_DOCS_URL,
  MockClusterClient,
  getApiToken,
  navigateToView,
  useRoleContext,
  waitForTriagedIssueByTitle,
} from './helpers.js';

test.describe('Tier 4 — Hybrid RAG, Abstention, Docs Drift Radar & SSRF Guard', () => {
  test('[T4-S09] Docs Crawler Ingestion & Chunk Browser Verification', async ({
    browser,
    request,
  }) => {
    const mocks = new MockClusterClient(request);
    await mocks.resetAll(true);
    const adminToken = await getApiToken(request, 'admin');

    const preCrawlRes = await request.get(`${API_BASE_URL}/api/v1/knowledge/crawl/status?limit=20`, {
      headers: { Authorization: `Bearer ${adminToken}` },
    });
    expect(preCrawlRes.ok()).toBeTruthy();
    const preCrawlIds = new Set(
      ((await preCrawlRes.json()) as Array<{ id: string }>).map((r) => r.id)
    );

    const { context, page, monitor } = await useRoleContext(browser, 'admin');
    try {
      await navigateToView(page, 'knowledge');

      // Trigger crawl on MOCK_DOCS_URL via the custom URL form (never mixing header sync buttons)
      const urlSection = page
        .locator('section')
        .filter({ has: page.getByRole('heading', { name: /Crawl a specific URL/i }) })
        .first();
      const urlInput = urlSection.getByPlaceholder(/https?:\/\/|crawl url|documentation url/i);
      await expect(urlInput).toBeVisible();
      await urlInput.fill(MOCK_DOCS_URL);

      const crawlPromise = page.waitForResponse(
        (res) =>
          res.url().includes('/api/v1/knowledge/crawl') &&
          res.request().method() === 'POST'
      );
      await urlSection.getByRole('button', { name: /Crawl URL|Start Crawl/i }).click();
      const crawlRes = await crawlPromise;
      expect([200, 202]).toContain(crawlRes.status());
      const crawlBody = (await crawlRes.json()) as { sync_run_id?: string | null };

      // Poll GET /api/v1/knowledge/crawl/status until the newly triggered run completes
      let completedRun:
        | { id: string; base_url: string; status: string; chunks_indexed: number }
        | undefined;
      await expect
        .poll(
          async () => {
            const statusRes = await request.get(
              `${API_BASE_URL}/api/v1/knowledge/crawl/status?limit=20`,
              { headers: { Authorization: `Bearer ${adminToken}` } }
            );
            if (!statusRes.ok()) return false;
            const runs = (await statusRes.json()) as Array<{
              id: string;
              base_url: string;
              status: string;
              chunks_indexed: number;
            }>;
            const target = crawlBody.sync_run_id
              ? runs.find((r) => r.id === crawlBody.sync_run_id)
              : runs.find((r) => !preCrawlIds.has(r.id) && r.base_url === MOCK_DOCS_URL);
            if (target && target.status === 'completed' && target.chunks_indexed > 0) {
              completedRun = target;
              return true;
            }
            return false;
          },
          { timeout: 25_000, intervals: [400, 800] }
        )
        .toBe(true);
      expect(completedRun?.status).toBe('completed');

      const docsReqs = await mocks.getDocsRequests();
      expect(docsReqs.count).toBeGreaterThan(0);

      // Refresh crawler status & verify the MOCK_DOCS_URL run row renders 'completed' in UI
      const statusSection = page
        .locator('section')
        .filter({ has: page.getByRole('heading', { name: /Crawler sync status/i }) })
        .first();
      await statusSection.getByRole('button', { name: /Refresh/i }).click();
      const runRow = statusSection.locator('tbody tr').filter({ hasText: MOCK_DOCS_URL }).first();
      await expect(runRow).toBeVisible({ timeout: 15_000 });
      await expect(runRow.getByText(/completed/i)).toBeVisible();

      // Verify Chunk Browser renders indexed chunks from mock_docs
      const chunkSection = page
        .locator('section')
        .filter({ has: page.getByRole('heading', { name: /Indexed corpus \/ chunk browser/i }) })
        .first();
      await chunkSection.getByRole('button').first().click();
      await expect(
        chunkSection.getByText(/istio-502|vault-pki|Istio/i).first()
      ).toBeVisible({ timeout: 15_000 });

      // Verify Live RAG Playground returns cited mock_docs URLs
      const playgroundSection = page
        .locator('section')
        .filter({ has: page.getByRole('heading', { name: /Live RAG Retrieval Playground/i }) })
        .first();
      const searchBox = playgroundSection.getByPlaceholder(/Enter search phrase/i);
      await searchBox.fill('Istio 502 PeerAuthentication');
      await playgroundSection.getByRole('button', { name: /Run Query/i }).click();

      const citedLink = playgroundSection.locator(`a[href^="${MOCK_DOCS_URL}"]`).first();
      await expect(citedLink).toBeVisible({ timeout: 15_000 });

      monitor.assertNoRuntimeErrors();
    } finally {
      await context.close();
    }
  });

  test('[T4-S10] Live RAG Playground Grounding vs < 0.65 Abstention', async ({
    browser,
    request,
  }) => {
    const mocks = new MockClusterClient(request);
    await mocks.resetAll(true);
    const adminToken = await getApiToken(request, 'admin');

    // Trigger crawl and wait until the run reaches 'completed' and chunks are indexed
    const crawlRes = await request.post(`${API_BASE_URL}/api/v1/knowledge/crawl`, {
      headers: { Authorization: `Bearer ${adminToken}` },
      data: { source_type: 'documentation', url: MOCK_DOCS_URL },
    });
    expect(crawlRes.ok()).toBeTruthy();
    const crawlBody = (await crawlRes.json()) as { sync_run_id?: string | null };

    await expect
      .poll(
        async () => {
          const statusRes = await request.get(
            `${API_BASE_URL}/api/v1/knowledge/crawl/status?limit=20`,
            { headers: { Authorization: `Bearer ${adminToken}` } }
          );
          if (!statusRes.ok()) return false;
          const runs = (await statusRes.json()) as Array<{
            id: string;
            source: string;
            status: string;
            chunks_indexed: number;
          }>;
          const target = crawlBody.sync_run_id
            ? runs.find((r) => r.id === crawlBody.sync_run_id)
            : runs.find((r) => r.source === 'documentation');
          return Boolean(target && target.status === 'completed' && target.chunks_indexed > 0);
        },
        { timeout: 25_000, intervals: [400, 800] }
      )
      .toBe(true);

    let knownChunkUrls = new Set<string>();
    await expect
      .poll(
        async () => {
          const chunksRes = await request.get(
            `${API_BASE_URL}/api/v1/knowledge/chunks?limit=200`,
            { headers: { Authorization: `Bearer ${adminToken}` } }
          );
          if (!chunksRes.ok()) return 0;
          const chunks = (await chunksRes.json()) as Array<{
            source_type: string;
            source_url: string;
          }>;
          knownChunkUrls = new Set(chunks.map((c) => c.source_url));
          return chunks.filter((c) => c.source_type === 'documentation').length;
        },
        { timeout: 15_000, intervals: [400, 800] }
      )
      .toBeGreaterThan(0);

    const runId = Date.now();
    const { context, page, monitor } = await useRoleContext(browser, 'reviewer');
    try {
      await navigateToView(page, 'knowledge');

      const playgroundSection = page
        .locator('section')
        .filter({ has: page.getByRole('heading', { name: /Live RAG Retrieval Playground/i }) })
        .first();
      const searchBox = playgroundSection.getByPlaceholder(/Enter search phrase/i);
      const runBtn = playgroundSection.getByRole('button', { name: /Run Query/i });

      // Query 1: In-corpus Istio 502 mTLS -> grounded result with valid MOCK_DOCS_URL
      await searchBox.fill('Istio 502 mTLS');
      const groundedPromise = page.waitForResponse(
        (res) =>
          res.url().includes('/api/v1/knowledge/playground') &&
          res.request().method() === 'POST'
      );
      await runBtn.click();
      const groundedRes = await groundedPromise;
      expect(groundedRes.status()).toBe(200);
      const groundedJson = (await groundedRes.json()) as {
        abstained: boolean;
        max_score: number;
        results: Array<{ source_url: string; similarity_score: number }>;
      };
      expect(groundedJson.abstained).toBe(false);
      expect(groundedJson.max_score).toBeGreaterThanOrEqual(0.65);
      expect(groundedJson.results.length).toBeGreaterThan(0);
      await expect(playgroundSection.locator(`a[href^="${MOCK_DOCS_URL}"]`).first()).toBeVisible();

      // Query 2: Out-of-corpus query (< 0.65) -> Abstention banner, zero >=0.65 results or invented URLs
      const oocQuery = `__unique_ooc__:t4s10-${runId} quantum blockchain erp`;
      await searchBox.fill(oocQuery);
      const abstainedPromise = page.waitForResponse(
        (res) =>
          res.url().includes('/api/v1/knowledge/playground') &&
          res.request().method() === 'POST'
      );
      await runBtn.click();
      const abstainedRes = await abstainedPromise;
      expect(abstainedRes.status()).toBe(200);
      const abstainedJson = (await abstainedRes.json()) as {
        abstained: boolean;
        max_score: number;
        results: Array<{ source_url: string; similarity_score: number }>;
      };
      expect(abstainedJson.abstained).toBe(true);
      expect(abstainedJson.max_score).toBeLessThan(0.65);
      for (const item of abstainedJson.results) {
        expect(item.similarity_score).toBeLessThan(0.65);
        expect(knownChunkUrls.has(item.source_url)).toBe(true);
      }

      await expect(
        playgroundSection.getByText(/abstain|insufficient|below.*0\.65|no grounded/i).first()
      ).toBeVisible();

      // Ensure no invented external URLs or stale >=65% grounded chips remain in Playground results
      const renderedLinks = await playgroundSection
        .locator('ol a[href]')
        .evaluateAll((els) => els.map((el) => el.getAttribute('href') ?? ''));
      for (const href of renderedLinks) {
        expect(knownChunkUrls.has(href)).toBe(true);
      }
      if (abstainedJson.results.length === 0) {
        expect(renderedLinks).toHaveLength(0);
      }
      const groundedScoreBadges = await playgroundSection
        .locator('ol span')
        .filter({ hasText: /^(?:6[5-9]|[789]\d|100)%$/ })
        .count();
      expect(groundedScoreBadges).toBe(0);

      monitor.assertNoRuntimeErrors();
    } finally {
      await context.close();
    }
  });

  test('[T4-S11] Docs Drift Radar Clustering & One-Click Academy Guide Draft', async ({
    browser,
    request,
  }) => {
    const mocks = new MockClusterClient(request);
    await mocks.resetAll(true);
    const reviewerToken = await getApiToken(request, 'reviewer');

    const runId = Date.now();
    const issue1Title = `[T4-S11-1] SAP ERP kafka-raft sync error ${runId}`;
    const issue2Title = `[T4-S11-2] ERP SAP kafka-raft webhook timeout ${runId}`;

    await mocks.emitWebhook({
      kind: 'issue',
      projectId: 101,
      action: 'open',
      title: issue1Title,
      description: `out_of_corpus sap erp kafka-raft sync failure ${runId}`,
    });
    await mocks.emitWebhook({
      kind: 'issue',
      projectId: 101,
      action: 'open',
      title: issue2Title,
      description: `out_of_corpus erp sap kafka-raft webhook timeout ${runId}`,
    });

    const issue1 = await waitForTriagedIssueByTitle(request, reviewerToken, issue1Title);
    const issue2 = await waitForTriagedIssueByTitle(request, reviewerToken, issue2Title);

    // Poll GET /api/v1/knowledge/drift to verify the two SAP ERP kafka-raft issues merged into one cluster (>= 2)
    let targetCluster:
      | { id: string; cluster_label: string; issue_count: number; sample_issue_ids: string[] }
      | undefined;
    await expect
      .poll(
        async () => {
          const driftRes = await request.get(`${API_BASE_URL}/api/v1/knowledge/drift`, {
            headers: { Authorization: `Bearer ${reviewerToken}` },
          });
          if (!driftRes.ok()) return false;
          const clusters = (await driftRes.json()) as Array<{
            id: string;
            cluster_label: string;
            issue_count: number;
            sample_issue_ids: string[];
          }>;
          const found = clusters.find(
            (c) =>
              c.issue_count >= 2 &&
              c.sample_issue_ids.includes(issue1.id) &&
              c.sample_issue_ids.includes(issue2.id)
          );
          if (found) {
            targetCluster = found;
            return true;
          }
          return false;
        },
        { timeout: 20_000, intervals: [400, 800] }
      )
      .toBe(true);
    expect(targetCluster).toBeDefined();

    const { context, page, monitor } = await useRoleContext(browser, 'reviewer');
    try {
      await navigateToView(page, 'drift');

      // Locate the specific merged SAP/ERP/kafka-raft cluster card with >= 2 issues
      const clusterCard = page
        .getByRole('button')
        .filter({ hasText: /SAP|ERP|kafka-raft/i })
        .filter({ hasText: /\b([2-9]|\d{2,})\s*issues\b/i })
        .first();
      await expect(clusterCard).toBeVisible({ timeout: 20_000 });
      await clusterCard.click();

      const draftBtn = page.getByRole('button', {
        name: /Generate Doc Draft|Regenerate Draft/i,
      });
      await expect(draftBtn).toBeVisible();

      const draftPromise = page.waitForResponse(
        (res) =>
          res.url().includes('/api/v1/knowledge/drift/') &&
          res.url().includes('/generate-draft') &&
          res.request().method() === 'POST'
      );
      await draftBtn.click();
      const draftRes = await draftPromise;
      expect(draftRes.status()).toBe(200);

      // Verify Markdown draft is rendered and status updates to draft generated
      await expect(page.locator('pre, [role="dialog"]').filter({ hasText: /#/ }).first()).toBeVisible();
      await expect(page.getByText(/draft generated|draft_generated/i).first()).toBeVisible();

      monitor.assertNoRuntimeErrors();
    } finally {
      await context.close();
    }
  });

  test('[T4-S16] SSRF Redirect Trap (302 -> 169.254.169.254) Blocked End-to-End', async ({
    browser,
    request,
  }) => {
    const mocks = new MockClusterClient(request);
    await mocks.resetAll(true);
    const adminToken = await getApiToken(request, 'admin');

    const ssrfUrl = `${MOCK_DOCS_URL}/ssrf-trap`;

    const { context, page, monitor } = await useRoleContext(browser, 'admin');
    try {
      await navigateToView(page, 'knowledge');

      // Scope strictly to the "Crawl a specific URL" section so header sync buttons are never clicked
      const urlSection = page
        .locator('section')
        .filter({ has: page.getByRole('heading', { name: /Crawl a specific URL/i }) })
        .first();
      const urlInput = urlSection.getByPlaceholder(/https?:\/\/|crawl url|documentation url/i);
      await expect(urlInput).toBeVisible();
      await urlInput.fill(ssrfUrl);

      const submitUrlBtn = urlSection.getByRole('button', { name: /Crawl URL|Start Crawl/i });
      await expect(submitUrlBtn).toBeVisible();

      const crawlPromise = page.waitForResponse(
        (res) =>
          res.url().includes('/api/v1/knowledge/crawl') &&
          res.request().method() === 'POST'
      );
      await submitUrlBtn.click();
      const crawlRes = await crawlPromise;
      expect([202, 400, 403, 422]).toContain(crawlRes.status());

      if (crawlRes.status() === 202) {
        const crawlBody = (await crawlRes.json()) as { sync_run_id?: string | null };
        let failedRun:
          | {
              id: string;
              base_url: string;
              status: string;
              error_message?: string | null;
            }
          | undefined;
        await expect
          .poll(
            async () => {
              const statusRes = await request.get(
                `${API_BASE_URL}/api/v1/knowledge/crawl/status?limit=20`,
                { headers: { Authorization: `Bearer ${adminToken}` } }
              );
              if (!statusRes.ok()) return false;
              const runs = (await statusRes.json()) as Array<{
                id: string;
                base_url: string;
                status: string;
                error_message?: string | null;
              }>;
              const target = crawlBody.sync_run_id
                ? runs.find((r) => r.id === crawlBody.sync_run_id)
                : runs.find((r) => r.base_url === ssrfUrl);
              if (target && target.status !== 'running') {
                failedRun = target;
                return true;
              }
              return false;
            },
            { timeout: 20_000, intervals: [400, 800] }
          )
          .toBe(true);

        expect(failedRun?.status).toBe('failed');
        expect(failedRun?.base_url).toBe(ssrfUrl);
        expect(failedRun?.error_message ?? '').toMatch(
          /ssrf|blocked|private|link-local|metadata|not allowed|forbidden|rejected/i
        );

        const statusSection = page
          .locator('section')
          .filter({ has: page.getByRole('heading', { name: /Crawler sync status/i }) })
          .first();
        await statusSection.getByRole('button', { name: /Refresh/i }).click();
        const runRow = statusSection.locator('tbody tr').filter({ hasText: ssrfUrl }).first();
        await expect(runRow).toBeVisible({ timeout: 15_000 });
        await expect(runRow.getByText(/failed/i)).toBeVisible();
      } else {
        await expect(
          page.getByText(/blocked|ssrf|private|metadata|failed|forbidden|rejected/i).first()
        ).toBeVisible({ timeout: 15_000 });
      }

      // Verify zero cloud metadata content leaked into DOM
      const bodyText = await page.locator('body').innerText();
      expect(bodyText).not.toContain('security-credentials');
      expect(bodyText).not.toContain('ami-id');

      monitor.assertNoRuntimeErrors({ allowedHttpErrorStatuses: [400, 403, 422] });
    } finally {
      await context.close();
    }
  });
});
