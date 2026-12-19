import { afterEach, describe, expect, it, vi } from 'vitest'
import { APP_CONFIG } from '../../src/config'
import {
  APPENDIX_D_METRIC_KEYS,
  ApiError,
  canonicalMetricName,
  computeSnapshotGenerationSuccess,
  evaluateRun,
  evaluateSnapshot,
  getRunEvaluation,
  indexMetricsByCanonicalName,
  normalizeMetricRecord,
} from '../../src/services/api'

const token = 'test-access-token'
const projectUrl = `${APP_CONFIG.apiUrl}/api/v1/projects/project%2F%20%23/evaluations`
const evaluation = { run_id: 'run-1', project_id: 'p', metric_records: [], assertion_details: { score: null, summary: {}, assertions: [] } }

function mockFetch(body, status = 200) {
  const fetchMock = vi.fn().mockResolvedValue(Response.json(body, { status }))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => vi.unstubAllGlobals())

describe('evaluation api client', () => {
  it('gets a persisted run evaluation with an encoded path and bearer token', async () => {
    const fetchMock = mockFetch(evaluation)
    await expect(getRunEvaluation(token, 'project/ #', 'run/?', undefined)).resolves.toEqual(evaluation)
    const [url, options] = fetchMock.mock.calls[0]
    expect(url).toBe(`${projectUrl}/runs/run%2F%3F`)
    expect(options.method).toBe('GET')
    expect(options.headers.Authorization).toBe(`Bearer ${token}`)
  })

  it('throws ApiError with status and code when the run is not evaluated', async () => {
    mockFetch({ detail: { code: 'NOT_FOUND', message: 'Not found', fields: {} } }, 404)
    const error = await getRunEvaluation(token, 'project/ #', 'run-1').catch((e) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error.status).toBe(404)
    expect(error.code).toBe('NOT_FOUND')
  })

  it('rejects a malformed evaluation body', async () => {
    mockFetch({ run_id: 'run-1' })
    await expect(getRunEvaluation(token, 'p', 'run-1')).rejects.toThrow('Invalid run evaluation response')
  })

  it('evaluates a run with POST and no body when no payload is given', async () => {
    const fetchMock = mockFetch(evaluation)
    await evaluateRun(token, 'project/ #', 'run-1')
    const [url, options] = fetchMock.mock.calls[0]
    expect(url).toBe(`${projectUrl}/runs/run-1/evaluate`)
    expect(options.method).toBe('POST')
    expect(options.body).toBeUndefined()
  })

  it('maps 422 INPUT_INVALID from evaluate', async () => {
    mockFetch({ detail: { code: 'INPUT_INVALID', message: 'bad', fields: { coverage_report: 'x' } } }, 422)
    const error = await evaluateRun(token, 'p', 'run-1', { run_status: 'COMPLETED' }).catch((e) => e)
    expect(error.status).toBe(422)
    expect(error.fields).toEqual({ coverage_report: 'x' })
  })

  it('computes snapshot generation success', async () => {
    const body = { snapshot_id: 's', valid_runs: 0, total_planned_runs: 2, evaluated_runs: 2, metric: { state: 'MEASURED', numeric_value: 0 } }
    const fetchMock = mockFetch(body)
    await expect(computeSnapshotGenerationSuccess(token, 'project/ #', 'snap/1')).resolves.toEqual(body)
    expect(fetchMock.mock.calls[0][0]).toBe(`${projectUrl}/snapshots/snap%2F1/generation-success`)
    expect(fetchMock.mock.calls[0][1].method).toBe('POST')
  })

  it('supports AbortSignal on evaluateRun and evaluateSnapshot without fabricating request bodies', async () => {
    const controller = new AbortController()
    const fetchMock = mockFetch(evaluation)
    await evaluateRun(token, 'project/ #', 'run-1', controller.signal)
    expect(fetchMock.mock.calls[0][1].body).toBeUndefined()
    expect(fetchMock.mock.calls[0][1].signal).toBe(controller.signal)

    await evaluateSnapshot(token, 'project/ #', 'snap-2', controller.signal)
    expect(fetchMock.mock.calls[1][0]).toBe(`${projectUrl}/snapshots/snap-2/evaluate`)
    expect(fetchMock.mock.calls[1][1].body).toBeUndefined()
    expect(fetchMock.mock.calls[1][1].signal).toBe(controller.signal)
  })

  it('indexes all 10 Appendix D metrics while keeping numeric zero distinct from N/A, FAILED, and TIMEOUT', () => {
    expect(APPENDIX_D_METRIC_KEYS).toHaveLength(10)
    expect(canonicalMetricName('generation_success')).toBe('generation_success_rate')
    expect(normalizeMetricRecord({ metric_name: 'syntax_validity', state: 'MEASURED', numeric_value: 0 }).numeric_value).toBe(0)
    expect(normalizeMetricRecord({ metric_name: 'pytest_collection', state: 'N/A', numeric_value: null }).numeric_value).toBeNull()
    const byName = indexMetricsByCanonicalName([
      { metric_name: 'structural_validity', state: 'MEASURED', numeric_value: 100 },
      { metric_name: 'pytest_collection', state: 'N/A', numeric_value: null, reason: 'SANDBOX_DISABLED' },
      { metric_name: 'execution_duration', state: 'TIMEOUT', numeric_value: null },
    ])
    expect(byName.structural_validity.numeric_value).toBe(100)
    expect(byName.pytest_collection.state).toBe('N/A')
    expect(byName.execution_duration.state).toBe('TIMEOUT')
  })
})
