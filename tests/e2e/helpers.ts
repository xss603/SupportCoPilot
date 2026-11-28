import { randomUUID } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  expect,
  type APIRequestContext,
  type Browser,
  type BrowserContext,
  type Page,
} from '@playwright/test';
import {
  ADMIN_AUTH_FILE,
  API_BASE_URL,
  BASE_URL,
  GITLAB_WEBHOOK_SECRET,
  MOCK_DOCS_URL,
  MOCK_GITLAB_URL,
  MOCK_LLM_URL,
  MOCK_SLACK_URL,
  REVIEWER_AUTH_FILE,
} from '../playwright.config.js';

export {
  ADMIN_AUTH_FILE,
  API_BASE_URL,
  BASE_URL,
  GITLAB_WEBHOOK_SECRET,
  MOCK_DOCS_URL,
  MOCK_GITLAB_URL,
  MOCK_LLM_URL,
  MOCK_SLACK_URL,
  REVIEWER_AUTH_FILE,
};

export const TOKEN_STORAGE_KEY = 'gitlab_support_auth_token';

export type UserRole = 'reviewer' | 'admin';

export interface RoleCredentials {
  username: string;
  password: string;
}

export function getRoleCredentials(role: UserRole): RoleCredentials {
  if (role === 'admin') {
    return {
      username: process.env.E2E_ADMIN_USERNAME ?? 'admin',
      password: process.env.E2E_ADMIN_PASSWORD ?? 'admin-password',
    };
  }
  return {
    username: process.env.E2E_REVIEWER_USERNAME ?? 'reviewer',
    password: process.env.E2E_REVIEWER_PASSWORD ?? 'reviewer-password',
  };
}

export type ViewName =
  | 'command_center'
  | 'triage_queue'
  | 'knowledge'
  | 'drift'
  | 'audit'
  | 'settings';

export type MockLlmMode =
  | 'normal'
  | 'low_confidence'
  | 'injection_trap'
  | 'error_500'
  | 'invalid_json';

export interface EmitWebhookOptions {
  kind?: 'issue' | 'note';
  targetUrl?: string;
  secret?: string;
  eventUuid?: string;
  projectId?: number;
  issueIid?: number;
  action?: string;
  title?: string;
  description?: string;
  noteBody?: string;
  authorUsername?: string;
  labels?: string[];
  upsertInStore?: boolean;
  deliver?: boolean;
}

export interface GitLabStateResponse {
  projects: Record<string, unknown>;
  issues: Array<Record<string, unknown>>;
  notes: Record<string, Array<Record<string, unknown>>>;
  labels: Record<string, Array<Record<string, unknown>>>;
  rate_limit: { remaining_429: number; retry_after: number };
  timeout: { delay_ms: number };
  emitted_webhooks: Array<Record<string, unknown>>;
  api_requests: Array<{
    timestamp: string;
    method: string;
    path: string;
    query: Record<string, string>;
  }>;
}

export interface LlmRequestsResponse {
  count: number;
  requests: Array<{
    timestamp: string;
    endpoint: string;
    model: string;
    input?: string[];
    messages?: Array<{ role: string; content: string }>;
    tools?: unknown;
    has_nonce_delimiters: boolean;
    detected_raw_injection: boolean;
    leaked_secrets: string[];
  }>;
}

export interface DocsRequestsResponse {
  count: number;
  requests: Array<{
    timestamp: string;
    method: string;
    path: string;
    user_agent: string;
    note: string;
  }>;
}

export interface SlackAlertsResponse {
  count: number;
  alerts: Array<{
    id: string;
    received_at: string;
    headers: Record<string, string>;
    payload: Record<string, unknown>;
  }>;
}

export class MockClusterClient {
  constructor(private readonly request: APIRequestContext) {}

  async resetAll(seedGitLab = true): Promise<void> {
    const [gl, llm, docs, slack] = await Promise.all([
      this.request.post(`${MOCK_GITLAB_URL}/_control/reset`, {
        data: { seed: seedGitLab },
      }),
      this.request.post(`${MOCK_LLM_URL}/_control/reset`),
      this.request.post(`${MOCK_DOCS_URL}/_control/reset`),
      this.request.post(`${MOCK_SLACK_URL}/_control/reset`),
    ]);
    expect(gl.ok(), `mock_gitlab reset failed: ${gl.status()}`).toBeTruthy();
    expect(llm.ok(), `mock_llm reset failed: ${llm.status()}`).toBeTruthy();
    expect(docs.ok(), `mock_docs reset failed: ${docs.status()}`).toBeTruthy();
    expect(slack.ok(), `mock_slack reset failed: ${slack.status()}`).toBeTruthy();
    await this.setLlmMode('normal', MOCK_DOCS_URL);
  }

  async emitWebhook(opts: EmitWebhookOptions): Promise<{
    status_code: number | null;
    response: string | null;
    event_uuid: string;
    payload: Record<string, unknown>;
  }> {
    const eventUuid = opts.eventUuid ?? randomUUID();
    const res = await this.request.post(`${MOCK_GITLAB_URL}/_control/emit-webhook`, {
      data: {
        kind: opts.kind ?? 'issue',
        target_url: opts.targetUrl ?? `${API_BASE_URL}/api/v1/webhooks/gitlab`,
        secret: opts.secret ?? GITLAB_WEBHOOK_SECRET,
        event_uuid: eventUuid,
        project_id: opts.projectId ?? 101,
        issue_iid: opts.issueIid,
        action: opts.action ?? 'open',
        title: opts.title ?? '502 Bad Gateway from Istio Ingress',
        description:
          opts.description ??
          'Upstream delayed connect error 111 when PeerAuthentication is STRICT.',
        note_body: opts.noteBody ?? 'Attached diagnostic output.',
        author_username: opts.authorUsername,
        labels: opts.labels ?? [],
        upsert_in_store: opts.upsertInStore ?? true,
        deliver: opts.deliver ?? true,
      },
    });
    expect(res.ok(), `emit-webhook control failed: ${res.status()}`).toBeTruthy();
    return res.json();
  }

  async setGitLabRateLimit(count: number, retryAfter = 1): Promise<void> {
    const res = await this.request.post(`${MOCK_GITLAB_URL}/_control/set-rate-limit`, {
      data: { count, retry_after: retryAfter },
    });
    expect(res.ok(), `set-rate-limit failed: ${res.status()}`).toBeTruthy();
  }

  async setGitLabTimeout(delayMs: number): Promise<void> {
    const res = await this.request.post(`${MOCK_GITLAB_URL}/_control/set-timeout`, {
      data: { delay_ms: delayMs },
    });
    expect(res.ok(), `set-timeout failed: ${res.status()}`).toBeTruthy();
  }

  async seedGitLabIssue(
    projectId: number,
    title: string,
    description: string,
    labels: string[] = []
  ): Promise<Record<string, unknown>> {
    const res = await this.request.post(
      `${MOCK_GITLAB_URL}/api/v4/projects/${projectId}/issues`,
      {
        data: { title, description, labels },
      }
    );
    expect(res.ok(), `seedGitLabIssue failed: ${res.status()}`).toBeTruthy();
    return res.json();
  }

  async getGitLabState(): Promise<GitLabStateResponse> {
    const res = await this.request.get(`${MOCK_GITLAB_URL}/_control/state`);
    expect(res.ok(), `getGitLabState failed: ${res.status()}`).toBeTruthy();
    return res.json();
  }

  async setLlmMode(mode: MockLlmMode, docsBaseUrl?: string): Promise<void> {
    const res = await this.request.post(`${MOCK_LLM_URL}/_control/set-mode`, {
      data: {
        mode,
        ...(docsBaseUrl ? { docs_base_url: docsBaseUrl } : {}),
      },
    });
    expect(res.ok(), `setLlmMode failed: ${res.status()}`).toBeTruthy();
  }

  async getLlmRequests(): Promise<LlmRequestsResponse> {
    const res = await this.request.get(`${MOCK_LLM_URL}/_control/requests`);
    expect(res.ok(), `getLlmRequests failed: ${res.status()}`).toBeTruthy();
    return res.json();
  }

  async getDocsRequests(): Promise<DocsRequestsResponse> {
    const res = await this.request.get(`${MOCK_DOCS_URL}/_control/requests`);
    expect(res.ok(), `getDocsRequests failed: ${res.status()}`).toBeTruthy();
    return res.json();
  }

  async toggleSlackError(enabled?: boolean): Promise<{ error_mode: boolean }> {
    const res = await this.request.post(`${MOCK_SLACK_URL}/_control/toggle-error`, {
      data: enabled === undefined ? {} : { enabled },
    });
    expect(res.ok(), `toggleSlackError failed: ${res.status()}`).toBeTruthy();
    return res.json();
  }

  async getSlackAlerts(): Promise<SlackAlertsResponse> {
    const res = await this.request.get(`${MOCK_SLACK_URL}/_alerts`);
    expect(res.ok(), `getSlackAlerts failed: ${res.status()}`).toBeTruthy();
    return res.json();
  }
}

export interface ErrorMonitor {
  consoleErrors: string[];
  pageErrors: string[];
  assertNoRuntimeErrors: (options?: { allowedHttpErrorStatuses?: number[] }) => void;
}

export function attachErrorListeners(page: Page): ErrorMonitor {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];

  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      consoleErrors.push(msg.text());
    }
  });
  page.on('pageerror', (err) => {
    pageErrors.push(`${err.name}: ${err.message}`);
  });

  return {
    consoleErrors,
    pageErrors,
    assertNoRuntimeErrors(options?: { allowedHttpErrorStatuses?: number[] }) {
      const allowed = options?.allowedHttpErrorStatuses ?? [];
      const unexpectedConsole = consoleErrors.filter((text) => {
        if (allowed.length === 0) return true;
        return !allowed.some((code) =>
          text.includes(`status of ${code}`) || text.includes(`(${code})`)
        );
      });
      expect(
        pageErrors,
        `Expected zero uncaught page errors, got: ${JSON.stringify(pageErrors)}`
      ).toEqual([]);
      expect(
        unexpectedConsole,
        `Expected zero console errors, got: ${JSON.stringify(unexpectedConsole)}`
      ).toEqual([]);
    },
  };
}

export async function loginViaUiOrApi(page: Page, role: UserRole): Promise<string> {
  const creds = getRoleCredentials(role);
  await page.goto(BASE_URL, { waitUntil: 'domcontentloaded' });

  const usernameField = page
    .getByLabel(/username/i)
    .or(page.getByPlaceholder(/username/i))
    .first();
  const passwordField = page
    .getByLabel(/password/i)
    .or(page.getByPlaceholder(/password/i))
    .first();

  if (await usernameField.isVisible({ timeout: 2500 }).catch(() => false)) {
    await usernameField.fill(creds.username);
    await passwordField.fill(creds.password);
    const submitBtn = page
      .getByRole('button', { name: /sign in|log in|login/i })
      .first();
    await submitBtn.click();
    await expect(
      page.getByRole('navigation').first()
    ).toBeVisible({ timeout: 10_000 });
    const stored = await page.evaluate((key) => window.localStorage.getItem(key), TOKEN_STORAGE_KEY);
    if (stored) return stored;
  }

  // Fallback or supplement: authenticate via API inside browser context so both
  // HttpOnly cookie (for EventSource withCredentials: true) and localStorage JWT are set.
  let loginRes = await page.request.post(`${BASE_URL}/api/v1/auth/login`, {
    data: creds,
  });
  if (loginRes.status() === 404) {
    loginRes = await page.request.post(`${API_BASE_URL}/api/v1/auth/login`, {
      data: creds,
    });
  }
  expect(
    loginRes.ok(),
    `POST /api/v1/auth/login for role=${role} failed with ${loginRes.status()} (${await loginRes.text()})`
  ).toBeTruthy();

  const data = (await loginRes.json()) as { access_token: string };
  await page.evaluate(
    ({ key, token }) => {
      window.localStorage.setItem(key, token);
    },
    { key: TOKEN_STORAGE_KEY, token: data.access_token }
  );
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByRole('navigation').first()).toBeVisible({ timeout: 15_000 });
  return data.access_token;
}

export async function useRoleContext(
  browser: Browser,
  role: UserRole
): Promise<{
  context: BrowserContext;
  page: Page;
  monitor: ErrorMonitor;
}> {
  const storagePath = role === 'admin' ? ADMIN_AUTH_FILE : REVIEWER_AUTH_FILE;
  const hasStorage = fs.existsSync(storagePath);
  const context = await browser.newContext({
    baseURL: BASE_URL,
    ...(hasStorage ? { storageState: storagePath } : {}),
  });
  const page = await context.newPage();

  if (!hasStorage) {
    await loginViaUiOrApi(page, role);
    const monitor = attachErrorListeners(page);
    return { context, page, monitor };
  }

  const monitor = attachErrorListeners(page);
  await page.goto(BASE_URL, { waitUntil: 'domcontentloaded' });
  // If token expired or login screen is shown, re-authenticate transparently
  const loginVisible = await page
    .getByRole('button', { name: /sign in|log in|login/i })
    .first()
    .isVisible({ timeout: 1500 })
    .catch(() => false);
  if (loginVisible) {
    await loginViaUiOrApi(page, role);
    monitor.consoleErrors.length = 0;
    monitor.pageErrors.length = 0;
  }
  return { context, page, monitor };
}

export async function getApiToken(
  request: APIRequestContext,
  role: UserRole
): Promise<string> {
  const creds = getRoleCredentials(role);
  const res = await request.post(`${API_BASE_URL}/api/v1/auth/login`, {
    data: creds,
  });
  expect(
    res.ok(),
    `API login for ${role} failed: ${res.status()} ${await res.text()}`
  ).toBeTruthy();
  const body = (await res.json()) as { access_token: string };
  return body.access_token;
}

export async function navigateToView(page: Page, view: ViewName): Promise<void> {
  const nav = page.getByRole('navigation').first();
  await expect(nav).toBeVisible();

  if (view === 'command_center') {
    await nav.getByRole('button', { name: /Command Center/i }).click();
    await expect(
      page.getByRole('heading', { name: /Platform Support Operations Cockpit|Command Center/i })
    ).toBeVisible();
    return;
  }

  if (view === 'triage_queue') {
    await nav.getByRole('button', { name: /Triage Queue/i }).click();
    await expect(
      page.getByRole('button', { name: /All Issues/i })
    ).toBeVisible();
    return;
  }

  if (view === 'knowledge') {
    await nav.getByRole('button', { name: /Docs & Academy/i }).click();
    await expect(
      page.getByRole('heading', { name: /Knowledge Explorer|Documentation & Academy/i })
    ).toBeVisible();
    return;
  }

  if (view === 'drift') {
    const directBtn = nav.getByRole('button', { name: /Docs Drift Radar/i });
    if (await directBtn.isVisible().catch(() => false)) {
      await directBtn.click();
    } else {
      await nav.getByRole('button', { name: /Docs & Academy/i }).click();
      await page
        .getByRole('button', { name: /Docs Drift|Drift Radar|Missing Docs/i })
        .first()
        .click();
    }
    await expect(
      page.getByRole('heading', { name: /Docs Drift Radar|Missing Docs/i })
    ).toBeVisible();
    return;
  }

  if (view === 'audit') {
    const directBtn = nav.getByRole('button', { name: /Audit Log/i });
    if (await directBtn.isVisible().catch(() => false)) {
      await directBtn.click();
    } else {
      await nav.getByRole('button', { name: /Guardrails & Rules|Rules, SLAs/i }).click();
      await page
        .getByRole('button', { name: /Audit Log/i })
        .first()
        .click();
    }
    await expect(
      page.getByRole('heading', { name: /Audit Log/i })
    ).toBeVisible();
    return;
  }

  await nav.getByRole('button', { name: /Guardrails & Rules|Rules, SLAs/i }).click();
  await expect(
    page.getByRole('heading', { name: /Automation Rules & Guardrails|Rules, SLAs/i })
  ).toBeVisible();
}

export interface ApiIssueSummary {
  id: string;
  iid: number;
  project_id: number;
  title: string;
  status: string;
  category?: string | null;
  priority?: string | null;
  confidence?: number | null;
  abstained?: boolean;
  sla?: {
    priority: string;
    status: 'ok' | 'at_risk' | 'breached';
    remaining_seconds: number;
  } | null;
}

export async function waitForTriagedIssueByTitle(
  request: APIRequestContext,
  token: string,
  titleNeedle: string,
  timeoutMs = 30_000
): Promise<ApiIssueSummary> {
  let matched: ApiIssueSummary | undefined;
  await expect
    .poll(
      async () => {
        const res = await request.get(
          `${API_BASE_URL}/api/v1/issues?search=${encodeURIComponent(titleNeedle)}&limit=50`,
          {
            headers: { Authorization: `Bearer ${token}` },
          }
        );
        if (!res.ok()) return false;
        const items = (await res.json()) as ApiIssueSummary[];
        const found = items.find(
          (i) =>
            i.title.includes(titleNeedle) &&
            !['ingested', 'triaging'].includes(i.status)
        );
        if (found) {
          matched = found;
          return true;
        }
        return false;
      },
      {
        message: `Timed out waiting for triaged issue matching "${titleNeedle}"`,
        timeout: timeoutMs,
        intervals: [400, 800, 1200],
      }
    )
    .toBe(true);

  if (!matched) {
    throw new Error(`Issue matching "${titleNeedle}" was not found`);
  }
  return matched;
}

export async function selectIssueInQueue(page: Page, titleOrIid: string | number): Promise<void> {
  const matcher =
    typeof titleOrIid === 'number'
      ? new RegExp(`#${titleOrIid}\\b`)
      : new RegExp(escapeRegExp(titleOrIid));
  const queueRow = page.locator('main ul li button').filter({ hasText: matcher }).first();
  if (await queueRow.isVisible({ timeout: 3000 }).catch(() => false)) {
    await queueRow.click();
    return;
  }
  const row = page.getByText(matcher).first();
  await expect(row).toBeVisible();
  await row.click();
}

export function ensureParentDir(filePath: string): void {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
}

export function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}
