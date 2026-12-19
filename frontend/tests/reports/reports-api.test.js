import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  deleteReportRun,
  downloadRunsCsv,
  downloadStrategyComparisonCsv,
  getReportHistory,
  getReportProgress,
  getStrategySummary,
} from '../../src/services/api'

let fetchMock

const errorResponse = (status, code, fields = {}) =>
  Response.json({ detail: { code, message: 'server text is never parsed', fields } }, { status })

const progress = {
  project_id: 'p1', snapshot_id: null, updated_at: '2026-12-01T10:00:00Z', planned_runs: 4, total_runs: 3,
  by_status: { QUEUED: 1, RUNNING: 0, COMPLETED: 2, FAILED: 0, TIMEOUT: 0, CANCELLED: 0 },
  unconfirmed_jobs: [], mismatch_reason: 'Job j1: 4 planned, 3 created', runs: [],
}

beforeEach(() => {
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => vi.unstubAllGlobals())

function calledUrl() {
  return new URL(fetchMock.mock.calls[0][0])
}

describe('reports API client (FR-RPT-001, 003, 004, 005, 006)', () => {
  it('getReportProgress calls GET /reports/progress with the bearer token and optional snapshot', async () => {
    fetchMock.mockResolvedValue(Response.json(progress))
    await expect(getReportProgress('tok', 'p 1', { snapshotId: 's1', experimentId: 'exp' })).resolves.toEqual(progress)
    const url = calledUrl()
    expect(url.pathname).toBe('/api/v1/projects/p%201/reports/progress')
    expect(url.searchParams.get('snapshot_id')).toBe('s1')
    expect(url.searchParams.get('experiment_id')).toBe('exp')
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe('Bearer tok')
  })

  it('getReportProgress throws ApiError 404 NOT_FOUND and rejects a malformed body', async () => {
    fetchMock.mockResolvedValueOnce(errorResponse(404, 'NOT_FOUND'))
    await expect(getReportProgress('tok', 'p1')).rejects.toMatchObject({ status: 404, code: 'NOT_FOUND' })
    fetchMock.mockResolvedValueOnce(Response.json({ planned_runs: 1 }))
    await expect(getReportProgress('tok', 'p1')).rejects.toThrow('Invalid progress response')
  })

  it('getReportHistory maps filters to query params and reads X-Total-Count', async () => {
    fetchMock.mockResolvedValue(Response.json([{ run_id: 'r1' }], { headers: { 'X-Total-Count': '57' } }))
    const result = await getReportHistory('tok', 'p1', {
      experimentId: 'e1', status: 'FAILED', strategy: 'L2', provider: 'groq', model: 'm', functionName: 'f',
      from: '2026-01-01', to: '2026-01-31', limit: 25, offset: 50,
    })
    expect(result).toEqual({ items: [{ run_id: 'r1' }], total: 57 })
    const url = calledUrl()
    expect(url.pathname).toBe('/api/v1/projects/p1/reports/history')
    expect(Object.fromEntries(url.searchParams)).toEqual({
      experiment_id: 'e1', status: 'FAILED', strategy: 'L2', provider: 'groq', model: 'm', function_name: 'f',
      from: '2026-01-01', to: '2026-01-31', limit: '25', offset: '50',
    })
  })

  it('getReportHistory sends no query for empty filters and returns an empty page with total 0', async () => {
    fetchMock.mockResolvedValue(Response.json([], { headers: { 'X-Total-Count': '0' } }))
    await expect(getReportHistory('tok', 'p1', {})).resolves.toEqual({ items: [], total: 0 })
    expect(calledUrl().search).toBe('')
  })

  it('getReportHistory surfaces 422 INPUT_INVALID with fields and 401', async () => {
    fetchMock.mockResolvedValueOnce(errorResponse(422, 'INPUT_INVALID', { from: 'Must be <= to' }))
    const error = await getReportHistory('tok', 'p1', { from: '2026-02-01', to: '2026-01-01' }).catch((e) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 422, code: 'INPUT_INVALID', fields: { from: 'Must be <= to' } })
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 401 }))
    await expect(getReportHistory('tok', 'p1')).rejects.toMatchObject({ status: 401 })
  })

  it('getStrategySummary returns the server summary as-is and validates its shape', async () => {
    const summary = { project_id: 'p1', snapshot_id: null, methodology: 'm', total_runs: 0, groups: [] }
    fetchMock.mockResolvedValueOnce(Response.json(summary))
    await expect(getStrategySummary('tok', 'p1')).resolves.toEqual(summary)
    expect(calledUrl().pathname).toBe('/api/v1/projects/p1/reports/strategy-summary')
    fetchMock.mockResolvedValueOnce(Response.json({ groups: 'x' }))
    await expect(getStrategySummary('tok', 'p1')).rejects.toThrow('Invalid strategy summary response')
    fetchMock.mockResolvedValueOnce(errorResponse(404, 'NOT_FOUND'))
    await expect(getStrategySummary('tok', 'p1', { snapshotId: 'foreign' })).rejects.toMatchObject({ status: 404, code: 'NOT_FOUND' })
  })

  it('downloadRunsCsv returns the server blob and the attachment filename', async () => {
    fetchMock.mockResolvedValue(new Response('id,status\r\n', {
      headers: { 'Content-Type': 'text/csv; charset=utf-8', 'Content-Disposition': 'attachment; filename="project-p1-runs.csv"' },
    }))
    const file = await downloadRunsCsv('tok', 'p1', {
      status: 'COMPLETED', strategy: 'L1', model: 'm', provider: 'groq', functionName: 'add', from: '2026-01-01', experimentId: 'e1',
    })
    expect(file.filename).toBe('project-p1-runs.csv')
    expect(await file.blob.text()).toBe('id,status\r\n')
    const url = calledUrl()
    expect(url.pathname).toBe('/api/v1/projects/p1/reports/exports/runs.csv')
    expect(Object.fromEntries(url.searchParams)).toEqual({
      status: 'COMPLETED', strategy: 'L1', model: 'm', provider: 'groq', function_name: 'add', from: '2026-01-01', experiment_id: 'e1',
    })
  })

  it('downloadStrategyComparisonCsv falls back to a filename when Content-Disposition is not exposed', async () => {
    fetchMock.mockResolvedValueOnce(new Response('strategy\r\n', { headers: { 'Content-Type': 'text/csv' } }))
    const file = await downloadStrategyComparisonCsv('tok', 'p1')
    expect(file.filename).toBe('project-p1-strategy-comparison.csv')
    expect(calledUrl().pathname).toBe('/api/v1/projects/p1/reports/exports/strategy-comparison.csv')
    fetchMock.mockResolvedValueOnce(errorResponse(404, 'NOT_FOUND'))
    await expect(downloadStrategyComparisonCsv('tok', 'p1')).rejects.toMatchObject({ status: 404, code: 'NOT_FOUND' })
  })

  it('deleteReportRun sends DELETE /reports/runs/{id} and returns the recomputed summary', async () => {
    fetchMock.mockResolvedValueOnce(Response.json({ total_runs: 1 }))
    await expect(deleteReportRun('tok', 'p1', 'r/1')).resolves.toEqual({ total_runs: 1 })
    expect(calledUrl().pathname).toBe('/api/v1/projects/p1/reports/runs/r%2F1')
    expect(fetchMock.mock.calls[0][1].method).toBe('DELETE')
  })

  it('deleteReportRun surfaces 404 NOT_FOUND and 403 ACCESS_DENIED', async () => {
    fetchMock.mockResolvedValueOnce(errorResponse(404, 'NOT_FOUND'))
    await expect(deleteReportRun('tok', 'p1', 'r1')).rejects.toMatchObject({ status: 404, code: 'NOT_FOUND' })
    fetchMock.mockResolvedValueOnce(errorResponse(403, 'ACCESS_DENIED'))
    await expect(deleteReportRun('tok', 'p1', 'r1')).rejects.toMatchObject({ status: 403, code: 'ACCESS_DENIED' })
  })
})
