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
  evaluateRun,
  getOrCreateSharedUser,
  startGenerationAndWait,
  triggerExecutionAndWait,
} from '../helpers/e2e_client.mjs';

const CALC_CODE = 'def add(a: int, b: int) -> int:\n    return a + b\n';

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

test.use({ reducedMotion: 'reduce' });

test.describe('FE-06 Tier 2: Metric State Distinction, 404/500 States & Multi-Execution Isolation @tier2 @fe06', () => {
  let user;

  test.beforeEach(() => {
    test.setTimeout(120_000);
  });

  test.beforeAll(async ({}, testInfo) => {
    testInfo.setTimeout(120_000);
    const tier2SharedUserFile = process.env.E2E_SHARED_USER_FILE
      ? path.join(path.dirname(process.env.E2E_SHARED_USER_FILE), 'e2e_t2_shared_user.json')
      : undefined;
    user = await getOrCreateSharedUser(tier2SharedUserFile);
  });

  test('distinctly renders numeric 0 (0.0% + zero), N/A, FAILED, and TIMEOUT states @tier2 @fe06', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    const project = await createProject(user.accessToken, {
      name: `FE06 T2 MetricStates ${Date.now()}`,
    });
    await configureGroq(user.accessToken, project.id);
    const source = await createSource(user.accessToken, project.id, CALC_CODE);
    const dataset = await createDataset(
      user.accessToken,
      project.id,
      [
        {
          row_number: 2,
          task_id: 'MS-1',
          task_title: 'Add',
          description: 'Sum',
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
    await approvePrompts(user.accessToken, project.id, ['L1', 'L2']);
    const { snapshot } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: `FE06 States Exp ${Date.now()}`,
      sourceId: source.source_id,
      sourceRevision: source.revision,
      functionNames: ['add'],
      datasetId: dataset.dataset_id,
      datasetRevision: dataset.revision,
      selectedRows: [2],
      strategies: ['L1', 'L2'],
    });
    const { runs } = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    const runZero = runs.find((r) => r.strategy === 'L1');
    const runFault = runs.find((r) => r.strategy === 'L2');

    const execZeroAndNA = await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: runZero.id,
      suiteName: 'FE06 Zero and NA',
    });
    const evalZero = await evaluateRun(user.accessToken, project.id, runZero.id, {
      execution_id: execZeroAndNA.id,
    });
    // Mark rubric TRIVIAL so real backend assertion_quality is MEASURED 0.0% while dynamic metrics stay N/A
    const zeroAssertions = evalZero?.assertion_details?.assertions || [];
    if (zeroAssertions.length > 0) {
      await apiRequest(`/projects/${project.id}/evaluations/runs/${runZero.id}/assertion-reviews`, {
        method: 'PUT',
        token: user.accessToken,
        body: {
          reviews: zeroAssertions.map((a) => ({
            assertion_id: a.id,
            rubric_label: 'TRIVIAL',
            notes: 'Zero assertion quality check',
          })),
        },
        expectedStatus: 200,
      });
      await evaluateRun(user.accessToken, project.id, runZero.id, {
        execution_id: execZeroAndNA.id,
      });
    }

    const execTimeoutAndFailed = await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: runFault.id,
      suiteName: 'FE06 Timeout and Failed',
    });
    await evaluateRun(user.accessToken, project.id, runFault.id, {
      execution_id: execTimeoutAndFailed.id,
    });

    // Simulate verified runner coverage=0.0% / TIMEOUT / FAILED in GET response while keeping POST /evaluate anti-spoofed
    await page.route(
      `**/api/v1/projects/${project.id}/evaluations/runs/*`,
      async (route) => {
        if (route.request().method() !== 'GET') {
          await route.continue();
          return;
        }
        const upstream = await route.fetch();
        if (upstream.status() !== 200) {
          await route.fulfill({ response: upstream });
          return;
        }
        const body = await upstream.json();
        const url = route.request().url();
        if (url.includes(runZero.id)) {
          body.metric_records = (body.metric_records || []).map((m) =>
            m.metric_name === 'line_coverage'
              ? { ...m, state: 'MEASURED', numeric_value: 0.0, numerator: 0, denominator: 5, reason: null }
              : m,
          );
          body.coverage_details = {
            ...(body.coverage_details || {}),
            covered_lines: 0,
            total_lines: 5,
            line_coverage: 0.0,
            unavailable_reason: null,
          };
        } else if (url.includes(runFault.id)) {
          body.metric_records = (body.metric_records || []).map((m) => {
            if (m.metric_name === 'line_coverage') {
              return { ...m, state: 'TIMEOUT', numeric_value: null, reason: 'coverage runner timed out' };
            }
            if (m.metric_name === 'mutation_score') {
              return { ...m, state: 'FAILED', numeric_value: null, reason: 'mutation runner failed' };
            }
            return m;
          });
        }
        await fulfillCorsJson(route, 200, body);
      },
    );

    await installAuthToken(page, user.accessToken);
    await gotoExecutionsReady(page, project.id, execZeroAndNA.id);
    await page.getByTestId(`inspect-run-btn-${execZeroAndNA.id}`).click();
    const dialog1 = page.getByRole('dialog');
    await expect(dialog1.getByTestId('metric-line-coverage')).toHaveText('0.0%');
    await expect(dialog1.getByTestId('metric-assertion-quality')).toHaveText('0.0%');
    await expect(dialog1.getByTestId('metric-mutation-score')).toHaveText('N/A');
    await dialog1.getByTestId('tab-quality-evaluation').click();
    await expect(dialog1.getByTestId('coverage-status-pill')).toHaveText('0.0%');
    await expect(dialog1.getByTestId('coverage-visualization-card')).toContainText(/zero/i);
    await expect(dialog1.getByTestId('mutation-status-pill')).toHaveText('N/A');
    await dialog1.getByRole('button', { name: 'Close dialog' }).click();

    // 2. Inspect TIMEOUT + FAILED
    await page.getByTestId(`inspect-run-btn-${execTimeoutAndFailed.id}`).click();
    const dialog2 = page.getByRole('dialog');
    await expect(dialog2.getByTestId('metric-line-coverage')).toHaveText('TIMEOUT');
    await expect(dialog2.getByTestId('metric-mutation-score')).toHaveText('FAILED');
    await dialog2.getByTestId('tab-quality-evaluation').click();
    await expect(dialog2.getByTestId('coverage-status-pill')).toHaveText('TIMEOUT');
    await expect(dialog2.getByTestId('mutation-status-pill')).toHaveText('FAILED');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('distinctly renders not yet evaluated state when evaluation API returns 404 @tier2 @fe06', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page, { allowStatuses: [404] });
    const project = await createProject(user.accessToken, {
      name: `FE06 T2 NotEvaluated ${Date.now()}`,
    });
    await configureGroq(user.accessToken, project.id);
    const source = await createSource(user.accessToken, project.id, CALC_CODE);
    await approvePrompts(user.accessToken, project.id, ['L1']);
    const { snapshot } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: `FE06 Uneval Exp ${Date.now()}`,
      sourceId: source.source_id,
      sourceRevision: source.revision,
      functionNames: ['add'],
      strategies: ['L1'],
    });
    const { runs } = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    const exec = await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: runs[0].id,
      suiteName: 'FE06 Never Evaluated',
    });

    await installAuthToken(page, user.accessToken);
    await gotoExecutionsReady(page, project.id, exec.id);

    const evalResPromise = page.waitForResponse(
      (res) =>
        res.request().method() === 'GET' &&
        res.url().includes(`/api/v1/projects/${project.id}/evaluations/runs/${runs[0].id}`),
    );
    await page.getByTestId(`inspect-run-btn-${exec.id}`).click();
    const evalRes = await evalResPromise;
    expect(evalRes.status()).toBe(404);

    const dialog = page.getByRole('dialog');
    await expect(dialog).toContainText(/not yet evaluated|not been evaluated|no evaluation/i);
    await expect(dialog).not.toContainText(/failed to load|load error|server error|500/i);
    await expect(dialog.getByTestId('metric-line-coverage')).toHaveText('N/A');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('distinctly renders evaluation load error state on HTTP 500 and recovers when retry succeeds @tier2 @fe06', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page, { allowStatuses: [500] });
    const project = await createProject(user.accessToken, {
      name: `FE06 T2 LoadError ${Date.now()}`,
    });
    await configureGroq(user.accessToken, project.id);
    const source = await createSource(user.accessToken, project.id, CALC_CODE);
    await approvePrompts(user.accessToken, project.id, ['L1']);
    const { snapshot } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: `FE06 LoadErr Exp ${Date.now()}`,
      sourceId: source.source_id,
      sourceRevision: source.revision,
      functionNames: ['add'],
      strategies: ['L1'],
    });
    const { runs } = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    const exec = await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: runs[0].id,
      suiteName: 'FE06 Load Error Exec',
    });
    await evaluateRun(user.accessToken, project.id, runs[0].id, {
      execution_id: exec.id,
    });

    let failEval = true;
    await page.route(
      `**/api/v1/projects/${project.id}/evaluations/runs/${runs[0].id}*`,
      async (route) => {
        if (failEval && route.request().method() === 'GET') {
          await fulfillCorsJson(route, 500, { detail: 'Simulated evaluation service outage' });
          return;
        }
        await route.continue();
      },
    );

    await installAuthToken(page, user.accessToken);
    await gotoExecutionsReady(page, project.id, exec.id);

    await page.getByTestId(`inspect-run-btn-${exec.id}`).click();
    const dialog = page.getByRole('dialog');
    const errorBanner = dialog.getByTestId('evaluation-load-error');
    await expect(errorBanner).toBeVisible();
    await expect(errorBanner).toContainText('Failed to load evaluation results');
    await expect(errorBanner).toContainText('Simulated evaluation service outage');
    await expect(dialog.getByTestId('evaluation-not-evaluated')).toHaveCount(0);
    await expect(dialog).not.toContainText(/not yet evaluated/i);

    failEval = false;
    await dialog.getByTestId('retry-evaluation-btn').click();
    await expect(errorBanner).toHaveCount(0);
    await expect(dialog.getByTestId('metric-syntax-validity')).toHaveText('100.0%');
    await expect(dialog.getByTestId('metric-line-coverage')).toHaveText('N/A');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('renders multi-execution ambiguity warning when >1 execution shares generation_run_id and evaluation_scope is run @tier2 @fe06', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    const project = await createProject(user.accessToken, {
      name: `FE06 T2 Ambiguity ${Date.now()}`,
    });
    await configureGroq(user.accessToken, project.id);
    const source = await createSource(user.accessToken, project.id, CALC_CODE);
    await approvePrompts(user.accessToken, project.id, ['L1']);
    const { snapshot } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: `FE06 Ambiguity Exp ${Date.now()}`,
      sourceId: source.source_id,
      sourceRevision: source.revision,
      functionNames: ['add'],
      strategies: ['L1'],
    });
    const { runs } = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    const run = runs[0];

    const execA = await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: run.id,
      suiteName: 'FE06 Sibling Exec A',
    });
    await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: run.id,
      suiteName: 'FE06 Sibling Exec B',
    });

    // Run-scoped evaluation without execution_id -> backend stores evaluation_scope: "run"
    await evaluateRun(user.accessToken, project.id, run.id, {});

    // Forward execution-scoped GET without ?execution_id so UI receives the real run-scoped payload and renders ambiguity warning
    await page.route(
      `**/api/v1/projects/${project.id}/evaluations/runs/${run.id}*`,
      async (route) => {
        if (route.request().method() === 'GET' && route.request().url().includes('execution_id=')) {
          const cleanUrl = route.request().url().split('?')[0];
          const upstream = await route.fetch({ url: cleanUrl });
          await route.fulfill({ response: upstream });
          return;
        }
        await route.continue();
      },
    );

    await installAuthToken(page, user.accessToken);
    await gotoExecutionsReady(page, project.id, execA.id);

    await page.getByTestId(`inspect-run-btn-${execA.id}`).click();
    const dialog = page.getByRole('dialog');
    const ambiguityWarning = dialog.getByTestId('evaluation-ambiguity-warning');
    await expect(ambiguityWarning).toBeVisible();
    await expect(ambiguityWarning).toContainText(/Shared run-level evaluation/i);
    await expect(ambiguityWarning).toContainText(/2 executions share generation run/i);
    await expect(dialog.getByTestId('evaluation-execution-scoped')).toHaveCount(0);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('isolates execution-scoped evaluations so second unevaluated execution (404) never shows first execution scores @tier2 @fe06', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page, { allowStatuses: [404] });
    const project = await createProject(user.accessToken, {
      name: `FE06 T2 Isolation ${Date.now()}`,
    });
    await configureGroq(user.accessToken, project.id);
    const source = await createSource(user.accessToken, project.id, CALC_CODE);
    await approvePrompts(user.accessToken, project.id, ['L1']);
    const { snapshot } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: `FE06 Isolation Exp ${Date.now()}`,
      sourceId: source.source_id,
      sourceRevision: source.revision,
      functionNames: ['add'],
      strategies: ['L1'],
    });
    const { runs } = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    const run = runs[0];

    const execA = await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: run.id,
      suiteName: 'FE06 Scoped Exec A',
    });
    const execB = await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: run.id,
      suiteName: 'FE06 Unscoped Exec B',
    });

    await evaluateRun(user.accessToken, project.id, run.id, {
      execution_id: execA.id,
    });

    await installAuthToken(page, user.accessToken);
    await gotoExecutionsReady(page, project.id, execA.id);

    // Open execA -> 100.0% syntax validity and scoped badge (no ambiguity warning)
    await page.getByTestId(`inspect-run-btn-${execA.id}`).click();
    const dialogA = page.getByRole('dialog');
    await expect(dialogA.getByTestId('metric-syntax-validity')).toHaveText('100.0%');
    await expect(dialogA.getByTestId('evaluation-ambiguity-warning')).toHaveCount(0);
    await expect(dialogA.getByTestId('evaluation-execution-scoped')).toBeVisible();
    await dialogA.getByRole('button', { name: 'Close dialog' }).click();

    // Open execB -> 404 from ?execution_id=execB.id -> must NOT display 50.0%
    const scopedEvalResPromise = page.waitForResponse(
      (res) =>
        res.request().method() === 'GET' &&
        res
          .url()
          .includes(`/api/v1/projects/${project.id}/evaluations/runs/${run.id}`) &&
        res.url().includes(`execution_id=${execB.id}`),
    );
    await page.getByTestId(`inspect-run-btn-${execB.id}`).click();
    const scopedRes = await scopedEvalResPromise;
    expect(scopedRes.status()).toBe(404);

    const dialogB = page.getByRole('dialog');
    await expect(dialogB.getByTestId('metric-line-coverage')).toHaveText('N/A');
    await expect(dialogB).toContainText(/not yet evaluated|no evaluation/i);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
