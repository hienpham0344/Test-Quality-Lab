import { afterEach, describe, expect, it, vi } from 'vitest'
import { APP_CONFIG } from '../../src/config'
import {
  ApiError,
  AuthApiError,
  approvePromptVersion,
  cancelGenerationJob,
  createProjectExperiment,
  createPromptVersion,
  deleteAiConfig,
  finalizePromptBundle,
  freezeExperimentSnapshot,
  getExperimentSnapshot,
  getPromptReadiness,
  listAiConfigs,
  listAiProviders,
  listPromptVersions,
  listPrompts,
  patchProjectExperiment,
  renderPromptPreview,
  rotateAiConfigEncryption,
  upsertAiConfig,
  validateExperimentConfig,
} from '../../src/services/api'

const token = 'test-access-token'
const projectId = 'project/ #'
const projectUrl = `${APP_CONFIG.apiUrl}/api/v1/projects/project%2F%20%23`
const provider = 'provider/?'
const strategy = 'L1/?'
const version = '2/#'
const experimentId = 'experiment/+#'
const snapshotId = 'snapshot/ ?'
const jobId = 'job/ #'
const signal = new AbortController().signal

const aiConfig = {
  api_key: 'synthetic-key-for-tests',
  default_model: 'test-model',
  default_params: { temperature: 0 },
}
const promptVersion = { user_template: 'Example test fixture', notes: 'Draft' }
const bundle = {
  strategies: [{ strategy: 'L1', user_template: 'Example test fixture', review_notes: 'Checked', placeholder_verified: true }],
}
const context = { function_name: 'sum_values' }
const config = {
  source_id: '11111111-1111-4111-8111-111111111111',
  source_revision: 1,
  function_names: ['sum_values'],
  models: [{ provider: 'openai', model: 'test-model' }],
  strategies: ['L1'],
}
const experiment = { name: 'Demo', config }
const patch = { description: null, name: 'Updated demo' }

function stubFetch(status, data) {
  const body = data === undefined ? null : JSON.stringify(data)
  const fetchMock = vi.fn().mockResolvedValue(new Response(body, { status }))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function expectRequest(fetchMock, method, path, body) {
  expect(fetchMock).toHaveBeenCalledTimes(1)
  const [url, options] = fetchMock.mock.calls[0]
  const headers = { Authorization: `Bearer ${token}` }
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  expect(url).toBe(`${projectUrl}${path}`)
  expect(options.method).toBe(method)
  expect(options.headers).toEqual(headers)
  expect(options.signal).toBe(signal)
  if (body === undefined) {
    expect(options.body).toBeUndefined()
  } else {
    expect(JSON.parse(options.body)).toEqual(body)
  }
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('Phase 1 API requests', () => {
  it.each([
    [listAiProviders, 'GET', '/ai-configs/providers', []],
    [listAiConfigs, 'GET', '/ai-configs', []],
    [upsertAiConfig, 'PUT', '/ai-configs/provider%2F%3F', [provider, aiConfig], aiConfig],
    [rotateAiConfigEncryption, 'POST', '/ai-configs/provider%2F%3F/rotate-encryption', [provider]],
    [listPrompts, 'GET', '/prompts', []],
    [getPromptReadiness, 'GET', '/prompts/readiness', []],
    [listPromptVersions, 'GET', '/prompts/L1%2F%3F/versions', [strategy]],
    [createPromptVersion, 'POST', '/prompts/L1%2F%3F/versions', [strategy, promptVersion], promptVersion],
    [approvePromptVersion, 'POST', '/prompts/L1%2F%3F/versions/2%2F%23/approve', [strategy, version]],
    [finalizePromptBundle, 'POST', '/prompts/bundles/finalize', [bundle], bundle],
    [renderPromptPreview, 'POST', '/prompts/L1%2F%3F/render', [strategy, context], { context }],
    [validateExperimentConfig, 'POST', '/experiments/validate', [config], config],
    [createProjectExperiment, 'POST', '/experiments', [experiment], experiment],
    [patchProjectExperiment, 'PATCH', '/experiments/experiment%2F%2B%23', [experimentId, patch], patch],
    [freezeExperimentSnapshot, 'POST', '/experiments/experiment%2F%2B%23/snapshots', [experimentId]],
    [getExperimentSnapshot, 'GET', '/experiments/experiment%2F%2B%23/snapshots/snapshot%2F%20%3F', [experimentId, snapshotId]],
    [cancelGenerationJob, 'POST', '/generation/jobs/job%2F%20%23/cancel', [jobId, '  No longer needed  '], { reason: 'No longer needed' }],
  ])('%s sends %s %s', async (call, method, path, args, body) => {
    const data = { id: 'result' }
    const fetchMock = stubFetch(200, data)

    await expect(call(token, projectId, ...args, signal)).resolves.toEqual(data)
    expectRequest(fetchMock, method, path, body)
  })

  it('returns null for deleteAiConfig on an empty HTTP 204 response', async () => {
    const fetchMock = stubFetch(204)

    await expect(deleteAiConfig(token, projectId, provider, signal)).resolves.toBeNull()
    expectRequest(fetchMock, 'DELETE', '/ai-configs/provider%2F%3F')
  })

  it.each([undefined, null, '', ' \t\n '])('omits the cancellation body for reason %j', async (reason) => {
    const fetchMock = stubFetch(200, { status: 'cancelled' })

    await cancelGenerationJob(token, projectId, jobId, reason, signal)
    expectRequest(fetchMock, 'POST', '/generation/jobs/job%2F%20%23/cancel')
  })
})

describe('Phase 1 API errors', () => {
  it.each([
    [401, AuthApiError, 'AUTH_SESSION_INVALID', 'Session expired', {}, () => listPrompts(token, projectId, signal)],
    [409, ApiError, 'GENERATION_CONFLICT', 'Job already finished', { status: 'completed' },
      () => cancelGenerationJob(token, projectId, jobId, undefined, signal)],
    [422, ApiError, 'INPUT_INVALID', 'Invalid request', { default_model: 'Required' },
      () => upsertAiConfig(token, projectId, provider, aiConfig, signal)],
    [503, ApiError, 'SERVICE_UNAVAILABLE', 'Vault unavailable', {},
      () => rotateAiConfigEncryption(token, projectId, provider, signal)],
  ])('propagates HTTP %i with its code, message and fields', async (status, ErrorType, code, message, fields, call) => {
    stubFetch(status, { detail: { code, message, fields } })

    const result = call()
    await expect(result).rejects.toBeInstanceOf(ErrorType)
    await expect(result).rejects.toMatchObject({ status, code, message, detail: message, fields })
  })

  it('redacts a reflected api_key from structured errors and emits no console logs', async () => {
    const logs = ['log', 'info', 'warn', 'error', 'debug'].map((method) => vi.spyOn(console, method).mockImplementation(() => {}))
    const apiKey = aiConfig.api_key
    stubFetch(422, {
      detail: {
        code: 'INPUT_INVALID',
        message: `Rejected ${apiKey}`,
        fields: { api_key: `Invalid value ${apiKey}`, default_model: 'Required' },
      },
    })

    const error = await upsertAiConfig(token, projectId, provider, aiConfig, signal).catch((caught) => caught)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({
      status: 422,
      code: 'INPUT_INVALID',
      message: 'Rejected [REDACTED]',
      detail: 'Rejected [REDACTED]',
      fields: { api_key: 'Invalid value [REDACTED]', default_model: 'Required' },
    })
    expect(error.stack).not.toContain(apiKey)
    for (const log of logs) expect(log).not.toHaveBeenCalled()
  })

  it('redacts a reflected api_key from string error details', async () => {
    stubFetch(503, { detail: `Cannot save ${aiConfig.api_key}` })

    await expect(upsertAiConfig(token, projectId, provider, aiConfig, signal)).rejects.toMatchObject({
      status: 503,
      code: null,
      message: 'Cannot save [REDACTED]',
      detail: 'Cannot save [REDACTED]',
    })
  })
})
