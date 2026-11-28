import { expect, test as setup } from '@playwright/test';
import {
  ADMIN_AUTH_FILE,
  API_BASE_URL,
  BASE_URL,
  REVIEWER_AUTH_FILE,
  ensureParentDir,
  loginViaUiOrApi,
} from './helpers.js';

setup('authenticate reviewer and admin roles', async ({ browser }) => {
  ensureParentDir(REVIEWER_AUTH_FILE);
  ensureParentDir(ADMIN_AUTH_FILE);

  // Verify unauthenticated request to protected endpoint fails closed (401)
  const anonContext = await browser.newContext({ baseURL: BASE_URL });
  const unauthMe = await anonContext.request.get(`${API_BASE_URL}/api/v1/auth/me`);
  expect(
    unauthMe.status(),
    'Protected /api/v1/auth/me must reject unauthenticated requests with 401'
  ).toBe(401);
  await anonContext.close();

  // Reviewer storageState (Bearer header + HttpOnly cookie-only check for SSE withCredentials)
  const reviewerCtx = await browser.newContext({ baseURL: BASE_URL });
  const reviewerPage = await reviewerCtx.newPage();
  const reviewerToken = await loginViaUiOrApi(reviewerPage, 'reviewer');
  const reviewerMe = await reviewerCtx.request.get(`${API_BASE_URL}/api/v1/auth/me`, {
    headers: { Authorization: `Bearer ${reviewerToken}` },
  });
  expect(reviewerMe.ok()).toBeTruthy();
  expect((await reviewerMe.json()).role).toBe('reviewer');

  const reviewerCookieMe = await reviewerCtx.request.get(`${API_BASE_URL}/api/v1/auth/me`);
  expect(
    reviewerCookieMe.ok(),
    `Expected HttpOnly session cookie to authenticate /api/v1/auth/me without Authorization header (got ${reviewerCookieMe.status()})`
  ).toBeTruthy();
  expect((await reviewerCookieMe.json()).role).toBe('reviewer');

  await reviewerCtx.storageState({ path: REVIEWER_AUTH_FILE });
  await reviewerCtx.close();

  // Admin storageState (Bearer header + HttpOnly cookie-only check)
  const adminCtx = await browser.newContext({ baseURL: BASE_URL });
  const adminPage = await adminCtx.newPage();
  const adminToken = await loginViaUiOrApi(adminPage, 'admin');
  const adminMe = await adminCtx.request.get(`${API_BASE_URL}/api/v1/auth/me`, {
    headers: { Authorization: `Bearer ${adminToken}` },
  });
  expect(adminMe.ok()).toBeTruthy();
  expect((await adminMe.json()).role).toBe('admin');

  const adminCookieMe = await adminCtx.request.get(`${API_BASE_URL}/api/v1/auth/me`);
  expect(
    adminCookieMe.ok(),
    `Expected HttpOnly session cookie to authenticate /api/v1/auth/me for admin without Authorization header (got ${adminCookieMe.status()})`
  ).toBeTruthy();
  expect((await adminCookieMe.json()).role).toBe('admin');

  await adminCtx.storageState({ path: ADMIN_AUTH_FILE });
  await adminCtx.close();
});
