import { test, expect } from '@playwright/test';
import {
  apiRequest,
  approvePrompts,
  configureGroq,
  createDataset,
  createExperimentAndFreeze,
  createProject,
  createSource,
  evaluateRun,
  loginViaUi,
  registerVerifyAndLogin,
  startGenerationAndWait,
  uniqueEmail,
} from '../helpers/e2e_client.mjs';

const CALC_CODE = 'def add(a: int, b: int) -> int:\n    return a + b\n';

function attachErrorCollectors(page) {
  const consoleErrors = [];
  const pageErrors = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      const text = msg.text();
      if (!/status of 401/i.test(text)) {
        consoleErrors.push(text);
      }
    }
  });
  page.on('pageerror', (err) => {
    pageErrors.push(err.message);
  });
  return { consoleErrors, pageErrors };
}

async function fulfillCorsJson(route, status, body) {
  if (route.request().method() === 'OPTIONS') {
    await route.continue();
    return;
  }
  await route.fulfill({
    status,
    contentType: 'application/json',
    headers: { 'Access-Control-Allow-Origin': '*' },
    body: JSON.stringify(body),
  });
}

async function safeLoginViaUi(page, user) {
  let loginRequestSent = false;
  const onRequest = (req) => {
    if (req.method() === 'POST' && req.url().includes('/api/v1/auth/login')) {
      loginRequestSent = true;
    }
  };
  page.on('request', onRequest);
  try {
    return await loginViaUi(page, user);
  } catch (err) {
    if (
      page.isClosed() ||
      loginRequestSent ||
      /Target page, context or browser has been closed|Test timeout/i.test(String(err))
    ) {
      throw err;
    }
    const hasToken = await page
      .evaluate(() => Boolean(window.sessionStorage.getItem('test-quality-lab:access-token')))
      .catch(() => true);
    if (hasToken) {
      throw err;
    }
    await page.waitForTimeout(300);
    return loginViaUi(page, user);
  } finally {
    page.off('request', onRequest);
  }
}

async function openProjectFromWorkspace(page, projectName) {
  const link = page.getByRole('link', { name: `Open project ${projectName}` }).first();
  await expect(link).toBeVisible();
  await link.click();
  await expect(page.getByRole('navigation', { name: 'Workspace' })).toBeVisible();
}

async function navigateProjectSection(page, linkName) {
  await page
    .getByRole('navigation', { name: 'Workspace' })
    .getByRole('link', { name: linkName, exact: true })
    .click();
}

async function spaNavigate(page, targetPath) {
  await page.evaluate((nextPath) => {
    window.history.pushState({}, '', nextPath);
    window.dispatchEvent(new PopStateEvent('popstate'));
  }, targetPath);
}

test.use({ reducedMotion: 'reduce' });

test.describe('FE-01 Tier 2: Session Refresh Coalescing, Retry Cap, ReturnTo, Polling Stop & Mutation Guard @tier2 @fe01', () => {
  let user;
  let project;
  let experiment;

  test.beforeEach(() => {
    test.setTimeout(120_000);
  });

  test.beforeAll(async ({ browser }, testInfo) => {
    testInfo.setTimeout(240_000);
    const feBaseUrl =
      testInfo.project.use.baseURL || process.env.E2E_FE_URL || 'http://127.0.0.1:5173';
    const warmContext = await browser.newContext({ baseURL: feBaseUrl, reducedMotion: 'reduce' });
    try {
      const warmPage = await warmContext.newPage();
      await warmPage.goto('/login', { waitUntil: 'domcontentloaded', timeout: 90_000 });
      await warmPage.waitForLoadState('networkidle', { timeout: 60_000 }).catch((err) => {
        void err;
      });
      await expect(warmPage.getByRole('heading', { name: 'Sign in' })).toBeVisible({
        timeout: 30_000,
      });
    } catch (err) {
      void err; // best-effort Vite warmup
    } finally {
      await warmContext.close().catch((err) => {
        void err;
      });
    }

    user = await registerVerifyAndLogin({
      email: uniqueEmail('e2e-fe01-t2'),
      displayName: 'FE01 Tier2 User',
    });
    for (let attempt = 0; attempt < 2; attempt += 1) {
      try {
        project = await createProject(user.accessToken, {
          name: `FE01 T2 Project ${Date.now()}`,
          description: 'Seeded for FE-01 Tier 2 fault/boundary checks',
        });
        await configureGroq(user.accessToken, project.id);
        const source = await createSource(user.accessToken, project.id, CALC_CODE);
        const dataset = await createDataset(
          user.accessToken,
          project.id,
          [
            {
              row_number: 2,
              task_id: 'FE01-T2',
              task_title: 'Add ints',
              description: 'Sum two integers',
              function_name: 'add',
              input_data: '{"a": 2, "b": 3}',
              expected_output: '5',
            },
          ],
          {
            selectRows: [2],
            referenceSourceId: source.source_id,
            referenceRevision: source.revision,
          },
        );
        await approvePrompts(user.accessToken, project.id, ['L1']);
        const exp = await createExperimentAndFreeze(user.accessToken, project.id, {
          name: `FE01 T2 Exp ${Date.now()}`,
          sourceId: source.source_id,
          sourceRevision: source.revision,
          functionNames: ['add'],
          datasetId: dataset.dataset_id,
          datasetRevision: dataset.revision,
          selectedRows: [2],
          strategies: ['L1'],
        });
        experiment = exp.experiment;
        const gen = await startGenerationAndWait(user.accessToken, project.id, exp.snapshot.id);
        await evaluateRun(user.accessToken, project.id, gen.runs[0].id, {});
        break;
      } catch (err) {
        if (attempt === 1 || !/fetch failed|ECONNRESET|other side closed/i.test(String(err))) {
          throw err;
        }
      }
    }
  });

  test('coalesces concurrent 401 responses on /executions into exactly one POST /auth/refresh @tier2 @fe01', async ({
    page,
  }) => {
    const initialToken = await safeLoginViaUi(page, user);
    await openProjectFromWorkspace(page, project.name);
    await page.waitForLoadState('networkidle');
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    let refreshCount = 0;
    const calls = { executions: [], datasets: [], sources: [] };
    const seenInitial401s = new Set();
    let releaseRefresh;
    const allThree401Promise = new Promise((resolve) => {
      releaseRefresh = resolve;
    });

    await page.route('**/api/v1/auth/refresh', async (route) => {
      if (route.request().method() === 'POST') {
        refreshCount += 1;
        await Promise.race([
          allThree401Promise,
          new Promise((_, reject) =>
            setTimeout(
              () => reject(new Error('Expected 3 concurrent 401s before refresh resolved')),
              8_000,
            ),
          ),
        ]);
      }
      await route.continue();
    });

    for (const [key, suffix] of [
      ['executions', 'executions'],
      ['datasets', 'datasets'],
      ['sources', 'sources'],
    ]) {
      await page.route(`**/api/v1/projects/${project.id}/${suffix}`, async (route) => {
        if (route.request().method() === 'GET') {
          const auth = route.request().headers().authorization || '';
          calls[key].push(auth);
          if (auth === `Bearer ${initialToken}`) {
            await fulfillCorsJson(route, 401, {
              detail: { code: 'AUTH_SESSION_INVALID', message: 'Expired' },
            });
            seenInitial401s.add(key);
            if (seenInitial401s.size === 3) {
              releaseRefresh();
            }
            return;
          }
        }
        await route.continue();
      });
    }

    const exec200Promise = page.waitForResponse(
      (res) =>
        res.request().method() === 'GET' &&
        res.url().endsWith(`/api/v1/projects/${project.id}/executions`) &&
        res.status() === 200,
    );
    const ds200Promise = page.waitForResponse(
      (res) =>
        res.request().method() === 'GET' &&
        res.url().endsWith(`/api/v1/projects/${project.id}/datasets`) &&
        res.status() === 200,
    );
    const src200Promise = page.waitForResponse(
      (res) =>
        res.request().method() === 'GET' &&
        res.url().endsWith(`/api/v1/projects/${project.id}/sources`) &&
        res.status() === 200,
    );

    await navigateProjectSection(page, 'Executions');
    await Promise.all([exec200Promise, ds200Promise, src200Promise]);
    await expect(page.getByTestId('trigger-new-run-btn')).toBeVisible();

    expect(refreshCount).toBe(1);
    expect(seenInitial401s.size).toBe(3);
    expect(calls.executions[0]).toBe(`Bearer ${initialToken}`);
    expect(calls.datasets[0]).toBe(`Bearer ${initialToken}`);
    expect(calls.sources[0]).toBe(`Bearer ${initialToken}`);
    expect(new Set(calls.executions).size).toBe(2);
    expect(new Set(calls.datasets).size).toBe(2);
    expect(new Set(calls.sources).size).toBe(2);
    expect(calls.executions.at(-1)).not.toBe(`Bearer ${initialToken}`);
    expect(calls.datasets.at(-1)).toBe(calls.executions.at(-1));
    expect(calls.sources.at(-1)).toBe(calls.executions.at(-1));
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('retries at most once when refreshed token also receives 401 and avoids infinite loop @tier2 @fe01', async ({
    page,
  }) => {
    const initialToken = await safeLoginViaUi(page, user);
    await openProjectFromWorkspace(page, project.name);
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    let refreshCount = 0;
    const attemptsAfterRefresh = [];

    await page.route('**/api/v1/auth/refresh', async (route) => {
      if (route.request().method() === 'POST') refreshCount += 1;
      await route.continue();
    });
    await page.route(`**/api/v1/projects/${project.id}/reports/results*`, async (route) => {
      if (route.request().method() === 'GET') {
        const auth = route.request().headers().authorization || '';
        if (auth && auth !== `Bearer ${initialToken}`) {
          attemptsAfterRefresh.push(auth);
        }
        await fulfillCorsJson(route, 401, {
          detail: { code: 'AUTH_SESSION_INVALID', message: 'Still rejected' },
        });
        return;
      }
      await route.continue();
    });

    await navigateProjectSection(page, 'Results & Reports');
    await page.waitForURL('**/login');
    await expect(page.getByRole('status')).toContainText(/Your session expired/i);

    await page.waitForTimeout(400);
    expect(refreshCount).toBe(1);
    expect(attemptsAfterRefresh).toHaveLength(1);

    const remainingToken = await page.evaluate(() =>
      window.sessionStorage.getItem('test-quality-lab:access-token'),
    );
    expect(remainingToken).toBeNull();
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('redirects to /login on terminal refresh failure and preserves returnTo pathname + search across re-login @tier2 @fe01', async ({
    page,
  }) => {
    test.setTimeout(150_000);
    await safeLoginViaUi(page, user);
    await openProjectFromWorkspace(page, project.name);
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    let blockRefresh = true;
    await page.route('**/api/v1/auth/refresh', async (route) => {
      if (blockRefresh && route.request().method() === 'POST') {
        await fulfillCorsJson(route, 401, {
          detail: { code: 'AUTH_REFRESH_EXPIRED', message: 'Refresh token revoked' },
        });
        return;
      }
      await route.continue();
    });
    await page.route(`**/api/v1/projects/${project.id}/reports/results*`, async (route) => {
      if (blockRefresh && route.request().method() === 'GET') {
        await fulfillCorsJson(route, 401, {
          detail: { code: 'AUTH_SESSION_INVALID', message: 'Expired' },
        });
        return;
      }
      await route.continue();
    });

    const targetPath = `/projects/${project.id}/results?experiment=${experiment.id}`;
    await spaNavigate(page, targetPath);
    await page.waitForURL('**/login');
    await expect(page.getByRole('status')).toContainText(/Your session expired/i);

    const clearedToken = await page.evaluate(() =>
      window.sessionStorage.getItem('test-quality-lab:access-token'),
    );
    expect(clearedToken).toBeNull();

    blockRefresh = false;
    await page.getByLabel('Email address', { exact: true }).fill(user.email);
    await page.getByLabel('Password', { exact: true }).fill(user.password);
    await page.getByRole('button', { name: 'Sign in' }).click();

    await page.waitForURL(
      new RegExp(`/projects/${project.id}/results\\?experiment=${experiment.id}`),
      { timeout: 30_000 },
    );
    await expect(page.getByTestId('results-dashboard-page')).toBeVisible();
    await expect(page.getByTestId('history-page-range')).toHaveText('Showing 1–1 of 1');
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('stops background polling cleanly on terminal 401 without further poll requests after redirect @tier2 @fe01', async ({
    page,
  }) => {
    await safeLoginViaUi(page, user);
    await openProjectFromWorkspace(page, project.name);
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    let force401 = false;
    let generationCallsAfterRedirect = 0;
    let redirected = false;

    await page.route('**/api/v1/auth/refresh', async (route) => {
      if (force401 && route.request().method() === 'POST') {
        await fulfillCorsJson(route, 401, {
          detail: { code: 'AUTH_REFRESH_EXPIRED', message: 'Expired' },
        });
        return;
      }
      await route.continue();
    });
    await page.route(`**/api/v1/projects/${project.id}/generation`, async (route) => {
      if (route.request().method() === 'GET') {
        if (redirected) {
          generationCallsAfterRedirect += 1;
        }
        if (force401) {
          await fulfillCorsJson(route, 401, {
            detail: { code: 'AUTH_SESSION_INVALID', message: 'Expired' },
          });
          return;
        }
      }
      await route.continue();
    });

    await navigateProjectSection(page, 'Generation');
    await expect(page.getByRole('heading', { name: 'Generation progress' })).toBeVisible();
    const refreshBtn = page.getByRole('button', { name: 'Refresh', exact: true });
    await expect(refreshBtn).toBeEnabled();

    force401 = true;
    await refreshBtn.click();
    await page.waitForURL('**/login');
    redirected = true;

    // Wait longer than the 5s GenerationProgressPage refetchInterval
    await page.waitForTimeout(6500);
    expect(generationCallsAfterRedirect).toBe(0);
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('does not duplicate POST mutation on 401 refresh or rapid double-click @tier2 @fe01', async ({
    page,
  }) => {
    const initialToken = await safeLoginViaUi(page, user);
    await openProjectFromWorkspace(page, project.name);
    await navigateProjectSection(page, 'Python source');
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    const { data: beforeSources } = await apiRequest(`/projects/${project.id}/sources`, {
      token: user.accessToken,
      expectedStatus: 200,
    });

    const uniqueFnName = `fe01_nodup_${Date.now()}`;
    const sourceCode = `def ${uniqueFnName}(x: int) -> int:\n    return x * 2\n`;

    let refreshCount = 0;
    const postAuthHeaders = [];

    await page.route('**/api/v1/auth/refresh', async (route) => {
      if (route.request().method() === 'POST') refreshCount += 1;
      await route.continue();
    });
    await page.route(`**/api/v1/projects/${project.id}/sources`, async (route) => {
      if (route.request().method() === 'POST') {
        const auth = route.request().headers().authorization || '';
        postAuthHeaders.push(auth);
        if (auth === `Bearer ${initialToken}`) {
          await fulfillCorsJson(route, 401, {
            detail: { code: 'AUTH_SESSION_INVALID', message: 'Expired before POST' },
          });
          return;
        }
      }
      await route.continue();
    });

    await page.locator('#python-code').fill(sourceCode);
    const submitBtn = page.getByRole('button', { name: /Validate and save source/i });
    await submitBtn.dblclick();

    await expect(page.getByText(/1 source saved\./i)).toBeVisible();
    expect(refreshCount).toBe(1);
    expect(postAuthHeaders).toHaveLength(2);
    expect(postAuthHeaders[0]).toBe(`Bearer ${initialToken}`);
    expect(postAuthHeaders[1]).not.toBe(`Bearer ${initialToken}`);

    const { data: afterSources } = await apiRequest(`/projects/${project.id}/sources`, {
      token: user.accessToken,
      expectedStatus: 200,
    });
    expect(afterSources.length - beforeSources.length).toBe(1);
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('does not retry or duplicate POST mutation when refresh fails on 401 @tier2 @fe01', async ({
    page,
  }) => {
    await safeLoginViaUi(page, user);
    await openProjectFromWorkspace(page, project.name);
    await navigateProjectSection(page, 'Python source');
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    const { data: beforeSources } = await apiRequest(`/projects/${project.id}/sources`, {
      token: user.accessToken,
      expectedStatus: 200,
    });

    let refreshCount = 0;
    let postCount = 0;

    await page.route('**/api/v1/auth/refresh', async (route) => {
      if (route.request().method() === 'POST') {
        refreshCount += 1;
        await fulfillCorsJson(route, 401, {
          detail: { code: 'AUTH_REFRESH_EXPIRED', message: 'Refresh rejected' },
        });
        return;
      }
      await route.continue();
    });
    await page.route(`**/api/v1/projects/${project.id}/sources`, async (route) => {
      if (route.request().method() === 'POST') {
        postCount += 1;
        await fulfillCorsJson(route, 401, {
          detail: { code: 'AUTH_SESSION_INVALID', message: 'Expired on POST' },
        });
        return;
      }
      await route.continue();
    });

    await page.locator('#python-code').fill(`def fe01_fail_${Date.now()}(x):\n    return x\n`);
    await page.getByRole('button', { name: /Validate and save source/i }).click();

    await page.waitForURL('**/login');
    await expect(page.getByRole('status')).toContainText(/Your session expired/i);
    expect(refreshCount).toBe(1);
    expect(postCount).toBe(1);

    const { data: afterSources } = await apiRequest(`/projects/${project.id}/sources`, {
      token: user.accessToken,
      expectedStatus: 200,
    });
    expect(afterSources.length).toBe(beforeSources.length);
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
