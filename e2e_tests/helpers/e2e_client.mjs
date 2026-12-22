import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { expect } from '@playwright/test';

export const E2E_API_URL = (process.env.E2E_API_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');
export const E2E_FE_URL = (process.env.E2E_FE_URL || 'http://127.0.0.1:5173').replace(/\/+$/, '');
export const E2E_MAILPIT_URL = (process.env.E2E_MAILPIT_URL || 'http://127.0.0.1:8025').replace(/\/+$/, '');

export const DEFAULT_PASSWORD = 'E2ETestPassword!123';
export const DEFAULT_SYSTEM_TEMPLATE =
  'Return a JSON object with one test_module string containing the Python pytest code.';
export const DEFAULT_USER_TEMPLATE =
  'Target: {function_name}\nSignature: {function_signature}\nCode:\n{function_code}\nCases:\n{csv_cases}\n';
export const DEFAULT_SCHEMA_VERSION = 'pytest-module/v1';
export const DEFAULT_OUTPUT_SCHEMA = Object.freeze({
  type: 'object',
  properties: {
    test_module: { type: 'string', minLength: 1 },
  },
  required: ['test_module'],
  additionalProperties: false,
});

export function uniqueEmail(prefix = 'e2e') {
  const rand = crypto.randomBytes(4).toString('hex');
  return `${prefix}-${Date.now()}-${rand}@example.com`;
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function waitForMailpitVerificationToken(
  email,
  { subjectSubstring = 'Verify', timeoutMs = 25_000, pollMs = 250 } = {},
) {
  const deadline = Date.now() + timeoutMs;
  const targetLower = email.trim().toLowerCase();
  const subjLower = subjectSubstring.trim().toLowerCase();

  while (Date.now() < deadline) {
    const res = await fetch(`${E2E_MAILPIT_URL}/api/v1/messages?limit=50`);
    if (res.ok) {
      const data = await res.json();
      const messages = data.messages || [];
      for (const msg of messages) {
        const recipients = msg.To || [];
        const matchesRecipient = recipients.some(
          (r) => String(r?.Address || '').trim().toLowerCase() === targetLower,
        );
        const subject = String(msg.Subject || '');
        if (!matchesRecipient || !subject.toLowerCase().includes(subjLower)) {
          continue;
        }
        const detailRes = await fetch(`${E2E_MAILPIT_URL}/api/v1/message/${msg.ID}`);
        if (detailRes.ok) {
          const detail = await detailRes.json();
          for (const body of [detail.Text, detail.HTML]) {
            if (!body) continue;
            const match = String(body).match(/#token=([^\s"'<>]+)/);
            if (match) {
              return decodeURIComponent(match[1]);
            }
          }
        }
        const rawRes = await fetch(`${E2E_MAILPIT_URL}/api/v1/message/${msg.ID}/raw`);
        if (rawRes.ok) {
          const rawText = await rawRes.text();
          const unfolded = rawText.replace(/=\r?\n/g, '').replace(/=3D/g, '=');
          const match = unfolded.match(/#token=([^\s"'<>]+)/);
          if (match) {
            return decodeURIComponent(match[1]);
          }
        }
      }
    }
    await sleep(pollMs);
  }
  throw new Error(`Timed out waiting for Mailpit token (${subjectSubstring}) for ${email}`);
}

export async function apiRequest(
  apiPath,
  { method = 'GET', token = null, body = undefined, headers = {}, expectedStatus = null, raw = false } = {},
) {
  const normalized = apiPath.startsWith('/') ? apiPath : `/${apiPath}`;
  const reqHeaders = { ...headers };
  if (token) {
    reqHeaders.Authorization = `Bearer ${token}`;
  }
  let payload = body;
  if (body !== undefined && !raw && typeof body === 'object' && !(body instanceof Uint8Array)) {
    if (!reqHeaders['Content-Type']) {
      reqHeaders['Content-Type'] = 'application/json';
    }
    payload = JSON.stringify(body);
  }

  const res = await fetch(`${E2E_API_URL}/api/v1${normalized}`, {
    method,
    headers: reqHeaders,
    body: payload,
  });

  const contentType = res.headers.get('content-type') || '';
  const data = contentType.includes('application/json')
    ? await res.json().catch(() => null)
    : await res.text();

  if (expectedStatus !== null) {
    const allowed = Array.isArray(expectedStatus) ? expectedStatus : [expectedStatus];
    if (!allowed.includes(res.status)) {
      throw new Error(
        `${method} /api/v1${normalized} returned ${res.status} (expected ${allowed.join(',')}): ${
          typeof data === 'string' ? data : JSON.stringify(data)
        }`,
      );
    }
  }
  return { status: res.status, data, headers: res.headers };
}

export async function registerAndVerify({
  email = uniqueEmail('e2e-ui'),
  password = DEFAULT_PASSWORD,
  displayName = 'E2E Browser User',
} = {}) {
  await apiRequest('/auth/register', {
    method: 'POST',
    body: {
      email,
      password,
      confirm_password: password,
      display_name: displayName,
    },
    expectedStatus: 201,
  });
  const token = await waitForMailpitVerificationToken(email, { subjectSubstring: 'Verify' });
  await apiRequest('/auth/verify', {
    method: 'POST',
    body: { token },
    expectedStatus: 200,
  });
  return { email, password };
}

export async function apiLogin(email, password = DEFAULT_PASSWORD) {
  const { data } = await apiRequest('/auth/login', {
    method: 'POST',
    body: { email, password },
    expectedStatus: 200,
  });
  return {
    accessToken: data.access_token,
    refreshToken: data.refresh_token,
    expiresIn: data.expires_in,
  };
}

export async function refreshAuth(refreshToken) {
  if (!refreshToken) {
    throw new Error('refreshToken is required');
  }
  const { data } = await apiRequest('/auth/refresh', {
    method: 'POST',
    body: { token: refreshToken },
    expectedStatus: 200,
  });
  return {
    accessToken: data.access_token,
    refreshToken: data.refresh_token,
    expiresIn: data.expires_in,
  };
}

export async function registerVerifyAndLogin(opts = {}) {
  const creds = await registerAndVerify(opts);
  const tokens = await apiLogin(creds.email, creds.password);
  return { ...creds, ...tokens };
}

export async function getOrCreateSharedUser(sharedUserFile = process.env.E2E_SHARED_USER_FILE) {
  if (sharedUserFile && fs.existsSync(sharedUserFile)) {
    try {
      const cached = JSON.parse(fs.readFileSync(sharedUserFile, 'utf-8'));
      if (cached?.email && cached?.password) {
        const tokens = await apiLogin(cached.email, cached.password);
        return { email: cached.email, password: cached.password, ...tokens };
      }
    } catch {
      // Fall through to register a new shared user
    }
  }
  const user = await registerVerifyAndLogin({ email: uniqueEmail('e2e-shared') });
  if (sharedUserFile) {
    fs.mkdirSync(path.dirname(sharedUserFile), { recursive: true });
    fs.writeFileSync(
      sharedUserFile,
      JSON.stringify({ email: user.email, password: user.password }),
      'utf-8',
    );
  }
  return user;
}

export async function createProject(token, { name, description = 'E2E seeded project' }) {
  const { data } = await apiRequest('/projects', {
    method: 'POST',
    token,
    body: { name, description },
    expectedStatus: 201,
  });
  return data;
}

export async function configureGroq(
  token,
  projectId,
  {
    apiKey = 'gsk_e2e_mock_secret_123456',
    defaultModel = 'llama-3.3-70b-versatile',
    defaultParams = {
      temperature: 0.0,
      max_tokens: 512,
      top_p: 1.0,
      timeout_seconds: 10.0,
    },
  } = {},
) {
  const { data } = await apiRequest(`/projects/${projectId}/ai-configs/groq`, {
    method: 'PUT',
    token,
    body: {
      api_key: apiKey,
      default_model: defaultModel,
      default_params: defaultParams,
    },
    expectedStatus: 200,
  });
  return data;
}

export async function createSource(token, projectId, code) {
  const { data } = await apiRequest(`/projects/${projectId}/sources`, {
    method: 'POST',
    token,
    body: { code },
    expectedStatus: 201,
  });
  return data;
}

export async function createSourceVersion(token, projectId, sourceId, code) {
  const { data } = await apiRequest(`/projects/${projectId}/sources/${sourceId}/versions`, {
    method: 'POST',
    token,
    body: { code },
    expectedStatus: 201,
  });
  return data;
}

export async function createDataset(
  token,
  projectId,
  rows,
  { selectRows = null, referenceSourceId = null, referenceRevision = 1 } = {},
) {
  let { data: version } = await apiRequest(`/projects/${projectId}/datasets`, {
    method: 'POST',
    token,
    body: { rows },
    expectedStatus: 201,
  });
  if (referenceSourceId !== null) {
    version = await setDatasetReference(
      token,
      projectId,
      version.dataset_id,
      referenceSourceId,
      referenceRevision,
    );
  }
  if (selectRows !== null) {
    version = await selectDatasetRows(token, projectId, version.dataset_id, selectRows);
  }
  return version;
}

export async function importDatasetCsv(
  token,
  projectId,
  csvText,
  mapping,
  {
    delimiter = null,
    selectRows = null,
    referenceSourceId = null,
    referenceRevision = 1,
  } = {},
) {
  const params = new URLSearchParams({ mapping: JSON.stringify(mapping) });
  if (delimiter) params.set('delimiter', delimiter);
  let { data: version } = await apiRequest(`/projects/${projectId}/datasets/import?${params}`, {
    method: 'POST',
    token,
    headers: { 'Content-Type': 'text/csv' },
    body: csvText,
    raw: true,
    expectedStatus: 201,
  });
  if (referenceSourceId !== null) {
    version = await setDatasetReference(
      token,
      projectId,
      version.dataset_id,
      referenceSourceId,
      referenceRevision,
    );
  }
  if (selectRows !== null) {
    version = await selectDatasetRows(token, projectId, version.dataset_id, selectRows);
  }
  return version;
}

export async function selectDatasetRows(token, projectId, datasetId, rowNumbers) {
  const { data } = await apiRequest(`/projects/${projectId}/datasets/${datasetId}/selection`, {
    method: 'POST',
    token,
    body: { row_numbers: rowNumbers },
    expectedStatus: 200,
  });
  return data;
}

export async function setDatasetReference(
  token,
  projectId,
  datasetId,
  sourceId,
  revision = 1,
) {
  const { data } = await apiRequest(`/projects/${projectId}/datasets/${datasetId}/reference`, {
    method: 'POST',
    token,
    body: { source_id: sourceId, revision },
    expectedStatus: 200,
  });
  return data;
}

export async function approvePrompts(
  token,
  projectId,
  strategies = ['L1'],
  {
    systemTemplate = DEFAULT_SYSTEM_TEMPLATE,
    userTemplate = DEFAULT_USER_TEMPLATE,
    notes = 'e2e',
    schemaVersion = DEFAULT_SCHEMA_VERSION,
    outputSchema = DEFAULT_OUTPUT_SCHEMA,
  } = {},
) {
  const approved = [];
  for (const strategy of strategies) {
    const { data: ver } = await apiRequest(`/projects/${projectId}/prompts/${strategy}/versions`, {
      method: 'POST',
      token,
      body: {
        origin: 'USER_CUSTOM',
        schema_version: schemaVersion,
        output_schema: outputSchema,
        system_template: systemTemplate,
        user_template: userTemplate,
        notes,
      },
      expectedStatus: 201,
    });
    const { data: app } = await apiRequest(
      `/projects/${projectId}/prompts/${strategy}/versions/${ver.version}/approve`,
      { method: 'POST', token, expectedStatus: 200 },
    );
    approved.push(app);
  }
  return approved;
}

export async function createExperimentAndFreeze(
  token,
  projectId,
  {
    name,
    sourceId,
    sourceRevision = 1,
    functionNames,
    datasetId = null,
    datasetRevision = null,
    selectedRows = null,
    models = [{ provider: 'groq', model: 'llama-3.3-70b-versatile' }],
    strategies = ['L1'],
    repeats = 1,
    parameters = {
      temperature: 0.0,
      max_tokens: 512,
      top_p: 1.0,
      timeout_seconds: 10.0,
    },
    description = 'E2E experiment',
  },
) {
  const config = {
    source_id: sourceId,
    source_revision: sourceRevision,
    function_names: functionNames,
    models,
    strategies,
    repeats,
    parameters,
  };
  if (datasetId !== null) {
    config.dataset_id = datasetId;
    config.dataset_revision = datasetRevision || 1;
  }
  if (selectedRows !== null) {
    config.selected_rows = selectedRows;
  }

  const { data: experiment } = await apiRequest(`/projects/${projectId}/experiments`, {
    method: 'POST',
    token,
    body: { name, description, config },
    expectedStatus: 201,
  });
  const { data: snapshot } = await apiRequest(
    `/projects/${projectId}/experiments/${experiment.id}/snapshots`,
    { method: 'POST', token, expectedStatus: 201 },
  );
  return { experiment, snapshot };
}

export async function startGenerationAndWait(
  token,
  projectId,
  snapshotId,
  { requestId = `e2e-gen-${crypto.randomBytes(6).toString('hex')}`, timeoutMs = 45_000 } = {},
) {
  const { data: launch } = await apiRequest(`/projects/${projectId}/generation`, {
    method: 'POST',
    token,
    body: { snapshot_id: snapshotId, request_id: requestId },
    expectedStatus: 202,
  });
  const jobId = launch.job_id;
  const deadline = Date.now() + timeoutMs;
  const terminal = new Set(['COMPLETED', 'FAILED', 'CANCELLED']);

  while (Date.now() < deadline) {
    const { data: dash } = await apiRequest(`/projects/${projectId}/generation`, {
      token,
      expectedStatus: 200,
    });
    const job = (dash.jobs || []).find((j) => j.id === jobId);
    if (job && terminal.has(job.status)) {
      const runs = (dash.runs || []).filter((r) => r.job_id === jobId);
      return { job, runs };
    }
    await sleep(500);
  }
  throw new Error(`Timed out waiting for generation job ${jobId}`);
}

export async function triggerExecutionAndWait(
  token,
  projectId,
  {
    generationRunId = null,
    suiteName = 'E2E Execution',
    sourceId = null,
    datasetId = null,
    timeoutMs = 30_000,
  } = {},
) {
  const execBody = {
    suite_name: suiteName,
    generation_run_id: generationRunId,
  };
  if (sourceId !== null && sourceId !== undefined) {
    execBody.source_id = sourceId;
  }
  if (datasetId !== null && datasetId !== undefined) {
    execBody.dataset_id = datasetId;
  }
  const { data: created } = await apiRequest(`/projects/${projectId}/executions`, {
    method: 'POST',
    token,
    body: execBody,
    expectedStatus: 201,
  });
  const deadline = Date.now() + timeoutMs;
  const terminal = new Set(['BLOCKED', 'COMPLETED', 'FAILED', 'TIMEOUT', 'CANCELLED']);

  while (Date.now() < deadline) {
    const { data: current } = await apiRequest(`/projects/${projectId}/executions/${created.id}`, {
      token,
      expectedStatus: 200,
    });
    if (terminal.has(current.status)) {
      return current;
    }
    await sleep(400);
  }
  throw new Error(`Timed out waiting for execution ${created.id}`);
}

export async function evaluateRun(token, projectId, runId, payload = {}) {
  const body = {};
  if (payload && payload.execution_id) {
    body.execution_id = payload.execution_id;
  } else if (payload && payload.executionId) {
    body.execution_id = payload.executionId;
  }
  const { data } = await apiRequest(`/projects/${projectId}/evaluations/runs/${runId}/evaluate`, {
    method: 'POST',
    token,
    body,
    expectedStatus: 200,
  });
  return data;
}

export async function suppressOnboarding(page) {
  await page.addInitScript(() => {
    window.localStorage.setItem('tql.onboarding.welcome', 'seen');
    window.localStorage.setItem('tql.onboarding.autostart', 'off');
  });
}

export async function loginViaUi(page, { email, password = DEFAULT_PASSWORD }) {
  await suppressOnboarding(page);
  await page.goto('/login');
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  await page.getByLabel('Email address', { exact: true }).fill(email);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.waitForURL('**/workspace');
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible();
  const storedToken = await page.evaluate(() =>
    window.sessionStorage.getItem('test-quality-lab:access-token'),
  );
  expect(storedToken).toBeTruthy();
  return storedToken;
}

export function parseCsv(text) {
  const cleaned = text.replace(/^\uFEFF/, '');
  const rows = [];
  let row = [];
  let field = '';
  let inQuotes = false;
  let hasField = false;

  for (let i = 0; i < cleaned.length; i += 1) {
    const ch = cleaned[i];
    if (inQuotes) {
      if (ch === '"') {
        if (cleaned[i + 1] === '"') {
          field += '"';
          i += 1;
        } else {
          inQuotes = false;
        }
      } else {
        field += ch;
      }
      continue;
    }

    if (ch === '"') {
      inQuotes = true;
      hasField = true;
    } else if (ch === ',') {
      row.push(field);
      field = '';
    } else if (ch === '\r') {
      if (cleaned[i + 1] === '\n') {
        i += 1;
      }
      row.push(field);
      rows.push(row);
      row = [];
      field = '';
      hasField = false;
    } else if (ch === '\n') {
      row.push(field);
      rows.push(row);
      row = [];
      field = '';
      hasField = false;
    } else {
      field += ch;
      hasField = true;
    }
  }

  if (hasField || row.length > 0) {
    row.push(field);
    rows.push(row);
  }

  if (rows.length === 0) {
    return { headers: [], rows: [] };
  }
  const headers = rows[0];
  const records = rows.slice(1).map((r) => {
    const obj = {};
    for (let i = 0; i < headers.length; i += 1) {
      obj[headers[i]] = r[i] ?? '';
    }
    return obj;
  });
  return { headers, rows: records };
}

export async function readDownloadText(download) {
  const filePath = await download.path();
  if (filePath) {
    return fs.readFileSync(filePath, 'utf-8');
  }
  const stream = await download.createReadStream();
  const chunks = [];
  for await (const chunk of stream) {
    chunks.push(Buffer.from(chunk));
  }
  return Buffer.concat(chunks).toString('utf-8');
}
