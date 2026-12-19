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
  DEFAULT_USER_TEMPLATE,
  evaluateRun,
  getOrCreateSharedUser,
  parseCsv,
  readDownloadText,
  startGenerationAndWait,
} from '../helpers/e2e_client.mjs';

const CALC_V1 = 'def add(a: int, b: int) -> int:\n    return a + b\n';
const CALC_V2 = 'def add(a: int, b: int) -> int:\n    return (a + b) + 0\n';

const APPENDIX_D_METRICS = [
  'structural_validity', 'syntax_validity', 'pytest_collection', 'runtime_pass_rate',
  'line_coverage', 'branch_coverage', 'mutation_score', 'assertion_quality',
  'execution_duration', 'generation_success_rate',
];

function expectResultsHeaders(headers) {
  expect(headers).toHaveLength(137);
  expect(headers).toEqual(expect.arrayContaining([
    ...APPENDIX_D_METRICS, 'seed_omission_reason', 'timeout_seconds', 'oracle_is_ground_truth',
  ]));
}

function defaultAddRow(overrides = {}) {
  return {
    row_number: 2,
    task_id: 'REP-T2-1',
    task_title: 'Add integers',
    description: 'Basic sum',
    function_name: 'add',
    input_data: '{"a": 2, "b": 3}',
    expected_output: '5',
    ...overrides,
  };
}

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

async function gotoResultsReady(page, url) {
  const root = page.getByTestId('results-dashboard-page');
  try {
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 45_000 });
  } catch (err) {
    if (page.isClosed()) throw err;
    await page.waitForTimeout(300);
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 45_000 });
  }
  await expect(root).toBeVisible({ timeout: 45_000 });
}

function waitForStrategySummaryResponse(page, projectId) {
  return page.waitForResponse(
    (res) =>
      res.request().method() === 'GET' &&
      res.url().includes(`/api/v1/projects/${projectId}/reports/strategy-summary`),
  );
}

function waitForResultsResponse(page, projectId) {
  return page.waitForResponse(
    (res) =>
      res.request().method() === 'GET' &&
      res.url().includes(`/api/v1/projects/${projectId}/reports/results`),
  );
}

test.use({ reducedMotion: 'reduce' });

test.describe('FE-02 & FE-03 Tier 2: Provenance Edge Cases, Missing Evidence, CSV Quoting & Reset Boundaries @tier2', () => {
  let user;
  let fe03Proj;
  let fe03Runs;

  test.beforeEach(() => {
    test.setTimeout(120_000);
  });

  test.beforeAll(async ({}, testInfo) => {
    testInfo.setTimeout(240_000);
    const tier2SharedUserFile = process.env.E2E_SHARED_USER_FILE
      ? path.join(path.dirname(process.env.E2E_SHARED_USER_FILE), 'e2e_t2_shared_user.json')
      : undefined;
    user = await getOrCreateSharedUser(tier2SharedUserFile);

    // Shared live-seeded FE-03 project (read-only across FE-03 filtering/export/reset tests)
    fe03Proj = await createProject(user.accessToken, {
      name: `FE03 T2 Shared ${Date.now()}`,
      description: 'Live-seeded multi-model L1/L2/L3 project for FE-03 Tier 2 tests',
    });
    await configureGroq(user.accessToken, fe03Proj.id);
    const src = await createSource(user.accessToken, fe03Proj.id, CALC_V1);
    const ds = await createDataset(user.accessToken, fe03Proj.id, [defaultAddRow()], {
      selectRows: [2],
      referenceSourceId: src.source_id,
      referenceRevision: src.revision,
    });
    await approvePrompts(user.accessToken, fe03Proj.id, ['L1', 'L2', 'L3']);

    const expA = await createExperimentAndFreeze(user.accessToken, fe03Proj.id, {
      name: `FE03 T2 70b ${Date.now()}`,
      sourceId: src.source_id,
      sourceRevision: src.revision,
      functionNames: ['add'],
      datasetId: ds.dataset_id,
      datasetRevision: ds.revision,
      selectedRows: [2],
      models: [{ provider: 'groq', model: 'llama-3.3-70b-versatile' }],
      strategies: ['L1', 'L2'],
    });
    const genA = await startGenerationAndWait(user.accessToken, fe03Proj.id, expA.snapshot.id);
    for (const run of genA.runs) {
      await evaluateRun(user.accessToken, fe03Proj.id, run.id, {});
    }

    const expB = await createExperimentAndFreeze(user.accessToken, fe03Proj.id, {
      name: `FE03 T2 8b ${Date.now()}`,
      sourceId: src.source_id,
      sourceRevision: src.revision,
      functionNames: ['add'],
      datasetId: ds.dataset_id,
      datasetRevision: ds.revision,
      selectedRows: [2],
      models: [{ provider: 'groq', model: 'llama-3.1-8b-instant' }],
      strategies: ['L3'],
    });
    const genB = await startGenerationAndWait(user.accessToken, fe03Proj.id, expB.snapshot.id);
    await evaluateRun(user.accessToken, fe03Proj.id, genB.runs[0].id, {});

    fe03Runs = {
      L1: genA.runs.find((r) => r.strategy === 'L1'),
      L2: genA.runs.find((r) => r.strategy === 'L2'),
      L3: genB.runs[0],
    };
  });

  // ---------------------------------------------------------------------------
  // FE-02 Tier 2 (>= 5 tests)
  // ---------------------------------------------------------------------------

  test('detects same dataset display name with different dataset_sha256 as non-matching @tier2 @fe02', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    const p1 = await createProject(user.accessToken, {
      name: `FE02 T2 SameDsName ${Date.now()}`,
    });
    await configureGroq(user.accessToken, p1.id);
    const src = await createSource(user.accessToken, p1.id, CALC_V1);
    await approvePrompts(user.accessToken, p1.id, ['L1', 'L2']);

    // Two distinct datasets both at revision=1 emit identical dataset_name ('dataset_rev_1.csv')
    const dsA = await createDataset(
      user.accessToken,
      p1.id,
      [defaultAddRow({ expected_output: '5' })],
      { selectRows: [2], referenceSourceId: src.source_id, referenceRevision: src.revision },
    );
    const dsB = await createDataset(
      user.accessToken,
      p1.id,
      [defaultAddRow({ expected_output: '99' })],
      { selectRows: [2], referenceSourceId: src.source_id, referenceRevision: src.revision },
    );
    expect(dsA.revision).toBe(dsB.revision);
    expect(dsA.sha256).not.toBe(dsB.sha256);

    const exp1 = await createExperimentAndFreeze(user.accessToken, p1.id, {
      name: `FE02 DsA ${Date.now()}`,
      sourceId: src.source_id,
      sourceRevision: src.revision,
      functionNames: ['add'],
      datasetId: dsA.dataset_id,
      datasetRevision: dsA.revision,
      selectedRows: [2],
      strategies: ['L1'],
    });
    const exp2 = await createExperimentAndFreeze(user.accessToken, p1.id, {
      name: `FE02 DsB ${Date.now()}`,
      sourceId: src.source_id,
      sourceRevision: src.revision,
      functionNames: ['add'],
      datasetId: dsB.dataset_id,
      datasetRevision: dsB.revision,
      selectedRows: [2],
      strategies: ['L2'],
    });

    const gen1 = await startGenerationAndWait(user.accessToken, p1.id, exp1.snapshot.id);
    const gen2 = await startGenerationAndWait(user.accessToken, p1.id, exp2.snapshot.id);
    for (const run of [...gen1.runs, ...gen2.runs]) {
      await evaluateRun(user.accessToken, p1.id, run.id, {});
    }

    await installAuthToken(page, user.accessToken);
    const resultsPromise = waitForResultsResponse(page, p1.id);
    await gotoResultsReady(page, `/projects/${p1.id}/results`);
    const resultsRes = await resultsPromise;
    expect(resultsRes.status()).toBe(200);
    const resultsPayload = await resultsRes.json();
    expect(resultsPayload.runs).toHaveLength(2);
    expect(new Set(resultsPayload.runs.map((r) => r.dataset_name))).toEqual(
      new Set([`dataset_rev_${dsA.revision}.csv`]),
    );
    expect(new Set(resultsPayload.runs.map((r) => r.dataset_sha256)).size).toBe(2);

    const summaryPromise = waitForStrategySummaryResponse(page, p1.id);
    await page.getByTestId('tab-comparison-btn').click();
    const summaryRes = await summaryPromise;
    expect(summaryRes.status()).toBe(200);
    const summary = await summaryRes.json();
    expect(summary.groups[0].status).toBe('INCOMPARABLE');
    expect(summary.provenance_conditions).toHaveLength(2);
    expect(new Set(summary.provenance_conditions.map((c) => c.dataset_revision))).toEqual(
      new Set([dsA.revision]),
    );
    expect(new Set(summary.provenance_conditions.map((c) => c.dataset_sha256)).size).toBe(2);
    expect(new Set(summary.provenance_conditions.map((c) => c.source_sha256)).size).toBe(1);

    const badge = page.getByTestId('comparability-status');
    await expect(badge).toBeVisible();
    await expect(badge).not.toHaveText('COMPARABLE');
    await expect(badge).toHaveText('INCOMPARABLE');

    await expect(page.getByTestId('comparability-reasons')).toContainText(
      /2 different measurement conditions/i,
    );
    await expect(page.getByTestId('strategy-chart-withheld')).toContainText('INCOMPARABLE');
    await expect(page.getByTestId('summary-cell-value').first()).toHaveText('Not pooled');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('detects different source_sha256 hashes as non-matching @tier2 @fe02', async ({ page }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    const p2 = await createProject(user.accessToken, {
      name: `FE02 T2 SrcDiff ${Date.now()}`,
    });
    await configureGroq(user.accessToken, p2.id);
    const srcV1 = await createSource(user.accessToken, p2.id, CALC_V1);
    const ds = await createDataset(user.accessToken, p2.id, [defaultAddRow()], {
      selectRows: [2],
      referenceSourceId: srcV1.source_id,
      referenceRevision: 1,
    });
    await approvePrompts(user.accessToken, p2.id, ['L1', 'L2']);

    const exp1 = await createExperimentAndFreeze(user.accessToken, p2.id, {
      name: `FE02 SrcV1 ${Date.now()}`,
      sourceId: srcV1.source_id,
      sourceRevision: 1,
      functionNames: ['add'],
      datasetId: ds.dataset_id,
      datasetRevision: ds.revision,
      selectedRows: [2],
      strategies: ['L1'],
    });
    const gen1 = await startGenerationAndWait(user.accessToken, p2.id, exp1.snapshot.id);

    const srcV2 = await createSourceVersion(user.accessToken, p2.id, srcV1.source_id, CALC_V2);
    expect(srcV2.sha256).not.toBe(srcV1.sha256);

    const exp2 = await createExperimentAndFreeze(user.accessToken, p2.id, {
      name: `FE02 SrcV2 ${Date.now()}`,
      sourceId: srcV1.source_id,
      sourceRevision: 2,
      functionNames: ['add'],
      datasetId: ds.dataset_id,
      datasetRevision: ds.revision,
      selectedRows: [2],
      strategies: ['L2'],
    });
    const gen2 = await startGenerationAndWait(user.accessToken, p2.id, exp2.snapshot.id);
    for (const run of [...gen1.runs, ...gen2.runs]) {
      await evaluateRun(user.accessToken, p2.id, run.id, {});
    }

    await installAuthToken(page, user.accessToken);
    const summaryPromise = waitForStrategySummaryResponse(page, p2.id);
    await gotoResultsReady(page, `/projects/${p2.id}/results?tab=comparison`);
    const summaryRes = await summaryPromise;
    expect(summaryRes.status()).toBe(200);
    const summary = await summaryRes.json();
    expect(summary.groups[0].status).toBe('INCOMPARABLE');
    expect(new Set(summary.provenance_conditions.map((c) => c.source_sha256)).size).toBe(2);

    const badge = page.getByTestId('comparability-status');
    await expect(badge).not.toHaveText('COMPARABLE');
    await expect(badge).toHaveText('INCOMPARABLE');

    await expect(page.getByTestId('comparability-reasons')).toContainText(
      /2 different measurement conditions/i,
    );
    await expect(page.getByTestId('strategy-chart-withheld')).toContainText('INCOMPARABLE');
    await expect(page.getByTestId('summary-cell-value').first()).toHaveText('Not pooled');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('detects differing frozen_parameters and condition_key as non-matching @tier2 @fe02', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    const p3 = await createProject(user.accessToken, {
      name: `FE02 T2 ParamDiff ${Date.now()}`,
    });
    await configureGroq(user.accessToken, p3.id);
    const src = await createSource(user.accessToken, p3.id, CALC_V1);
    const ds = await createDataset(user.accessToken, p3.id, [defaultAddRow()], {
      selectRows: [2],
      referenceSourceId: src.source_id,
      referenceRevision: 1,
    });
    await approvePrompts(user.accessToken, p3.id, ['L1', 'L2']);

    const exp1 = await createExperimentAndFreeze(user.accessToken, p3.id, {
      name: `FE02 ParamsA ${Date.now()}`,
      sourceId: src.source_id,
      sourceRevision: 1,
      functionNames: ['add'],
      datasetId: ds.dataset_id,
      datasetRevision: ds.revision,
      selectedRows: [2],
      strategies: ['L1'],
      parameters: { temperature: 0.0, max_tokens: 512, top_p: 1.0, timeout_seconds: 10.0 },
    });
    const exp2 = await createExperimentAndFreeze(user.accessToken, p3.id, {
      name: `FE02 ParamsB ${Date.now()}`,
      sourceId: src.source_id,
      sourceRevision: 1,
      functionNames: ['add'],
      datasetId: ds.dataset_id,
      datasetRevision: ds.revision,
      selectedRows: [2],
      strategies: ['L2'],
      parameters: { temperature: 0.8, max_tokens: 1024, top_p: 0.9, timeout_seconds: 15.0 },
    });

    const gen1 = await startGenerationAndWait(user.accessToken, p3.id, exp1.snapshot.id);
    const gen2 = await startGenerationAndWait(user.accessToken, p3.id, exp2.snapshot.id);
    for (const run of [...gen1.runs, ...gen2.runs]) {
      await evaluateRun(user.accessToken, p3.id, run.id, {});
    }

    await installAuthToken(page, user.accessToken);
    const summaryPromise = waitForStrategySummaryResponse(page, p3.id);
    await gotoResultsReady(page, `/projects/${p3.id}/results?tab=comparison`);
    const summaryRes = await summaryPromise;
    expect(summaryRes.status()).toBe(200);
    const summary = await summaryRes.json();
    expect(summary.groups[0].status).toBe('INCOMPARABLE');
    const conds = summary.provenance_conditions;
    expect(conds).toHaveLength(2);
    expect(new Set(conds.map((c) => c.condition_key)).size).toBe(2);
    expect(new Set(conds.map((c) => c.source_sha256)).size).toBe(1);
    expect(new Set(conds.map((c) => c.dataset_sha256)).size).toBe(1);
    expect(conds[0].frozen_parameters).not.toEqual(conds[1].frozen_parameters);
    expect(new Set(conds.map((c) => c.frozen_parameters?.temperature))).toEqual(new Set([0.0, 0.8]));
    expect(new Set(conds.map((c) => c.frozen_parameters?.max_tokens))).toEqual(new Set([512, 1024]));

    const badge = page.getByTestId('comparability-status');
    await expect(badge).toBeVisible();
    await expect(badge).not.toHaveText('COMPARABLE');
    await expect(badge).toHaveText('INCOMPARABLE');

    await expect(page.getByTestId('comparability-reasons')).toContainText(
      /2 different measurement conditions/i,
    );
    await expect(page.getByTestId('strategy-chart-withheld')).toContainText('INCOMPARABLE');
    await expect(page.getByTestId('summary-cell-value').first()).toHaveText('Not pooled');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('missing provenance fields report INSUFFICIENT_EVIDENCE and never COMPATIBLE or PASS @tier2 @fe02', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    const p4 = await createProject(user.accessToken, {
      name: `FE02 T2 MissingDs ${Date.now()}`,
    });
    await configureGroq(user.accessToken, p4.id);
    const src = await createSource(user.accessToken, p4.id, CALC_V1);
    await approvePrompts(user.accessToken, p4.id, ['L1', 'L2']);

    const exp = await createExperimentAndFreeze(user.accessToken, p4.id, {
      name: `FE02 NoDs ${Date.now()}`,
      sourceId: src.source_id,
      sourceRevision: 1,
      functionNames: ['add'],
      datasetId: null,
      strategies: ['L1', 'L2'],
    });
    const gen = await startGenerationAndWait(user.accessToken, p4.id, exp.snapshot.id);
    for (const run of gen.runs) {
      await evaluateRun(user.accessToken, p4.id, run.id, {});
    }

    await installAuthToken(page, user.accessToken);
    const summaryPromise = waitForStrategySummaryResponse(page, p4.id);
    await gotoResultsReady(page, `/projects/${p4.id}/results?tab=comparison`);
    const summaryRes = await summaryPromise;
    expect(summaryRes.status()).toBe(200);
    const summary = await summaryRes.json();
    expect(summary.missing_provenance_fields).toContain('dataset_sha256');
    expect(summary.groups[0].status).toBe('INSUFFICIENT_EVIDENCE');

    const badge = page.getByTestId('comparability-status');
    await expect(badge).toBeVisible();
    await expect(badge).toHaveText('INSUFFICIENT_EVIDENCE');
    await expect(badge).not.toHaveText('COMPARABLE');

    await expect(page.getByTestId('comparability-reasons')).toContainText(
      'Missing provenance fields (dataset_sha256)',
    );
    await expect(page.getByTestId('strategy-chart-withheld')).toContainText(
      'INSUFFICIENT_EVIDENCE',
    );

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('single-run comparison boundary never reports COMPATIBLE and preserves 0, N/A, FAILED, TIMEOUT in Matrix @tier2 @fe02', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    const p5 = await createProject(user.accessToken, {
      name: `FE02 T2 States ${Date.now()}`,
    });
    await configureGroq(user.accessToken, p5.id);
    const src = await createSource(user.accessToken, p5.id, CALC_V1);
    const ds = await createDataset(user.accessToken, p5.id, [defaultAddRow()], {
      selectRows: [2],
      referenceSourceId: src.source_id,
      referenceRevision: 1,
    });

    // [MOCK:SYNTAX_ERROR] yields real MEASURED 0.0% syntax_validity & 0.0% generation_success_rate alongside N/A sandbox metrics
    await approvePrompts(user.accessToken, p5.id, ['L1'], {
      userTemplate: `${DEFAULT_USER_TEMPLATE}\n[MOCK:SYNTAX_ERROR]\n`,
    });
    await approvePrompts(user.accessToken, p5.id, ['L2']);

    const expSingle = await createExperimentAndFreeze(user.accessToken, p5.id, {
      name: `FE02 SingleL1 ${Date.now()}`,
      sourceId: src.source_id,
      sourceRevision: 1,
      functionNames: ['add'],
      datasetId: ds.dataset_id,
      datasetRevision: ds.revision,
      selectedRows: [2],
      strategies: ['L1'],
    });
    const genSingle = await startGenerationAndWait(user.accessToken, p5.id, expSingle.snapshot.id);
    await evaluateRun(user.accessToken, p5.id, genSingle.runs[0].id, {});

    const expStates = await createExperimentAndFreeze(user.accessToken, p5.id, {
      name: `FE02 StatesL2 ${Date.now()}`,
      sourceId: src.source_id,
      sourceRevision: 1,
      functionNames: ['add'],
      datasetId: ds.dataset_id,
      datasetRevision: ds.revision,
      selectedRows: [2],
      strategies: ['L2'],
    });
    const genStates = await startGenerationAndWait(user.accessToken, p5.id, expStates.snapshot.id);
    await evaluateRun(user.accessToken, p5.id, genStates.runs[0].id, {});

    // Overlay FAILED + TIMEOUT on L2 GET reporting views while keeping POST /evaluate anti-spoofed
    await page.route(`**/api/v1/projects/${p5.id}/reports/**`, async (route) => {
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
        body.runs = (body.runs || []).map((r) =>
          (r.id || r.run_id) === genStates.runs[0].id
            ? {
                ...r,
                line_coverage: 'FAILED',
                mutation_score: 'TIMEOUT',
                metrics: {
                  ...(r.metrics || {}),
                  coverage: 'FAILED',
                  line_coverage: 'FAILED',
                  mutation_score: 'TIMEOUT',
                },
              }
            : r,
        );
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
              st.metrics = (st.metrics || []).map((m) => {
                if (m.metric === 'line_coverage') {
                  return { ...m, valid_samples: 0, mean: null, pooled_value: null, excluded: { FAILED: 1 } };
                }
                if (m.metric === 'mutation_score') {
                  return { ...m, valid_samples: 0, mean: null, pooled_value: null, excluded: { TIMEOUT: 1 } };
                }
                return m;
              });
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

    await installAuthToken(page, user.accessToken);

    // 5a: Single-run experiment view never reports COMPATIBLE / COMPARABLE
    await gotoResultsReady(
      page,
      `/projects/${p5.id}/results?experiment=${expSingle.experiment.id}&tab=comparison`,
    );
    const badge = page.getByTestId('comparability-status');
    await expect(badge).toHaveText('INSUFFICIENT_EVIDENCE');
    await expect(badge).not.toContainText(/COMPATIBLE|^COMPARABLE$/i);
    await expect(page.getByTestId('comparability-reasons')).toContainText(
      /Fewer than two strategies/i,
    );

    // 10 Appendix D columns: 0=structural_validity(100.0%), 1=syntax_validity(0.0%), 4=line_coverage(N/A), 9=generation_success_rate(0.0%)
    const singleL1Cells = page.getByTestId('strategy-row-L1').getByTestId('summary-cell-value');
    await expect(singleL1Cells).toHaveCount(10);
    await expect(singleL1Cells.nth(1)).toHaveText('0.0%');
    await expect(singleL1Cells.nth(4)).toHaveText('N/A');
    await expect(singleL1Cells.nth(9)).toHaveText('0.0%');

    // 5b: Combined project History + Comparison views verify exact 0.0%, N/A, FAILED, TIMEOUT states
    await gotoResultsReady(page, `/projects/${p5.id}/results`);
    const histRowL1 = page.getByTestId(`result-row-${genSingle.runs[0].id}`);
    const histRowL2 = page.getByTestId(`result-row-${genStates.runs[0].id}`);
    await expect(histRowL1).toContainText('0.0%');
    await expect(histRowL1).toContainText('N/A');
    await expect(histRowL2).toContainText('FAILED');
    await expect(histRowL2).toContainText('TIMEOUT');

    await page.getByTestId('tab-comparison-btn').click();
    const l1Row = page.getByTestId('strategy-row-L1');
    const l1Cells = l1Row.getByTestId('summary-cell-value');
    await expect(l1Cells).toHaveCount(10);
    await expect(l1Cells.nth(1)).toHaveText('0.0%');
    await expect(l1Cells.nth(4)).toHaveText('N/A');
    await expect(l1Cells.nth(9)).toHaveText('0.0%');

    const l2Row = page.getByTestId('strategy-row-L2');
    await expect(l2Row.getByTestId('excluded-FAILED')).toHaveText('FAILED ×1');
    await expect(l2Row.getByTestId('excluded-TIMEOUT')).toHaveText('TIMEOUT ×1');
    await expect(l2Row.getByTestId('excluded-N/A').first()).toHaveText('N/A ×1');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  // ---------------------------------------------------------------------------
  // FE-03 Tier 2 (>= 5 tests)
  // ---------------------------------------------------------------------------

  test('combined model + baseline + partial strategy subset export parity across repeated CSV exports @tier2 @fe03', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    await installAuthToken(page, user.accessToken);
    await gotoResultsReady(page, `/projects/${fe03Proj.id}/results?tab=comparison`);

    await page.getByTestId('strategy-model-filter').selectOption('llama-3.3-70b-versatile');
    await page.getByTestId('strategy-baseline-select').selectOption('L2');
    await page.getByTestId('strategy-toggle-L3').click();
    await page.getByTestId('strategy-toggle-L4').click();
    await page.getByTestId('strategy-toggle-L5').click();

    await expect(page.getByTestId('strategy-group')).toHaveCount(1);
    await expect(page.getByTestId('strategy-row-L1')).toBeVisible();
    await expect(page.getByTestId('strategy-row-L2')).toBeVisible();
    await expect(page.getByTestId('strategy-row-L3')).toHaveCount(0);

    const dl1Promise = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const csv1 = await readDownloadText(await dl1Promise);

    const dl2Promise = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const csv2 = await readDownloadText(await dl2Promise);

    expect(csv1).toBe(csv2);

    const parsed = parseCsv(csv1);
    expect(parsed.rows.map((r) => r.strategy)).toEqual(['L1', 'L2']);
    for (const row of parsed.rows) {
      expect(row.total_runs).toBe('1');
      expect(row.model).toBe('llama-3.3-70b-versatile');
    }
    const l2Row = parsed.rows.find((r) => r.strategy === 'L2');
    expect(l2Row?.baseline_coverage_delta).toBe('N/A');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('handles zero matching History rows export boundary and empty strategy toggle boundary @tier2 @fe03', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    await installAuthToken(page, user.accessToken);
    await gotoResultsReady(page, `/projects/${fe03Proj.id}/results`);

    // 1. Block stale downloads during debounce and refuse an empty export on both endpoints.
    const exportButton = page.getByTestId('export-csv-btn');
    await expect(exportButton).toBeEnabled();
    const downloads = [];
    page.on('download', (download) => downloads.push(download));
    await page.getByTestId('search-results-input').fill('nonexistent-filter-xyz');
    expect(await exportButton.isDisabled()).toBe(true);
    await expect(page.getByTestId('history-total')).toHaveText('0 matching runs');
    await expect(page.getByTestId('results-no-matches-state')).toBeVisible();
    await expect(exportButton).toBeDisabled();

    for (const path of [
      'results.csv?search=nonexistent-filter-xyz',
      'strategy-comparison.csv?model=nonexistent-filter-xyz',
    ]) {
      const { data } = await apiRequest(`/projects/${fe03Proj.id}/reports/exports/${path}`, {
        token: user.accessToken,
        expectedStatus: 422,
      });
      expect(data.detail).toMatchObject({
        code: 'INPUT_INVALID',
        message: 'No matching report rows available to export',
      });
    }
    expect(downloads).toHaveLength(0);
    await page.getByTestId('no-matches-reset-btn').click();
    await expect(page.getByTestId('history-total')).toHaveText('3 matching runs');
    await expect(exportButton).toBeEnabled();

    // 2. Server function filter with zero matching runs displays no-matches state and disables export
    await page.getByTestId('filter-function-input').fill('nonexistent_fn_xyz');
    await expect(page.getByTestId('results-no-matches-state')).toBeVisible();
    await expect(page.getByTestId('history-total')).toHaveText('0 matching runs');
    await expect(page.getByTestId('export-csv-btn')).toBeDisabled();
    await page.getByTestId('no-matches-reset-btn').click();
    await expect(page.getByTestId('history-total')).toHaveText('3 matching runs');

    // 3. On Comparison view, toggling off all L1..L5 shows empty filter state and disables export until re-enabled
    await page.getByTestId('tab-comparison-btn').click();
    for (const key of ['L1', 'L2', 'L3', 'L4', 'L5']) {
      await page.getByTestId(`strategy-toggle-${key}`).click();
    }
    await expect(page.getByTestId('strategy-filter-empty')).toBeVisible();
    await expect(page.getByTestId('export-comparison-csv-btn')).toBeDisabled();

    await page.getByTestId('strategy-toggle-L1').click();
    await expect(page.getByTestId('strategy-row-L1')).toBeVisible();
    await expect(page.getByTestId('export-comparison-csv-btn')).toBeEnabled();

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('History filtered CSV exports only active filtered scope and Comparison Strategy CSV is scope-accurate @tier2 @fe03', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    await installAuthToken(page, user.accessToken);
    await gotoResultsReady(page, `/projects/${fe03Proj.id}/results`);

    await expect(page.getByTestId('export-filter-note')).toContainText(/filtered runs CSV/i);

    await page.getByTestId('filter-strategy-select').selectOption('L1');
    await expect(page.getByTestId(`result-row-${fe03Runs.L1.id}`)).toBeVisible();
    await expect(page.getByTestId(`result-row-${fe03Runs.L2.id}`)).toHaveCount(0);
    await expect(page.getByTestId(`result-row-${fe03Runs.L3.id}`)).toHaveCount(0);

    const historyDlPromise = page.waitForEvent('download');
    await page.getByTestId('export-csv-btn').click();
    const historyParsed = parseCsv(await readDownloadText(await historyDlPromise));
    expectResultsHeaders(historyParsed.headers);
    expect(historyParsed.rows).toHaveLength(1);
    expect(historyParsed.rows[0].run_id).toBe(fe03Runs.L1.id);
    expect(historyParsed.rows[0].strategy).toBe('L1');

    // Strategy Comparison tab export reflects selected strategy subset 1:1
    await page.getByTestId('tab-comparison-btn').click();
    for (const key of ['L2', 'L3', 'L4', 'L5']) {
      await page.getByTestId(`strategy-toggle-${key}`).click();
    }
    const compDlPromise = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const compParsed = parseCsv(await readDownloadText(await compDlPromise));
    const suffixes = [
      'mean', 'min', 'max', 'pooled', 'pooled_numerator', 'pooled_denominator',
      'valid_samples', 'excluded', 'unit',
    ];
    for (const metric of APPENDIX_D_METRICS) {
      expect(compParsed.headers).toEqual(expect.arrayContaining(suffixes.map((s) => `${metric}_${s}`)));
    }
    expect(compParsed.rows.map((r) => r.strategy)).toEqual(['L1']);
    expect(Number(compParsed.rows[0].total_runs)).toBe(1);
    expect(compParsed.rows.find((r) => r.strategy === 'L2')).toBeUndefined();
    expect(compParsed.rows.find((r) => r.strategy === 'L3')).toBeUndefined();

    // Re-enabling all strategies restores full 3-strategy scope
    for (const key of ['L2', 'L3', 'L4', 'L5']) {
      await page.getByTestId(`strategy-toggle-${key}`).click();
    }
    const compAllPromise = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const compAllParsed = parseCsv(await readDownloadText(await compAllPromise));
    // Unified SRS v1.2 StrategySummaryService orders groups by (provider, model, function_name)
    expect(compAllParsed.rows.map((r) => r.strategy)).toEqual(['L3', 'L1', 'L2']);
    for (const key of ['L1', 'L2', 'L3']) {
      const row = compAllParsed.rows.find((r) => r.strategy === key);
      expect(Number(row.total_runs)).toBe(1);
    }

    // Back on History tab, reset-filters-btn restores all 3 runs
    await page.getByTestId('tab-history-btn').click();
    await page.getByTestId('reset-filters-btn').click();
    await expect(page.getByTestId('history-total')).toHaveText('3 matching runs');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('preserves RFC-4180 CSV quoting for commas, double quotes, and Vietnamese/emoji characters @tier2 @fe03', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    const p9 = await createProject(user.accessToken, {
      name: `FE03 T2 Quoting ${Date.now()}`,
    });
    await configureGroq(user.accessToken, p9.id);
    const src = await createSource(user.accessToken, p9.id, CALC_V1);
    const ds = await createDataset(
      user.accessToken,
      p9.id,
      [
        defaultAddRow({
          task_title: 'Kiểm thử, "Alpha" 🧪',
          description: 'Tính tổng tiếng Việt 🚀',
        }),
      ],
      { selectRows: [2], referenceSourceId: src.source_id, referenceRevision: src.revision },
    );
    await approvePrompts(user.accessToken, p9.id, ['L1']);

    const trickyExpName = 'Suite "Alpha", Beta — kiểm thử 🧪';
    const exp = await createExperimentAndFreeze(user.accessToken, p9.id, {
      name: trickyExpName,
      sourceId: src.source_id,
      sourceRevision: src.revision,
      functionNames: ['add'],
      datasetId: ds.dataset_id,
      datasetRevision: ds.revision,
      selectedRows: [2],
      strategies: ['L1'],
    });
    await startGenerationAndWait(user.accessToken, p9.id, exp.snapshot.id);

    await installAuthToken(page, user.accessToken);
    const resultsResPromise = page.waitForResponse(
      (res) =>
        res.request().method() === 'GET' &&
        res.url().includes(`/api/v1/projects/${p9.id}/reports/results`),
    );
    await gotoResultsReady(page, `/projects/${p9.id}/results`);
    const resultsRes = await resultsResPromise;
    expect(resultsRes.status()).toBe(200);

    const dlPromise = page.waitForEvent('download');
    await page.getByTestId('export-csv-btn').click();
    const rawCsv = await readDownloadText(await dlPromise);
    expect(rawCsv).toContain('"Suite ""Alpha"", Beta — kiểm thử 🧪 #1"');

    const parsed = parseCsv(rawCsv);
    expectResultsHeaders(parsed.headers);
    expect(parsed.rows).toHaveLength(1);
    expect(parsed.rows[0].suite_name).toBe(`${trickyExpName} #1`);
    expect(parsed.rows[0].dataset_name).toBe(`dataset_rev_${ds.revision}.csv`);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('reset controls restore full export scope on both History and Strategy Comparison views @tier2 @fe03', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    await installAuthToken(page, user.accessToken);
    await gotoResultsReady(page, `/projects/${fe03Proj.id}/results`);

    // Filter History -> export 1 -> reset -> export all 3 seeded runs
    await page.getByTestId('filter-strategy-select').selectOption('L1');
    const dlFiltered = page.waitForEvent('download');
    await page.getByTestId('export-csv-btn').click();
    expect(parseCsv(await readDownloadText(await dlFiltered)).rows).toHaveLength(1);

    await page.getByTestId('reset-filters-btn').click();
    const dlRestoredHistory = page.waitForEvent('download');
    await page.getByTestId('export-csv-btn').click();
    expect(parseCsv(await readDownloadText(await dlRestoredHistory)).rows).toHaveLength(3);

    // Filter Comparison -> export subset -> restore ALL model, L1 baseline & all toggles -> export full scope
    await page.getByTestId('tab-comparison-btn').click();
    await page.getByTestId('strategy-model-filter').selectOption('llama-3.3-70b-versatile');
    await page.getByTestId('strategy-baseline-select').selectOption('L2');
    await page.getByTestId('strategy-toggle-L3').click();
    await page.getByTestId('strategy-toggle-L4').click();
    await page.getByTestId('strategy-toggle-L5').click();

    const dlFilteredComp = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const parsedFilteredComp = parseCsv(await readDownloadText(await dlFilteredComp));
    expect(parsedFilteredComp.rows.map((r) => r.strategy)).toEqual(['L1', 'L2']);

    await page.getByTestId('strategy-model-filter').selectOption('ALL');
    await page.getByTestId('strategy-baseline-select').selectOption('L1');
    await page.getByTestId('strategy-toggle-L3').click();
    await page.getByTestId('strategy-toggle-L4').click();
    await page.getByTestId('strategy-toggle-L5').click();

    const dlRestoredComp = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const parsedComp = parseCsv(await readDownloadText(await dlRestoredComp));

    expect(parsedComp.rows.map((r) => r.strategy)).toEqual(['L3', 'L1', 'L2']);
    expect(new Set(parsedComp.rows.map((r) => r.model))).toEqual(
      new Set(['llama-3.3-70b-versatile', 'llama-3.1-8b-instant']),
    );
    const l1Row = parsedComp.rows.find((r) => r.strategy === 'L1');
    expect(l1Row?.baseline_coverage_delta).toBe('N/A');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
