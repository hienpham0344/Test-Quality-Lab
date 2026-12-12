import { test, expect } from '@playwright/test';
import {
  apiRequest,
  approvePrompts,
  configureGroq,
  createDataset,
  createExperimentAndFreeze,
  createProject,
  createSource,
  getOrCreateSharedUser,
  startGenerationAndWait,
} from '../helpers/e2e_client.mjs';

const CALC_CODE = 'def add(a: int, b: int) -> int:\n    return a + b\n';
const HARDCODED_EMPTY_SHA256 =
  'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855';

function attachErrorCollectors(page, { allowStatuses = [] } = {}) {
  const consoleErrors = [];
  const pageErrors = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      const text = msg.text();
      const allowed = allowStatuses.some((code) =>
        new RegExp(`status of ${code}\\b`, 'i').test(text),
      );
      if (!allowed) {
        consoleErrors.push(text);
      }
    }
  });
  page.on('pageerror', (err) => {
    pageErrors.push(err.message);
  });
  return { consoleErrors, pageErrors };
}

async function installAuthToken(page, accessToken) {
  await page.addInitScript((token) => {
    window.localStorage.setItem('tql.onboarding.welcome', 'seen');
    window.localStorage.setItem('tql.onboarding.autostart', 'off');
    window.sessionStorage.setItem('test-quality-lab:access-token', token);
  }, accessToken);
}

async function gotoExecutionsReady(page, projectId, collectors = null) {
  const triggerBtn = page.getByTestId('trigger-new-run-btn');
  const url = `/projects/${projectId}/executions`;
  const startConsoleLen = collectors ? collectors.consoleErrors.length : 0;
  try {
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 45_000 });
  } catch (err) {
    if (page.isClosed()) throw err;
    if (collectors) {
      const kept = collectors.consoleErrors
        .slice(startConsoleLen)
        .filter((msg) => !/ERR_NETWORK_CHANGED/i.test(msg));
      collectors.consoleErrors.splice(
        startConsoleLen,
        collectors.consoleErrors.length - startConsoleLen,
        ...kept,
      );
    }
    await page.waitForTimeout(300);
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 45_000 });
  }
  await expect(triggerBtn).toBeVisible({ timeout: 45_000 });
}

async function getExecutionDetail(token, projectId, executionId) {
  const { data } = await apiRequest(`/projects/${projectId}/executions/${executionId}`, {
    token,
    expectedStatus: 200,
  });
  return data;
}

test.use({ reducedMotion: 'reduce' });

test.describe('FE-05 Tier 1: Execution Trigger Binding, Frozen Snapshot & Sandbox Policy @tier1 @fe05', () => {
  let user;
  let project;
  let snapshot;
  let runOlder;
  let runNewer;

  test.beforeEach(() => {
    test.setTimeout(180_000);
  });

  test.beforeAll(async ({}, testInfo) => {
    testInfo.setTimeout(180_000);
    user = await getOrCreateSharedUser();
    project = await createProject(user.accessToken, {
      name: `FE05 T1 Project ${Date.now()}`,
      description: 'Seeded for FE-05 Tier 1 execution triggering tests',
    });
    await configureGroq(user.accessToken, project.id);
    const source = await createSource(user.accessToken, project.id, CALC_CODE);
    const dataset = await createDataset(
      user.accessToken,
      project.id,
      [
        {
          row_number: 2,
          task_id: 'FE05-1',
          task_title: 'Add positive numbers',
          description: 'Basic addition check',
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
    await approvePrompts(user.accessToken, project.id, ['L1', 'L2']);

    const olderExp = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: `FE05 Older Exp ${Date.now()}`,
      sourceId: source.source_id,
      sourceRevision: source.revision,
      functionNames: ['add'],
      datasetId: dataset.dataset_id,
      datasetRevision: dataset.revision,
      selectedRows: [2],
      strategies: ['L1'],
    });
    snapshot = olderExp.snapshot;
    const olderGen = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    runOlder = olderGen.runs[0];

    const newerExp = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: `FE05 Newer Exp ${Date.now()}`,
      sourceId: source.source_id,
      sourceRevision: source.revision,
      functionNames: ['add'],
      datasetId: dataset.dataset_id,
      datasetRevision: dataset.revision,
      selectedRows: [2],
      strategies: ['L2'],
    });
    const newerGen = await startGenerationAndWait(user.accessToken, project.id, newerExp.snapshot.id);
    runNewer = newerGen.runs[0];
  });

  test('TriggerExecutionModal lists eligible COMPLETED generation runs @tier1 @fe05', async ({
    page,
  }) => {
    const collectors = attachErrorCollectors(page);
    const { consoleErrors, pageErrors } = collectors;
    await installAuthToken(page, user.accessToken);
    await gotoExecutionsReady(page, project.id, collectors);

    await expect(page.getByTestId('trigger-new-run-btn')).toBeVisible();
    await page.getByTestId('trigger-new-run-btn').click();
    await expect(page.locator('#trigger-modal-title')).toHaveText('Launch Execution Run');

    const runSelect = page
      .locator('#generation-run-select')
      .or(page.getByLabel(/generation run/i));
    await expect(runSelect).toBeVisible({ timeout: 45_000 });

    const optionValues = await runSelect
      .locator('option')
      .evaluateAll((opts) => opts.map((o) => o.value));
    expect(optionValues).toContain(runOlder.id);
    expect(optionValues).toContain(runNewer.id);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('selecting the older generation run sends exact generation_run_id in POST /executions and persists it @tier1 @fe05', async ({
    page,
  }) => {
    const collectors = attachErrorCollectors(page);
    const { consoleErrors, pageErrors } = collectors;
    await installAuthToken(page, user.accessToken);
    await gotoExecutionsReady(page, project.id, collectors);

    await page.getByTestId('trigger-new-run-btn').click();
    const runSelect = page
      .locator('#generation-run-select')
      .or(page.getByLabel(/generation run/i));
    await expect(runSelect).toBeVisible({ timeout: 45_000 });
    await runSelect.selectOption(runOlder.id);

    const suiteName = `FE05 Older Run Suite ${Date.now()}`;
    await page.locator('#suite-name-input').fill(suiteName);

    const postReqPromise = page.waitForRequest(
      (req) =>
        req.method() === 'POST' &&
        req.url().endsWith(`/api/v1/projects/${project.id}/executions`),
    );
    const postResPromise = page.waitForResponse(
      (res) =>
        res.request().method() === 'POST' &&
        res.url().endsWith(`/api/v1/projects/${project.id}/executions`),
    );

    await page.getByRole('button', { name: 'Start Execution' }).click();
    const postReq = await postReqPromise;
    const postRes = await postResPromise;
    expect(postRes.status()).toBe(201);

    const sentBody = postReq.postDataJSON();
    expect(sentBody.generation_run_id).toBe(runOlder.id);
    expect(sentBody.suite_name).toBe(suiteName);

    const created = await postRes.json();
    expect(created.generation_run_id).toBe(runOlder.id);

    const persisted = await getExecutionDetail(user.accessToken, project.id, created.id);
    expect(persisted.generation_run_id).toBe(runOlder.id);
    expect(persisted.suite_name).toBe(suiteName);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('default trigger leaves source_id and dataset_id null to use frozen snapshot @tier1 @fe05', async ({
    page,
  }) => {
    const collectors = attachErrorCollectors(page);
    const { consoleErrors, pageErrors } = collectors;
    await installAuthToken(page, user.accessToken);
    await gotoExecutionsReady(page, project.id, collectors);

    await page.getByTestId('trigger-new-run-btn').click();
    const runSelect = page
      .locator('#generation-run-select')
      .or(page.getByLabel(/generation run/i));
    await expect(runSelect).toBeVisible({ timeout: 45_000 });
    await runSelect.selectOption(runOlder.id);

    const suiteName = `FE05 Frozen Default ${Date.now()}`;
    await page.locator('#suite-name-input').fill(suiteName);

    const postReqPromise = page.waitForRequest(
      (req) =>
        req.method() === 'POST' &&
        req.url().endsWith(`/api/v1/projects/${project.id}/executions`),
    );
    const postResPromise = page.waitForResponse(
      (res) =>
        res.request().method() === 'POST' &&
        res.url().endsWith(`/api/v1/projects/${project.id}/executions`),
    );

    await page.getByRole('button', { name: 'Start Execution' }).click();
    const sentBody = (await postReqPromise).postDataJSON();
    const created = await (await postResPromise).json();

    expect(sentBody.generation_run_id).toBe(runOlder.id);
    expect(sentBody.source_id ?? null).toBeNull();
    expect(sentBody.dataset_id ?? null).toBeNull();

    const detail = await getExecutionDetail(user.accessToken, project.id, created.id);
    expect(detail.source_sha256).toBe(snapshot.source_sha256);
    expect(detail.dataset_sha256).toBe(snapshot.dataset_sha256);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('displays sandbox disabled policy notice and BLOCKED execution status @tier1 @fe05', async ({
    page,
  }) => {
    const collectors = attachErrorCollectors(page);
    const { consoleErrors, pageErrors } = collectors;
    await installAuthToken(page, user.accessToken);
    await gotoExecutionsReady(page, project.id, collectors);

    await expect(page.getByRole('heading', { name: /Sandbox execution policy/i })).toBeVisible();
    await expect(
      page.getByText(/Untrusted (?:code|Python) execution is (?:currently )?disabled/i).first(),
    ).toBeVisible();

    await page.getByTestId('trigger-new-run-btn').click();
    await expect(
      page.getByText(/Untrusted (?:code|Python) execution is (?:currently )?disabled/i).last(),
    ).toBeVisible();

    const runSelect = page
      .locator('#generation-run-select')
      .or(page.getByLabel(/generation run/i));
    await expect(runSelect).toBeVisible({ timeout: 45_000 });
    await runSelect.selectOption(runOlder.id);

    const suiteName = `FE05 Sandbox Policy ${Date.now()}`;
    await page.locator('#suite-name-input').fill(suiteName);

    const postResPromise = page.waitForResponse(
      (res) =>
        res.request().method() === 'POST' &&
        res.url().endsWith(`/api/v1/projects/${project.id}/executions`),
    );
    await page.getByRole('button', { name: 'Start Execution' }).click();
    const created = await (await postResPromise).json();

    const card = page.getByTestId(`execution-card-${created.id}`);
    await expect(card).toBeVisible();
    await expect(card.getByText('Blocked', { exact: true })).toBeVisible({ timeout: 25_000 });

    const detail = await getExecutionDetail(user.accessToken, project.id, created.id);
    expect(detail.status).toBe('BLOCKED');
    expect(detail.error?.code).toBe('SANDBOX_DISABLED');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('execution list updates cleanly and detail modal displays real provenance without hardcoded fallbacks @tier1 @fe05', async ({
    page,
  }) => {
    const collectors = attachErrorCollectors(page, { allowStatuses: [404] });
    const { consoleErrors, pageErrors } = collectors;
    await installAuthToken(page, user.accessToken);
    await gotoExecutionsReady(page, project.id, collectors);

    await page.getByTestId('trigger-new-run-btn').click();
    const runSelect = page
      .locator('#generation-run-select')
      .or(page.getByLabel(/generation run/i));
    await expect(runSelect).toBeVisible({ timeout: 45_000 });
    await runSelect.selectOption(runNewer.id);

    const suiteName = `FE05 Detail Provenance ${Date.now()}`;
    await page.locator('#suite-name-input').fill(suiteName);

    const postResPromise = page.waitForResponse(
      (res) =>
        res.request().method() === 'POST' &&
        res.url().endsWith(`/api/v1/projects/${project.id}/executions`),
    );
    await page.getByRole('button', { name: 'Start Execution' }).click();
    const created = await (await postResPromise).json();

    const card = page.getByTestId(`execution-card-${created.id}`);
    await expect(card).toBeVisible();
    await expect(card).toContainText(suiteName);
    await expect(card).toContainText(/Blocked/i, { timeout: 25_000 });

    const detailReqPromise = page.waitForRequest(
      (req) =>
        req.method() === 'GET' &&
        req.url().endsWith(`/api/v1/projects/${project.id}/executions/${created.id}`),
    );
    await page.getByTestId(`inspect-run-btn-${created.id}`).click();
    await detailReqPromise;

    await expect(page.locator('#execution-detail-title')).toHaveText(suiteName);
    const provenanceCard = page.getByTestId('provenance-audit-card');
    await expect(provenanceCard).toBeVisible();
    await expect(provenanceCard).not.toContainText(HARDCODED_EMPTY_SHA256);
    await expect(provenanceCard).not.toContainText('snap-202611-001');
    await expect(provenanceCard).not.toContainText('HumanEval Benchmarks');
    await expect(provenanceCard).toContainText(snapshot.source_sha256.slice(0, 12));

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
