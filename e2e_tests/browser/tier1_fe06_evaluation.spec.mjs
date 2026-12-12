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
  getOrCreateSharedUser,
  startGenerationAndWait,
  triggerExecutionAndWait,
} from '../helpers/e2e_client.mjs';

const CALC_CODE = 'def add(a: int, b: int) -> int:\n    return a + b\n';
const HARDCODED_EMPTY_SHA256 =
  'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855';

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

async function gotoExecutionsReady(page, projectId, executionId) {
  const url = `/projects/${projectId}/executions`;
  const btn = page.getByTestId(`inspect-run-btn-${executionId}`);
  try {
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 45_000 });
  } catch (err) {
    if (page.isClosed()) throw err;
    await page.waitForTimeout(300);
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 45_000 });
  }
  await expect(btn).toBeVisible({ timeout: 45_000 });
}

async function listAssertionReviewsApi(token, projectId, runId) {
  const { data } = await apiRequest(
    `/projects/${projectId}/evaluations/runs/${runId}/assertion-reviews`,
    { token, expectedStatus: 200 },
  );
  return data;
}

test.use({ reducedMotion: 'reduce' });

test.describe('FE-06 Tier 1: Evaluation API Metrics, Real Provenance, Assertion Reviews & Detail Tabs @tier1 @fe06', () => {
  test.beforeEach(() => {
    test.setTimeout(120_000);
  });

  let user;
  let project;
  let snapshot;
  let run;
  let execution;

  test.beforeAll(async ({}, testInfo) => {
    testInfo.setTimeout(120_000);
    user = await getOrCreateSharedUser();
    project = await createProject(user.accessToken, {
      name: `FE06 T1 Project ${Date.now()}`,
      description: 'Seeded for FE-06 Tier 1 evaluation UI checks',
    });
    await configureGroq(user.accessToken, project.id);
    const source = await createSource(user.accessToken, project.id, CALC_CODE);
    const dataset = await createDataset(
      user.accessToken,
      project.id,
      [
        {
          row_number: 2,
          task_id: 'FE06-1',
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
      name: `FE06 T1 Exp ${Date.now()}`,
      sourceId: source.source_id,
      sourceRevision: source.revision,
      functionNames: ['add'],
      datasetId: dataset.dataset_id,
      datasetRevision: dataset.revision,
      selectedRows: [2],
      strategies: ['L1'],
    });
    snapshot = exp.snapshot;
    const gen = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    run = gen.runs[0];
    execution = await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: run.id,
      suiteName: 'FE06 T1 Evaluated Execution',
    });

    await evaluateRun(user.accessToken, project.id, run.id, {
      execution_id: execution.id,
      coverage_trace: {
        covered_lines: 4,
        total_lines: 5,
        covered_ranges: ['1-4'],
        missed_ranges: ['5'],
        runner_status: 'COMPLETED',
        verified: true,
      },
      mutation_report: {
        runner_status: 'COMPLETED',
        mutants: [
          {
            id: 'mut-1',
            operator: 'AOR',
            line: 2,
            original: 'a + b',
            mutated: 'a - b',
            status: 'KILLED',
            killed_by: 'test_add_positive',
          },
          {
            id: 'mut-2',
            operator: 'AOR',
            line: 2,
            original: 'a + b',
            mutated: 'a * b',
            status: 'KILLED',
            killed_by: 'test_add_positive',
          },
          {
            id: 'mut-3',
            operator: 'ROR',
            line: 2,
            original: 'a + b',
            mutated: 'a + 1',
            status: 'KILLED',
            killed_by: 'test_add_zero',
          },
          {
            id: 'mut-4',
            operator: 'SDL',
            line: 2,
            original: 'a + b',
            mutated: 'a + b + 0',
            status: 'SURVIVED',
            killed_by: null,
          },
        ],
      },
    });
  });

  test('opening ExecutionDetailModal fetches getExecution and GET /evaluations/runs/{run_id} @tier1 @fe06', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await installAuthToken(page, user.accessToken);
    await gotoExecutionsReady(page, project.id, execution.id);

    const execDetailPromise = page.waitForRequest(
      (req) =>
        req.method() === 'GET' &&
        req.url().endsWith(`/api/v1/projects/${project.id}/executions/${execution.id}`),
    );
    const evalPromise = page.waitForRequest(
      (req) =>
        req.method() === 'GET' &&
        req.url().includes(`/api/v1/projects/${project.id}/evaluations/runs/${run.id}`),
    );

    await page.getByTestId(`inspect-run-btn-${execution.id}`).click();
    const dialog = page.getByRole('dialog');
    await expect(dialog.locator('#execution-detail-title')).toHaveText(execution.suite_name);

    const execReq = await execDetailPromise;
    const evalReq = await evalPromise;
    expect(execReq.url()).toContain(execution.id);
    expect(evalReq.url()).toContain(run.id);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('renders Coverage, Mutation Score, Assertion Quality, and Validity metrics from Evaluation API @tier1 @fe06', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await installAuthToken(page, user.accessToken);
    await gotoExecutionsReady(page, project.id, execution.id);

    await page.getByTestId(`inspect-run-btn-${execution.id}`).click();
    const dialog = page.getByRole('dialog');
    await expect(dialog.locator('#execution-detail-title')).toHaveText(execution.suite_name);

    await expect(dialog.getByTestId('metric-line-coverage')).toHaveText('80.0%');
    await expect(dialog.getByTestId('metric-mutation-score')).toHaveText('75.0%');
    await expect(dialog.getByTestId('metric-assertion-quality')).not.toHaveText('N/A');
    await expect(dialog.getByTestId('metric-assertion-quality')).toContainText(/%$/);
    await expect(dialog.getByTestId('metric-validity')).toContainText(/PASSED|100\.0%/i);

    await dialog.getByTestId('tab-quality-evaluation').click();
    await expect(dialog.getByTestId('coverage-status-pill')).toHaveText('80.0%');
    await expect(dialog.getByTestId('mutation-status-pill')).toHaveText('75.0%');
    await expect(dialog.getByTestId('assertion-status-pill')).toContainText(/%$/);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('ProvenanceAuditCard renders real source/snapshot hashes without hardcoded fallbacks @tier1 @fe06', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await installAuthToken(page, user.accessToken);
    await gotoExecutionsReady(page, project.id, execution.id);

    await page.getByTestId(`inspect-run-btn-${execution.id}`).click();
    const provenanceCard = page.getByTestId('provenance-audit-card');
    await expect(provenanceCard).toBeVisible();

    await expect(provenanceCard).not.toContainText(HARDCODED_EMPTY_SHA256);
    await expect(provenanceCard).not.toContainText('snap-202611-001');
    await expect(provenanceCard).not.toContainText('HumanEval Benchmarks');
    await expect(provenanceCard).toContainText(snapshot.source_sha256.slice(0, 12));

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('AssertionQualityCard loads and persists assertion reviews via GET/PUT assertion-reviews @tier1 @fe06', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await installAuthToken(page, user.accessToken);
    await gotoExecutionsReady(page, project.id, execution.id);

    const getReviewsPromise = page.waitForRequest(
      (req) =>
        req.method() === 'GET' &&
        req
          .url()
          .includes(`/api/v1/projects/${project.id}/evaluations/runs/${run.id}/assertion-reviews`),
    );

    await page.getByTestId(`inspect-run-btn-${execution.id}`).click();
    await page.getByTestId('tab-quality-evaluation').click();
    const assertionCard = page.getByTestId('assertion-quality-card');
    await expect(assertionCard).toBeVisible();
    await getReviewsPromise;

    await expect(assertionCard).toContainText('test_add_positive');
    const reviewNote = `FE06 verified assertion review ${Date.now()}`;
    const rubricSelect = assertionCard
      .locator('[data-testid^="review-rubric-"]')
      .or(assertionCard.getByLabel(/rubric/i))
      .first();
    await expect(rubricSelect).toBeVisible();
    await rubricSelect.selectOption('EFFECTIVE');

    const reviewInput = assertionCard
      .locator('[data-testid^="review-notes-"]')
      .or(assertionCard.getByLabel(/review note|comment/i))
      .or(assertionCard.getByPlaceholder(/review|note|comment/i))
      .first();
    await expect(reviewInput).toBeVisible();
    await reviewInput.fill(reviewNote);

    const putReviewPromise = page.waitForResponse(
      (res) =>
        res.request().method() === 'PUT' &&
        res
          .url()
          .includes(`/api/v1/projects/${project.id}/evaluations/runs/${run.id}/assertion-reviews`),
    );
    const saveBtn = assertionCard
      .locator('[data-testid^="save-review-btn-"]')
      .or(assertionCard.getByRole('button', { name: /^save( review)?$/i }))
      .first();
    await saveBtn.click();
    const putRes = await putReviewPromise;
    expect(putRes.status()).toBe(200);

    const persistedBody = await listAssertionReviewsApi(user.accessToken, project.id, run.id);
    const persistedList = Array.isArray(persistedBody)
      ? persistedBody
      : persistedBody.reviews || [];
    expect(persistedList.some((r) => r.notes === reviewNote)).toBe(true);

    // Close and reopen modal to confirm persisted review reloads from GET assertion-reviews
    await page.getByRole('button', { name: 'Close dialog' }).click();
    await page.getByTestId(`inspect-run-btn-${execution.id}`).click();
    await page.getByTestId('tab-quality-evaluation').click();
    const reloadedCard = page.getByTestId('assertion-quality-card');
    await expect(
      reloadedCard.locator('[data-testid^="review-notes-"]').first(),
    ).toHaveValue(reviewNote);
    await expect(
      reloadedCard.locator('[data-testid^="review-rubric-"]').first(),
    ).toHaveValue('EFFECTIVE');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('all 4 ExecutionDetailModal tabs render evaluated details cleanly without errors @tier1 @fe06', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await installAuthToken(page, user.accessToken);
    await gotoExecutionsReady(page, project.id, execution.id);

    await page.getByTestId(`inspect-run-btn-${execution.id}`).click();
    await expect(page.getByTestId('tab-all-overview')).toBeVisible();
    await expect(page.getByTestId('quality-evaluation-view')).toBeVisible();

    await page.getByTestId('tab-quality-evaluation').click();
    await expect(page.getByTestId('coverage-visualization-card')).toBeVisible();
    await expect(page.getByTestId('mutation-visualization-card')).toBeVisible();
    await expect(page.getByTestId('assertion-quality-card')).toBeVisible();

    await page.getByTestId('tab-test-cases').click();
    await expect(page.getByTestId('quality-evaluation-view')).toBeHidden();
    await expect(page.getByRole('dialog')).toContainText(/Executed Test Cases/i);
    await expect(page.getByRole('dialog')).toContainText(/No individual test cases recorded|test_add/i);

    await page.getByTestId('tab-safe-logs').click();
    await expect(page.getByRole('dialog')).toContainText(/Sandbox Execution Logs/i);
    await expect(page.getByRole('dialog')).toContainText(/Sanitized Output/i);

    await page.getByTestId('tab-all-overview').click();
    await expect(page.getByTestId('provenance-audit-card')).toBeVisible();

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
