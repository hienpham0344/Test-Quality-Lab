import { test, expect } from '@playwright/test';
import {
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
  triggerExecutionAndWait,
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
  const nav = page.getByRole('navigation', { name: 'Workspace' });
  await expect(nav).toBeVisible();
  await expect(nav.getByRole('link', { name: 'Project details', exact: true })).toBeVisible();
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

test.describe('FE-01 Tier 1: Transparent 401 Session Refresh Across Protected Routes @tier1 @fe01', () => {
  let user;
  let project;
  let run;
  let execution;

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
      email: uniqueEmail('e2e-fe01-t1'),
      displayName: 'FE01 Tier1 User',
    });
    project = await createProject(user.accessToken, {
      name: `FE01 T1 Project ${Date.now()}`,
      description: 'Seeded for FE-01 Tier 1 route refresh checks',
    });
    await configureGroq(user.accessToken, project.id);
    const source = await createSource(user.accessToken, project.id, CALC_CODE);
    const dataset = await createDataset(
      user.accessToken,
      project.id,
      [
        {
          row_number: 2,
          task_id: 'FE01-T1',
          task_title: 'Add ints',
          description: 'Sum two integers',
          function_name: 'add',
          input_data: '{"a": 1, "b": 2}',
          expected_output: '3',
        },
      ],
      {
        selectRows: [2],
        referenceSourceId: source.source_id,
        referenceRevision: source.revision,
      },
    );
    await approvePrompts(user.accessToken, project.id, ['L1']);
    const { snapshot } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: `FE01 T1 Exp ${Date.now()}`,
      sourceId: source.source_id,
      sourceRevision: source.revision,
      functionNames: ['add'],
      datasetId: dataset.dataset_id,
      datasetRevision: dataset.revision,
      selectedRows: [2],
      strategies: ['L1'],
    });
    const gen = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    run = gen.runs[0];
    execution = await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: run.id,
      suiteName: 'FE01 T1 Seeded Execution',
    });
    await evaluateRun(user.accessToken, project.id, run.id, { execution_id: execution.id });
  });

  test('refreshes once and retries on 401 for /projects/:id/sources/new @tier1 @fe01', async ({
    page,
  }) => {
    const initialToken = await safeLoginViaUi(page, user);
    await openProjectFromWorkspace(page, project.name);
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    let refreshCount = 0;
    const authHeaders = [];
    await page.route('**/api/v1/auth/refresh', async (route) => {
      if (route.request().method() === 'POST') refreshCount += 1;
      await route.continue();
    });
    await page.route(`**/api/v1/projects/${project.id}/sources`, async (route) => {
      if (route.request().method() === 'GET') {
        const auth = route.request().headers().authorization || '';
        authHeaders.push(auth);
        if (auth === `Bearer ${initialToken}`) {
          await fulfillCorsJson(route, 401, {
            detail: { code: 'AUTH_SESSION_INVALID', message: 'Token expired' },
          });
          return;
        }
      }
      await route.continue();
    });

    await navigateProjectSection(page, 'Python source');
    await expect(page).toHaveURL(new RegExp(`/projects/${project.id}/sources/new$`));
    await expect(page.getByRole('heading', { name: 'Python source' })).toBeVisible();
    await expect(page.getByText('Paste Python code')).toBeVisible();
    await expect(page.getByText(/Untitled source/i)).toBeVisible();

    expect(refreshCount).toBe(1);
    expect(authHeaders[0]).toBe(`Bearer ${initialToken}`);

    const updatedToken = await page.evaluate(() =>
      window.sessionStorage.getItem('test-quality-lab:access-token'),
    );
    expect(updatedToken).toBeTruthy();
    expect(updatedToken).not.toBe(initialToken);
    expect(authHeaders.at(-1)).toBe(`Bearer ${updatedToken}`);
    expect(new Set(authHeaders).size).toBe(2);
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('refreshes once and retries on 401 for /projects/:id/datasets @tier1 @fe01', async ({
    page,
  }) => {
    const initialToken = await safeLoginViaUi(page, user);
    await openProjectFromWorkspace(page, project.name);
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    let refreshCount = 0;
    const authHeaders = [];
    await page.route('**/api/v1/auth/refresh', async (route) => {
      if (route.request().method() === 'POST') refreshCount += 1;
      await route.continue();
    });
    await page.route(`**/api/v1/projects/${project.id}/datasets`, async (route) => {
      if (route.request().method() === 'GET') {
        const auth = route.request().headers().authorization || '';
        authHeaders.push(auth);
        if (auth === `Bearer ${initialToken}`) {
          await fulfillCorsJson(route, 401, {
            detail: { code: 'AUTH_SESSION_INVALID', message: 'Token expired' },
          });
          return;
        }
      }
      await route.continue();
    });

    await navigateProjectSection(page, 'Datasets');
    await expect(page).toHaveURL(new RegExp(`/projects/${project.id}/datasets$`));
    await expect(page.getByRole('heading', { name: 'Datasets' })).toBeVisible();
    await expect(page.getByRole('button', { name: /Project Datasets \(1\)/i })).toBeVisible();

    expect(refreshCount).toBe(1);
    expect(authHeaders[0]).toBe(`Bearer ${initialToken}`);

    const updatedToken = await page.evaluate(() =>
      window.sessionStorage.getItem('test-quality-lab:access-token'),
    );
    expect(updatedToken).toBeTruthy();
    expect(updatedToken).not.toBe(initialToken);
    expect(authHeaders.at(-1)).toBe(`Bearer ${updatedToken}`);
    expect(new Set(authHeaders).size).toBe(2);
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('refreshes once and retries on 401 for /projects/:id/executions @tier1 @fe01', async ({
    page,
  }) => {
    const initialToken = await safeLoginViaUi(page, user);
    await openProjectFromWorkspace(page, project.name);
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    let refreshCount = 0;
    const execAuthHeaders = [];
    await page.route('**/api/v1/auth/refresh', async (route) => {
      if (route.request().method() === 'POST') refreshCount += 1;
      await route.continue();
    });
    await page.route(`**/api/v1/projects/${project.id}/executions`, async (route) => {
      if (route.request().method() === 'GET') {
        const auth = route.request().headers().authorization || '';
        execAuthHeaders.push(auth);
        if (auth === `Bearer ${initialToken}`) {
          await fulfillCorsJson(route, 401, {
            detail: { code: 'AUTH_SESSION_INVALID', message: 'Token expired' },
          });
          return;
        }
      }
      await route.continue();
    });

    await navigateProjectSection(page, 'Executions');
    await expect(page).toHaveURL(new RegExp(`/projects/${project.id}/executions$`));
    await expect(page.getByTestId('trigger-new-run-btn')).toBeVisible();
    await expect(page.getByTestId(`execution-card-${execution.id}`)).toBeVisible();

    expect(refreshCount).toBe(1);
    expect(execAuthHeaders[0]).toBe(`Bearer ${initialToken}`);

    const updatedToken = await page.evaluate(() =>
      window.sessionStorage.getItem('test-quality-lab:access-token'),
    );
    expect(updatedToken).toBeTruthy();
    expect(updatedToken).not.toBe(initialToken);
    expect(execAuthHeaders.at(-1)).toBe(`Bearer ${updatedToken}`);
    expect(new Set(execAuthHeaders).size).toBe(2);
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('refreshes once and retries on 401 for /projects/:id/generation/runs/:runId @tier1 @fe01', async ({
    page,
  }) => {
    const initialToken = await safeLoginViaUi(page, user);
    await openProjectFromWorkspace(page, project.name);
    await navigateProjectSection(page, 'Generation');
    await expect(page.getByRole('link', { name: `View artifacts for run ${run.id}` })).toBeVisible();
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    let refreshCount = 0;
    const artifactAuthHeaders = [];
    await page.route('**/api/v1/auth/refresh', async (route) => {
      if (route.request().method() === 'POST') refreshCount += 1;
      await route.continue();
    });
    await page.route(
      `**/api/v1/projects/${project.id}/generation/runs/${run.id}/artifacts`,
      async (route) => {
        if (route.request().method() === 'GET') {
          const auth = route.request().headers().authorization || '';
          artifactAuthHeaders.push(auth);
          if (auth === `Bearer ${initialToken}`) {
            await fulfillCorsJson(route, 401, {
              detail: { code: 'AUTH_SESSION_INVALID', message: 'Token expired' },
            });
            return;
          }
        }
        await route.continue();
      },
    );

    await page.getByRole('link', { name: `View artifacts for run ${run.id}` }).click();
    await expect(page).toHaveURL(
      new RegExp(`/projects/${project.id}/generation/runs/${run.id}$`),
    );
    await expect(page.getByRole('heading', { name: 'Generation artifacts' })).toBeVisible();
    await expect(page.getByTestId('run-status')).toHaveText('COMPLETED');

    expect(refreshCount).toBe(1);
    expect(artifactAuthHeaders[0]).toBe(`Bearer ${initialToken}`);

    const updatedToken = await page.evaluate(() =>
      window.sessionStorage.getItem('test-quality-lab:access-token'),
    );
    expect(updatedToken).toBeTruthy();
    expect(updatedToken).not.toBe(initialToken);
    expect(artifactAuthHeaders.at(-1)).toBe(`Bearer ${updatedToken}`);
    expect(new Set(artifactAuthHeaders).size).toBe(2);
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('refreshes once and retries on 401 for /projects/:id/results @tier1 @fe01', async ({
    page,
  }) => {
    const initialToken = await safeLoginViaUi(page, user);
    await openProjectFromWorkspace(page, project.name);
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    let refreshCount = 0;
    const resultsAuthHeaders = [];
    await page.route('**/api/v1/auth/refresh', async (route) => {
      if (route.request().method() === 'POST') refreshCount += 1;
      await route.continue();
    });
    await page.route(`**/api/v1/projects/${project.id}/reports/results*`, async (route) => {
      if (route.request().method() === 'GET') {
        const auth = route.request().headers().authorization || '';
        resultsAuthHeaders.push(auth);
        if (auth === `Bearer ${initialToken}`) {
          await fulfillCorsJson(route, 401, {
            detail: { code: 'AUTH_SESSION_INVALID', message: 'Token expired' },
          });
          return;
        }
      }
      await route.continue();
    });

    await navigateProjectSection(page, 'Results & Reports');
    await expect(page).toHaveURL(new RegExp(`/projects/${project.id}/results$`));
    await expect(page.getByTestId('results-dashboard-page')).toBeVisible();
    await expect(page.getByTestId('history-page-range')).toHaveText('Showing 1–1 of 1');
    await expect(page.getByTestId(`inspect-run-btn-${run.id}`)).toBeVisible();

    expect(refreshCount).toBe(1);
    expect(resultsAuthHeaders[0]).toBe(`Bearer ${initialToken}`);

    const updatedToken = await page.evaluate(() =>
      window.sessionStorage.getItem('test-quality-lab:access-token'),
    );
    expect(updatedToken).toBeTruthy();
    expect(updatedToken).not.toBe(initialToken);
    expect(resultsAuthHeaders.at(-1)).toBe(`Bearer ${updatedToken}`);
    expect(new Set(resultsAuthHeaders).size).toBe(2);
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('refreshes once and retries on 401 for /projects/:id/reports @tier1 @fe01', async ({
    page,
  }) => {
    const initialToken = await safeLoginViaUi(page, user);
    await openProjectFromWorkspace(page, project.name);
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    let refreshCount = 0;
    const resultsAuthHeaders = [];
    await page.route('**/api/v1/auth/refresh', async (route) => {
      if (route.request().method() === 'POST') refreshCount += 1;
      await route.continue();
    });
    await page.route(`**/api/v1/projects/${project.id}/reports/results*`, async (route) => {
      if (route.request().method() === 'GET') {
        const auth = route.request().headers().authorization || '';
        resultsAuthHeaders.push(auth);
        if (auth === `Bearer ${initialToken}`) {
          await fulfillCorsJson(route, 401, {
            detail: { code: 'AUTH_SESSION_INVALID', message: 'Token expired' },
          });
          return;
        }
      }
      await route.continue();
    });

    await spaNavigate(page, `/projects/${project.id}/reports`);
    await expect(page).toHaveURL(new RegExp(`/projects/${project.id}/reports$`));
    await expect(page.getByTestId('results-dashboard-page')).toBeVisible();
    await expect(page.getByTestId('history-page-range')).toHaveText('Showing 1–1 of 1');
    await expect(page.getByTestId(`inspect-run-btn-${run.id}`)).toBeVisible();

    expect(refreshCount).toBe(1);
    expect(resultsAuthHeaders[0]).toBe(`Bearer ${initialToken}`);

    const updatedToken = await page.evaluate(() =>
      window.sessionStorage.getItem('test-quality-lab:access-token'),
    );
    expect(updatedToken).toBeTruthy();
    expect(updatedToken).not.toBe(initialToken);
    expect(resultsAuthHeaders.at(-1)).toBe(`Bearer ${updatedToken}`);
    expect(new Set(resultsAuthHeaders).size).toBe(2);
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
