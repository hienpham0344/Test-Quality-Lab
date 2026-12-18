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
  parseCsv,
  readDownloadText,
  startGenerationAndWait,
} from '../helpers/e2e_client.mjs';

const CALC_V1 = 'def add(a: int, b: int) -> int:\n    return a + b\n';
const CALC_V2 = 'def add(a: int, b: int) -> int:\n    return (a + b) + 0\n';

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

test.use({ reducedMotion: 'reduce' });

test.describe('FE-02 & FE-03 Tier 1: Provenance Comparison, Strategy Summary & Scope-Accurate CSV Exports @tier1', () => {
  test.beforeEach(() => {
    test.setTimeout(120_000);
  });

  let user;
  let sharedProject;
  let sharedExp;
  let multiModelProject;
  let multiModelExp;
  let multiSnapProject;
  let multiSnapExp;

  test.beforeAll(async ({}, testInfo) => {
    testInfo.setTimeout(120_000);
    user = await getOrCreateSharedUser();

    // 1. Single-model, 3-strategy (L1, L2, L3) matching provenance project
    sharedProject = await createProject(user.accessToken, {
      name: `FE02-03 T1 Shared ${Date.now()}`,
      description: 'Seeded L1/L2/L3 matching snapshot project',
    });
    await configureGroq(user.accessToken, sharedProject.id);
    const src = await createSource(user.accessToken, sharedProject.id, CALC_V1);
    const ds = await createDataset(
      user.accessToken,
      sharedProject.id,
      [
        {
          row_number: 2,
          task_id: 'REP-1',
          task_title: 'Add integers',
          description: 'Basic sum',
          function_name: 'add',
          input_data: '{"a": 2, "b": 3}',
          expected_output: '5',
        },
      ],
      { selectRows: [2], referenceSourceId: src.source_id, referenceRevision: src.revision },
    );
    await approvePrompts(user.accessToken, sharedProject.id, ['L1', 'L2', 'L3']);
    const exp1 = await createExperimentAndFreeze(user.accessToken, sharedProject.id, {
      name: `FE02-03 T1 Exp ${Date.now()}`,
      sourceId: src.source_id,
      sourceRevision: src.revision,
      functionNames: ['add'],
      datasetId: ds.dataset_id,
      datasetRevision: ds.revision,
      selectedRows: [2],
      strategies: ['L1', 'L2', 'L3'],
    });
    sharedExp = exp1.experiment;
    const gen1 = await startGenerationAndWait(user.accessToken, sharedProject.id, exp1.snapshot.id);
    // SRS v1.2 anti-spoofing (H02): public /evaluate rejects spoofed coverage_trace / mutation_report
    await apiRequest(`/projects/${sharedProject.id}/evaluations/runs/${gen1.runs[0].id}/evaluate`, {
      method: 'POST',
      token: user.accessToken,
      body: {
        coverage_trace: { covered_lines: 3, total_lines: 5, runner_status: 'COMPLETED', verified: true },
      },
      expectedStatus: 422,
    });

    const rubricByStrategy = { L1: 'EFFECTIVE', L2: 'WEAK', L3: 'TRIVIAL' };
    for (let i = 0; i < gen1.runs.length; i += 1) {
      const r = gen1.runs[i];
      const initialEval = await evaluateRun(user.accessToken, sharedProject.id, r.id, {});
      const assertions = initialEval?.assertion_details?.assertions || [];
      if (assertions.length > 0) {
        const label = rubricByStrategy[r.strategy] || 'EFFECTIVE';
        const isMixedWeak = r.strategy === 'L2';
        await apiRequest(`/projects/${sharedProject.id}/evaluations/runs/${r.id}/assertion-reviews`, {
          method: 'PUT',
          token: user.accessToken,
          body: {
            reviews: assertions.map((a, idx) => ({
              assertion_id: a.id,
              rubric_label: isMixedWeak ? (idx % 2 === 0 ? 'EFFECTIVE' : 'WEAK') : label,
              notes: `SRS v1.2 rubric ${label}`,
            })),
          },
          expectedStatus: 200,
        });
        await evaluateRun(user.accessToken, sharedProject.id, r.id, {});
      }
    }

    // 2. Multi-model project (2 models on L1 & L2 under identical frozen snapshot)
    multiModelProject = await createProject(user.accessToken, {
      name: `FE02-03 T1 MultiModel ${Date.now()}`,
    });
    await configureGroq(user.accessToken, multiModelProject.id);
    const mmSrc = await createSource(user.accessToken, multiModelProject.id, CALC_V1);
    const mmDs = await createDataset(
      user.accessToken,
      multiModelProject.id,
      [
        {
          row_number: 2,
          task_id: 'MM-1',
          task_title: 'Add integers',
          description: 'Basic sum',
          function_name: 'add',
          input_data: '{"a": 4, "b": 5}',
          expected_output: '9',
        },
      ],
      { selectRows: [2], referenceSourceId: mmSrc.source_id, referenceRevision: mmSrc.revision },
    );
    await approvePrompts(user.accessToken, multiModelProject.id, ['L1', 'L2']);
    const exp2 = await createExperimentAndFreeze(user.accessToken, multiModelProject.id, {
      name: `FE02-03 MultiModel Exp ${Date.now()}`,
      sourceId: mmSrc.source_id,
      sourceRevision: mmSrc.revision,
      functionNames: ['add'],
      datasetId: mmDs.dataset_id,
      datasetRevision: mmDs.revision,
      selectedRows: [2],
      models: [
        { provider: 'groq', model: 'llama-3.3-70b-versatile' },
        { provider: 'groq', model: 'llama-3.1-8b-instant' },
      ],
      strategies: ['L1', 'L2'],
    });
    multiModelExp = exp2.experiment;
    const gen2 = await startGenerationAndWait(user.accessToken, multiModelProject.id, exp2.snapshot.id);
    for (const r of gen2.runs) {
      await evaluateRun(user.accessToken, multiModelProject.id, r.id, {});
    }

    // 3. Multi-snapshot experiment (Snapshot 1: source rev 1 L1; Snapshot 2: source rev 2 L2)
    multiSnapProject = await createProject(user.accessToken, {
      name: `FE02 T1 MultiSnap ${Date.now()}`,
    });
    await configureGroq(user.accessToken, multiSnapProject.id);
    const msSrcV1 = await createSource(user.accessToken, multiSnapProject.id, CALC_V1);
    const msDs = await createDataset(
      user.accessToken,
      multiSnapProject.id,
      [
        {
          row_number: 2,
          task_id: 'MS-1',
          task_title: 'Add',
          description: 'Sum',
          function_name: 'add',
          input_data: '{"a": 1, "b": 1}',
          expected_output: '2',
        },
      ],
      { selectRows: [2], referenceSourceId: msSrcV1.source_id, referenceRevision: msSrcV1.revision },
    );
    await approvePrompts(user.accessToken, multiSnapProject.id, ['L1', 'L2']);
    const exp3 = await createExperimentAndFreeze(user.accessToken, multiSnapProject.id, {
      name: `FE02 MultiSnap Exp ${Date.now()}`,
      sourceId: msSrcV1.source_id,
      sourceRevision: 1,
      functionNames: ['add'],
      datasetId: msDs.dataset_id,
      datasetRevision: msDs.revision,
      selectedRows: [2],
      strategies: ['L1'],
    });
    multiSnapExp = exp3.experiment;
    const gen3a = await startGenerationAndWait(user.accessToken, multiSnapProject.id, exp3.snapshot.id);
    await evaluateRun(user.accessToken, multiSnapProject.id, gen3a.runs[0].id, {});

    const msSrcV2 = await createSourceVersion(
      user.accessToken,
      multiSnapProject.id,
      msSrcV1.source_id,
      CALC_V2,
    );
    await apiRequest(`/projects/${multiSnapProject.id}/experiments/${multiSnapExp.id}`, {
      method: 'PATCH',
      token: user.accessToken,
      body: {
        config: {
          source_id: msSrcV1.source_id,
          source_revision: msSrcV2.revision,
          function_names: ['add'],
          dataset_id: msDs.dataset_id,
          dataset_revision: msDs.revision,
          selected_rows: [2],
          models: [{ provider: 'groq', model: 'llama-3.3-70b-versatile' }],
          strategies: ['L2'],
          repeats: 1,
          parameters: { temperature: 0.0, max_tokens: 512, top_p: 1.0, timeout_seconds: 10.0 },
        },
      },
      expectedStatus: 200,
    });
    const { data: snap3b } = await apiRequest(
      `/projects/${multiSnapProject.id}/experiments/${multiSnapExp.id}/snapshots`,
      { method: 'POST', token: user.accessToken, expectedStatus: 201 },
    );
    const gen3b = await startGenerationAndWait(user.accessToken, multiSnapProject.id, snap3b.id);
    await evaluateRun(user.accessToken, multiSnapProject.id, gen3b.runs[0].id, {});
  });

  // ---------------------------------------------------------------------------
  // FE-02 Tier 1 (>= 5 tests)
  // ---------------------------------------------------------------------------

  test('fetches /reports/strategy-summary when viewing Strategy Comparison @tier1 @fe02', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await installAuthToken(page, user.accessToken);

    const summaryResPromise = page.waitForResponse(
      (res) =>
        res.request().method() === 'GET' &&
        res.url().includes(`/api/v1/projects/${sharedProject.id}/reports/strategy-summary`),
    );

    await page.goto(
      `/projects/${sharedProject.id}/results?experiment=${sharedExp.id}&tab=comparison`,
      { waitUntil: 'domcontentloaded', timeout: 45_000 },
    );
    await expect(page.getByTestId('strategy-comparison-view')).toBeVisible();

    const summaryRes = await summaryResPromise;
    expect(summaryRes.status()).toBe(200);
    const payload = await summaryRes.json();
    expect(payload.total_runs).toBeGreaterThanOrEqual(3);
    expect(payload.provenance_conditions.length).toBeGreaterThanOrEqual(1);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('detects matching dataset_sha256, source_sha256, and frozen_parameters provenance as comparable @tier1 @fe02', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await installAuthToken(page, user.accessToken);
    await gotoResultsReady(
      page,
      `/projects/${sharedProject.id}/results?experiment=${sharedExp.id}&tab=comparison`,
    );

    const notice = page.getByTestId('comparability-notice');
    await expect(notice).toBeVisible();
    await expect(notice).toHaveAttribute('data-status', 'COMPARABLE');

    const badge = page.getByTestId('comparability-status');
    await expect(badge).toBeVisible();
    await expect(badge).toHaveText('COMPARABLE');
    await expect(badge).not.toContainText(/INCOMPARABLE|INSUFFICIENT/i);

    await expect(page.getByTestId('comparability-reasons')).toHaveCount(0);
    await expect(notice).toContainText('Strategies with valid samples: L1, L2, L3');
    await expect(notice).toContainText('Measurement condition sets: 1');
    await expect(page.getByTestId('strategy-comparison-charts')).toBeVisible();

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('displays comparability badge and evaluated strategy metrics across L1, L2, L3 rows @tier1 @fe02', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await installAuthToken(page, user.accessToken);
    await gotoResultsReady(
      page,
      `/projects/${sharedProject.id}/results?experiment=${sharedExp.id}&tab=comparison`,
    );

    await expect(page.getByTestId('comparability-notice')).toBeVisible();
    await expect(page.getByTestId('strategy-comparison-matrix')).toBeVisible();

    for (const key of ['L1', 'L2', 'L3']) {
      const row = page.getByTestId(`strategy-row-${key}`);
      await expect(row).toBeVisible();
      await expect(row).toContainText(/\d+\.\d%/);
    }

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('handles multi-snapshot experiment view and detects cross-snapshot source divergence @tier1 @fe02', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await installAuthToken(page, user.accessToken);

    const summaryResPromise = page.waitForResponse(
      (res) =>
        res.request().method() === 'GET' &&
        res.url().includes(`/api/v1/projects/${multiSnapProject.id}/reports/strategy-summary`) &&
        res.url().includes(`experiment_id=${multiSnapExp.id}`) &&
        res.url().includes('snapshot_ids='),
    );

    await page.goto(
      `/projects/${multiSnapProject.id}/results?experiment=${multiSnapExp.id}&tab=comparison`,
      { waitUntil: 'domcontentloaded', timeout: 45_000 },
    );
    const summaryRes = await summaryResPromise;
    expect(summaryRes.status()).toBe(200);
    const summaryData = await summaryRes.json();
    expect(summaryData.provenance_conditions.length).toBe(2);

    await expect(page.getByTestId('strategy-snapshot-select')).toBeVisible();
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

  test('model filter isolates a single model and resolves multi-model caution @tier1 @fe02', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await installAuthToken(page, user.accessToken);
    await gotoResultsReady(
      page,
      `/projects/${multiModelProject.id}/results?experiment=${multiModelExp.id}&tab=comparison`,
    );

    const groups = page.getByTestId('strategy-group');
    await expect(groups).toHaveCount(2);

    const allModelsDl = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const allModelsCsv = parseCsv(await readDownloadText(await allModelsDl));
    // Unified SRS v1.2 StrategySummaryService groups per (model, function_name)
    expect(new Set(allModelsCsv.rows.map((r) => r.model))).toEqual(
      new Set(['llama-3.3-70b-versatile', 'llama-3.1-8b-instant']),
    );
    expect(allModelsCsv.rows[0].comparability_status).toBe('COMPARABLE');

    await page.getByTestId('strategy-model-filter').selectOption('llama-3.3-70b-versatile');
    await expect(groups).toHaveCount(1);
    await expect(groups.first()).toContainText('llama-3.3-70b-versatile');
    await expect(groups.first()).not.toContainText('llama-3.1-8b-instant');
    await expect(page.getByTestId('comparability-status')).toHaveText('COMPARABLE');

    const singleModelDl = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const singleModelCsv = parseCsv(await readDownloadText(await singleModelDl));
    expect(singleModelCsv.rows.length).toBeGreaterThanOrEqual(2);
    for (const row of singleModelCsv.rows) {
      expect(row.model).toBe('llama-3.3-70b-versatile');
      expect(row.comparability_status).toBe('COMPARABLE');
    }

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  // ---------------------------------------------------------------------------
  // FE-03 Tier 1 (>= 5 tests)
  // ---------------------------------------------------------------------------

  test('Strategy Comparison CSV export matches displayed table rows @tier1 @fe03', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await installAuthToken(page, user.accessToken);
    await gotoResultsReady(
      page,
      `/projects/${sharedProject.id}/results?experiment=${sharedExp.id}&tab=comparison`,
    );

    await expect(page.getByTestId('strategy-comparison-matrix')).toBeVisible();
    const visibleStrategyKeys = await page
      .locator('[data-testid^="strategy-row-"]')
      .evaluateAll((els) =>
        els.map((el) => el.getAttribute('data-testid').replace('strategy-row-', '')),
      );
    expect(visibleStrategyKeys).toEqual(expect.arrayContaining(['L1', 'L2', 'L3']));

    const dlPromise = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const csvText = await readDownloadText(await dlPromise);
    const parsed = parseCsv(csvText);

    expect(parsed.rows.map((r) => r.strategy)).toEqual(visibleStrategyKeys);
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('model filter selection is reflected in exported Strategy Comparison CSV @tier1 @fe03', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await installAuthToken(page, user.accessToken);
    await gotoResultsReady(
      page,
      `/projects/${multiModelProject.id}/results?experiment=${multiModelExp.id}&tab=comparison`,
    );

    const targetModel = 'llama-3.1-8b-instant';
    await page.getByTestId('strategy-model-filter').selectOption(targetModel);

    const dlPromise = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const csvText = await readDownloadText(await dlPromise);
    const parsed = parseCsv(csvText);

    expect(parsed.rows.length).toBeGreaterThanOrEqual(2);
    for (const row of parsed.rows) {
      expect(Number(row.total_runs)).toBeGreaterThan(0);
      expect(row.model).toBe(targetModel);
    }

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('baseline selection is reflected in exported Strategy Comparison CSV @tier1 @fe03', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await installAuthToken(page, user.accessToken);
    await gotoResultsReady(
      page,
      `/projects/${sharedProject.id}/results?experiment=${sharedExp.id}&tab=comparison`,
    );

    await page.getByTestId('strategy-baseline-select').selectOption('L2');

    const reqPromise = page.waitForRequest(
      (req) =>
        req.method() === 'GET' &&
        req.url().includes(`/api/v1/projects/${sharedProject.id}/reports/exports/strategy-comparison.csv`),
    );
    const dlPromise = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const exportReq = await reqPromise;
    expect(new URL(exportReq.url()).searchParams.get('baseline_strategy')).toBe('L2');

    const csvText = await readDownloadText(await dlPromise);
    const parsed = parseCsv(csvText);

    const l2Row = parsed.rows.find((r) => r.strategy === 'L2');
    const l1Row = parsed.rows.find((r) => r.strategy === 'L1');
    const l3Row = parsed.rows.find((r) => r.strategy === 'L3');
    expect(l2Row).toBeTruthy();
    expect(l1Row).toBeTruthy();
    expect(l3Row).toBeTruthy();
    // Dynamic coverage & mutation deltas stay honest N/A while sandbox execution is disabled
    expect(l2Row.baseline_coverage_delta).toBe('N/A');
    expect(l2Row.baseline_mutation_delta).toBe('N/A');
    expect(l1Row.baseline_coverage_delta).toBe('N/A');
    // Static evaluated rubric & validity metrics export distinct numeric values (including 0.0 vs N/A)
    expect(Number(l1Row.assertion_quality_mean)).toBe(100);
    expect(Number(l2Row.assertion_quality_mean)).toBe(50);
    expect(Number(l3Row.assertion_quality_mean)).toBe(0);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('strategy toggles (L1..L5) filter StrategyComparisonMatrix and exported CSV 1:1 @tier1 @fe03', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await installAuthToken(page, user.accessToken);
    await gotoResultsReady(
      page,
      `/projects/${sharedProject.id}/results?experiment=${sharedExp.id}&tab=comparison`,
    );

    // Keep only L1 and L2 enabled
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
    const parsed = parseCsv(await readDownloadText(await dlPromise));

    expect(parsed.rows.map((r) => r.strategy)).toEqual(['L1', 'L2']);
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('History CSV export has explicit scope label and matches displayed History rows @tier1 @fe03', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await installAuthToken(page, user.accessToken);
    await gotoResultsReady(page, `/projects/${sharedProject.id}/results?experiment=${sharedExp.id}`);

    await expect(page.getByTestId('results-history-table')).toBeVisible();
    const exportBtn = page.getByTestId('export-csv-btn');
    await expect(exportBtn).toBeVisible();
    await expect(page.getByTestId('export-filter-note')).toBeVisible();
    const titleAttr = (await exportBtn.getAttribute('title')) || '';
    const btnText = (await exportBtn.innerText()) || '';
    expect(`${btnText} ${titleAttr}`).toMatch(/filtered|history|results/i);

    const visibleRunIds = await page
      .locator('[data-testid^="result-row-"]')
      .evaluateAll((els) =>
        els.map((el) => el.getAttribute('data-testid').replace('result-row-', '')),
      );
    expect(visibleRunIds.length).toBe(3);

    const dlPromise = page.waitForEvent('download');
    await exportBtn.click();
    const parsed = parseCsv(await readDownloadText(await dlPromise));
    expect(parsed.rows.map((r) => r.run_id)).toEqual(visibleRunIds);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
