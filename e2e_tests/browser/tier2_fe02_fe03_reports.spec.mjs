import path from 'node:path';
import { test, expect } from '@playwright/test';
import {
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

function parseComparisonCsvTable(csvText) {
  const cleaned = csvText.replace(/^\uFEFF/, '');
  const lines = cleaned.split(/\r?\n/);
  const metadata = {};
  const tableLines = [];
  let inTable = false;
  for (const line of lines) {
    const unquoted = line.replace(/^"|"$/g, '').replace(/""/g, '"');
    if (unquoted.startsWith('# ')) {
      const idx = unquoted.indexOf(':');
      if (idx > 2) {
        metadata[unquoted.slice(2, idx).trim()] = unquoted.slice(idx + 1).trim();
      }
    }
    if (unquoted.startsWith('# Comparability Audit Checks')) {
      break;
    }
    if (!inTable) {
      if (/^"?Strategy Key"?,/.test(line)) {
        inTable = true;
        tableLines.push(line);
      }
      continue;
    }
    if (line.trim() === '') break;
    tableLines.push(line);
  }
  const parsed = parseCsv(tableLines.join('\r\n'));
  return { metadata, ...parsed };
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
      await evaluateRun(user.accessToken, fe03Proj.id, run.id, {
        coverage_trace: {
          covered_lines: 4,
          total_lines: 5,
          runner_status: 'COMPLETED',
          verified: true,
        },
      });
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
    await evaluateRun(user.accessToken, fe03Proj.id, genB.runs[0].id, {
      coverage_trace: {
        covered_lines: 3,
        total_lines: 5,
        runner_status: 'COMPLETED',
        verified: true,
      },
    });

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
      await evaluateRun(user.accessToken, p1.id, run.id, {
        coverage_trace: { covered_lines: 4, total_lines: 5, runner_status: 'COMPLETED', verified: true },
      });
    }

    await installAuthToken(page, user.accessToken);
    const resultsPromise = waitForResultsResponse(page, p1.id);
    const summaryPromise = waitForStrategySummaryResponse(page, p1.id);
    await gotoResultsReady(page, `/projects/${p1.id}/results?tab=comparison`);
    const resultsRes = await resultsPromise;
    expect(resultsRes.status()).toBe(200);
    const resultsPayload = await resultsRes.json();
    expect(resultsPayload.runs).toHaveLength(2);
    expect(new Set(resultsPayload.runs.map((r) => r.dataset_name))).toEqual(
      new Set([`dataset_rev_${dsA.revision}.csv`]),
    );
    expect(new Set(resultsPayload.runs.map((r) => r.dataset_sha256)).size).toBe(2);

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

    const badge = page.getByTestId('comparability-status-badge');
    await expect(badge).toBeVisible();
    await expect(badge).not.toHaveText('Fully Comparable Benchmark');
    await expect(badge).toHaveText('Direct Comparison Inadvisable');

    await page.getByTestId('comparability-toggle-audit-btn').click();
    await expect(page.getByTestId('audit-check-dataset_consistency')).toContainText(/Divergent/i);
    await expect(page.getByTestId('audit-check-source_consistency')).toContainText(/Pass/i);
    await expect(page.getByTestId('audit-check-experimental_conditions')).toContainText(/Divergent/i);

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
      await evaluateRun(user.accessToken, p2.id, run.id, {
        coverage_trace: { covered_lines: 4, total_lines: 5, runner_status: 'COMPLETED', verified: true },
      });
    }

    await installAuthToken(page, user.accessToken);
    const summaryPromise = waitForStrategySummaryResponse(page, p2.id);
    await gotoResultsReady(page, `/projects/${p2.id}/results?tab=comparison`);
    const summaryRes = await summaryPromise;
    expect(summaryRes.status()).toBe(200);
    const summary = await summaryRes.json();
    expect(summary.groups[0].status).toBe('INCOMPARABLE');
    expect(new Set(summary.provenance_conditions.map((c) => c.source_sha256)).size).toBe(2);

    const badge = page.getByTestId('comparability-status-badge');
    await expect(badge).not.toHaveText('Fully Comparable Benchmark');
    await expect(badge).toHaveText('Direct Comparison Inadvisable');

    await page.getByTestId('comparability-toggle-audit-btn').click();
    await expect(page.getByTestId('audit-check-source_consistency')).toContainText(/Divergent/i);
    await expect(page.getByTestId('audit-check-dataset_consistency')).toContainText(/Pass/i);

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
      await evaluateRun(user.accessToken, p3.id, run.id, {
        coverage_trace: { covered_lines: 4, total_lines: 5, runner_status: 'COMPLETED', verified: true },
      });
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

    const badge = page.getByTestId('comparability-status-badge');
    await expect(badge).toBeVisible();
    await expect(badge).not.toHaveText('Fully Comparable Benchmark');
    await expect(badge).toHaveText('Direct Comparison Inadvisable');

    await page.getByTestId('comparability-toggle-audit-btn').click();
    await expect(page.getByTestId('audit-check-experimental_conditions')).toContainText(/Divergent/i);
    await expect(page.getByTestId('audit-check-source_consistency')).toContainText(/Pass/i);
    await expect(page.getByTestId('audit-check-dataset_consistency')).toContainText(/Pass/i);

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
      await evaluateRun(user.accessToken, p4.id, run.id, {
        coverage_trace: { covered_lines: 4, total_lines: 5, runner_status: 'COMPLETED', verified: true },
      });
    }

    await installAuthToken(page, user.accessToken);
    const summaryPromise = waitForStrategySummaryResponse(page, p4.id);
    await gotoResultsReady(page, `/projects/${p4.id}/results?tab=comparison`);
    const summaryRes = await summaryPromise;
    expect(summaryRes.status()).toBe(200);
    const summary = await summaryRes.json();
    expect(summary.missing_provenance_fields).toContain('dataset_sha256');
    expect(summary.groups[0].status).toBe('INSUFFICIENT_EVIDENCE');

    const badge = page.getByTestId('comparability-status-badge');
    await expect(badge).toBeVisible();
    await expect(badge).toHaveText('Insufficient Provenance Evidence');
    await expect(badge).not.toContainText(/COMPATIBLE|Comparable|Inadvisable/i);

    await page.getByTestId('comparability-toggle-audit-btn').click();
    await expect(page.getByTestId('audit-check-dataset_consistency')).toContainText(/Insufficient Evidence/i);
    await expect(page.getByTestId('audit-check-dataset_consistency')).not.toContainText(/Pass/i);
    await expect(page.getByTestId('audit-check-backend_provenance_audit')).toContainText(/Insufficient Evidence/i);
    await expect(page.getByTestId('missing-provenance-fields')).toContainText('dataset_sha256');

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

    // [MOCK:NO_CALL] generates `assert 1 == 1` -> trivial assertion -> 0.0% assertion quality
    await approvePrompts(user.accessToken, p5.id, ['L1'], {
      userTemplate: `${DEFAULT_USER_TEMPLATE}\n[MOCK:NO_CALL]\n`,
    });
    // [MOCK:SYNTAX_ERROR] keeps parsed=PASSED (COMPLETED) while ast.parse raises SyntaxError -> N/A assertion
    await approvePrompts(user.accessToken, p5.id, ['L2'], {
      userTemplate: `${DEFAULT_USER_TEMPLATE}\n[MOCK:SYNTAX_ERROR]\n`,
    });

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
    await evaluateRun(user.accessToken, p5.id, genSingle.runs[0].id, {
      coverage_trace: { covered_lines: 0, total_lines: 5, runner_status: 'COMPLETED', verified: true },
    });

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
    await evaluateRun(user.accessToken, p5.id, genStates.runs[0].id, {
      coverage_trace: {
        covered_lines: 0,
        total_lines: 0,
        runner_status: 'FAILED',
        error_message: 'coverage runner failed',
        verified: true,
      },
      mutation_report: {
        runner_status: 'TIMEOUT',
        error_message: 'mutation runner timed out',
        mutants: [],
      },
    });

    await installAuthToken(page, user.accessToken);

    // 5a: Single-run experiment view never reports COMPATIBLE
    await gotoResultsReady(
      page,
      `/projects/${p5.id}/results?experiment=${expSingle.experiment.id}&tab=comparison`,
    );
    const badge = page.getByTestId('comparability-status-badge');
    await expect(badge).toHaveText('Insufficient Data for Comparison');
    await expect(badge).not.toContainText(/COMPATIBLE/i);

    await expect(page.getByTestId('delta-coverage-L1').locator('span').first()).toHaveText('0.0%');
    await expect(page.getByTestId('delta-mutation-L1').locator('span').first()).toHaveText('N/A');
    await expect(page.getByTestId('delta-assertion-L1').locator('span').first()).toHaveText('0.0%');

    // 5b: Combined project view verifies exact per-cell 0.0%, N/A, FAILED, TIMEOUT states
    await gotoResultsReady(page, `/projects/${p5.id}/results?tab=comparison`);
    await expect(page.getByTestId('delta-coverage-L1').locator('span').first()).toHaveText('0.0%');
    await expect(page.getByTestId('delta-mutation-L1').locator('span').first()).toHaveText('N/A');
    await expect(page.getByTestId('delta-assertion-L1').locator('span').first()).toHaveText('0.0%');

    await expect(page.getByTestId('delta-coverage-L2').locator('span').first()).toHaveText('FAILED');
    await expect(page.getByTestId('delta-mutation-L2').locator('span').first()).toHaveText('TIMEOUT');
    await expect(page.getByTestId('delta-assertion-L2').locator('span').first()).toHaveText('N/A');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  // ---------------------------------------------------------------------------
  // FE-03 Tier 2 (>= 5 tests)
  // ---------------------------------------------------------------------------

  test('combined model + baseline + partial strategy subset export parity across both CSV buttons @tier2 @fe03', async ({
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

    const dl1Promise = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-top-btn').click();
    const csv1 = await readDownloadText(await dl1Promise);

    const dl2Promise = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const csv2 = await readDownloadText(await dl2Promise);

    const normalize = (txt) => txt.replace(/^"?# Generated At:.*$/m, '# Generated At: <NORM>');
    expect(normalize(csv1)).toBe(normalize(csv2));

    const parsed = parseComparisonCsvTable(csv1);
    expect(parsed.metadata['Model Filter']).toBe('llama-3.3-70b-versatile');
    expect(parsed.metadata['Baseline Strategy']).toContain('L2');
    expect(parsed.rows.map((r) => r['Strategy Key'])).toEqual(['L1', 'L2']);
    for (const row of parsed.rows) {
      expect(row['Run Count']).toBe('1');
      expect(row['Selected Models']).toBe('llama-3.3-70b-versatile');
    }

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('handles zero matching History rows export boundary and enforces >= 1 strategy toggle @tier2 @fe03', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    await installAuthToken(page, user.accessToken);
    await gotoResultsReady(page, `/projects/${fe03Proj.id}/results`);

    await page.getByTestId('search-results-input').fill('nonexistent-filter-xyz');
    await expect(page.getByTestId('results-no-matches-state')).toBeVisible();

    const dlPromise = page.waitForEvent('download');
    await page.getByTestId('export-csv-btn').click();
    const parsed = parseCsv(await readDownloadText(await dlPromise));
    expect(parsed.rows).toHaveLength(0);
    await expect(page.getByTestId('dashboard-feedback')).toContainText(/0\s+runs/i);

    // On Comparison view, toggling off L2..L5 leaves L1, and clicking L1 cannot leave 0 strategies
    await page.getByTestId('tab-comparison-btn').click();
    await page.getByTestId('strategy-toggle-L2').click();
    await page.getByTestId('strategy-toggle-L3').click();
    await page.getByTestId('strategy-toggle-L4').click();
    await page.getByTestId('strategy-toggle-L5').click();
    await page.getByTestId('strategy-toggle-L1').click();
    await expect(page.getByTestId('comparison-row-L1')).toBeVisible();

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('History filtered CSV exports only active filtered scope and History Strategy CSV is scope-accurate @tier2 @fe03', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);

    await installAuthToken(page, user.accessToken);
    await gotoResultsReady(page, `/projects/${fe03Proj.id}/results`);

    await page.getByTestId('filter-strategy-select').selectOption('L1');
    await expect(page.getByTestId(`result-row-${fe03Runs.L1.id}`)).toBeVisible();
    await expect(page.getByTestId(`result-row-${fe03Runs.L2.id}`)).toHaveCount(0);
    await expect(page.getByTestId(`result-row-${fe03Runs.L3.id}`)).toHaveCount(0);

    const historyDlPromise = page.waitForEvent('download');
    await page.getByTestId('export-csv-btn').click();
    const historyParsed = parseCsv(await readDownloadText(await historyDlPromise));
    expect(historyParsed.rows).toHaveLength(1);
    expect(historyParsed.rows[0]['Run ID']).toBe(fe03Runs.L1.id);

    const historyCompBtn = page.getByTestId('export-comparison-csv-filters-btn');
    await expect(historyCompBtn).toBeVisible();
    const filteredScopeLabel = `${await historyCompBtn.innerText()} ${(await historyCompBtn.getAttribute('title')) || ''}`;
    expect(filteredScopeLabel).toMatch(/filtered/i);

    const compDlPromise = page.waitForEvent('download');
    await historyCompBtn.click();
    const compParsed = parseComparisonCsvTable(await readDownloadText(await compDlPromise));
    expect(compParsed.rows.map((r) => r['Strategy Key'])).toEqual(['L1']);
    expect(Number(compParsed.rows[0]['Run Count'])).toBe(1);
    expect(compParsed.rows.find((r) => r['Strategy Key'] === 'L2')).toBeUndefined();
    expect(compParsed.rows.find((r) => r['Strategy Key'] === 'L3')).toBeUndefined();

    // Resetting filters restores full scope on export-comparison-csv-filters-btn
    await page.getByTestId('reset-filters-btn').click();
    const allScopeLabel = `${await historyCompBtn.innerText()} ${(await historyCompBtn.getAttribute('title')) || ''}`;
    expect(allScopeLabel).toMatch(/all\s+3\s+runs/i);

    const compAllPromise = page.waitForEvent('download');
    await historyCompBtn.click();
    const compAllParsed = parseComparisonCsvTable(await readDownloadText(await compAllPromise));
    expect(compAllParsed.rows.map((r) => r['Strategy Key'])).toEqual(['L1', 'L2', 'L3', 'L4', 'L5']);
    for (const key of ['L1', 'L2', 'L3']) {
      const row = compAllParsed.rows.find((r) => r['Strategy Key'] === key);
      expect(Number(row['Run Count'])).toBe(1);
    }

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
    expect(parsed.headers).toHaveLength(15);
    expect(parsed.rows).toHaveLength(1);
    expect(parsed.rows[0]['Suite Name']).toBe(`${trickyExpName} #1`);
    expect(parsed.rows[0]['Dataset']).toBe(`dataset_rev_${ds.revision}.csv`);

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

    // Filter Comparison -> export subset -> reset -> export all 5 strategies & ALL model & L1 baseline
    await page.getByTestId('tab-comparison-btn').click();
    await page.getByTestId('strategy-model-filter').selectOption('llama-3.3-70b-versatile');
    await page.getByTestId('strategy-baseline-select').selectOption('L2');
    await page.getByTestId('strategy-toggle-L3').click();
    await page.getByTestId('strategy-toggle-L4').click();
    await page.getByTestId('strategy-toggle-L5').click();

    await page.getByTestId('reset-comparison-controls-btn').click();
    const dlRestoredComp = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-top-btn').click();
    const parsedComp = parseComparisonCsvTable(await readDownloadText(await dlRestoredComp));

    expect(parsedComp.metadata['Model Filter']).toBe('ALL');
    expect(parsedComp.metadata['Baseline Strategy']).toContain('L1');
    expect(parsedComp.rows.map((r) => r['Strategy Key'])).toEqual(['L1', 'L2', 'L3', 'L4', 'L5']);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
