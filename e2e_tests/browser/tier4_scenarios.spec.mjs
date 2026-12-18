import { test, expect } from '@playwright/test';
import {
  DEFAULT_PASSWORD,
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
  suppressOnboarding,
  triggerExecutionAndWait,
  uniqueEmail,
  waitForMailpitVerificationToken,
} from '../helpers/e2e_client.mjs';

const CALC_SOURCE_V1 =
  'def add(a: int, b: int) -> int:\n    return a + b\n\ndef sub(a: int, b: int) -> int:\n    return a - b\n';
const CALC_SOURCE_V2 =
  'def add(a: int, b: int) -> int:\n    return (a + b) + 0\n\ndef sub(a: int, b: int) -> int:\n    return a - b\n';
const SECRET_API_KEY = 'gsk_e2e_mock_secret_123456';

let cachedSharedUserPromise = null;
function getSharedUserCached() {
  if (!cachedSharedUserPromise) {
    cachedSharedUserPromise = getOrCreateSharedUser();
  }
  return cachedSharedUserPromise;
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

test.describe('Tier 4 Real-World End-User Scenarios @tier4', () => {
  test('S1: End-to-end handover pipeline from Mailpit signup to filtered CSV export @tier4 @be01 @fe05 @fe06 @fe02 @fe03', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { consoleErrors, pageErrors } = attachRuntimeErrorCollectors(page);
    const email = uniqueEmail('e2e-t4-s1');

    // 1. Register via /signup -> verify via Mailpit -> sign in via /login
    await suppressOnboarding(page);
    await page.goto('/signup');
    await page.getByLabel('Email address', { exact: true }).fill(email);
    await page.getByLabel('Display name (optional)', { exact: true }).fill('Handover QA');
    await page.getByLabel('Password', { exact: true }).fill(DEFAULT_PASSWORD);
    await page.getByLabel('Confirm password', { exact: true }).fill(DEFAULT_PASSWORD);
    await page.getByRole('button', { name: 'Create account' }).click();
    await expect(page.getByRole('status')).toContainText('Check your inbox');

    const verifyToken = await waitForMailpitVerificationToken(email, { subjectSubstring: 'Verify' });
    await page.goto(`/verify-email#token=${encodeURIComponent(verifyToken)}`);
    await expect(page.getByRole('status')).toContainText('Your email is verified');
    await page.getByRole('link', { name: 'Back to sign in' }).click();

    await page.getByLabel('Email address', { exact: true }).fill(email);
    await page.getByLabel('Password', { exact: true }).fill(DEFAULT_PASSWORD);
    await page.getByRole('button', { name: 'Sign in' }).click();
    await page.waitForURL('**/workspace');
    const accessToken = await page.evaluate(() =>
      window.sessionStorage.getItem('test-quality-lab:access-token'),
    );
    expect(accessToken).toBeTruthy();

    // 2. Create project via UI -> redirects to Python source
    const projectName = `S1 Handover UI ${Date.now()}`;
    await page.getByRole('link', { name: /New project/i }).first().click();
    await page.locator('#edit-project-name').fill(projectName);
    await page.getByRole('button', { name: 'Create project', exact: true }).click();
    await page.waitForURL(/\/projects\/[0-9a-f-]+\/sources\/new/);
    await expect(page.getByRole('navigation', { name: 'Workspace' })).toBeVisible();
    const projectIdMatch = page.url().match(/\/projects\/([^/]+)/);
    expect(projectIdMatch).toBeTruthy();
    const projectId = projectIdMatch[1];

    // 3. Upload Python source via UI
    await page.locator('#python-code').fill(CALC_SOURCE_V1);
    await page.getByRole('button', { name: /Validate and save source/i }).click();
    await expect(page.locator('section[aria-label="Uploaded files"]')).toContainText('Rev. 1');

    const { data: sources } = await apiRequest(`/projects/${projectId}/sources`, {
      token: accessToken,
      expectedStatus: 200,
    });
    const sourceId = sources[0].id;

    // 4. Upload valid Vietnamese/emoji CSV dataset via UI
    await navigateProjectSection(page, 'Datasets');
    await page.getByRole('button', { name: 'Or paste CSV text directly' }).click();
    await page.locator('#csv-paste-textarea').fill(
      'task_id,task_title,description,function_name,input_data,expected_output\n"S1-01","Bộ dữ liệu thử nghiệm 🎯","Kiểm thử tổng ✅",add,"{""a"": 3, ""b"": 4}",7\n"S1-02","Phép trừ thử nghiệm ➖","Kiểm thử hiệu ✅",sub,"{""a"": 9, ""b"": 4}",5',
    );
    await page.getByRole('button', { name: 'Preview pasted CSV' }).click();
    const s1ImportBtn = page.getByRole('button', { name: /Import dataset \(2 rows\)/i });
    await expect(s1ImportBtn).toBeVisible();
    await s1ImportBtn.click();
    await expect(page.getByRole('heading', { name: 'Dataset Snapshot' })).toBeVisible();

    await page.getByRole('button', { name: 'Link Reference Source' }).click();
    const s1RefSourceSelect = page.locator('#reference-source-select');
    await expect(s1RefSourceSelect).toBeVisible();
    await s1RefSourceSelect.selectOption(sourceId);
    await page.locator('#reference-revision-select').selectOption('1');
    await page.getByRole('button', { name: 'Link reference & check rows' }).click();
    await expect(page.getByRole('status')).toContainText(/Rows were checked again/i);
    await page.getByRole('button', { name: 'Select all valid' }).click();
    await page.getByRole('button', { name: /Save Selection Snapshot \(2\)/i }).click();
    await expect(page.getByText(/Selection snapshot saved/i)).toBeVisible();

    // 5. Configure Groq, approve L1 & L2, create 2 experiments (older & newer), generate via mock_llm
    await configureGroq(accessToken, projectId, { apiKey: SECRET_API_KEY });
    await approvePrompts(accessToken, projectId, ['L1', 'L2']);

    const { data: datasets } = await apiRequest(`/projects/${projectId}/datasets`, {
      token: accessToken,
      expectedStatus: 200,
    });
    const { snapshot: snap1 } = await createExperimentAndFreeze(accessToken, projectId, {
      name: 'S1 Older Exp',
      sourceId,
      sourceRevision: 1,
      functionNames: ['add'],
      datasetId: datasets[0].id,
      datasetRevision: datasets[0].current_revision,
      selectedRows: [2],
      strategies: ['L1', 'L2'],
    });
    const { runs: olderRuns } = await startGenerationAndWait(accessToken, projectId, snap1.id);
    const olderL1 = olderRuns.find((r) => r.strategy === 'L1');
    const olderL2 = olderRuns.find((r) => r.strategy === 'L2');

    const { snapshot: snap2 } = await createExperimentAndFreeze(accessToken, projectId, {
      name: 'S1 Newer Exp',
      sourceId,
      sourceRevision: 1,
      functionNames: ['sub'],
      datasetId: datasets[0].id,
      datasetRevision: datasets[0].current_revision,
      selectedRows: [3],
      strategies: ['L1'],
    });
    await startGenerationAndWait(accessToken, projectId, snap2.id);

    // 6. Trigger execution for the OLDER L1 artifact via Executions modal
    await navigateProjectSection(page, 'Executions');
    await page.getByTestId('trigger-new-run-btn').click();
    const runSelect = page
      .locator('#generation-run-select')
      .or(page.getByLabel(/generation run/i));
    await expect(runSelect).toBeVisible();
    await runSelect.selectOption(olderL1.id);

    const execReqPromise = page.waitForRequest(
      (req) =>
        req.method() === 'POST' &&
        req.url().includes(`/api/v1/projects/${projectId}/executions`),
    );
    await page.locator('#suite-name-input').fill('S1 Older Run Execution');
    await page.getByRole('button', { name: 'Start Execution' }).click();
    const execReq = await execReqPromise;
    expect(execReq.postDataJSON().generation_run_id).toBe(olderL1.id);

    // 7. Evaluate older L1 (scoped to olderExec) & L2, inspect ExecutionDetailModal, then export filtered Comparison CSV
    const { data: execList } = await apiRequest(`/projects/${projectId}/executions`, {
      token: accessToken,
      expectedStatus: 200,
    });
    const olderExec = execList.find((e) => e.generation_run_id === olderL1.id);
    expect(olderExec).toBeTruthy();

    const s1Eval = await evaluateRun(accessToken, projectId, olderL1.id, {
      execution_id: olderExec.id,
    });
    const s1Assertions = s1Eval?.assertion_details?.assertions || [];
    if (s1Assertions.length > 0) {
      await apiRequest(`/projects/${projectId}/evaluations/runs/${olderL1.id}/assertion-reviews`, {
        method: 'PUT',
        token: accessToken,
        body: {
          reviews: s1Assertions.map((a) => ({
            assertion_id: a.id,
            rubric_label: 'TRIVIAL',
            notes: 'S1 zero assertion quality verification',
          })),
        },
        expectedStatus: 200,
      });
      await evaluateRun(accessToken, projectId, olderL1.id, { execution_id: olderExec.id });
    }
    await evaluateRun(accessToken, projectId, olderL1.id, {});
    await evaluateRun(accessToken, projectId, olderL2.id, {});

    await page.getByTestId(`inspect-run-btn-${olderExec.id}`).click();
    const s1Modal = page.getByRole('dialog');
    await expect(s1Modal.getByTestId('metric-line-coverage')).toHaveText('N/A');
    await expect(s1Modal.getByTestId('metric-assertion-quality')).toHaveText('0.0%');
    await expect(s1Modal.getByTestId('metric-syntax-validity')).toHaveText('100.0%');
    await expect(s1Modal.getByTestId('provenance-audit-card')).not.toContainText(
      'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
    );
    await page.getByRole('button', { name: 'Close dialog' }).click();

    await navigateProjectSection(page, 'Results & Reports');
    await page.getByTestId('tab-comparison-btn').click();
    const dlPromise = page.waitForEvent('download');
    await page.getByTestId('export-comparison-csv-btn').click();
    const csvText = await readDownloadText(await dlPromise);
    expect(csvText).not.toContain(SECRET_API_KEY);
    const compCsv = parseCsv(csvText);
    expect(compCsv.rows.map((r) => r.strategy)).toEqual(
      expect.arrayContaining(['L1', 'L2']),
    );

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('S2: Snapshot immutability after source/dataset revision drift @tier4 @fe05 @fe02 @fe06', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { consoleErrors, pageErrors } = attachRuntimeErrorCollectors(page);
    const user = await getSharedUserCached();
    const project = await createProject(user.accessToken, {
      name: `T4-S2 ${Date.now()}`,
    });
    await configureGroq(user.accessToken, project.id);
    const src1 = await createSource(user.accessToken, project.id, CALC_SOURCE_V1);
    const ds1 = await createDataset(
      user.accessToken,
      project.id,
      [
        {
          row_number: 2,
          task_id: 'S2-R1',
          function_name: 'add',
          input_data: '{"a": 1, "b": 2}',
          expected_output: '3',
        },
        {
          row_number: 3,
          task_id: 'S2-R2',
          function_name: 'add',
          input_data: '{"a": 5, "b": 6}',
          expected_output: '11',
        },
      ],
      { selectRows: [2], referenceSourceId: src1.source_id, referenceRevision: src1.revision },
    );
    await approvePrompts(user.accessToken, project.id, ['L1', 'L2']);

    const { snapshot: snap1 } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: 'S2 Snap1',
      sourceId: src1.source_id,
      sourceRevision: src1.revision,
      functionNames: ['add'],
      datasetId: ds1.dataset_id,
      datasetRevision: ds1.revision,
      selectedRows: [2],
      strategies: ['L1'],
    });
    const { runs: runs1 } = await startGenerationAndWait(user.accessToken, project.id, snap1.id);
    await evaluateRun(user.accessToken, project.id, runs1[0].id, {});

    // Drift source & dataset to Rev 2
    const src2 = await createSourceVersion(
      user.accessToken,
      project.id,
      src1.source_id,
      CALC_SOURCE_V2,
    );
    await setDatasetReference(
      user.accessToken,
      project.id,
      ds1.dataset_id,
      src2.source_id,
      src2.revision,
    );
    const ds2 = await selectDatasetRows(user.accessToken, project.id, ds1.dataset_id, [2, 3]);

    await authenticateViaSessionStorage(page, user.accessToken);
    await openProjectFromWorkspace(page, project.name);
    await navigateProjectSection(page, 'Executions');

    await page.getByTestId('trigger-new-run-btn').click();
    const runSelect = page
      .locator('#generation-run-select')
      .or(page.getByLabel(/generation run/i));
    await expect(runSelect).toBeVisible();
    await runSelect.selectOption(runs1[0].id);
    await page.locator('#suite-name-input').fill('S2 Frozen Default Run');

    const postPromise = page.waitForRequest(
      (req) =>
        req.method() === 'POST' &&
        req.url().includes(`/api/v1/projects/${project.id}/executions`),
    );
    await page.getByRole('button', { name: 'Start Execution' }).click();
    const postReq = await postPromise;
    expect(postReq.postDataJSON().source_id ?? null).toBeNull();
    expect(postReq.postDataJSON().dataset_id ?? null).toBeNull();

    await expect(page.getByText('S2 Frozen Default Run')).toBeVisible();
    const { data: execList } = await apiRequest(`/projects/${project.id}/executions`, {
      token: user.accessToken,
      expectedStatus: 200,
    });
    const defaultExec = execList.find((e) => e.suite_name === 'S2 Frozen Default Run');
    expect(defaultExec.source_sha256).toBe(snap1.source_sha256);
    expect(defaultExec.dataset_sha256).toBe(snap1.dataset_sha256);
    await evaluateRun(user.accessToken, project.id, runs1[0].id, { execution_id: defaultExec.id });

    await page.getByTestId(`inspect-run-btn-${defaultExec.id}`).click();
    await expect(page.getByTestId('provenance-audit-card')).toContainText(snap1.source_sha256);
    await page.getByRole('button', { name: 'Close dialog' }).click();

    // Freeze Snapshot 2 on drifted Rev 2 and verify Comparability Audit flags divergence
    const { snapshot: snap2 } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: 'S2 Snap2',
      sourceId: src2.source_id,
      sourceRevision: src2.revision,
      functionNames: ['add'],
      datasetId: ds2.dataset_id,
      datasetRevision: ds2.revision,
      selectedRows: [2, 3],
      strategies: ['L2'],
    });
    const { runs: runs2 } = await startGenerationAndWait(user.accessToken, project.id, snap2.id);
    await evaluateRun(user.accessToken, project.id, runs2[0].id, {});

    await navigateProjectSection(page, 'Results & Reports');
    await page.getByTestId('tab-comparison-btn').click();
    await expect(page.getByTestId('comparability-status')).toHaveText('INCOMPARABLE');
    await expect(page.getByTestId('comparability-reasons')).toContainText(
      /2 different measurement conditions/i,
    );
    await expect(page.getByTestId('strategy-chart-withheld')).toContainText('INCOMPARABLE');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('S3: Multi-execution run isolation and assertion review persistence @tier4 @fe05 @fe06', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { consoleErrors, pageErrors } = attachRuntimeErrorCollectors(page, {
      allowExpected404: true,
    });
    const user = await getSharedUserCached();
    const project = await createProject(user.accessToken, {
      name: `T4-S3 ${Date.now()}`,
    });
    await configureGroq(user.accessToken, project.id);
    const src = await createSource(user.accessToken, project.id, CALC_SOURCE_V1);
    await approvePrompts(user.accessToken, project.id, ['L1']);
    const { snapshot } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: 'S3 Multi Exec',
      sourceId: src.source_id,
      sourceRevision: src.revision,
      functionNames: ['add'],
      strategies: ['L1'],
    });
    const { runs } = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    const run = runs[0];

    const exec1 = await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: run.id,
      suiteName: 'S3 Exec 1',
    });
    const exec2 = await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: run.id,
      suiteName: 'S3 Exec 2',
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

    // Anti-spoofing (H02): spoofed coverage_trace on public /evaluate is rejected with 422
    await apiRequest(`/projects/${project.id}/evaluations/runs/${run.id}/evaluate`, {
      method: 'POST',
      token: user.accessToken,
      body: {
        execution_id: exec1.id,
        coverage_trace: { covered_lines: 2, total_lines: 4, runner_status: 'COMPLETED', verified: true },
      },
      expectedStatus: 422,
    });

    // Scoped evaluation for exec1 isolates exec1 from exec2
    await evaluateRun(user.accessToken, project.id, run.id, {
      execution_id: exec1.id,
    });

    await page.getByTestId(`inspect-run-btn-${exec1.id}`).click();
    const s3Modal1 = page.getByRole('dialog');
    await expect(s3Modal1.getByTestId('metric-syntax-validity')).toHaveText('100.0%');
    await expect(s3Modal1.getByTestId('metric-line-coverage')).toHaveText('N/A');
    await expect(s3Modal1.getByTestId('evaluation-execution-scoped')).toBeVisible();
    await expect(s3Modal1.getByTestId('evaluation-ambiguity-warning')).toHaveCount(0);
    await expect(s3Modal1.getByTestId('provenance-audit-card')).not.toContainText('snap-202611-001');

    const rubricSelect = page.getByLabel(/Rubric for /i).first();
    await expect(rubricSelect).toBeVisible();
    await rubricSelect.selectOption('EFFECTIVE');
    const reviewInput = page.getByLabel(/Review notes for /i).first();
    await reviewInput.fill('S3 persistent assertion review');
    await page.locator('[data-testid^="save-review-btn-"]').first().click();
    await expect(page.locator('[data-testid^="review-status-"]').first()).toContainText(/saved/i);
    await page.getByRole('button', { name: 'Close dialog' }).click();

    // Reopen exec1 -> review comment persisted
    await page.getByTestId(`inspect-run-btn-${exec1.id}`).click();
    await expect(page.getByLabel(/Review notes for /i).first()).toHaveValue(
      'S3 persistent assertion review',
    );
    await page.getByRole('button', { name: 'Close dialog' }).click();

    // Open exec2 -> must NOT display exec1's evaluation as belonging to exec2
    await page.getByTestId(`inspect-run-btn-${exec2.id}`).click();
    const s3Modal2 = page.getByRole('dialog');
    await expect(s3Modal2.getByTestId('metric-line-coverage')).toHaveText('N/A');
    await expect(s3Modal2.getByTestId('evaluation-not-evaluated')).toBeVisible();
    await expect(s3Modal2.getByText(/not yet evaluated|no evaluation/i).first()).toBeVisible();

    const non404Errors = consoleErrors.filter((m) => !/status of 404/i.test(m));
    expect(non404Errors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('S4: Session expiry recovery, single refresh, mutation non-duplication, and terminal returnTo @tier4 @fe01 @fe05 @fe03', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { consoleErrors, pageErrors } = attachRuntimeErrorCollectors(page, {
      allowExpected401: true,
    });
    const user = await registerVerifyAndLogin({
      email: uniqueEmail('e2e-t4-s4-ui'),
    });
    const project = await createProject(user.accessToken, {
      name: `T4-S4 ${Date.now()}`,
    });
    await configureGroq(user.accessToken, project.id);
    const src = await createSource(user.accessToken, project.id, CALC_SOURCE_V1);
    await approvePrompts(user.accessToken, project.id, ['L1']);
    const { snapshot } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: 'S4 Session Recovery',
      sourceId: src.source_id,
      sourceRevision: src.revision,
      functionNames: ['add'],
      strategies: ['L1'],
    });
    const { runs } = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    const run = runs[0];
    await evaluateRun(user.accessToken, project.id, run.id, {});

    await loginViaUi(page, user);
    await openProjectFromWorkspace(page, project.name);

    let refreshCalls = 0;
    let forceTerminalExpiry = false;
    let expiredTokenA = null;
    let expiredTokenB = null;
    let execPosts = 0;

    await page.route('**/api/v1/auth/refresh', async (route) => {
      refreshCalls += 1;
      if (forceTerminalExpiry) {
        await route.fulfill({
          status: 401,
          contentType: 'application/json',
          body: JSON.stringify({
            detail: { code: 'AUTH_SESSION_INVALID', message: 'Refresh expired' },
          }),
        });
        return;
      }
      await route.continue();
    });
    await page.route(`**/api/v1/projects/${project.id}`, async (route) => {
      const authHdr = route.request().headers().authorization;
      if (forceTerminalExpiry || (expiredTokenA && authHdr === `Bearer ${expiredTokenA}`)) {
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
      const authHdr = route.request().headers().authorization;
      if (forceTerminalExpiry || (expiredTokenA && authHdr === `Bearer ${expiredTokenA}`)) {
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
    await page.route(`**/api/v1/projects/${project.id}/executions`, async (route) => {
      if (route.request().method() === 'POST') {
        execPosts += 1;
        if (expiredTokenB && route.request().headers().authorization === `Bearer ${expiredTokenB}`) {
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
    });

    // Part A: Concurrent 401 on Results -> single refresh + CSV export
    expiredTokenA = await page.evaluate(() =>
      window.sessionStorage.getItem('test-quality-lab:access-token'),
    );
    await navigateProjectSection(page, 'Results & Reports');
    await expect(page.getByTestId('results-dashboard-page')).toBeVisible();
    await expect(page.getByTestId('history-page-range')).toHaveText('Showing 1–1 of 1');
    await expect(page.getByTestId(`inspect-run-btn-${run.id}`)).toBeVisible();
    expect(refreshCalls).toBe(1);
    expiredTokenA = null;

    const dlPromise = page.waitForEvent('download');
    await page.getByTestId('export-csv-btn').click();
    const csvRows = parseCsv(await readDownloadText(await dlPromise)).rows;
    expect(csvRows).toHaveLength(1);

    // Part B: 401 on POST /executions -> single refresh + zero duplicate writes
    await navigateProjectSection(page, 'Executions');
    expiredTokenB = await page.evaluate(() =>
      window.sessionStorage.getItem('test-quality-lab:access-token'),
    );
    await page.getByTestId('trigger-new-run-btn').click();
    const runSelect = page
      .locator('#generation-run-select')
      .or(page.getByLabel(/generation run/i));
    await expect(runSelect).toBeVisible();
    await runSelect.selectOption(run.id);
    await page.locator('#suite-name-input').fill('S4 Non-Dup Execution');
    await page.getByRole('button', { name: 'Start Execution' }).click();
    await expect(page.getByText('S4 Non-Dup Execution')).toBeVisible();
    expect(refreshCalls).toBe(2);
    expect(execPosts).toBe(2);

    // Part C: Terminal expiry on Results (?tab=comparison) -> /login -> returnTo restored
    await navigateProjectSection(page, 'Results & Reports');
    await page.getByTestId('tab-comparison-btn').click();
    await expect(page).toHaveURL(new RegExp(`/projects/${project.id}/results\\?tab=comparison`));

    forceTerminalExpiry = true;
    await page.getByTestId('refresh-results-btn').click();
    await page.waitForURL('**/login');
    await expect(page.getByRole('status')).toContainText('Your session expired');

    forceTerminalExpiry = false;
    await page.getByLabel('Email address', { exact: true }).fill(user.email);
    await page.getByLabel('Password', { exact: true }).fill(user.password);
    await page.getByRole('button', { name: 'Sign in' }).click();

    await page.waitForURL(new RegExp(`/projects/${project.id}/results\\?tab=comparison`));
    await expect(page.getByTestId('strategy-comparison-view')).toBeVisible();

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('S5: Artifact lifecycle, run deletion, orphan cleanup, and /reports consistency @tier4 @be02 @fe02 @fe03', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { consoleErrors, pageErrors } = attachRuntimeErrorCollectors(page);
    const user = await getSharedUserCached();
    const project = await createProject(user.accessToken, {
      name: `T4-S5 ${Date.now()}`,
    });
    await configureGroq(user.accessToken, project.id);
    const src = await createSource(user.accessToken, project.id, CALC_SOURCE_V1);
    await approvePrompts(user.accessToken, project.id, ['L1', 'L2']);
    const { snapshot } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: 'S5 Cleanup UI',
      sourceId: src.source_id,
      sourceRevision: src.revision,
      functionNames: ['add'],
      strategies: ['L1', 'L2'],
    });
    const { runs } = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    const runKeep = runs.find((r) => r.strategy === 'L1');
    const runDelete = runs.find((r) => r.strategy === 'L2');

    const execKeep = await triggerExecutionAndWait(user.accessToken, project.id, {
      generationRunId: runKeep.id,
      suiteName: 'S5 Keep Exec',
    });
    await evaluateRun(user.accessToken, project.id, runKeep.id, { execution_id: execKeep.id });
    await evaluateRun(user.accessToken, project.id, runDelete.id, {});

    await authenticateViaSessionStorage(page, user.accessToken);
    await openProjectFromWorkspace(page, project.name);
    await navigateProjectSection(page, 'Results & Reports');
    await expect(page.getByTestId('history-page-range')).toHaveText('Showing 1–2 of 2');

    await apiRequest(`/projects/${project.id}/reports/runs/${runDelete.id}`, {
      method: 'DELETE',
      token: user.accessToken,
      expectedStatus: 200,
    });
    const { data: dryRun } = await apiRequest(
      `/projects/${project.id}/audit/cleanup-orphans?dry_run=true`,
      { method: 'POST', token: user.accessToken, expectedStatus: 200 },
    );
    expect(dryRun.dry_run).toBe(true);
    const { data: liveCleanup } = await apiRequest(
      `/projects/${project.id}/audit/cleanup-orphans?dry_run=false`,
      { method: 'POST', token: user.accessToken, expectedStatus: 200 },
    );
    expect(liveCleanup.dry_run).toBe(false);

    await page.getByTestId('refresh-results-btn').click();
    await expect(page.getByTestId('history-page-range')).toHaveText('Showing 1–1 of 1');

    const dlHist = page.waitForEvent('download');
    await page.getByTestId('export-csv-btn').click();
    const histRows = parseCsv(await readDownloadText(await dlHist)).rows;
    expect(histRows).toHaveLength(1);
    expect(histRows[0].strategy).toBe('L1');

    await page.getByTestId('tab-comparison-btn').click();
    await expect(page.getByTestId('strategy-row-L1')).toContainText('1/1 completed');
    await expect(page.getByTestId('strategy-row-L2')).toHaveCount(0);

    await navigateProjectSection(page, 'Executions');
    await page.getByTestId(`inspect-run-btn-${execKeep.id}`).click();
    const modal = page.getByRole('dialog');
    await expect(modal.getByTestId('quality-evaluation-view')).toBeVisible();
    await expect(modal.getByTestId('metric-syntax-validity')).toHaveText('100.0%');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('S6: Malformed dataset rejection recovery and valid Vietnamese CSV pipeline completion @tier4 @be01 @fe05 @fe02', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { consoleErrors, pageErrors } = attachRuntimeErrorCollectors(page);
    const user = await getSharedUserCached();
    const project = await createProject(user.accessToken, {
      name: `T4-S6 ${Date.now()}`,
    });
    await configureGroq(user.accessToken, project.id);
    const src = await createSource(user.accessToken, project.id, CALC_SOURCE_V1);
    await approvePrompts(user.accessToken, project.id, ['L1', 'L2']);

    // Attempt top-level lone-surrogate & raw NaN imports -> 422, zero partial datasets committed
    const surrRes = await apiRequest(`/projects/${project.id}/datasets`, {
      method: 'POST',
      token: user.accessToken,
      headers: { 'Content-Type': 'application/json' },
      body: '{"rows":[{"row_number":2,"task_id":"S6-BAD-SURR","task_title":"Bad \\ud800","function_name":"add"}]}',
      raw: true,
      expectedStatus: 422,
    });
    expect(surrRes.data?.detail?.code).toBe('CSV_SCHEMA');

    const nanRes = await apiRequest(`/projects/${project.id}/datasets`, {
      method: 'POST',
      token: user.accessToken,
      headers: { 'Content-Type': 'application/json' },
      body: '{"rows":[{"row_number":2,"task_id":"S6-NAN","function_name":"add","expected_output":NaN}]}',
      raw: true,
      expectedStatus: 422,
    });
    expect(nanRes.data?.detail?.code).toBe('CSV_SCHEMA');

    await authenticateViaSessionStorage(page, user.accessToken);
    await openProjectFromWorkspace(page, project.name);
    await navigateProjectSection(page, 'Datasets');

    // Confirm zero datasets persisted after rejected payloads
    await expect(page.getByRole('button', { name: 'Project Datasets (0)' })).toBeVisible();

    // Recover by pasting valid Vietnamese/emoji CSV through UI
    await page.getByRole('button', { name: 'Or paste CSV text directly' }).click();
    await page.locator('#csv-paste-textarea').fill(
      'task_id,task_title,function_name,input_data,expected_output\n"S6-GOOD","Kiểm_thử_🌟",add,"{""a"": 10, ""b"": 5}",15',
    );
    await page.getByRole('button', { name: 'Preview pasted CSV' }).click();
    const s6ImportBtn = page.getByRole('button', { name: /Import dataset \(1 rows\)/i });
    await expect(s6ImportBtn).toBeVisible();
    await s6ImportBtn.click();
    await expect(page.getByRole('heading', { name: 'Dataset Snapshot' })).toBeVisible();

    await page.getByRole('button', { name: 'Link Reference Source' }).click();
    const s6RefSourceSelect = page.locator('#reference-source-select');
    await expect(s6RefSourceSelect).toBeVisible();
    await s6RefSourceSelect.selectOption(src.source_id);
    await page.locator('#reference-revision-select').selectOption(String(src.revision));
    await page.getByRole('button', { name: 'Link reference & check rows' }).click();
    await expect(page.getByRole('status')).toContainText(/Rows were checked again/i);
    await page.getByRole('button', { name: 'Select all valid' }).click();
    await page.getByRole('button', { name: /Save Selection Snapshot \(1\)/i }).click();
    await expect(page.getByText(/Selection snapshot saved/i)).toBeVisible();

    const { data: dsList } = await apiRequest(`/projects/${project.id}/datasets`, {
      token: user.accessToken,
      expectedStatus: 200,
    });
    expect(dsList).toHaveLength(1);

    const { snapshot } = await createExperimentAndFreeze(user.accessToken, project.id, {
      name: 'S6 Recovered Pipeline',
      sourceId: src.source_id,
      sourceRevision: src.revision,
      functionNames: ['add'],
      datasetId: dsList[0].id,
      datasetRevision: dsList[0].current_revision,
      selectedRows: [2],
      strategies: ['L1', 'L2'],
    });
    const { runs } = await startGenerationAndWait(user.accessToken, project.id, snapshot.id);
    for (const r of runs) {
      await evaluateRun(user.accessToken, project.id, r.id, {});
    }

    await navigateProjectSection(page, 'Results & Reports');
    await expect(page.getByTestId('history-page-range')).toHaveText('Showing 1–2 of 2');
    await page.getByTestId('tab-comparison-btn').click();
    const badge = page.getByTestId('comparability-status');
    await expect(badge).toBeVisible();
    await expect(badge).not.toContainText(/INCOMPARABLE|INSUFFICIENT/i);
    await expect(badge).toHaveText('COMPARABLE');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
