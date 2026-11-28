import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig, devices } from '@playwright/test';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

export const BASE_URL = process.env.BASE_URL ?? 'http://localhost:5173';
export const API_BASE_URL = process.env.API_BASE_URL ?? 'http://localhost:8000';
export const MOCK_GITLAB_URL = process.env.MOCK_GITLAB_URL ?? 'http://127.0.0.1:9001';
export const MOCK_LLM_URL = process.env.MOCK_LLM_URL ?? 'http://127.0.0.1:9002';
export const MOCK_DOCS_URL = process.env.MOCK_DOCS_URL ?? 'http://127.0.0.1:9003';
export const MOCK_SLACK_URL = process.env.MOCK_SLACK_URL ?? 'http://127.0.0.1:9004';
export const GITLAB_WEBHOOK_SECRET =
  process.env.GITLAB_WEBHOOK_SECRET ?? 'mock-webhook-secret-xyz';

const gitlabMockUrl = new URL(MOCK_GITLAB_URL);
const llmMockUrl = new URL(MOCK_LLM_URL);
const docsMockUrl = new URL(MOCK_DOCS_URL);
const slackMockUrl = new URL(MOCK_SLACK_URL);
const mockRunnerHost = gitlabMockUrl.hostname.replace(/^\[(.*)\]$/, '$1');
const urlPort = (u: URL, fallback: number): string =>
  u.port || (u.protocol === 'https:' ? '443' : String(fallback));
const repoRootDir = path.resolve(__dirname, '..');

export const REVIEWER_AUTH_FILE = path.resolve(__dirname, 'test-results/.auth/reviewer.json');
export const ADMIN_AUTH_FILE = path.resolve(__dirname, 'test-results/.auth/admin.json');

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: {
    timeout: 12_000,
  },
  outputDir: 'test-results',
  reporter: [
    ['list'],
    ['html', { open: 'never', outputFolder: 'playwright-report' }],
  ],
  use: {
    baseURL: BASE_URL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
    viewport: { width: 1440, height: 900 },
  },
  projects: [
    {
      name: 'setup',
      testMatch: /auth\.setup\.ts/,
    },
    {
      name: 'chromium',
      use: {
        ...devices['Desktop Chrome'],
      },
      dependencies: ['setup'],
    },
  ],
  webServer:
    process.env.PW_START_MOCKS === '1'
      ? {
          command: [
            'backend/.venv/bin/python -m tests.mocks.mock_runner',
            `--host ${mockRunnerHost}`,
            `--gitlab-port ${urlPort(gitlabMockUrl, 9001)}`,
            `--llm-port ${urlPort(llmMockUrl, 9002)}`,
            `--docs-port ${urlPort(docsMockUrl, 9003)}`,
            `--slack-port ${urlPort(slackMockUrl, 9004)}`,
          ].join(' '),
          cwd: repoRootDir,
          url: `${MOCK_GITLAB_URL}/healthz`,
          reuseExistingServer: true,
          timeout: 30_000,
        }
      : undefined,
});
