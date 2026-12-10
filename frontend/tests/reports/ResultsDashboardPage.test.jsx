// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ResultsDashboardPage } from '../../src/features/reports/ResultsDashboardPage'

let container
let root
let fetchMock
let client
let onExpire
const session = { accessToken: 'test-token' }

const historyItem = (runId, status, extra = {}) => ({
  run_id: runId, job_id: 'job-1', experiment_id: 'exp-1', experiment_name: 'Experiment A', snapshot_id: 'snap-1',
  snapshot_number: 1, function_name: 'add', provider: 'groq', model: 'model-a', strategy: 'L1', repeat_index: 1,
  status, artifact_eligible: true, error_code: null, created_at: '2026-12-01T10:00:00Z', finished_at: null, ...extra,
})

const resultRun = (id, metrics) => ({
  id, project_id: 'proj-1', snapshot_id: 'snap-1', suite_name: `Suite ${id}`, function_name: 'add', provider: 'groq',
  model: 'model-a', strategy: 'L1', repeat_index: 1, status: 'COMPLETED', total_cases: 2, completed_cases: 2,
  passed_cases: 2, failed_cases: 0, timeout_cases: 0, metrics, error_message: null, created_at: '2026-12-01T10:00:00Z',
})

const progress = {
  project_id: 'proj-1', snapshot_id: null, updated_at: '2026-12-01T10:00:00Z', planned_runs: 3, total_runs: 2,
  by_status: { QUEUED: 0, RUNNING: 1, COMPLETED: 1, FAILED: 0, TIMEOUT: 0, CANCELLED: 0 },
  unconfirmed_jobs: [], mismatch_reason: 'Job job-1: 3 planned, 2 created', runs: [],
}

const summary = { pass_rate: 100, avg_coverage: 0, avg_mutation_score: 'N/A', avg_assertion_quality: 'TIMEOUT' }

const strategySummary = {
  project_id: 'proj-1', snapshot_id: null, methodology: 'Pooled only under identical conditions.', total_runs: 2,
  groups: [{
    provider: 'groq', model: 'model-a', function_name: 'add', status: 'INSUFFICIENT_EVIDENCE', reasons: [],
    condition_keys: ['k'], strategies_with_valid_samples: ['L1'],
    strategies: [{ strategy: 'L1', runs: 2, completed_runs: 1, metrics: [{
      metric: 'line_coverage', unit: 'percent', valid_samples: 1, excluded: {}, mean: 0, min: 0, max: 0,
      pooled_numerator: 0, pooled_denominator: 4, pooled_value: 0,
    }] }],
  }],
}

let historyPages

function routes({ history, deleteResponse, results } = {}) {
  return async (url, init = {}) => {
    const { pathname, searchParams } = new URL(url)
    const method = init.method ?? 'GET'
    if (pathname.endsWith('/reports/progress')) return Response.json(progress)
    if (pathname.endsWith('/reports/history')) {
      if (history) return history(searchParams)
      const items = historyPages.shift() ?? []
      return Response.json(items, { headers: { 'X-Total-Count': String(items.length) } })
    }
    if (pathname.endsWith('/reports/results')) {
      return results ? results() : Response.json({ runs: [resultRun('run-1', { line_coverage: 0, mutation_score: 'FAILED' })], summary })
    }
    if (pathname.endsWith('/reports/strategy-summary')) return Response.json(strategySummary)
    if (pathname.endsWith('/reports/exports/runs.csv')) {
      return new Response('id\r\n', { headers: { 'Content-Type': 'text/csv', 'Content-Disposition': 'attachment; filename="project-proj-1-runs.csv"' } })
    }
    if (pathname.endsWith('/reports/exports/strategy-comparison.csv')) return new Response('strategy\r\n', { headers: { 'Content-Type': 'text/csv' } })
    if (method === 'DELETE' && pathname.includes('/reports/runs/')) return deleteResponse ? deleteResponse() : Response.json({ total_runs: 1 })
    return Response.json({ id: 'proj-1', name: 'Project One' })
  }
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
  client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  onExpire = vi.fn()
  historyPages = []
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  client.clear()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

async function renderPage(path = '/projects/proj-1/results') {
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/projects/:projectId/results" element={<ResultsDashboardPage session={session} onExpire={onExpire} />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )
  })
}

const get = (selector) => document.body.querySelector(selector)
const calls = (fragment) => fetchMock.mock.calls.filter(([url]) => url.includes(fragment))

function change(element, value) {
  Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(element, value)
  element.dispatchEvent(new Event('change', { bubbles: true }))
}

describe('ResultsDashboardPage (UC-11, UC-13)', () => {
  it('loads progress, history and metric states from the reports endpoints', async () => {
    historyPages = [[historyItem('run-1', 'COMPLETED'), historyItem('run-2', 'RUNNING')]]
    fetchMock.mockImplementation(routes())
    await renderPage()
    await vi.waitFor(() => expect(get('[data-testid="result-row-run-1"]')).not.toBeNull())
    expect(get('[data-testid="progress-planned-vs-actual"]').textContent).toContain('Planned runs: 3')
    expect(get('[data-testid="progress-mismatch-reason"]').textContent).toBe('Job job-1: 3 planned, 2 created')
    expect(get('[data-testid="kpi-avg_coverage"]').textContent).toBe('0.0%')
    expect(get('[data-testid="kpi-avg_mutation_score"]').textContent).toBe('N/A')
    const row = get('[data-testid="result-row-run-1"]').textContent
    expect(row).toContain('0.0%')
    expect(row).toContain('FAILED')
    expect(get('[data-testid="history-total"]').textContent).toBe('2 matching runs')
    for (const anchor of ['reports-filters', 'reports-progress', 'reports-history', 'reports-export']) {
      expect(get(`[data-tour="${anchor}"]`)).not.toBeNull()
    }
    const historyUrl = new URL(calls('/reports/history')[0][0])
    expect(Object.fromEntries(historyUrl.searchParams)).toEqual({ limit: '25', offset: '0' })
  })

  it('sends filters and the experiment to the server history endpoint', async () => {
    fetchMock.mockImplementation(routes())
    await renderPage('/projects/proj-1/results?experiment=exp-9')
    await vi.waitFor(() => expect(get('[data-testid="results-empty-state"]')).not.toBeNull())
    expect(new URL(calls('/reports/history')[0][0]).searchParams.get('experiment_id')).toBe('exp-9')

    await act(async () => change(get('[data-testid="filter-status-select"]'), 'TIMEOUT'))
    await act(async () => change(get('[data-testid="filter-strategy-select"]'), 'L4'))
    await vi.waitFor(() => {
      const last = new URL(calls('/reports/history').at(-1)[0]).searchParams
      expect(last.get('status')).toBe('TIMEOUT')
      expect(last.get('strategy')).toBe('L4')
    })
    await vi.waitFor(() => expect(get('[data-testid="results-no-matches-state"]')).not.toBeNull())
  })

  it('shows server 422 field errors beside the filters', async () => {
    fetchMock.mockImplementation(routes({
      history: () => Response.json({ detail: { code: 'INPUT_INVALID', message: 'x', fields: { status: 'Allowed: ...' } } }, { status: 422 }),
    }))
    await renderPage()
    await vi.waitFor(() => expect(get('[data-testid="history-error"]')).not.toBeNull())
    expect(get('[data-testid="history-error"]').textContent).toContain('Invalid filter: status')
    expect(get('[data-testid="filter-status-select"]').getAttribute('aria-invalid')).toBe('true')
  })

  it('calls onExpire when a reports endpoint answers 401', async () => {
    fetchMock.mockImplementation(routes({ history: () => new Response(null, { status: 401 }) }))
    await renderPage()
    await vi.waitFor(() => expect(onExpire).toHaveBeenCalledWith(session))
  })

  it('downloads the server-built CSV as a blob (no client-built CSV)', async () => {
    const page = () => Response.json([historyItem('run-1', 'COMPLETED')], { headers: { 'X-Total-Count': '1' } })
    fetchMock.mockImplementation(routes({ history: page }))
    const original = { create: URL.createObjectURL, revoke: URL.revokeObjectURL }
    const createObjectURL = vi.fn(() => 'blob:mock')
    URL.createObjectURL = createObjectURL
    URL.revokeObjectURL = vi.fn()
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    try {
      await renderPage()
      await vi.waitFor(() => expect(get('[data-testid="result-row-run-1"]')).not.toBeNull())
      await act(async () => change(get('[data-testid="filter-status-select"]'), 'COMPLETED'))
      await act(async () => get('[data-testid="export-runs-csv-btn"]').click())
      await vi.waitFor(() => expect(get('[data-testid="dashboard-feedback"]').textContent).toContain('project-proj-1-runs.csv'))
      const exportUrl = new URL(calls('/reports/exports/runs.csv')[0][0])
      expect(exportUrl.searchParams.get('status')).toBe('COMPLETED')
      const blob = createObjectURL.mock.calls[0][0]
      expect(await blob.text()).toBe('id\r\n')
      expect(clickSpy).toHaveBeenCalled()
    } finally {
      URL.createObjectURL = original.create
      URL.revokeObjectURL = original.revoke
    }
  })

  it('reports an export failure mapped by status', async () => {
    historyPages = [[historyItem('run-1', 'COMPLETED')]]
    fetchMock.mockImplementation(async (url, init) => {
      if (url.includes('/exports/runs.csv')) return Response.json({ detail: { code: 'NOT_FOUND', message: 'x' } }, { status: 404 })
      return routes()(url, init)
    })
    await renderPage()
    await vi.waitFor(() => expect(get('[data-testid="result-row-run-1"]')).not.toBeNull())
    await act(async () => get('[data-testid="export-runs-csv-btn"]').click())
    await vi.waitFor(() => expect(get('[data-testid="dashboard-feedback"]').textContent).toContain('not found'))
  })

  it('confirms deletion in an in-app dialog, cancel deletes nothing, confirm deletes and refreshes', async () => {
    const confirmSpy = vi.fn(() => true)
    vi.stubGlobal('confirm', confirmSpy)
    historyPages = [[historyItem('run-1', 'COMPLETED')], [historyItem('run-1', 'COMPLETED')], []]
    fetchMock.mockImplementation(routes())
    await renderPage()
    await vi.waitFor(() => expect(get('[data-testid="result-row-run-1"]')).not.toBeNull())

    await act(async () => get('[data-testid="delete-run-btn-run-1"]').click())
    expect(get('[data-testid="delete-run-dialog"]').textContent).toContain('run-1')
    await act(async () => get('[data-testid="cancel-delete-run-btn"]').click())
    expect(get('[data-testid="delete-run-dialog"]')).toBeNull()
    expect(fetchMock.mock.calls.some(([, init]) => init?.method === 'DELETE')).toBe(false)

    await act(async () => get('[data-testid="delete-run-btn-run-1"]').click())
    const historyCallsBefore = calls('/reports/history').length
    await act(async () => get('[data-testid="confirm-delete-run-btn"]').click())
    await vi.waitFor(() => expect(get('[data-testid="delete-run-dialog"]')).toBeNull())
    const deleteCall = fetchMock.mock.calls.find(([, init]) => init?.method === 'DELETE')
    expect(new URL(deleteCall[0]).pathname).toBe('/api/v1/projects/proj-1/reports/runs/run-1')
    await vi.waitFor(() => expect(calls('/reports/history').length).toBeGreaterThan(historyCallsBefore))
    expect(get('[data-testid="dashboard-feedback"]').textContent).toContain('Deleted the results of run run-1')
    expect(confirmSpy).not.toHaveBeenCalled()
  })

  it('keeps the dialog open with a mapped error when deletion fails', async () => {
    historyPages = [[historyItem('run-1', 'COMPLETED')]]
    fetchMock.mockImplementation(routes({
      deleteResponse: () => Response.json({ detail: { code: 'ACCESS_DENIED', message: 'x' } }, { status: 403 }),
    }))
    await renderPage()
    await vi.waitFor(() => expect(get('[data-testid="result-row-run-1"]')).not.toBeNull())
    await act(async () => get('[data-testid="delete-run-btn-run-1"]').click())
    await act(async () => get('[data-testid="confirm-delete-run-btn"]').click())
    await vi.waitFor(() => expect(get('[data-testid="delete-run-error"]').textContent).toContain('refused'))
    expect(get('[data-testid="delete-run-dialog"]')).not.toBeNull()
  })

  it('shows the server strategy summary on the comparison tab without ranking', async () => {
    fetchMock.mockImplementation(routes())
    await renderPage('/projects/proj-1/results?tab=comparison')
    await vi.waitFor(() => expect(get('[data-testid="comparability-status"]')?.textContent).toBe('INSUFFICIENT_EVIDENCE'))
    expect(get('[data-tour="reports-comparison"]')).not.toBeNull()
    expect(calls('/reports/history')).toHaveLength(0)
    expect(container.textContent).not.toMatch(/\bbest\b|winner/i)
    expect(get('[data-testid="summary-cell-value"]').textContent).toBe('0.0%')
  })

  it('opens the drilldown for a run that has results', async () => {
    historyPages = [[historyItem('run-1', 'COMPLETED')]]
    fetchMock.mockImplementation(routes())
    await renderPage()
    await vi.waitFor(() => expect(get('[data-testid="inspect-run-btn-run-1"]')).not.toBeNull())
    await act(async () => get('[data-testid="inspect-run-btn-run-1"]').click())
    expect(get('[role="dialog"]').textContent).toContain('Suite run-1')
  })
})
