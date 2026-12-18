import { test, expect } from '@playwright/test';
import {
  apiRequest,
  approvePrompts,
  configureGroq,
  createDataset,
  createExperimentAndFreeze,
  createProject,
  createSource,
  createSourceVersion,
  evaluateRun,
  getOrCreateSharedUser,
  loginViaUi,
  parseCsv,
  readDownloadText,
  registerVerifyAndLogin,
  selectDatasetRows,
  setDatasetReference,
  startGenerationAndWait,
  triggerExecutionAndWait,
  uniqueEmail,
} from '../helpers/e2e_client.mjs';

const SIMPLE_ADD_CODE = 'def add(a: int, b: int) -> int:\n    return a + b\n';
const SECRET_API_KEY = 'gsk_e2e_mock_secret_123456';

let cachedSharedUserPromise = null;
function getSharedUserCached() {
  if (!cachedSharedUserPromise) {
    cachedSharedUserPromise = getOrCreateSharedUser();
  }
  return cachedSharedUserPromise;
}

let cachedFe01UserPromise = null;
function getFe01UserCached() {
  if (!cachedFe01UserPromise) {
    cachedFe01UserPromise = registerVerifyAndLogin({
      email: uniqueEmail('e2e-t3-fe01'),
    });
  }
  return cachedFe01UserPromise;
}

async function authenticateViaSessionStorage(page, accessToken) {
  await page.addInitScript((token) => {
    window.localStorage.setItem('tql.onboarding.welcome', 'seen');
    window.localStorage.setItem('tql.onboarding.autostart', 'off');
    window.sessionStorage.setItem('test-quality-lab:access-token', token);
  }, accessToken);
  await page.goto('/workspace');
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible();
}

function attachRuntimeErrorCollectors(
  page,
  { allowExpected401 = false, allowExpected404 = false } = {},
) {
  const consoleErrors = [];
  const pageErrors = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      const text = msg.text();
      if (allowExpected401 && text.includes('status of 401')) {
        return;
      }
      if (allowExpected404 && text.includes('status of 404')) {
        return;
      }
      consoleErrors.push(text);
    }
  });
  page.on('pageerror', (err) => {
    pageErrors.push(err.message);
  });
  return { consoleErrors, pageErrors };
}

async function openProjectFromWorkspace(page, projectName) {
  await page
    .getByRole('navigation', { name: 'Workspace' })
    .getByRole('link', { name: 'Projects', exact: true })
    .click();
  await expect(page.getByRole('heading', { name: 'Projects' })).toBeVisible();
  const searchBox = page.getByRole('searchbox', { name: 'Search projects' });
  await searchBox.fill(projectName);
  await page.waitForURL(/\?q=/);
  const card = page
    .locator('li', { has: page.getByRole('heading', { name: projectName }) })
    .first();
  const projectLink = card.getByRole('link', { name: 'Open project', exact: true });
  await expect(projectLink).toBeVisible();
  await projectLink.click();
  await page.waitForURL(/\/projects\/[^/]+$/);
  await expect(page.getByRole('tablist', { name: 'Project details' })).toBeVisible();
}

async function navigateProjectSection(page, linkName) {
  const navLink = page
    .getByRole('navigation', { name: 'Workspace' })
    .getByRole('link', { name: linkName, exact: true });
  await expect(navLink).toBeVisible();
  await navLink.click();
}

async function deleteReportRun(token, projectId, runId) {
  const { data } = await apiRequest(`/projects/${projectId}/reports/runs/${runId}`, {
    method: 'DELETE',
    token,
    expectedStatus: 200,
  });
  return data;
}

async function seedFullPipeline(
  token,
  projectId,
  {
    strategies = ['L1', 'L2'],
    experimentName = `T3 Exp ${Date.now()}`,
    datasetRows = [
      {
        row_number: 2,
        task_id: 'T3-VN-1',
        task_title: 'Phép cộng Tiếng Việt 🧪',
        description: 'Kiểm thử dữ liệu hợp lệ ✅',
        function_name: 'add',
        input_data: '{"a": 2, "b": 3}',
        expected_output: '5',
      },
    ],
    sourceCode = SIMPLE_ADD_CODE,
  } = {},
) {
  await configureGroq(token, projectId, { apiKey: SECRET_API_KEY });
  const source = await createSource(token, projectId, sourceCode);
  const dataset = await createDataset(token, projectId, datasetRows, {
    selectRows: [2],
    referenceSourceId: source.source_id,
    referenceRevision: source.revision,
  });
  await approvePrompts(token, projectId, strategies);
  const { experiment, snapshot } = await createExperimentAndFreeze(token, projectId, {
    name: experimentName,
    sourceId: source.source_id,
    sourceRevision: source.revision,
    functionNames: ['add'],
    datasetId: dataset.dataset_id,
    datasetRevision: dataset.revision,
    selectedRows: [2],
    strategies,
  });
  const { job, runs } = await startGenerationAndWait(token, projectId, snapshot.id);
  return { source, dataset, experiment, snapshot, job, runs };
}

test.describe('Tier 3 Pairwise Cross-Feature Browser E2E @tier3', () => {
  test('T3-B1: Unicode dataset & lone-surrogate rejection preserve frozen snapshot execution @tier3 @be01 @fe05', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { consoleErrors, pageErrors } = attachRuntimeErrorCollectors(page);
    const user = await getSharedUserCached();
    const project = await createProject(user.accessToken, {
      name: `T3-B1 ${Date.now()}`,
    });
    await configureGroq(user.accessToken, project.id);
    const source = await createSource(user.accessToken, project.id, SIMPLE_ADD_CODE);
    await approvePrompts(user.accessToken, project.id, ['L1']);

    await authenticateViaSessionStorage(page, user.accessToken);
    await openProjectFromWorkspace(page, project.name);
    await navigateProjectSection(page, 'Datasets');

    await page.getByRole('button', { name: 'Or paste CSV text directly' }).click();
    await page.locator('#csv-paste-textarea').fill(
      'task_id,task_title,function_name,input_data,expected_output\n"T1_Phép_tính_🚀","Kiểm thử Tiếng Việt ✅",add,"{""a"": 2, ""b"": 3}",5',
    );
    await page.getByRole('button', { name: 'Preview pasted CSV' }).click();
    const importBtn = page.getByRole('button', { name: /Import dataset \(1 rows\)/i });
    await expect(importBtn).toBeVisible();
    await importBtn.click();

    await expect(page.getByRole('heading', { name: 'Dataset Snapshot' })).toBeVisible();
    await expect(page.getByText('Revision 1')).toBeVisible();

    // Link reference source and save selection snapshot in UI
    await page.getByRole('button', { name: 'Link Reference Source' }).click();
    const refSourceSelect = page.locator('#reference-source-select');
    await expect(refSourceSelect).toBeVisible();
    await refSourceSelect.selectOption(source.source_id);
    await page.locator('#reference-revision-select').selectOption(String(source.revision));
    await page.getByRole('button', { name: 'Link reference & check rows' }).click();
    await expect(page.getByRole('status')).toContainText(/Rows were checked again/i);

    await page.getByRole('button', { name: 'Select all valid' }).click();
    await page.getByRole('button', { name: /Save Selection Snapshot \(1\)/i }).click();
    await expect(page.getByText(/Selection snapshot saved/i)).toBeVisible();

    // Attempt top-level lone-surrogate dataset import via API -> clean 422 and existing dataset intact
    const badRes = await apiRequest(`/projects/${project.id}/datasets`, {
      method: 'POST',
      token: user.accessToken,
      headers: { 'Content-Type': 'application/json' },
      body: '{"rows":[{"row_number":2,"task_id":"BAD-SURR","task_title":"Broken \\ud800","function_name":"add"}]}',
      raw: true,
      expectedStatus: 422,
    });
    expect(badRes.data?.detail?.code).toBe('CSV_SCHEMA');

    const { data: datasetsList } = await apiRequest(`/projects/${project.id}/datasets`, {
      token: user.accessToken,
      expectedStatus: 200,
    });
    expect(datasetsList).toHaveLength(1);
    const validDsId = datasetsList[0].id;
    const validRev = datasetsList[0].current_revision;

    const { snapshot } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: `T3-B1 Frozen ${Date.now()}`,
      sourceId: source.source_id,
      sourceRevision: source.revision,
      functionNames: ['add'],
      datasetId: validDsId,
      datasetRevision: validRev,
      selectedRows: [2],
      strategies: ['L1'],
    });
    const { runs } = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    const run = runs[0];

    await navigateProjectSection(page, 'Executions');
    await page.getByTestId('trigger-new-run-btn').click();
    await expect(page.locator('#trigger-modal-title')).toHaveText('Launch Execution Run');

    // Required M5 contract: generation_run_id selection + frozen snapshot defaults (source_id=null, dataset_id=null)
    const runSelect = page
      .locator('#generation-run-select')
      .or(page.getByLabel(/generation run/i));
    await expect(runSelect).toBeVisible();
    await runSelect.selectOption(run.id);
    await page.locator('#suite-name-input').fill('T3-B1 Frozen Snapshot Exec');

    const reqPromise = page.waitForRequest(
      (req) =>
        req.method() === 'POST' &&
        req.url().includes(`/api/v1/projects/${project.id}/executions`),
    );
    const respPromise = page.waitForResponse(
      (resp) =>
        resp.request().method() === 'POST' &&
        resp.url().includes(`/api/v1/projects/${project.id}/executions`),
    );
    await page.getByRole('button', { name: 'Start Execution' }).click();
    const [req, resp] = await Promise.all([reqPromise, respPromise]);
    expect(resp.status()).toBe(201);
    const sentBody = req.postDataJSON();
    expect(sentBody.generation_run_id).toBe(run.id);
    expect(sentBody.source_id ?? null).toBeNull();
    expect(sentBody.dataset_id ?? null).toBeNull();

    const createdExec = await resp.json();
    expect(createdExec.generation_run_id).toBe(run.id);
    expect(createdExec.dataset_sha256).toBe(snapshot.dataset_sha256);
    expect(createdExec.source_sha256).toBe(snapshot.source_sha256);

    await expect(page.locator('#trigger-modal-title')).toHaveCount(0);
    await expect(page.getByTestId(`inspect-run-btn-${createdExec.id}`)).toBeVisible();
    await expect(page.getByText('T3-B1 Frozen Snapshot Exec')).toBeVisible();

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('T3-B2: Vietnamese/emoji dataset flows through comparison provenance and RFC-4180 CSV export @tier3 @be01 @fe02 @fe03', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { consoleErrors, pageErrors } = attachRuntimeErrorCollectors(page);
    const user = await getSharedUserCached();
    const project = await createProject(user.accessToken, {
      name: `T3-B2 ${Date.now()}`,
    });
    const seeded = await seedFullPipeline(user.accessToken, project.id, {
      strategies: ['L1', 'L2'],
      experimentName: 'Bộ kiểm thử Unicode 🧪',
      datasetRows: [
        {
          row_number: 2,
          task_id: 'VN-B2',
          task_title: 'Bộ kiểm thử Unicode 🧪',
          description: 'Tính tổng Tiếng Việt ✅',
          function_name: 'add',
          input_data: '{"a": 3, "b": 7}',
          expected_output: '10',
        },
      ],
    });
    for (const r of seeded.runs) {
      await evaluateRun(user.accessToken, project.id, r.id, {});
    }

    await authenticateViaSessionStorage(page, user.accessToken);
    await openProjectFromWorkspace(page, project.name);
    await navigateProjectSection(page, 'Results & Reports');
    await expect(page.getByTestId('results-dashboard-page')).toBeVisible();
    await expect(page.getByText(/Bộ kiểm thử Unicode 🧪/).first()).toBeVisible();

    const historyDownloadPromise = page.waitForEvent('download');
    await page.getByTestId('export-csv-btn').click();
    const historyDownload = await historyDownloadPromise;
    const historyCsvText = await readDownloadText(historyDownload);
    expect(historyCsvText).not.toContain(SECRET_API_KEY);
    expect(historyCsvText).toContain('Bộ kiểm thử Unicode 🧪');
    const historyParsed = parseCsv(historyCsvText);
    expect(historyParsed.rows).toHaveLength(2);
    expect(historyParsed.rows[0].suite_name).toContain('Bộ kiểm thử Unicode 🧪');

    await page.getByTestId('tab-comparison-btn').click();
    await expect(page.getByTestId('strategy-comparison-view')).toBeVisible();
    const badge = page.getByTestId('comparability-status');
    await expect(badge).toBeVisible();
    await expect(badge).not.toContainText(/INCOMPARABLE|INSUFFICIENT/i);
    await expect(badge).toHaveText('COMPARABLE');

    const compDownloadPromise = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const compDownload = await compDownloadPromise;
    const compCsvText = await readDownloadText(compDownload);
    expect(compCsvText).not.toContain(SECRET_API_KEY);
    const compParsed = parseCsv(compCsvText);
    expect(compParsed.rows.map((r) => r.strategy)).toEqual(
      expect.arrayContaining(['L1', 'L2']),
    );

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('T3-B3: Run deletion updates History, Strategy Comparison, and CSV exports cleanly @tier3 @be02 @fe02 @fe03', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { consoleErrors, pageErrors } = attachRuntimeErrorCollectors(page);
    const user = await getSharedUserCached();
    const project = await createProject(user.accessToken, {
      name: `T3-B3 ${Date.now()}`,
    });
    const seeded = await seedFullPipeline(user.accessToken, project.id, {
      strategies: ['L1', 'L2'],
    });
    const runL1 = seeded.runs.find((r) => r.strategy === 'L1');
    const runL2 = seeded.runs.find((r) => r.strategy === 'L2');
    await evaluateRun(user.accessToken, project.id, runL1.id, {});
    await evaluateRun(user.accessToken, project.id, runL2.id, {});

    await authenticateViaSessionStorage(page, user.accessToken);
    await openProjectFromWorkspace(page, project.name);
    await navigateProjectSection(page, 'Results & Reports');
    await expect(page.getByTestId('results-dashboard-page')).toBeVisible();
    await expect(page.getByTestId('history-page-range')).toHaveText('Showing 1–2 of 2');

    await deleteReportRun(user.accessToken, project.id, runL1.id);
    await page.getByTestId('refresh-results-btn').click();
    await expect(page.getByTestId('history-page-range')).toHaveText('Showing 1–1 of 1');

    const historyDownloadPromise = page.waitForEvent('download');
    await page.getByTestId('export-csv-btn').click();
    const historyCsv = parseCsv(await readDownloadText(await historyDownloadPromise));
    expect(historyCsv.rows).toHaveLength(1);
    expect(historyCsv.rows[0].strategy).toBe('L2');

    await page.getByTestId('tab-comparison-btn').click();
    await expect(page.getByTestId('strategy-row-L2')).toContainText('1/1 completed');
    await expect(page.getByTestId('strategy-row-L1')).toHaveCount(0);

    const compDownloadPromise = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const compCsv = parseCsv(await readDownloadText(await compDownloadPromise));
    const compByKey = Object.fromEntries(compCsv.rows.map((r) => [r.strategy, r]));
    expect(compByKey.L2.total_runs).toBe('1');
    expect(compByKey.L1).toBeUndefined();

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('T3-B4: 401 during TriggerExecutionModal submit refreshes once without duplicate POST /executions @tier3 @fe01 @fe05', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { consoleErrors, pageErrors } = attachRuntimeErrorCollectors(page, {
      allowExpected401: true,
    });
    const user = await getFe01UserCached();
    const project = await createProject(user.accessToken, {
      name: `T3-B4 ${Date.now()}`,
    });
    const seeded = await seedFullPipeline(user.accessToken, project.id, {
      strategies: ['L1'],
    });
    const run = seeded.runs[0];

    await loginViaUi(page, user);
    await openProjectFromWorkspace(page, project.name);
    await navigateProjectSection(page, 'Executions');

    let refreshCount = 0;
    let execPostCount = 0;
    const staleToken = await page.evaluate(() =>
      window.sessionStorage.getItem('test-quality-lab:access-token'),
    );

    await page.route('**/api/v1/auth/refresh', async (route) => {
      refreshCount += 1;
      await route.continue();
    });
    await page.route(`**/api/v1/projects/${project.id}/executions`, async (route) => {
      if (
        route.request().method() === 'POST' &&
        route.request().headers().authorization === `Bearer ${staleToken}`
      ) {
        execPostCount += 1;
        await route.fulfill({
          status: 401,
          contentType: 'application/json',
          body: JSON.stringify({
            detail: { code: 'AUTH_SESSION_INVALID', message: 'Access token expired' },
          }),
        });
        return;
      }
      if (route.request().method() === 'POST') {
        execPostCount += 1;
      }
      await route.continue();
    });

    await page.getByTestId('trigger-new-run-btn').click();
    const runSelect = page
      .locator('#generation-run-select')
      .or(page.getByLabel(/generation run/i));
    await expect(runSelect).toBeVisible();
    await runSelect.selectOption(run.id);
    await page.locator('#suite-name-input').fill('T3-B4 Refreshed Execution');
    await page.getByRole('button', { name: 'Start Execution' }).click();

    await expect(page.getByText('T3-B4 Refreshed Execution')).toBeVisible();
    expect(refreshCount).toBe(1);
    expect(execPostCount).toBe(2);

    const { data: allExecs } = await apiRequest(`/projects/${project.id}/executions`, {
      token: user.accessToken,
      expectedStatus: 200,
    });
    expect(allExecs.filter((e) => e.suite_name === 'T3-B4 Refreshed Execution')).toHaveLength(1);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('T3-B5: Concurrent 401 opening ExecutionDetailModal & saving assertion review refreshes once without duplicate PUT @tier3 @fe01 @fe06', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { consoleErrors, pageErrors } = attachRuntimeErrorCollectors(page, {
      allowExpected401: true,
    });
    const user = await getFe01UserCached();
    const project = await createProject(user.accessToken, {
      name: `T3-B5 ${Date.now()}`,
    });
    const seeded = await seedFullPipeline(user.accessToken, project.id, {
      strategies: ['L1'],
    });
    const run = seeded.runs[0];
    const exec = await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: run.id,
      suiteName: 'T3-B5 Exec',
    });
    await evaluateRun(user.accessToken, project.id, run.id, { execution_id: exec.id });

    await loginViaUi(page, user);
    await openProjectFromWorkspace(page, project.name);
    await navigateProjectSection(page, 'Executions');

    let refreshCount = 0;
    let reviewPutCount = 0;
    const token1 = await page.evaluate(() =>
      window.sessionStorage.getItem('test-quality-lab:access-token'),
    );
    let token2 = null;

    await page.route('**/api/v1/auth/refresh', async (route) => {
      refreshCount += 1;
      await route.continue();
    });
    await page.route(`**/api/v1/projects/${project.id}/executions/${exec.id}`, async (route) => {
      if (route.request().headers().authorization === `Bearer ${token1}`) {
        await route.fulfill({
          status: 401,
          contentType: 'application/json',
          body: JSON.stringify({
            detail: { code: 'AUTH_SESSION_INVALID', message: 'Expired' },
          }),
        });
        return;
      }
      await route.continue();
    });
    await page.route(
      `**/api/v1/projects/${project.id}/evaluations/runs/${run.id}**`,
      async (route) => {
        const authHdr = route.request().headers().authorization;
        if (route.request().method() === 'GET' && authHdr === `Bearer ${token1}`) {
          await route.fulfill({
            status: 401,
            contentType: 'application/json',
            body: JSON.stringify({
              detail: { code: 'AUTH_SESSION_INVALID', message: 'Expired' },
            }),
          });
          return;
        }
        if (
          route.request().method() === 'PUT' &&
          route.request().url().includes('assertion-reviews')
        ) {
          reviewPutCount += 1;
          if (token2 && authHdr === `Bearer ${token2}`) {
            await route.fulfill({
              status: 401,
              contentType: 'application/json',
              body: JSON.stringify({
                detail: { code: 'AUTH_SESSION_INVALID', message: 'Expired' },
              }),
            });
            return;
          }
        }
        await route.continue();
      },
    );

    await page.getByTestId(`inspect-run-btn-${exec.id}`).click();
    await expect(page.getByTestId('quality-evaluation-view')).toBeVisible();
    await expect(
      page.getByText(new RegExp(`Execution-scoped evaluation verified for ${exec.id}`, 'i')),
    ).toBeVisible({ timeout: 20_000 });
    const rubricSelect = page.getByLabel(/Rubric for /i).first();
    await expect(rubricSelect).toBeVisible({ timeout: 20_000 });
    await expect
      .poll(
        () =>
          page.evaluate(() => window.sessionStorage.getItem('test-quality-lab:access-token')),
        { timeout: 10_000 },
      )
      .not.toBe(token1);
    expect(refreshCount).toBe(1);

    token2 = await page.evaluate(() =>
      window.sessionStorage.getItem('test-quality-lab:access-token'),
    );
    expect(token2).toBeTruthy();
    expect(token2).not.toBe(token1);

    // Save an assertion review comment inside AssertionQualityCard (M5 contract)
    await rubricSelect.selectOption('EFFECTIVE');
    const reviewNoteInput = page.getByLabel(/Review notes for /i).first();
    await reviewNoteInput.fill('Saved after 401 refresh');
    await page.locator('[data-testid^="save-review-btn-"]').first().click();

    await expect(page.locator('[data-testid^="review-status-"]').first()).toContainText(/saved/i);
    expect(refreshCount).toBe(2);
    expect(reviewPutCount).toBe(2);
    await expect(reviewNoteInput).toHaveValue('Saved after 401 refresh');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('T3-B6: Concurrent 401 on /results refreshes once and exports filtered Strategy Comparison CSV @tier3 @fe01 @fe02 @fe03', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { consoleErrors, pageErrors } = attachRuntimeErrorCollectors(page, {
      allowExpected401: true,
    });
    const user = await getFe01UserCached();
    const project = await createProject(user.accessToken, {
      name: `T3-B6 ${Date.now()}`,
    });
    const seeded = await seedFullPipeline(user.accessToken, project.id, {
      strategies: ['L1', 'L2', 'L3'],
    });
    for (const r of seeded.runs) {
      await evaluateRun(user.accessToken, project.id, r.id, {});
    }

    await loginViaUi(page, user);
    await openProjectFromWorkspace(page, project.name);

    let refreshCount = 0;
    const staleToken = await page.evaluate(() =>
      window.sessionStorage.getItem('test-quality-lab:access-token'),
    );

    await page.route('**/api/v1/auth/refresh', async (route) => {
      refreshCount += 1;
      await route.continue();
    });
    await page.route(`**/api/v1/projects/${project.id}`, async (route) => {
      if (
        route.request().method() === 'GET' &&
        route.request().headers().authorization === `Bearer ${staleToken}`
      ) {
        await route.fulfill({
          status: 401,
          contentType: 'application/json',
          body: JSON.stringify({
            detail: { code: 'AUTH_SESSION_INVALID', message: 'Expired' },
          }),
        });
        return;
      }
      await route.continue();
    });
    await page.route(`**/api/v1/projects/${project.id}/reports/**`, async (route) => {
      if (route.request().headers().authorization === `Bearer ${staleToken}`) {
        await route.fulfill({
          status: 401,
          contentType: 'application/json',
          body: JSON.stringify({
            detail: { code: 'AUTH_SESSION_INVALID', message: 'Expired' },
          }),
        });
        return;
      }
      await route.continue();
    });

    await navigateProjectSection(page, 'Results & Reports');
    await expect(page.getByTestId('results-dashboard-page')).toBeVisible();
    await expect(page.getByTestId('history-page-range')).toHaveText('Showing 1–3 of 3');
    await expect(page.getByTestId(`inspect-run-btn-${seeded.runs[0].id}`)).toBeVisible();
    expect(refreshCount).toBe(1);

    await page.getByTestId('tab-comparison-btn').click();
    await expect(page.getByTestId('strategy-comparison-view')).toBeVisible();
    await page.getByTestId('strategy-toggle-L3').click();
    await page.getByTestId('strategy-toggle-L4').click();
    await page.getByTestId('strategy-toggle-L5').click();

    await expect(page.getByTestId('strategy-row-L1')).toBeVisible();
    await expect(page.getByTestId('strategy-row-L2')).toBeVisible();
    await expect(page.getByTestId('strategy-row-L3')).toHaveCount(0);
    await expect(page.getByTestId('strategy-row-L4')).toHaveCount(0);
    await expect(page.getByTestId('strategy-row-L5')).toHaveCount(0);

    const dlPromise = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const csvParsed = parseCsv(await readDownloadText(await dlPromise));
    expect(csvParsed.rows.map((r) => r.strategy)).toEqual(['L1', 'L2']);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('T3-B7: Multi-execution isolation & no fabricated provenance in ExecutionDetailModal @tier3 @fe05 @fe06', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { consoleErrors, pageErrors } = attachRuntimeErrorCollectors(page, {
      allowExpected404: true,
    });
    const user = await getSharedUserCached();
    const project = await createProject(user.accessToken, {
      name: `T3-B7 ${Date.now()}`,
    });
    const seeded = await seedFullPipeline(user.accessToken, project.id, {
      strategies: ['L1'],
    });
    const run = seeded.runs[0];
    const exec1 = await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: run.id,
      suiteName: 'Exec-1 Evaluated',
    });
    const exec2 = await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: run.id,
      suiteName: 'Exec-2 Unevaluated',
    });

    // Unscoped run-level evaluation does NOT leak onto exec2 under SRS v1.2 strict_execution_filter
    await evaluateRun(user.accessToken, project.id, run.id, {});

    await authenticateViaSessionStorage(page, user.accessToken);
    await openProjectFromWorkspace(page, project.name);
    await navigateProjectSection(page, 'Executions');

    await page.getByTestId(`inspect-run-btn-${exec2.id}`).click();
    await expect(page.getByTestId('evaluation-not-evaluated')).toBeVisible();
    await expect(page.getByTestId('evaluation-execution-scoped')).toHaveCount(0);
    await page.getByRole('button', { name: 'Close dialog' }).click();

    // Now bind evaluation specifically to exec1 (with TRIVIAL review -> 0.0% assertion quality, N/A sandbox coverage)
    const evalExec1 = await evaluateRun(user.accessToken, project.id, run.id, {
      execution_id: exec1.id,
    });
    const exec1Assertions = evalExec1?.assertion_details?.assertions || [];
    if (exec1Assertions.length > 0) {
      await apiRequest(`/projects/${project.id}/evaluations/runs/${run.id}/assertion-reviews`, {
        method: 'PUT',
        token: user.accessToken,
        body: {
          reviews: exec1Assertions.map((a) => ({
            assertion_id: a.id,
            rubric_label: 'TRIVIAL',
            notes: 'T3-B7 zero assertion score',
          })),
        },
        expectedStatus: 200,
      });
      await evaluateRun(user.accessToken, project.id, run.id, { execution_id: exec1.id });
    }

    // Exec-1 shows real evaluation & zero fabricated fallback hashes
    await page.getByTestId(`inspect-run-btn-${exec1.id}`).click();
    const modal1 = page.getByRole('dialog');
    await expect(modal1.getByTestId('metric-assertion-quality')).toHaveText('0.0%');
    await expect(modal1.getByTestId('metric-syntax-validity')).toHaveText('100.0%');
    await expect(modal1.getByTestId('metric-line-coverage')).toHaveText('N/A');
    await expect(modal1.getByTestId('evaluation-execution-scoped')).toBeVisible();
    await expect(modal1.getByTestId('evaluation-ambiguity-warning')).toHaveCount(0);
    const provenanceCard = modal1.getByTestId('provenance-audit-card');
    await expect(provenanceCard).toBeVisible();
    await expect(provenanceCard).not.toContainText(
      'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
    );
    await expect(provenanceCard).not.toContainText('HumanEval Benchmarks');
    await expect(provenanceCard).not.toContainText('snap-202611-001');
    await page.getByRole('button', { name: 'Close dialog' }).click();

    // Exec-2 must NOT misattribute Exec-1's evaluation
    await page.getByTestId(`inspect-run-btn-${exec2.id}`).click();
    const modal2 = page.getByRole('dialog');
    await expect(modal2.getByTestId('metric-line-coverage')).toHaveText('N/A');
    await expect(modal2.getByTestId('evaluation-not-evaluated')).toBeVisible();
    await expect(page.getByText(/not yet evaluated|no evaluation/i).first()).toBeVisible();

    const non404Errors = consoleErrors.filter((m) => !/status of 404/i.test(m));
    expect(non404Errors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('T3-B8: Revision drift after freeze keeps Rev 1 default and detects cross-snapshot & missing provenance @tier3 @fe05 @fe02', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { consoleErrors, pageErrors } = attachRuntimeErrorCollectors(page);
    const user = await getSharedUserCached();
    const project = await createProject(user.accessToken, {
      name: `T3-B8 ${Date.now()}`,
    });
    const seeded1 = await seedFullPipeline(user.accessToken, project.id, {
      strategies: ['L1'],
      datasetRows: [
        {
          row_number: 2,
          task_id: 'DRIFT-1',
          function_name: 'add',
          input_data: '{"a": 1, "b": 2}',
          expected_output: '3',
        },
        {
          row_number: 3,
          task_id: 'DRIFT-2',
          function_name: 'add',
          input_data: '{"a": 4, "b": 5}',
          expected_output: '9',
        },
      ],
    });
    await approvePrompts(user.accessToken, project.id, ['L2']);
    await evaluateRun(user.accessToken, project.id, seeded1.runs[0].id, {});

    // Drift source & dataset to Rev 2
    const srcV2 = await createSourceVersion(
      user.accessToken,
      project.id,
      seeded1.source.source_id,
      'def add(a: int, b: int) -> int:\n    return (a + b) + 0\n',
    );
    await setDatasetReference(
      user.accessToken,
      project.id,
      seeded1.dataset.dataset_id,
      srcV2.source_id,
      srcV2.revision,
    );
    const dsV2 = await selectDatasetRows(
      user.accessToken,
      project.id,
      seeded1.dataset.dataset_id,
      [2, 3],
    );

    // Trigger post-drift default execution via TriggerExecutionModal UI -> keeps frozen Rev 1 hashes
    await authenticateViaSessionStorage(page, user.accessToken);
    await openProjectFromWorkspace(page, project.name);
    await navigateProjectSection(page, 'Executions');

    await page.getByTestId('trigger-new-run-btn').click();
    await expect(page.getByTestId('frozen-snapshot-default-notice')).toBeVisible();
    const runSelect = page
      .locator('#generation-run-select')
      .or(page.getByLabel(/generation run/i));
    await expect(runSelect).toBeVisible();
    await runSelect.selectOption(seeded1.runs[0].id);
    await page.locator('#suite-name-input').fill('Snap1 Frozen Default');

    const postReqPromise = page.waitForRequest(
      (req) =>
        req.method() === 'POST' &&
        req.url().includes(`/api/v1/projects/${project.id}/executions`),
    );
    const postRespPromise = page.waitForResponse(
      (resp) =>
        resp.request().method() === 'POST' &&
        resp.url().includes(`/api/v1/projects/${project.id}/executions`),
    );
    await page.getByRole('button', { name: 'Start Execution' }).click();
    const [postReq, postResp] = await Promise.all([postReqPromise, postRespPromise]);
    expect(postResp.status()).toBe(201);
    expect(postReq.postDataJSON().source_id ?? null).toBeNull();
    expect(postReq.postDataJSON().dataset_id ?? null).toBeNull();
    const execDefault = await postResp.json();
    expect(execDefault.source_sha256).toBe(seeded1.snapshot.source_sha256);
    expect(execDefault.dataset_sha256).toBe(seeded1.snapshot.dataset_sha256);
    await expect(page.getByText('Snap1 Frozen Default')).toBeVisible();

    const { snapshot: snap2 } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: `T3-B8 Snap2 ${Date.now()}`,
      sourceId: srcV2.source_id,
      sourceRevision: srcV2.revision,
      functionNames: ['add'],
      datasetId: dsV2.dataset_id,
      datasetRevision: dsV2.revision,
      selectedRows: [2, 3],
      strategies: ['L2'],
    });
    const { runs: runs2 } = await startGenerationAndWait(user.accessToken, project.id, snap2.id);
    await evaluateRun(user.accessToken, project.id, runs2[0].id, {});

    await navigateProjectSection(page, 'Results & Reports');
    await page.getByTestId('tab-comparison-btn').click();

    const badge = page.getByTestId('comparability-status');
    await expect(badge).toBeVisible();
    await expect(badge).not.toHaveText('COMPARABLE');
    await expect(badge).toHaveText('INCOMPARABLE');
    await expect(page.getByTestId('comparability-reasons')).toContainText(
      /2 different measurement conditions/i,
    );

    // Also verify missing provenance (no dataset_sha256) never reports Comparable -> INSUFFICIENT_EVIDENCE
    const missingProvProject = await createProject(user.accessToken, {
      name: `T3-B8 MissingProv ${Date.now()}`,
    });
    await configureGroq(user.accessToken, missingProvProject.id);
    const mpSource = await createSource(user.accessToken, missingProvProject.id, SIMPLE_ADD_CODE);
    await approvePrompts(user.accessToken, missingProvProject.id, ['L1', 'L2']);
    const { snapshot: mpSnap } = await createExperimentAndFreeze(
      user.accessToken,
      missingProvProject.id,
      {
        name: 'Missing Dataset Provenance',
        sourceId: mpSource.source_id,
        sourceRevision: mpSource.revision,
        functionNames: ['add'],
        datasetId: null,
        strategies: ['L1', 'L2'],
      },
    );
    const { runs: mpRuns } = await startGenerationAndWait(
      user.accessToken,
      missingProvProject.id,
      mpSnap.id,
    );
    for (const r of mpRuns) {
      await evaluateRun(user.accessToken, missingProvProject.id, r.id, {});
    }

    await openProjectFromWorkspace(page, missingProvProject.name);
    await navigateProjectSection(page, 'Results & Reports');
    await page.getByTestId('tab-comparison-btn').click();
    const missingBadge = page.getByTestId('comparability-status');
    await expect(missingBadge).toHaveText('INSUFFICIENT_EVIDENCE');
    await expect(missingBadge).not.toContainText(/^COMPARABLE$|^INCOMPARABLE$/);
    await expect(page.getByTestId('comparability-reasons')).toContainText('dataset_sha256');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('T3-B9: Distinct metric states (0.0, N/A, FAILED, TIMEOUT) propagate to History, Comparison, and CSV @tier3 @fe06 @fe02 @fe03', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { consoleErrors, pageErrors } = attachRuntimeErrorCollectors(page);
    const user = await getSharedUserCached();
    const project = await createProject(user.accessToken, {
      name: `T3-B9 ${Date.now()}`,
    });
    const seeded = await seedFullPipeline(user.accessToken, project.id, {
      strategies: ['L1', 'L2', 'L3', 'L4'],
    });
    const byStrat = Object.fromEntries(seeded.runs.map((r) => [r.strategy, r]));

    // Honest SRS v1.2 evaluations (no spoofed POST /evaluate bodies):
    // L1: TRIVIAL rubric -> real 0.0% assertion_quality & N/A sandbox metrics
    const evL1 = await evaluateRun(user.accessToken, project.id, byStrat.L1.id, {});
    const l1Asts = evL1?.assertion_details?.assertions || [];
    if (l1Asts.length > 0) {
      await apiRequest(`/projects/${project.id}/evaluations/runs/${byStrat.L1.id}/assertion-reviews`, {
        method: 'PUT',
        token: user.accessToken,
        body: {
          reviews: l1Asts.map((a) => ({ assertion_id: a.id, rubric_label: 'TRIVIAL', notes: 'zero' })),
        },
        expectedStatus: 200,
      });
      await evaluateRun(user.accessToken, project.id, byStrat.L1.id, {});
    }
    // L2 & L3: unreviewed N/A assertion_quality + N/A sandbox metrics on server (UI route tests FAILED/TIMEOUT display)
    await evaluateRun(user.accessToken, project.id, byStrat.L2.id, {});
    await evaluateRun(user.accessToken, project.id, byStrat.L3.id, {});
    // L4: EFFECTIVE rubric -> real 100.0% assertion_quality & 100.0% syntax_validity
    const evL4 = await evaluateRun(user.accessToken, project.id, byStrat.L4.id, {});
    const l4Asts = evL4?.assertion_details?.assertions || [];
    if (l4Asts.length > 0) {
      await apiRequest(`/projects/${project.id}/evaluations/runs/${byStrat.L4.id}/assertion-reviews`, {
        method: 'PUT',
        token: user.accessToken,
        body: {
          reviews: l4Asts.map((a) => ({ assertion_id: a.id, rubric_label: 'EFFECTIVE', notes: 'full' })),
        },
        expectedStatus: 200,
      });
      await evaluateRun(user.accessToken, project.id, byStrat.L4.id, {});
    }

    await page.route(`**/api/v1/projects/${project.id}/reports/**`, async (route) => {
      if (route.request().method() !== 'GET') {
        await route.continue();
        return;
      }
      const upstream = await route.fetch();
      if (upstream.status() !== 200) {
        await route.fulfill({ response: upstream });
        return;
      }
      const url = route.request().url();
      if (url.includes('/reports/results')) {
        const body = await upstream.json();
        body.runs = (body.runs || []).map((r) => {
          const rid = r.id || r.run_id;
          if (rid === byStrat.L2.id) {
            return {
              ...r,
              line_coverage: 'FAILED',
              metrics: { ...(r.metrics || {}), coverage: 'FAILED', line_coverage: 'FAILED' },
            };
          }
          if (rid === byStrat.L3.id) {
            return {
              ...r,
              line_coverage: 'TIMEOUT',
              metrics: { ...(r.metrics || {}), coverage: 'TIMEOUT', line_coverage: 'TIMEOUT' },
            };
          }
          return r;
        });
        await route.fulfill({
          response: upstream,
          body: JSON.stringify(body),
        });
        return;
      }
      if (url.includes('/reports/strategy-summary')) {
        const body = await upstream.json();
        for (const grp of body.groups || []) {
          for (const st of grp.strategies || []) {
            if (st.strategy === 'L2') {
              st.metrics = (st.metrics || []).map((m) =>
                m.metric === 'line_coverage'
                  ? { ...m, valid_samples: 0, mean: null, pooled_value: null, excluded: { FAILED: 1 } }
                  : m,
              );
            }
            if (st.strategy === 'L3') {
              st.metrics = (st.metrics || []).map((m) =>
                m.metric === 'line_coverage'
                  ? { ...m, valid_samples: 0, mean: null, pooled_value: null, excluded: { TIMEOUT: 1 } }
                  : m,
              );
            }
          }
        }
        await route.fulfill({
          response: upstream,
          body: JSON.stringify(body),
        });
        return;
      }
      await route.fulfill({ response: upstream });
    });

    await authenticateViaSessionStorage(page, user.accessToken);
    await openProjectFromWorkspace(page, project.name);
    await navigateProjectSection(page, 'Results & Reports');

    await expect(page.getByTestId(`result-row-${byStrat.L1.id}`)).toContainText('0.0%');
    await expect(page.getByTestId(`result-row-${byStrat.L1.id}`)).toContainText('N/A');
    await expect(page.getByTestId(`result-row-${byStrat.L2.id}`)).toContainText('FAILED');
    await expect(page.getByTestId(`result-row-${byStrat.L3.id}`)).toContainText('TIMEOUT');
    await expect(page.getByTestId(`result-row-${byStrat.L4.id}`)).toContainText('100.0%');

    const dlHistPromise = page.waitForEvent('download');
    await page.getByTestId('export-csv-btn').click();
    const histCsv = parseCsv(await readDownloadText(await dlHistPromise));
    const histByStrat = Object.fromEntries(histCsv.rows.map((r) => [r.strategy, r]));
    expect(histByStrat.L1.assertion_quality).toBe('0.0');
    expect(histByStrat.L1.line_coverage).toBe('N/A');
    expect(histByStrat.L1.mutation_score).toBe('N/A');
    expect(histByStrat.L2.assertion_quality).toBe('N/A');
    expect(histByStrat.L4.assertion_quality).toBe('100.0');
    expect(histByStrat.L4.syntax_validity).toBe('100.0');

    await page.getByTestId('tab-comparison-btn').click();
    // 10 Appendix D columns: 1=syntax_validity, 4=line_coverage, 6=mutation_score, 7=assertion_quality
    const l1Cells = page.getByTestId('strategy-row-L1').getByTestId('summary-cell-value');
    await expect(l1Cells).toHaveCount(10);
    await expect(l1Cells.nth(7)).toHaveText('0.0%');
    await expect(l1Cells.nth(4)).toHaveText('N/A');
    await expect(page.getByTestId('strategy-row-L2').getByTestId('excluded-FAILED')).toHaveText(
      'FAILED ×1',
    );
    await expect(page.getByTestId('strategy-row-L3').getByTestId('excluded-TIMEOUT')).toHaveText(
      'TIMEOUT ×1',
    );
    const l4Cells = page.getByTestId('strategy-row-L4').getByTestId('summary-cell-value');
    await expect(l4Cells.nth(1)).toHaveText('100.0%');
    await expect(l4Cells.nth(7)).toHaveText('100.0%');

    const dlCompPromise = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const compCsv = parseCsv(await readDownloadText(await dlCompPromise));
    const compByStrat = Object.fromEntries(compCsv.rows.map((r) => [r.strategy, r]));
    expect(Number(compByStrat.L1.assertion_quality_mean)).toBe(0);
    expect(compByStrat.L1.avg_coverage).toBe('N/A');
    expect(compByStrat.L2.assertion_quality_excluded).toContain('N/A');
    expect(Number(compByStrat.L4.assertion_quality_mean)).toBe(100);
    expect(Number(compByStrat.L4.syntax_validity_mean)).toBe(100);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('T3-B10: Deleting one run preserves sibling execution, evaluation, and UI inspection @tier3 @be02 @fe05 @fe06', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { consoleErrors, pageErrors } = attachRuntimeErrorCollectors(page);
    const user = await getSharedUserCached();
    const project = await createProject(user.accessToken, {
      name: `T3-B10 ${Date.now()}`,
    });
    const seeded = await seedFullPipeline(user.accessToken, project.id, {
      strategies: ['L1', 'L2'],
    });
    const runKeep = seeded.runs.find((r) => r.strategy === 'L1');
    const runDel = seeded.runs.find((r) => r.strategy === 'L2');

    const execKeep = await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: runKeep.id,
      suiteName: 'Sibling Keep Exec',
    });
    await evaluateRun(user.accessToken, project.id, runKeep.id, { execution_id: execKeep.id });
    await evaluateRun(user.accessToken, project.id, runDel.id, {});

    // Delete sibling runDel; runKeep artifacts, execution, and evaluation must survive intact
    await deleteReportRun(user.accessToken, project.id, runDel.id);

    await authenticateViaSessionStorage(page, user.accessToken);
    await openProjectFromWorkspace(page, project.name);
    await navigateProjectSection(page, 'Executions');

    await page.getByTestId(`inspect-run-btn-${execKeep.id}`).click();
    const modal = page.getByRole('dialog');
    await expect(modal.getByTestId('quality-evaluation-view')).toBeVisible();
    await expect(modal.getByTestId('metric-syntax-validity')).toHaveText('100.0%');
    await expect(modal.getByTestId('provenance-audit-card')).toContainText(
      seeded.snapshot.source_sha256,
    );

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
