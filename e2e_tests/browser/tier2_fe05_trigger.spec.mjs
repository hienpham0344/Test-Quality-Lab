import path from 'node:path';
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
  getOrCreateSharedUser,
  selectDatasetRows,
  startGenerationAndWait,
} from '../helpers/e2e_client.mjs';

const CODE_V1 = 'def add(a: int, b: int) -> int:\n    return a + b\n';
const CODE_V2 = 'def add(a: int, b: int) -> int:\n    return (a + b) * 1\n';
const BAD_SYNTAX_PROMPT = 'Return [MOCK:SYNTAX_ERROR] invalid python test.';

function attachErrorCollectors(page) {
  const consoleErrors = [];
  const pageErrors = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      consoleErrors.push(msg.text());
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

async function gotoExecutionsPage(page, projectId, collectors = null) {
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

test.describe('FE-05 Tier 2: Snapshot Drift, Override Clarity, Empty/Ineligible Runs, Cancel & Validation @tier2 @fe05', () => {
  let user;

  test.beforeEach(() => {
    test.setTimeout(180_000);
  });

  test.beforeAll(async ({}, testInfo) => {
    testInfo.setTimeout(180_000);
    const tier2SharedUserFile = process.env.E2E_SHARED_USER_FILE
      ? path.join(path.dirname(process.env.E2E_SHARED_USER_FILE), 'e2e_t2_shared_user.json')
      : undefined;
    user = await getOrCreateSharedUser(tier2SharedUserFile);
  });

  test('updating source and dataset to rev 2 after freeze still triggers rev 1 frozen snapshot by default @tier2 @fe05', async ({
    page,
  }) => {
    const collectors = attachErrorCollectors(page);
    const { consoleErrors, pageErrors } = collectors;
    const project = await createProject(user.accessToken, {
      name: `FE05 T2 Drift ${Date.now()}`,
    });
    await configureGroq(user.accessToken, project.id);

    // Seed an unrelated first source & dataset to ensure defaults never silently pick [0]
    await createSource(user.accessToken, project.id, 'def unrelated():\n    return 0\n');
    await createDataset(user.accessToken, project.id, [
      {
        row_number: 2,
        task_id: 'UNRELATED-1',
        task_title: 'Unrelated row',
        description: 'Noise dataset 0',
        function_name: 'unrelated',
        input_data: '{}',
        expected_output: '0',
      },
    ]);

    const srcV1 = await createSource(user.accessToken, project.id, CODE_V1);
    const dsV1 = await createDataset(
      user.accessToken,
      project.id,
      [
        {
          row_number: 2,
          task_id: 'DRIFT-1',
          task_title: 'Row one',
          description: 'Add 1 and 2',
          function_name: 'add',
          input_data: '{"a": 1, "b": 2}',
          expected_output: '3',
        },
        {
          row_number: 3,
          task_id: 'DRIFT-2',
          task_title: 'Row two',
          description: 'Add 3 and 4',
          function_name: 'add',
          input_data: '{"a": 3, "b": 4}',
          expected_output: '7',
        },
      ],
      { selectRows: [2], referenceSourceId: srcV1.source_id, referenceRevision: 1 },
    );

    await approvePrompts(user.accessToken, project.id, ['L1']);
    const { snapshot } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: `FE05 Drift Snap ${Date.now()}`,
      sourceId: srcV1.source_id,
      sourceRevision: 1,
      functionNames: ['add'],
      datasetId: dsV1.dataset_id,
      datasetRevision: dsV1.revision,
      selectedRows: [2],
      strategies: ['L1'],
    });
    const { runs } = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    const run = runs[0];

    // Mutate BOTH source and dataset to newer revisions AFTER freeze
    const srcV2 = await createSourceVersion(user.accessToken, project.id, srcV1.source_id, CODE_V2);
    const dsV2 = await selectDatasetRows(user.accessToken, project.id, dsV1.dataset_id, [2, 3]);
    expect(srcV2.sha256).not.toBe(snapshot.source_sha256);
    expect(dsV2.sha256).not.toBe(snapshot.dataset_sha256);

    await installAuthToken(page, user.accessToken);
    await gotoExecutionsPage(page, project.id, collectors);
    await page.getByTestId('trigger-new-run-btn').click();

    const runSelect = page
      .locator('#generation-run-select')
      .or(page.getByLabel(/generation run/i));
    await expect(runSelect).toBeVisible({ timeout: 45_000 });
    await runSelect.selectOption(run.id);

    // Ensure no silent pre-selection of datasets[0]/sources[0]
    const datasetSelect = page.locator('#dataset-select');
    if ((await datasetSelect.count()) > 0 && (await datasetSelect.isVisible())) {
      await expect(datasetSelect).toHaveValue('');
    }
    const sourceSelect = page.locator('#source-select');
    if ((await sourceSelect.count()) > 0 && (await sourceSelect.isVisible())) {
      await expect(sourceSelect).toHaveValue('');
    }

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

    expect(sentBody.generation_run_id).toBe(run.id);
    expect(sentBody.source_id ?? null).toBeNull();
    expect(sentBody.dataset_id ?? null).toBeNull();

    const detail = await getExecutionDetail(user.accessToken, project.id, created.id);
    expect(detail.source_sha256).toBe(snapshot.source_sha256);
    expect(detail.dataset_sha256).toBe(snapshot.dataset_sha256);
    expect(detail.source_sha256).not.toBe(srcV2.sha256);
    expect(detail.dataset_sha256).not.toBe(dsV2.sha256);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('explicit override displays selected item, current_revision, and warning or stays strictly frozen @tier2 @fe05', async ({
    page,
  }) => {
    const collectors = attachErrorCollectors(page);
    const { consoleErrors, pageErrors } = collectors;
    const project = await createProject(user.accessToken, {
      name: `FE05 T2 Override ${Date.now()}`,
    });
    await configureGroq(user.accessToken, project.id);

    const srcV1 = await createSource(user.accessToken, project.id, CODE_V1);
    const dsV1 = await createDataset(
      user.accessToken,
      project.id,
      [
        {
          row_number: 2,
          task_id: 'OVR-1',
          task_title: 'Row 1',
          description: 'Add',
          function_name: 'add',
          input_data: '{"a": 1, "b": 1}',
          expected_output: '2',
        },
        {
          row_number: 3,
          task_id: 'OVR-2',
          task_title: 'Row 2',
          description: 'Add 2',
          function_name: 'add',
          input_data: '{"a": 2, "b": 2}',
          expected_output: '4',
        },
      ],
      { selectRows: [2], referenceSourceId: srcV1.source_id, referenceRevision: srcV1.revision },
    );
    await approvePrompts(user.accessToken, project.id, ['L1']);
    const { snapshot } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: `FE05 Override Snap ${Date.now()}`,
      sourceId: srcV1.source_id,
      sourceRevision: 1,
      functionNames: ['add'],
      datasetId: dsV1.dataset_id,
      datasetRevision: dsV1.revision,
      selectedRows: [2],
      strategies: ['L1'],
    });
    const { runs } = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    const run = runs[0];

    const srcV2 = await createSourceVersion(user.accessToken, project.id, srcV1.source_id, CODE_V2);
    const dsV2 = await selectDatasetRows(user.accessToken, project.id, dsV1.dataset_id, [2, 3]);

    await installAuthToken(page, user.accessToken);
    await gotoExecutionsPage(page, project.id, collectors);
    await page.getByTestId('trigger-new-run-btn').click();

    const runSelect = page
      .locator('#generation-run-select')
      .or(page.getByLabel(/generation run/i));
    await expect(runSelect).toBeVisible({ timeout: 45_000 });
    await runSelect.selectOption(run.id);

    const dialog = page.getByRole('dialog');
    const overrideToggle = dialog
      .getByRole('checkbox', { name: /override/i })
      .or(dialog.getByRole('button', { name: /override/i }));
    const hasOverrideToggle =
      (await overrideToggle.count()) > 0 && (await overrideToggle.first().isVisible());
    if (hasOverrideToggle) {
      await overrideToggle.first().click();
    }

    const datasetSelect = dialog.locator('#dataset-select');
    const sourceSelect = dialog.locator('#source-select');
    const datasetCount = await datasetSelect.count();
    const sourceCount = await sourceSelect.count();
    expect(datasetCount).toBe(sourceCount);
    if (hasOverrideToggle) {
      expect(datasetCount).toBe(1);
    }

    if (datasetCount > 0) {
      // Must default to frozen snapshot (''), never pre-selected datasets[0]/sources[0]
      await expect(datasetSelect).toHaveValue('');
      await expect(sourceSelect).toHaveValue('');

      await datasetSelect.selectOption(dsV1.dataset_id);
      await sourceSelect.selectOption(srcV1.source_id);

      // Must clearly display current_revision and override warning banner
      if (hasOverrideToggle) {
        const warningBanner = dialog.getByTestId('override-warning-banner');
        await expect(warningBanner).toBeVisible();
        await expect(warningBanner).toContainText(/Overriding frozen snapshot inputs/i);
      }
      const revisionSummary = dialog.getByTestId('override-revision-summary');
      await expect(revisionSummary).toContainText(new RegExp(`rev\\s*${dsV2.revision}`, 'i'));
      await expect(revisionSummary).toContainText(new RegExp(`rev\\s*${srcV2.revision}`, 'i'));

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
      await dialog.getByRole('button', { name: 'Start Execution' }).click();
      const sentBody = (await postReqPromise).postDataJSON();
      const created = await (await postResPromise).json();

      expect(sentBody.dataset_id).toBe(dsV1.dataset_id);
      expect(sentBody.source_id).toBe(srcV1.source_id);
      const detail = await getExecutionDetail(user.accessToken, project.id, created.id);
      // SRS v1.2 execution input lock (FR-EXE-001 / BR-02): execution stays pinned to frozen snapshot hashes
      expect(detail.source_sha256).toBe(srcV1.sha256);
      expect(detail.dataset_sha256).toBe(dsV1.sha256);
    } else {
      // If override controls were removed altogether, frozen snapshot is strictly enforced
      const postReqPromise = page.waitForRequest(
        (req) =>
          req.method() === 'POST' &&
          req.url().endsWith(`/api/v1/projects/${project.id}/executions`),
      );
      await dialog.getByRole('button', { name: 'Start Execution' }).click();
      const sentBody = (await postReqPromise).postDataJSON();
      expect(sentBody.source_id ?? null).toBeNull();
      expect(sentBody.dataset_id ?? null).toBeNull();
    }

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('disables trigger or blocks submission with empty state when zero eligible COMPLETED runs exist (excluding FAILED runs) @tier2 @fe05', async ({
    page,
  }) => {
    const collectors = attachErrorCollectors(page);
    const { consoleErrors, pageErrors } = collectors;
    const project = await createProject(user.accessToken, {
      name: `FE05 T2 NoEligible ${Date.now()}`,
    });
    await configureGroq(user.accessToken, project.id);
    const source = await createSource(user.accessToken, project.id, CODE_V1);
    await approvePrompts(user.accessToken, project.id, ['L1'], {
      userTemplate: BAD_SYNTAX_PROMPT,
    });
    const { snapshot } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: `FE05 Failed Only ${Date.now()}`,
      sourceId: source.source_id,
      sourceRevision: 1,
      functionNames: ['add'],
      strategies: ['L1'],
    });
    const { runs } = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    expect(runs[0].status === 'FAILED' || runs[0].artifact_eligible === false).toBe(true);

    let postCalls = 0;
    await page.route(`**/api/v1/projects/${project.id}/executions`, async (route) => {
      if (route.request().method() === 'POST') {
        postCalls += 1;
      }
      await route.continue();
    });

    await installAuthToken(page, user.accessToken);
    await gotoExecutionsPage(page, project.id, collectors);
    await page.getByTestId('trigger-new-run-btn').click();

    const dialog = page.getByRole('dialog');
    await expect(dialog).toContainText(/no eligible|no completed|generate/i);
    const runSelect = dialog
      .locator('#generation-run-select')
      .or(dialog.getByLabel(/generation run/i));
    if ((await runSelect.count()) > 0) {
      const optionValues = await runSelect
        .locator('option')
        .evaluateAll((opts) => opts.map((o) => o.value).filter(Boolean));
      expect(optionValues).not.toContain(runs[0].id);
      expect(optionValues).toHaveLength(0);
    }

    await expect(dialog.getByRole('button', { name: 'Start Execution' })).toBeDisabled();
    expect(postCalls).toBe(0);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('cancelling or closing TriggerExecutionModal does not fire POST /executions @tier2 @fe05', async ({
    page,
  }) => {
    const collectors = attachErrorCollectors(page);
    const { consoleErrors, pageErrors } = collectors;
    const project = await createProject(user.accessToken, {
      name: `FE05 T2 CancelModal ${Date.now()}`,
    });
    await configureGroq(user.accessToken, project.id);
    const source = await createSource(user.accessToken, project.id, CODE_V1);
    await approvePrompts(user.accessToken, project.id, ['L1']);
    const { snapshot } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: `FE05 Cancel Snap ${Date.now()}`,
      sourceId: source.source_id,
      sourceRevision: 1,
      functionNames: ['add'],
      strategies: ['L1'],
    });
    await startGenerationAndWait(user.accessToken, project.id, snapshot.id);

    let postCount = 0;
    await page.route(`**/api/v1/projects/${project.id}/executions`, async (route) => {
      if (route.request().method() === 'POST') postCount += 1;
      await route.continue();
    });

    await installAuthToken(page, user.accessToken);
    await gotoExecutionsPage(page, project.id, collectors);

    await page.getByTestId('trigger-new-run-btn').click();
    await expect(page.locator('#trigger-modal-title')).toBeVisible();
    await page.getByRole('dialog').getByRole('button', { name: 'Cancel', exact: true }).click();
    await expect(page.locator('#trigger-modal-title')).toHaveCount(0);

    await page.getByTestId('trigger-new-run-btn').click();
    await expect(page.locator('#trigger-modal-title')).toBeVisible();
    await page.getByRole('button', { name: 'Close dialog' }).click();
    await expect(page.locator('#trigger-modal-title')).toHaveCount(0);

    expect(postCount).toBe(0);
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('validates suite name, guards double-submit, and preserves custom suite name @tier2 @fe05', async ({
    page,
  }) => {
    const collectors = attachErrorCollectors(page);
    const { consoleErrors, pageErrors } = collectors;
    const project = await createProject(user.accessToken, {
      name: `FE05 T2 SuiteValidation ${Date.now()}`,
    });
    await configureGroq(user.accessToken, project.id);
    const source = await createSource(user.accessToken, project.id, CODE_V1);
    await approvePrompts(user.accessToken, project.id, ['L1']);
    const { snapshot } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: `FE05 Suite Snap ${Date.now()}`,
      sourceId: source.source_id,
      sourceRevision: 1,
      functionNames: ['add'],
      strategies: ['L1'],
    });
    const { runs } = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    const run = runs[0];

    let postCalls = 0;
    await page.route(`**/api/v1/projects/${project.id}/executions`, async (route) => {
      if (route.request().method() === 'POST') {
        postCalls += 1;
        await new Promise((resolve) => setTimeout(resolve, 250));
      }
      await route.continue();
    });

    await installAuthToken(page, user.accessToken);
    await gotoExecutionsPage(page, project.id, collectors);
    await page.getByTestId('trigger-new-run-btn').click();

    const runSelect = page
      .locator('#generation-run-select')
      .or(page.getByLabel(/generation run/i));
    await expect(runSelect).toBeVisible({ timeout: 45_000 });
    await runSelect.selectOption(run.id);

    // Empty suite name must be blocked by required input / validation before POST
    const suiteInput = page.locator('#suite-name-input');
    await suiteInput.fill('');
    await page.getByRole('button', { name: 'Start Execution' }).click();
    expect(postCalls).toBe(0);

    const customSuite = `Custom Suite FE05-T2 ${Date.now()}`;
    await suiteInput.fill(customSuite);

    const postResPromise = page.waitForResponse(
      (res) =>
        res.request().method() === 'POST' &&
        res.url().endsWith(`/api/v1/projects/${project.id}/executions`),
    );
    await page.getByRole('button', { name: 'Start Execution' }).dblclick();
    const created = await (await postResPromise).json();

    expect(postCalls).toBe(1);
    await expect(page.getByTestId(`execution-card-${created.id}`)).toContainText(customSuite);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
