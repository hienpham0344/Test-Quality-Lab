import { APP_CONFIG } from '../config'

const baseUrl = APP_CONFIG.apiUrl

/** Error returned by the API: {"detail": {"code", "message", "fields"}} (docs/api/contracts). */
export class ApiError extends Error {
  constructor(status, code = null, fields = {}, message = `Request failed (${status})`) {
    super(message)
    this.status = status
    this.code = code
    this.fields = fields
    this.detail = message
  }
}

export { ApiError as AuthApiError }

async function readJson(response) {
  try {
    return await response.json()
  } catch {
    return null
  }
}

/**
 * Sends the request and throws ApiError for a non-2xx response; returns the raw Response otherwise.
 * `body` is sent as JSON. `rawBody` (a Blob/File) is sent unchanged with `contentType`,
 * for endpoints that read raw file bytes (e.g. CSV preview/import).
 */
async function send(path, { method = 'GET', body, rawBody, contentType, filename, accessToken, signal } = {}) {
  const headers = {}
  if (rawBody !== undefined) headers['Content-Type'] = contentType || 'application/octet-stream'
  else if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (filename !== undefined) headers['X-Filename'] = filename
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`
  let payload
  if (rawBody !== undefined) payload = rawBody
  else if (body !== undefined) payload = JSON.stringify(body)
  const response = await fetch(`${baseUrl}/api/v1${path}`, {
    method,
    headers,
    signal,
    cache: 'no-store',
    body: payload,
  })
  if (!response.ok) {
    const data = await readJson(response)
    const detail = data?.detail ?? {}
    throw new ApiError(response.status, detail.code ?? null, detail.fields ?? {}, typeof detail === 'string' ? detail : detail.message)
  }
  return response
}

async function requestWithHeaders(path, options) {
  const response = await send(path, options)
  return { data: await readJson(response), headers: response.headers }
}

/** File download: the server-built body as a Blob plus the attachment filename (or `fallbackName`). */
async function requestFile(path, options, fallbackName) {
  const response = await send(path, options)
  const disposition = response.headers?.get?.('Content-Disposition') ?? ''
  const match = /filename="?([^";]+)"?/i.exec(disposition)
  return { blob: await response.blob(), filename: match ? match[1] : fallbackName }
}

async function request(path, options) {
  return (await requestWithHeaders(path, options)).data
}

/** `?a=1&b=2` from defined, non-empty values only; '' when nothing is set. Arrays serialize as repeated params and omit when empty. */
function queryString(params = {}) {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null) continue
    if (Array.isArray(value)) {
      for (const item of value) {
        if (item === undefined || item === null) continue
        const text = typeof item === 'string' ? item.trim() : String(item)
        if (text) query.append(key, text)
      }
      continue
    }
    const text = typeof value === 'string' ? value.trim() : String(value)
    if (text) query.set(key, text)
  }
  const text = query.toString()
  return text ? `?${text}` : ''
}

function isAbortSignal(value) {
  return Boolean(value && typeof value === 'object' && 'aborted' in value)
}

function stripAllSentinel(value) {
  return typeof value === 'string' && value.trim().toUpperCase() === 'ALL' ? undefined : value
}

function totalFrom(headers, fallback) {
  const raw = headers?.get?.('X-Total-Count')
  const total = raw === null || raw === undefined ? Number.NaN : Number(raw)
  return Number.isInteger(total) && total >= 0 ? total : fallback
}

/**
 * Runs `call(accessToken)`; on 401 asks `onRefresh(session)` once for a new session and retries.
 * `onRefresh` returns the refreshed session or null. A second 401 is thrown to the caller.
 */
export async function withSessionRefresh(session, onRefresh, call) {
  try {
    return await call(session?.accessToken)
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 401 || !onRefresh) throw error
    const refreshed = await onRefresh(session)
    if (!refreshed?.accessToken) throw error
    return call(refreshed.accessToken)
  }
}

export async function getHealth() {
  const response = await fetch(`${baseUrl}/health`)
  if (!response.ok) throw new Error('API health check failed')
  return response.json()
}

// --- UC-01 registration and email verification ---
export function registerAccount({ email, password, confirmPassword, displayName }) {
  return request('/auth/register', {
    method: 'POST',
    body: {
      email,
      password,
      confirm_password: confirmPassword,
      display_name: displayName || null,
    },
  })
}

export function register(email, password, confirmPassword, displayName) {
  return registerAccount({ email, password, confirmPassword, displayName })
}

export function forgotPassword(email) {
  return request('/auth/password/forgot', { method: 'POST', body: { email } })
}

export { requestVerificationEmail as requestVerification }

export function requestVerificationEmail(email) {
  return request('/auth/verification/request', { method: 'POST', body: { email } })
}

export function verifyEmail(token) {
  return request('/auth/verify', { method: 'POST', body: { token } })
}

// --- UC-02 sessions ---
export function login(email, password) {
  return request('/auth/login', { method: 'POST', body: { email, password } })
}

export function refreshSession(refreshToken) {
  return request('/auth/refresh', { method: 'POST', body: { token: refreshToken } })
}

export function logout(accessToken) {
  return request('/auth/logout', { method: 'POST', accessToken, signal: AbortSignal.timeout(10000) })
}

export function getCurrentUser(accessToken) {
  return request('/auth/me', { accessToken })
}

// --- UC-12 password reset ---
export function resetPassword(token, newPassword) {
  return request('/auth/password/reset', {
    method: 'POST',
    body: { token, new_password: newPassword },
  })
}

export const PROJECT_PAGE_LIMIT = 100

/** FR-PRJ-003: one page of owned projects. Params: q, sort (created_at|updated_at|name), order, limit (1-100), offset. */
export async function listProjects(accessToken, { q, sort, order, limit, offset } = {}, signal) {
  const { data, headers } = await requestWithHeaders(
    `/projects${queryString({ q, sort, order, limit, offset })}`,
    { accessToken, signal },
  )
  if (!Array.isArray(data)) throw new Error('Invalid project list')
  return { items: data, total: totalFrom(headers, data.length) }
}

/** Every owned project, fetched in pages of 100 (the API maximum). Used by the dashboard summary. */
export async function listAllProjects(accessToken, { q, sort, order } = {}, signal) {
  const items = []
  for (let page = 0; page < 1000; page += 1) {
    // The first page relies on the server defaults (limit 100, offset 0); later pages page by offset.
    const paging = items.length ? { limit: PROJECT_PAGE_LIMIT, offset: items.length } : {}
    const result = await listProjects(accessToken, { q, sort, order, ...paging }, signal)
    items.push(...result.items)
    if (result.items.length < PROJECT_PAGE_LIMIT || items.length >= result.total) break
  }
  return items
}

export function getProject(accessToken, projectId, signal) {
  return request(`/projects/${encodeURIComponent(projectId)}`, { accessToken, signal })
}

export function createProject(accessToken, { name, description }, signal) {
  return request('/projects', {
    accessToken,
    method: 'POST',
    body: {
      name: typeof name === 'string' ? name.trim() : name,
      description: typeof description === 'string' ? (description.trim() || null) : (description ?? null),
    },
    signal,
  })
}

export function updateProject(accessToken, projectId, { name, description }, signal) {
  const payload = {}
  if (name !== undefined) {
    payload.name = typeof name === 'string' ? name.trim() : name
  }
  if (description !== undefined) {
    payload.description = typeof description === 'string' ? (description.trim() || null) : (description ?? null)
  }
  return request(`/projects/${encodeURIComponent(projectId)}`, {
    accessToken,
    method: 'PATCH',
    body: payload,
    signal,
  })
}

export async function getProjectHistory(accessToken, projectId, { from, to, limit, offset } = {}, signal) {
  const data = await request(
    `/projects/${encodeURIComponent(projectId)}/history${queryString({ from, to, limit, offset })}`,
    { accessToken, signal },
  )
  if (!Array.isArray(data)) throw new Error('Invalid project history')
  return data
}

// --- UC-05 Datasets & CSV input ---
/**
 * FR-CSV-001/002: the server reads the raw CSV file (UTF-8, comma or semicolon) and returns
 * `{headers, delimiter, row_count, preview_rows: [{row_number, values}]}`. Nothing is saved.
 * `delimiter` is optional (',' or ';'); omit it to let the server detect it.
 */
export function previewDatasetCsv(accessToken, projectId, file, { delimiter } = {}, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/datasets/preview${queryString({ delimiter })}`
  return request(path, { accessToken, method: 'POST', rawBody: file, contentType: 'text/csv', signal })
}

/**
 * FR-CSV-002..004/006: imports the same raw CSV file with `mapping` (canonical field -> CSV header)
 * and the delimiter returned by preview. Returns dataset revision 1 with per-row statuses and reasons.
 */
export function importDatasetCsv(accessToken, projectId, file, { mapping, delimiter } = {}, signal) {
  const query = queryString({ delimiter, mapping: JSON.stringify(mapping ?? {}) })
  const path = `/projects/${encodeURIComponent(projectId)}/datasets/import${query}`
  return request(path, { accessToken, method: 'POST', rawBody: file, contentType: 'text/csv', signal })
}

export function createDataset(accessToken, projectId, { rows }, signal) {
  return request(`/projects/${projectId}/datasets`, {
    accessToken,
    method: 'POST',
    body: { rows },
    signal,
  })
}

export async function listDatasets(accessToken, projectId, signal) {
  const data = await request(`/projects/${projectId}/datasets`, { accessToken, signal })
  if (!Array.isArray(data)) throw new Error('Invalid dataset list')
  return data
}

export function getDataset(accessToken, projectId, datasetId, signal) {
  return request(`/projects/${projectId}/datasets/${datasetId}`, { accessToken, signal })
}

export function getDatasetVersion(accessToken, projectId, datasetId, revision, signal) {
  return request(`/projects/${projectId}/datasets/${datasetId}/versions/${revision}`, { accessToken, signal })
}

export function selectDatasetRows(accessToken, projectId, datasetId, rowNumbers, signal) {
  return request(`/projects/${projectId}/datasets/${datasetId}/selection`, {
    accessToken,
    method: 'POST',
    body: { row_numbers: rowNumbers },
    signal,
  })
}

export function linkDatasetReference(accessToken, projectId, datasetId, sourceId, revision, signal) {
  return request(`/projects/${projectId}/datasets/${datasetId}/reference`, {
    accessToken,
    method: 'POST',
    body: { source_id: sourceId, revision },
    signal,
  })
}

// --- UC-04 Sources & Python input ---
/** UC-04: Server validates Python syntax and returns available functions. Never execute uploaded code in the browser. */
export function uploadPythonSource(accessToken, projectId, file, signal) {
  return request(`/projects/${encodeURIComponent(projectId)}/sources`, {
    method: 'POST', accessToken, rawBody: file, filename: file.name, contentType: 'text/x-python', signal,
  })
}

export function createPythonSource(accessToken, projectId, code, signal) {
  return request(`/projects/${encodeURIComponent(projectId)}/sources`, {
    method: 'POST',
    accessToken,
    body: { code },
    signal,
  })
}

export function listPythonSources(accessToken, projectId, signal) {
  return request(`/projects/${encodeURIComponent(projectId)}/sources`, { accessToken, signal })
}

export function createSourceVersion(accessToken, projectId, sourceId, code, signal) {
  const body = code && typeof code === 'object' ? code : { code }
  return request(`/projects/${encodeURIComponent(projectId)}/sources/${encodeURIComponent(sourceId)}/versions`, {
    accessToken,
    method: 'POST',
    body,
    signal,
  })
}

export function listSourceVersions(accessToken, projectId, sourceId, signal) {
  return request(`/projects/${encodeURIComponent(projectId)}/sources/${encodeURIComponent(sourceId)}/versions`, {
    accessToken,
    signal,
  })
}

export function getSourceVersion(accessToken, projectId, sourceId, revision, signal) {
  return request(
    `/projects/${encodeURIComponent(projectId)}/sources/${encodeURIComponent(sourceId)}/versions/${encodeURIComponent(revision)}`,
    {
      accessToken,
      signal,
    },
  )
}

export function getPythonSource(accessToken, projectId, source, signal) {
  return getSourceVersion(accessToken, projectId, source.id, source.current_revision, signal)
}

export function listAiProviders(accessToken, projectId, signal) {
  return request(`/projects/${encodeURIComponent(projectId)}/ai-configs/providers`, { accessToken, signal })
}

export function listAiConfigs(accessToken, projectId, signal) {
  return request(`/projects/${encodeURIComponent(projectId)}/ai-configs`, { accessToken, signal })
}

function redactSecretError(error, apiKey) {
  if (!(error instanceof ApiError) || typeof apiKey !== 'string' || !apiKey) return error
  const redact = (value) => typeof value === 'string' ? value.replaceAll(apiKey, '[REDACTED]') : value
  const fields = Object.fromEntries(Object.entries(error.fields).map(([field, message]) => [redact(field), redact(message)]))
  return new ApiError(error.status, redact(error.code), fields, redact(error.message))
}

export async function upsertAiConfig(accessToken, projectId, provider, payload, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/ai-configs/${encodeURIComponent(provider)}`
  const apiKey = payload?.api_key

  try {
    return await request(path, { accessToken, method: 'PUT', body: payload, signal })
  } catch (error) {
    throw redactSecretError(error, apiKey)
  }
}

export function listAiProviderModels(accessToken, projectId, provider, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/ai-configs/${encodeURIComponent(provider)}/models`
  return request(path, { accessToken, signal })
}

export async function fetchAiProviderModels(accessToken, projectId, provider, payload = {}, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/ai-configs/${encodeURIComponent(provider)}/models`
  const apiKey = payload?.api_key

  try {
    return await request(path, { accessToken, method: 'POST', body: payload, signal })
  } catch (error) {
    throw redactSecretError(error, apiKey)
  }
}

export function rotateAiConfigEncryption(accessToken, projectId, provider, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/ai-configs/${encodeURIComponent(provider)}/rotate-encryption`
  return request(path, { accessToken, method: 'POST', signal })
}

export function deleteAiConfig(accessToken, projectId, provider, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/ai-configs/${encodeURIComponent(provider)}`
  return request(path, { accessToken, method: 'DELETE', signal })
}

export function listPrompts(accessToken, projectId, signal) {
  return request(`/projects/${encodeURIComponent(projectId)}/prompts`, { accessToken, signal })
}

export function getPromptReadiness(accessToken, projectId, signal) {
  return request(`/projects/${encodeURIComponent(projectId)}/prompts/readiness`, { accessToken, signal })
}

export function normalizePromptVersion(version) {
  if (!version || typeof version !== 'object') return version
  return {
    ...version,
    origin: typeof version.origin === 'string' && version.origin ? version.origin : 'LEGACY_UNKNOWN',
    output_schema: version.output_schema ?? null,
    schema_version: version.schema_version ?? null,
  }
}

function sanitizeDefinedFields(payload) {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) return payload
  return Object.fromEntries(Object.entries(payload).filter(([, value]) => value !== undefined))
}

export function listPromptVersions(accessToken, projectId, strategy, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/prompts/${encodeURIComponent(strategy)}/versions`
  return request(path, { accessToken, signal })
}

export function createPromptVersion(accessToken, projectId, strategy, payload, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/prompts/${encodeURIComponent(strategy)}/versions`
  return request(path, { accessToken, method: 'POST', body: sanitizeDefinedFields(payload), signal })
}

export function approvePromptVersion(accessToken, projectId, strategy, version, payloadOrSignal, maybeSignal) {
  const signal = isAbortSignal(payloadOrSignal) ? payloadOrSignal : maybeSignal
  const body = !isAbortSignal(payloadOrSignal) && payloadOrSignal && typeof payloadOrSignal === 'object'
    ? sanitizeDefinedFields(payloadOrSignal)
    : undefined
  const path = `/projects/${encodeURIComponent(projectId)}/prompts/${encodeURIComponent(strategy)}/versions/${encodeURIComponent(version)}/approve`
  return request(path, { accessToken, method: 'POST', body, signal })
}

export function finalizePromptBundle(accessToken, projectId, payload, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/prompts/bundles/finalize`
  return request(path, { accessToken, method: 'POST', body: payload, signal })
}

export function renderPromptPreview(accessToken, projectId, strategy, context, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/prompts/${encodeURIComponent(strategy)}/render`
  return request(path, { accessToken, method: 'POST', body: { context }, signal })
}

export async function getGenerationProgress(accessToken, projectId, signal) {
  const data = await request(`/projects/${encodeURIComponent(projectId)}/generation`, { accessToken, signal })
  if (!Array.isArray(data?.approved_snapshots) || !Array.isArray(data?.runs) || typeof data?.launch_enabled !== 'boolean') {
    throw new Error('Invalid generation response')
  }
  return data
}

export async function getGenerationArtifacts(accessToken, projectId, runId, signal) {
  const project = encodeURIComponent(projectId)
  const run = encodeURIComponent(runId)
  const data = await request(`/projects/${project}/generation/runs/${run}/artifacts`, { accessToken, signal })
  if (!data || !['raw_response', 'parsed_test'].every((field) =>
    data[field] === null || typeof data[field] === 'string')) {
    throw new Error('Invalid generation artifacts response')
  }
  return data
}

export function startGeneration(accessToken, projectId, snapshotId, requestId) {
  return request(`/projects/${encodeURIComponent(projectId)}/generation`, {
    accessToken, method: 'POST', body: { snapshot_id: snapshotId, request_id: requestId },
  })
}

export function cancelGenerationJob(accessToken, projectId, jobId, reason, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/generation/jobs/${encodeURIComponent(jobId)}/cancel`
  const trimmedReason = reason?.trim()
  return request(path, { accessToken, method: 'POST', body: trimmedReason ? { reason: trimmedReason } : undefined, signal })
}

// --- UC-08 Execution status and cancellation (S5) ---
export async function listExecutions(accessToken, projectId, signal) {
  const data = await request(`/projects/${projectId}/executions`, { accessToken, signal })
  if (!Array.isArray(data)) throw new Error('Invalid execution list')
  return data
}

export async function getExecution(accessToken, projectId, executionId, signal) {
  const data = await request(`/projects/${projectId}/executions/${executionId}`, { accessToken, signal })
  if (!data || typeof data !== 'object' || Array.isArray(data) || typeof data.id !== 'string') {
    throw new Error('Invalid execution response')
  }
  return data
}

export function triggerExecution(
  accessToken,
  projectId,
  { generationRunId, datasetId, sourceId, suiteName } = {},
  signal,
) {
  return request(`/projects/${encodeURIComponent(projectId)}/executions`, {
    accessToken,
    method: 'POST',
    body: {
      generation_run_id: generationRunId || null,
      dataset_id: datasetId || null,
      source_id: sourceId || null,
      suite_name: suiteName || 'Test Suite Execution',
    },
    signal,
  })
}

export function cancelExecution(accessToken, projectId, executionId, { reason } = {}, signal) {
  return request(`/projects/${projectId}/executions/${executionId}/cancel`, {
    accessToken,
    method: 'POST',
    body: {
      reason: reason || 'Cancelled by user',
    },
    signal,
  })
}

export function normalizeExperimentConfig(config) {
  if (!config || typeof config !== 'object' || Array.isArray(config)) return config
  const isCsvOnly = config.input_mode === 'CSV_ONLY' || config.source_id === null
  if (!isCsvOnly) return { ...config }
  const normalized = { ...config, source_id: null }
  if (Object.hasOwn(config, 'source_revision')) {
    if (config.source_revision === '' || config.source_revision === undefined) {
      normalized.source_revision = null
    }
  } else if (config.input_mode === 'CSV_ONLY') {
    normalized.source_revision = null
  }
  return normalized
}

function normalizeExperimentPayload(payload) {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) return payload
  if (!Object.hasOwn(payload, 'config') || !payload.config || typeof payload.config !== 'object') {
    return payload
  }
  return { ...payload, config: normalizeExperimentConfig(payload.config) }
}

export function validateExperimentConfig(accessToken, projectId, config, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/experiments/validate`
  return request(path, { accessToken, method: 'POST', body: normalizeExperimentConfig(config), signal })
}

export function createProjectExperiment(accessToken, projectId, payload, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/experiments`
  return request(path, { accessToken, method: 'POST', body: normalizeExperimentPayload(payload), signal })
}

export async function listProjectExperiments(accessToken, projectId, { status, order, limit, offset }, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/experiments`
  const { data, headers } = await requestWithHeaders(path + queryString({ status, order, limit, offset }), { accessToken, signal })
  if (!Array.isArray(data)) throw new Error('Invalid experiments response')
  return { items: data, total: totalFrom(headers, data.length) }
}

export function getProjectExperiment(accessToken, projectId, experimentId, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/experiments/${encodeURIComponent(experimentId)}`
  return request(path, { accessToken, signal })
}

export function patchProjectExperiment(accessToken, projectId, experimentId, payload, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/experiments/${encodeURIComponent(experimentId)}`
  return request(path, { accessToken, method: 'PATCH', body: normalizeExperimentPayload(payload), signal })
}

export function freezeExperimentSnapshot(accessToken, projectId, experimentId, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/experiments/${encodeURIComponent(experimentId)}/snapshots`
  return request(path, { accessToken, method: 'POST', signal })
}

export async function listExperimentSnapshots(accessToken, projectId, experimentId, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/experiments/${encodeURIComponent(experimentId)}/snapshots`
  const data = await request(path, { accessToken, signal })
  if (!Array.isArray(data)) throw new Error('Invalid experiment snapshots response')
  return data
}

export function getExperimentSnapshot(accessToken, projectId, experimentId, snapshotId, signal) {
  const path = `/projects/${encodeURIComponent(projectId)}/experiments/${encodeURIComponent(experimentId)}/snapshots/${encodeURIComponent(snapshotId)}`
  return request(path, { accessToken, signal })
}

// --- UC-11 Results dashboard, history and filters (S7, FR-RPT-001/002/003) ---
function reportsPath(projectId) {
  return `/projects/${encodeURIComponent(projectId)}/reports`
}

export async function getProjectRunCount(accessToken, projectId, signal) {
  const data = await request(`${reportsPath(projectId)}/summary`, { accessToken, signal })
  if (!Number.isInteger(data?.total_runs) || data.total_runs < 0) throw new Error('Invalid report run count')
  return data.total_runs
}

/**
 * FR-RPT-001/002/003: every run of the project (generation outcome + evaluated metrics) with the summary.
 * Metric values are numbers or the state strings 'N/A' | 'FAILED' | 'TIMEOUT' (never coerced to 0).
 * Errors are thrown; there is no silent fallback to other data.
 */
export async function getProjectResults(accessToken, projectId, filtersOrSignal, maybeSignal) {
  const signal = isAbortSignal(filtersOrSignal) ? filtersOrSignal : maybeSignal
  const filters = !isAbortSignal(filtersOrSignal) && filtersOrSignal && typeof filtersOrSignal === 'object'
    ? filtersOrSignal
    : {}
  const query = queryString({
    experiment_id: stripAllSentinel(filters.experimentId),
    snapshot_id: stripAllSentinel(filters.snapshotId),
    status: stripAllSentinel(filters.status),
    strategy: stripAllSentinel(filters.strategy),
    provider: stripAllSentinel(filters.provider),
    model: stripAllSentinel(filters.model),
    function_name: filters.functionName,
    from: filters.from,
    to: filters.to,
    search: filters.search,
  })
  const data = await request(`${reportsPath(projectId)}/results${query}`, { accessToken, signal })
  if (!data || !Array.isArray(data.runs)) throw new Error('Invalid results response')
  return data
}

/** FR-RPT-001: planned vs actual runs, counts per status, UNCONFIRMED jobs and the position of every run. */
export async function getReportProgress(accessToken, projectId, { snapshotId, experimentId } = {}, signal) {
  const data = await request(`${reportsPath(projectId)}/progress${queryString({ snapshot_id: snapshotId, experiment_id: experimentId })}`, { accessToken, signal })
  if (!data || !Number.isInteger(data.planned_runs) || !Number.isInteger(data.total_runs) || !data.by_status ||
    !Array.isArray(data.unconfirmed_jobs) || !Array.isArray(data.runs)) {
    throw new Error('Invalid progress response')
  }
  return data
}

/**
 * FR-RPT-003: one page of the owner's run history, newest first; `total` comes from `X-Total-Count`.
 * Filters: experimentId, snapshotId, status, strategy, provider, model, functionName, from, to, limit (1-200), offset.
 */
export async function getReportHistory(accessToken, projectId, filters = {}, signal) {
  const { experimentId, snapshotId, status, strategy, provider, model, functionName, from, to, search, limit, offset } = filters
  const query = queryString({
    experiment_id: experimentId, snapshot_id: snapshotId, status, strategy, provider, model,
    function_name: functionName, from, to, search, limit, offset,
  })
  const { data, headers } = await requestWithHeaders(`${reportsPath(projectId)}/history${query}`, { accessToken, signal })
  if (!Array.isArray(data)) throw new Error('Invalid history response')
  return { items: data, total: totalFrom(headers, data.length) }
}

/**
 * FR-EVL-006 / FR-RPT-004: comparable L1-L5 summary per model and function. The server never ranks strategies.
 * Accepts either a string `snapshotId` or an options object `{ snapshotId, experimentId, snapshotIds }`.
 */
export async function getStrategySummary(accessToken, projectId, snapshotIdOrOpts, maybeSignal) {
  let opts = {}
  let signal = maybeSignal
  if (typeof snapshotIdOrOpts === 'string') {
    opts = { snapshotId: snapshotIdOrOpts }
  } else if (isAbortSignal(snapshotIdOrOpts)) {
    signal = snapshotIdOrOpts
  } else if (snapshotIdOrOpts && typeof snapshotIdOrOpts === 'object') {
    opts = snapshotIdOrOpts
  }
  const normalizedSnapshotId = stripAllSentinel(opts.snapshotId)
  const normalizedExperimentId = stripAllSentinel(opts.experimentId)
  const query = queryString({
    snapshot_id: normalizedSnapshotId,
    experiment_id: normalizedExperimentId,
    snapshot_ids: opts.snapshotIds,
  })
  const data = await request(`${reportsPath(projectId)}/strategy-summary${query}`, { accessToken, signal })
  if (!data || !Array.isArray(data.groups)) {
    throw new Error('Invalid strategy summary response')
  }
  return data
}

/**
 * FR-RPT-005: server-built, formula-safe runs CSV, filtered with the same rules as `/reports/history`
 * (plus `search`). Omit `status` for all runs; `ALL` is rejected. Returns { blob, filename }.
 */
export function downloadRunsCsv(accessToken, projectId, filters = {}, signal) {
  const { experimentId, snapshotId, status, strategy, provider, model, functionName, from, to, search } = filters
  const query = queryString({
    experiment_id: experimentId, snapshot_id: snapshotId, status, strategy, provider, model,
    function_name: functionName, from, to, search,
  })
  return requestFile(`${reportsPath(projectId)}/exports/runs.csv${query}`, { accessToken, signal }, `project-${projectId}-runs.csv`)
}

/**
 * FR-RPT-005: server-built, formula-safe strategy comparison CSV. Returns { blob, filename }.
 * Supports both 3-arg `(accessToken, projectId, signal)` and 4-arg `(accessToken, projectId, opts, signal)`.
 */
export function downloadStrategyComparisonCsv(accessToken, projectId, optsOrSignal, maybeSignal) {
  const signal = isAbortSignal(optsOrSignal) ? optsOrSignal : maybeSignal
  const opts = !isAbortSignal(optsOrSignal) && optsOrSignal && typeof optsOrSignal === 'object' ? optsOrSignal : {}
  const query = queryString({
    snapshot_id: stripAllSentinel(opts.snapshotId),
    experiment_id: stripAllSentinel(opts.experimentId),
    snapshot_ids: opts.snapshotIds,
    model: stripAllSentinel(opts.model),
    baseline_strategy: opts.baselineStrategy,
    strategies: opts.strategies,
  })
  return requestFile(
    `${reportsPath(projectId)}/exports/strategy-comparison.csv${query}`,
    { accessToken, signal },
    `project-${projectId}-strategy-comparison.csv`,
  )
}

/** FR-RPT-006: deletes one run's response, artifact and metrics; returns the recomputed report summary. */
export function deleteReportRun(accessToken, projectId, runId, signal) {
  return request(`${reportsPath(projectId)}/runs/${encodeURIComponent(runId)}`, { accessToken, method: 'DELETE', signal })
}

// --- UC-10 Quality evaluation and assertion reviews (S6, FE-06, FR-EVL-001..007, NFR-REP-001) ---
export const APPENDIX_D_METRIC_KEYS = Object.freeze([
  'structural_validity',
  'syntax_validity',
  'pytest_collection',
  'runtime_pass_rate',
  'line_coverage',
  'branch_coverage',
  'mutation_score',
  'assertion_quality',
  'execution_duration',
  'generation_success_rate',
])

export const METRIC_KEYS = APPENDIX_D_METRIC_KEYS
export const METRIC_STATES = Object.freeze(['MEASURED', 'N/A', 'FAILED', 'TIMEOUT'])

export function canonicalMetricName(name) {
  if (typeof name !== 'string') return ''
  const trimmed = name.trim()
  if (trimmed === 'generation_success') return 'generation_success_rate'
  return trimmed
}

export function normalizeMetricRecord(record) {
  if (!record || typeof record !== 'object') return record
  const canonical = canonicalMetricName(record.metric_name ?? record.metric ?? '')
  const state = typeof record.state === 'string' && METRIC_STATES.includes(record.state)
    ? record.state
    : record.state
  const numericValue = state === 'MEASURED' && typeof record.numeric_value === 'number' && Number.isFinite(record.numeric_value)
    ? record.numeric_value
    : null
  return {
    ...record,
    canonical_metric_name: canonical,
    numeric_value: numericValue,
  }
}

export function indexMetricsByCanonicalName(records) {
  const indexed = Object.fromEntries(APPENDIX_D_METRIC_KEYS.map((key) => [key, null]))
  if (!Array.isArray(records)) return indexed
  for (const raw of records) {
    if (!raw || typeof raw !== 'object') continue
    const normalized = normalizeMetricRecord(raw)
    const key = normalized.canonical_metric_name
    if (!key) continue
    const rawName = typeof raw.metric_name === 'string' ? raw.metric_name.trim() : ''
    if (key === 'generation_success_rate' && rawName === 'generation_success' && indexed[key] !== null) {
      continue
    }
    indexed[key] = normalized
  }
  return indexed
}

function evaluationsPath(projectId) {
  return `/projects/${encodeURIComponent(projectId)}/evaluations`
}

function assertRunEvaluation(data) {
  if (!data || typeof data.run_id !== 'string' || !Array.isArray(data.metric_records)) {
    throw new Error('Invalid run evaluation response')
  }
  return data
}

/**
 * Persisted evaluation of one generation run. 404 NOT_FOUND: the run is not evaluated yet, or not owned.
 * Supports both `(accessToken, projectId, runId, signal)` and `(accessToken, projectId, runId, { executionId }, signal)`.
 */
export async function getRunEvaluation(accessToken, projectId, runId, optsOrSignal, maybeSignal) {
  const signal = isAbortSignal(optsOrSignal) ? optsOrSignal : maybeSignal
  const opts = !isAbortSignal(optsOrSignal) && optsOrSignal && typeof optsOrSignal === 'object' ? optsOrSignal : {}
  const path = `${evaluationsPath(projectId)}/runs/${encodeURIComponent(runId)}${queryString({ execution_id: opts.executionId })}`
  return assertRunEvaluation(await request(path, { accessToken, signal }))
}

export function getAssertionReviews(accessToken, projectId, runId, signal) {
  const path = `${evaluationsPath(projectId)}/runs/${encodeURIComponent(runId)}/assertion-reviews`
  return request(path, { accessToken, signal })
}

export function upsertAssertionReviews(accessToken, projectId, runId, reviews, signal) {
  const path = `${evaluationsPath(projectId)}/runs/${encodeURIComponent(runId)}/assertion-reviews`
  return request(path, {
    accessToken,
    method: 'PUT',
    body: { reviews },
    signal,
  })
}

/**
 * Evaluates a run using trusted stored generation/execution evidence. Without a payload no request body is sent.
 */
export async function evaluateRun(accessToken, projectId, runId, payloadOrSignal, maybeSignal) {
  const signal = isAbortSignal(payloadOrSignal) ? payloadOrSignal : maybeSignal
  const body = !isAbortSignal(payloadOrSignal) && payloadOrSignal !== undefined && payloadOrSignal !== null
    ? payloadOrSignal
    : undefined
  const path = `${evaluationsPath(projectId)}/runs/${encodeURIComponent(runId)}/evaluate`
  return assertRunEvaluation(await request(path, { accessToken, method: 'POST', body, signal }))
}

/** Evaluates a frozen experiment snapshot without accepting spoofed runtime traces. */
export function evaluateSnapshot(accessToken, projectId, snapshotId, payloadOrSignal, maybeSignal) {
  const signal = isAbortSignal(payloadOrSignal) ? payloadOrSignal : maybeSignal
  const body = !isAbortSignal(payloadOrSignal) && payloadOrSignal !== undefined && payloadOrSignal !== null
    ? payloadOrSignal
    : undefined
  const path = `${evaluationsPath(projectId)}/snapshots/${encodeURIComponent(snapshotId)}/evaluate`
  return request(path, { accessToken, method: 'POST', body, signal })
}

/** FR-EVL-005: recomputes the snapshot-level generation success metric from the evaluated runs. */
export async function computeSnapshotGenerationSuccess(accessToken, projectId, snapshotId, payloadOrSignal, maybeSignal) {
  const signal = isAbortSignal(payloadOrSignal) ? payloadOrSignal : maybeSignal
  const body = !isAbortSignal(payloadOrSignal) && payloadOrSignal !== undefined && payloadOrSignal !== null
    ? payloadOrSignal
    : undefined
  const path = `${evaluationsPath(projectId)}/snapshots/${encodeURIComponent(snapshotId)}/generation-success`
  const data = await request(path, { accessToken, method: 'POST', body, signal })
  if (!data || typeof data.metric !== 'object' || data.metric === null) throw new Error('Invalid generation success response')
  return data
}

// --- Audit trail and integrity (SRS §4.8, NFR-OBS-001, NFR-DAT) ---
/** The signed-in user's own audit events, newest first. `from`/`to`: YYYY-MM-DD or ISO 8601; `limit` 1..200. */
export async function listAuditEvents(accessToken, { action, from, to, limit, offset } = {}, signal) {
  const data = await request(`/audit-events${queryString({ action, from, to, limit, offset })}`, { accessToken, signal })
  if (!Array.isArray(data)) throw new Error('Invalid audit events response')
  return data
}

/** Recomputes the SHA-256 digests of the project's stored records and artifacts (read-only). */
export async function verifyProjectIntegrity(accessToken, projectId, signal) {
  const data = await request(`/projects/${encodeURIComponent(projectId)}/audit/integrity`, { accessToken, signal })
  if (!data || typeof data.ok !== 'boolean' || !Array.isArray(data.violations)) throw new Error('Invalid integrity response')
  return data
}
