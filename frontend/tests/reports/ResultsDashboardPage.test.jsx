// @vitest-environment jsdom
import { act, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ResultsDashboardPage } from '../../src/features/reports/ResultsDashboardPage'

let container
let root
let fetchMock
let client
const session = { accessToken: 'test-token' }
let onExpire

const mockProject = {
  id: 'proj-123',
  name: 'Benchmarking Project Alpha',
  description: 'Project for test generation and mutation evaluation',
}

const mockRuns = [
  {
    id: 'exec-1',
    project_id: 'proj-123',
    suite_name: 'HumanEval Baseline Run',
    dataset_name: 'HumanEval Python',
    source_name: 'solution.py',
    status: 'COMPLETED',
    model: 'GPT-4o',
    strategy: 'L1: Zero-shot',
    total_cases: 10,
    completed_cases: 10,
    passed_cases: 10,
    failed_cases: 0,
    metrics: { coverage: 95.0, mutation_score: 90.0, validity: 'PASSED' },
    duration_ms: 20000,
    created_at: '2026-11-25T10:00:00Z',
    cases: [{ id: 'c1', name: 'test_add', status: 'PASSED', duration_ms: 10 }],
    logs: ['[10:00:00] Run started', '[10:00:20] Completed'],
  },
  {
    id: 'exec-2',
    project_id: 'proj-123',
    suite_name: 'MBPP Failing Run',
    dataset_name: 'MBPP Sanitized',
    source_name: 'solution.py',
    status: 'FAILED',
    model: 'Claude 3.5 Sonnet',
    strategy: 'L2: Few-shot',
    total_cases: 5,
    completed_cases: 5,
    passed_cases: 2,
    failed_cases: 3,
    metrics: { coverage: 50.0, mutation_score: 0, validity: 'FAILED' },
    duration_ms: 15000,
    created_at: '2026-11-25T11:00:00Z',
    cases: [{ id: 'c2', name: 'test_calc', status: 'FAILED', duration_ms: 12, error: 'AssertionError' }],
    logs: ['[11:00:00] Run started', '[11:00:15] Failed'],
  },
]

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
  client = new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
    },
  })
  onExpire = vi.fn()
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  client.clear()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

async function waitForAct(assertion, timeoutMs = 2000) {
  const deadline = performance.now() + timeoutMs
  let lastErr
  while (performance.now() < deadline) {
    await act(async () => {
      if (vi.isFakeTimers()) {
        await vi.advanceTimersByTimeAsync(15)
      } else {
        await new Promise((resolve) => setTimeout(resolve, 15))
      }
    })
    try {
      assertion()
      return
    } catch (err) {
      lastErr = err
    }
  }
  throw lastErr
}

async function renderPage(path = '/projects/proj-123/results', onRefresh) {
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route
              path="/projects/:projectId/results"
              element={<ResultsDashboardPage session={session} onExpire={onExpire} onRefresh={onRefresh} />}
            />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    )
  })
}

function changeInput(element, value) {
  const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set
  nativeSetter.call(element, value)
  element.dispatchEvent(new Event('input', { bubbles: true }))
}

describe('ResultsDashboardPage integration (FR-RPT-001, FR-RPT-002, FR-RPT-003)', () => {
  it('shows only the runs in the selected experiment snapshots', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.endsWith('/experiments/experiment-1/snapshots')) return Response.json([{ id: 'snapshot-1' }])
      if (url.endsWith('/reports/results')) {
        return Response.json({ runs: mockRuns.map((run, index) => ({ ...run, snapshot_id: `snapshot-${index + 1}` })) })
      }
      return Response.json({ name: 'Project' })
    })

    await renderPage('/projects/proj-123/results?experiment=experiment-1')
    await waitForAct(() => expect(container.querySelector('tbody')?.textContent).toContain('HumanEval Baseline Run'))
    expect(container.querySelector('tbody').textContent).not.toContain('MBPP Failing Run')
    expect(container.querySelector('a[href="/projects/proj-123/experiments"]')?.textContent).toBe('Back to experiments')
  })

  it('renders title, breadcrumbs, progress overview, and history table', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/api/v1/projects/proj-123/reports/results')) {
        return { ok: true, json: async () => ({ project_id: 'proj-123', total_runs: mockRuns.length, runs: mockRuns }) }
      }
      if (url.includes('/api/v1/projects/proj-123')) {
        return { ok: true, json: async () => mockProject }
      }
      return { ok: true, json: async () => ({}) }
    })

    await renderPage()

    await waitForAct(() => {
      expect(container.textContent).toContain('Results & Reports')
      expect(container.textContent).toContain('Benchmarking Project Alpha')
      expect(container.textContent).toContain('Execution Campaign Progress')
      expect(container.textContent).toContain('HumanEval Baseline Run')
      expect(container.textContent).toContain('MBPP Failing Run')
    })
  })

  it('filters runs by status when filter dropdown is changed', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/api/v1/projects/proj-123/reports/results')) {
        return { ok: true, json: async () => ({ project_id: 'proj-123', total_runs: mockRuns.length, runs: mockRuns }) }
      }
      if (url.includes('/api/v1/projects/proj-123')) {
        return { ok: true, json: async () => mockProject }
      }
      return { ok: true, json: async () => ({}) }
    })

    await renderPage()

    await waitForAct(() => {
      expect(container.textContent).toContain('HumanEval Baseline Run')
    })

    const statusSelect = container.querySelector('[data-testid="filter-status-select"]')
    expect(statusSelect).toBeTruthy()

    await act(async () => {
      statusSelect.value = 'COMPLETED'
      statusSelect.dispatchEvent(new Event('change', { bubbles: true }))
    })

    expect(container.textContent).toContain('HumanEval Baseline Run')
    expect(container.textContent).not.toContain('MBPP Failing Run')
  })

  it('filters runs when typing search query', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/api/v1/projects/proj-123/reports/results')) {
        return { ok: true, json: async () => ({ project_id: 'proj-123', total_runs: mockRuns.length, runs: mockRuns }) }
      }
      if (url.includes('/api/v1/projects/proj-123')) {
        return { ok: true, json: async () => mockProject }
      }
      return { ok: true, json: async () => ({}) }
    })

    await renderPage()

    await waitForAct(() => {
      expect(container.textContent).toContain('HumanEval Baseline Run')
    })

    const searchInput = container.querySelector('[data-testid="search-results-input"]')
    expect(searchInput).toBeTruthy()

    await act(async () => {
      changeInput(searchInput, 'MBPP')
    })

    expect(container.textContent).not.toContain('HumanEval Baseline Run')
    expect(container.textContent).toContain('MBPP Failing Run')
  })

  it('opens and closes drilldown inspection modal', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/api/v1/projects/proj-123/reports/results')) {
        return { ok: true, json: async () => ({ project_id: 'proj-123', total_runs: mockRuns.length, runs: mockRuns }) }
      }
      if (url.includes('/api/v1/projects/proj-123')) {
        return { ok: true, json: async () => mockProject }
      }
      return { ok: true, json: async () => ({}) }
    })

    await renderPage()

    await waitForAct(() => {
      expect(container.textContent).toContain('HumanEval Baseline Run')
    })

    const inspectBtn = container.querySelector('[data-testid="inspect-run-btn-exec-1"]')
    expect(inspectBtn).toBeTruthy()

    await act(async () => {
      inspectBtn.click()
    })

    // Modal dialog is in document.body
    const dialog = document.body.querySelector('[role="dialog"]')
    expect(dialog).toBeTruthy()
    expect(dialog.textContent).toContain('HumanEval Baseline Run')

    // Close modal
    const closeBtn = dialog.querySelector('button[aria-label="Close dialog"]')
    expect(closeBtn).toBeTruthy()

    await act(async () => {
      closeBtn.click()
    })

    expect(document.body.querySelector('[role="dialog"]')).toBeNull()
  })

  it('triggers CSV and JSON export and shows feedback toast', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/api/v1/projects/proj-123/reports/results')) {
        return { ok: true, json: async () => ({ project_id: 'proj-123', total_runs: mockRuns.length, runs: mockRuns }) }
      }
      if (url.includes('/api/v1/projects/proj-123')) {
        return { ok: true, json: async () => mockProject }
      }
      return { ok: true, json: async () => ({}) }
    })

    const origCreate = global.URL.createObjectURL
    const origRevoke = global.URL.revokeObjectURL
    global.URL.createObjectURL = vi.fn(() => 'blob:mock-url')
    global.URL.revokeObjectURL = vi.fn()

    await renderPage()

    await waitForAct(() => {
      expect(container.textContent).toContain('HumanEval Baseline Run')
    })

    const csvBtn = container.querySelector('[data-testid="export-csv-btn"]')
    expect(csvBtn).toBeTruthy()

    await act(async () => {
      csvBtn.click()
    })

    const feedback = container.querySelector('[data-testid="dashboard-feedback"]')
    expect(feedback).toBeTruthy()
    expect(feedback.textContent).toContain('Successfully exported 2 runs to results-proj-123')

    global.URL.createObjectURL = origCreate
    global.URL.revokeObjectURL = origRevoke
  })

  it('calls onExpire when API returns 401 error', async () => {
    fetchMock.mockImplementation(async () => ({
      ok: false,
      status: 401,
      json: async () => ({ detail: { code: 'SESSION_EXPIRED', message: 'Session expired' } }),
    }))

    await renderPage()

    await waitForAct(() => {
      expect(onExpire).toHaveBeenCalled()
    })
  })

  it('switches between History and Strategy Comparison tabs and exports comparison CSV (FR-RPT-004/005)', async () => {
    let strategySummaryCalls = 0
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/api/v1/projects/proj-123/reports/strategy-summary')) {
        strategySummaryCalls += 1
        return {
          ok: true,
          json: async () => ({
            project_id: 'proj-123',
            snapshot_id: null,
            experiment_id: null,
            snapshot_ids: null,
            methodology: 'provenance-grouped',
            total_runs: mockRuns.length,
            provenance_conditions: [],
            missing_provenance_fields: ['source_sha256'],
            groups: [],
          }),
        }
      }
      if (url.includes('/api/v1/projects/proj-123/reports/results')) {
        return { ok: true, json: async () => ({ project_id: 'proj-123', total_runs: mockRuns.length, runs: mockRuns }) }
      }
      if (url.includes('/api/v1/projects/proj-123')) {
        return { ok: true, json: async () => mockProject }
      }
      return { ok: true, json: async () => ({}) }
    })

    const origCreate = global.URL.createObjectURL
    const origRevoke = global.URL.revokeObjectURL
    global.URL.createObjectURL = vi.fn(() => 'blob:mock-comparison-url')
    global.URL.revokeObjectURL = vi.fn()

    await renderPage()

    await waitForAct(() => {
      expect(container.textContent).toContain('HumanEval Baseline Run')
    })
    expect(strategySummaryCalls).toBe(0)

    // Click Strategy Comparison Tab
    const compTabBtn = container.querySelector('[data-testid="tab-comparison-btn"]')
    expect(compTabBtn).toBeTruthy()

    await act(async () => {
      compTabBtn.click()
    })

    await waitForAct(() => {
      expect(strategySummaryCalls).toBe(1)
    })

    // Strategy Comparison View should be rendered
    expect(container.querySelector('[data-testid="strategy-comparison-view"]')).toBeTruthy()
    expect(container.querySelector('[data-testid="comparability-notice-banner"]')).toBeTruthy()
    expect(container.querySelector('[data-testid="strategy-comparison-charts"]')).toBeTruthy()
    expect(container.querySelector('[data-testid="strategy-comparison-matrix"]')).toBeTruthy()

    // Click Export Comparison CSV button in comparison view
    const exportCompBtn = container.querySelector('[data-testid="export-comparison-csv-top-btn"]')
    expect(exportCompBtn).toBeTruthy()

    await act(async () => {
      exportCompBtn.click()
    })

    const feedback = container.querySelector('[data-testid="dashboard-feedback"]')
    expect(feedback).toBeTruthy()
    expect(feedback.textContent).toContain('Successfully exported strategy benchmark comparison to strategy-comparison-proj-123')

    // Switch back to History Tab
    const historyTabBtn = container.querySelector('[data-testid="tab-history-btn"]')
    await act(async () => {
      historyTabBtn.click()
    })

    expect(container.querySelector('[data-testid="results-history-table"]')).toBeTruthy()

    global.URL.createObjectURL = origCreate
    global.URL.revokeObjectURL = origRevoke
  })
})

describe('ResultsDashboardPage data source (/reports/results)', () => {
  const backendRun = {
    id: 'run-1', project_id: 'proj-123', suite_name: 'Smoke frozen #1', source_name: 'source_rev_1.py',
    dataset_name: 'dataset_rev_1.csv', function_name: 'add', provider: 'groq', model: 'llama-3.3-70b-versatile',
    strategy: 'L2', status: 'FAILED', total_cases: 1, completed_cases: 1, passed_cases: 0, failed_cases: 1,
    timeout_cases: 0, duration_ms: null, created_at: '2026-11-28T03:29:28',
    metrics: { coverage: 'FAILED', line_coverage: 'FAILED', mutation_score: 'N/A', assertion_quality: 'FAILED',
      assertion_score: 'FAILED', syntax_validity: 'FAILED', validity: 'FAILED' },
    error_message: 'groq returned HTTP 401',
  }

  function mockBackend(resultsResponse) {
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/reports/results')) return resultsResponse()
      if (url.includes('/executions')) throw new Error('must not read executions for results')
      if (url.includes('/api/v1/projects/proj-123')) return { ok: true, json: async () => mockProject }
      return { ok: true, json: async () => ({}) }
    })
  }

  it('lists the generation runs from /reports/results with their metric states (not 0)', async () => {
    mockBackend(() => ({ ok: true, json: async () => ({ project_id: 'proj-123', total_runs: 1, runs: [backendRun] }) }))
    await renderPage()
    await waitForAct(() => expect(container.textContent).toContain('Smoke frozen #1'))
    expect(container.textContent).toContain('llama-3.3-70b-versatile')
    expect(container.textContent).toContain('FAILED')
    expect(container.textContent).toContain('N/A')
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/projects/proj-123/reports/results'))).toBe(true)
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/executions'))).toBe(false)
  })

  it('offers only models that actually ran (no placeholder model names)', async () => {
    mockBackend(() => ({ ok: true, json: async () => ({ project_id: 'proj-123', total_runs: 0, runs: [] }) }))
    await renderPage()
    await waitForAct(() => expect(container.textContent).toContain('Results & Reports'))
    await waitForAct(() => expect(container.querySelector('[data-testid=results-loading-state]')).toBeNull())
    for (const fake of ['GPT-4o', 'Claude 3.5 Sonnet', 'Gemini 1.5 Pro']) expect(container.textContent).not.toContain(fake)
  })

  it('shows an error instead of falling back to other data when results fail to load', async () => {
    mockBackend(() => ({ ok: false, status: 503, json: async () => ({ detail: { code: 'SERVICE_UNAVAILABLE', message: 'down', fields: {} } }) }))
    await renderPage()
    await waitForAct(() => expect(container.querySelector('[data-testid=results-error-state]')).not.toBeNull())
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/executions'))).toBe(false)
  })

  it('coalesces concurrent 401s across getProject, getProjectResults, and listExperimentSnapshots into 1 onRefresh call and retries each once', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    let resolveRefresh
    const onRefresh = vi.fn(() => new Promise((resolve) => {
      resolveRefresh = () => resolve(refreshed)
    }))
    const counts = { project: 0, results: 0, snapshots: 0 }

    fetchMock.mockImplementation(async (url, opts) => {
      const authed = opts?.headers?.Authorization === 'Bearer refreshed-token'
      if (url.endsWith('/reports/results')) {
        counts.results += 1
        return authed
          ? { ok: true, json: async () => ({ project_id: 'proj-123', total_runs: 1, runs: [{ ...mockRuns[0], snapshot_id: 'snap-1' }] }) }
          : { ok: false, status: 401 }
      }
      if (url.endsWith('/experiments/exp-1/snapshots')) {
        counts.snapshots += 1
        return authed
          ? { ok: true, json: async () => [{ id: 'snap-1' }] }
          : { ok: false, status: 401 }
      }
      if (url.endsWith('/projects/proj-123')) {
        counts.project += 1
        return authed
          ? { ok: true, json: async () => mockProject }
          : { ok: false, status: 401 }
      }
      return { ok: true, json: async () => ({}) }
    })

    await renderPage('/projects/proj-123/results?experiment=exp-1', onRefresh)
    await waitForAct(() => expect(onRefresh).toHaveBeenCalledTimes(1))
    await act(async () => resolveRefresh())

    await waitForAct(() => {
      expect(container.textContent).toContain('HumanEval Baseline Run')
    })
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
    expect(counts).toEqual({ project: 2, results: 2, snapshots: 2 })
    expect(onExpire).not.toHaveBeenCalled()
  })

  it('stops 10s polling cleanly on 401 and calls onExpire with refreshed session once without error flash', async () => {
    vi.useFakeTimers()
    try {
      const refreshed = { accessToken: 'refreshed-token' }
      const onRefresh = vi.fn(async () => refreshed)
      fetchMock.mockResolvedValue({
        ok: false,
        status: 401,
        json: async () => ({ detail: { code: 'SESSION_EXPIRED', message: 'Session expired' } }),
      })

      await renderPage('/projects/proj-123/results?experiment=exp-1', onRefresh)

      await waitForAct(() => {
        expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
        expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
      })
      expect(container.querySelector('[data-testid="results-error-state"]')).toBeNull()

      const callsAfterExpiry = fetchMock.mock.calls.length
      await act(async () => {
        await vi.advanceTimersByTimeAsync(35000)
      })
      expect(fetchMock.mock.calls.length).toBe(callsAfterExpiry)
    } finally {
      vi.useRealTimers()
    }
  })

  it('does not re-trigger onRefresh or onExpire on late sibling 401s when onExpire sets session to null, and recovers on a new session', async () => {
    const s1 = { accessToken: 'access-1' }
    const s3 = { accessToken: 'access-3' }
    const onRefresh = vi.fn(async () => {
      await new Promise((resolve) => setTimeout(resolve, 10))
      return null
    })
    const expireSpy = vi.fn()
    let updateSession

    fetchMock.mockImplementation(async (url, opts) => {
      if (opts?.headers?.Authorization === 'Bearer access-3') {
        if (url.endsWith('/projects/proj-123')) return { ok: true, json: async () => mockProject }
        if (url.endsWith('/reports/results')) {
          return { ok: true, json: async () => ({ project_id: 'proj-123', total_runs: 1, runs: [{ ...mockRuns[0], snapshot_id: 'snap-1' }] }) }
        }
        if (url.endsWith('/experiments/exp-1/snapshots')) return { ok: true, json: async () => [{ id: 'snap-1' }] }
      }
      if (url.endsWith('/projects/proj-123')) return { ok: false, status: 401 }
      await new Promise((resolve) => setTimeout(resolve, url.endsWith('/reports/results') ? 25 : 35))
      return { ok: false, status: 401 }
    })

    function Harness() {
      const [currentSession, setCurrentSession] = useState(s1)
      updateSession = setCurrentSession
      return (
        <QueryClientProvider client={client}>
          <MemoryRouter initialEntries={['/projects/proj-123/results?experiment=exp-1']}>
            <Routes>
              <Route
                path="/projects/:projectId/results"
                element={
                  <ResultsDashboardPage
                    session={currentSession}
                    onRefresh={onRefresh}
                    onExpire={(attempted) => {
                      expireSpy(attempted)
                      setCurrentSession(null)
                    }}
                  />
                }
              />
            </Routes>
          </MemoryRouter>
        </QueryClientProvider>
      )
    }

    await act(async () => {
      root.render(<Harness />)
    })

    await waitForAct(() => {
      expect(expireSpy).toHaveBeenCalledTimes(1)
    })
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 60))
    })

    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(s1)
    expect(expireSpy).toHaveBeenCalledExactlyOnceWith(s1)

    await act(async () => {
      updateSession(s3)
    })
    await waitForAct(() => {
      expect(container.textContent).toContain('HumanEval Baseline Run')
    })
  })

  it('does not call onExpire a second time with stale S1 when S1->S2->401 expires before slower siblings resolve', async () => {
    const s1 = { accessToken: 'access-1' }
    const s2 = { accessToken: 'access-2' }
    const onRefresh = vi.fn(async () => {
      await new Promise((resolve) => setTimeout(resolve, 10))
      return s2
    })
    const expireSpy = vi.fn()

    fetchMock.mockImplementation(async (url) => {
      if (url.endsWith('/projects/proj-123')) return { ok: false, status: 401 }
      await new Promise((resolve) => setTimeout(resolve, 30))
      return { ok: false, status: 401 }
    })

    function Harness() {
      const [currentSession, setCurrentSession] = useState(s1)
      return (
        <QueryClientProvider client={client}>
          <MemoryRouter initialEntries={['/projects/proj-123/results?experiment=exp-1']}>
            <Routes>
              <Route
                path="/projects/:projectId/results"
                element={
                  <ResultsDashboardPage
                    session={currentSession}
                    onRefresh={onRefresh}
                    onExpire={(attempted) => {
                      expireSpy(attempted)
                      setCurrentSession(null)
                    }}
                  />
                }
              />
            </Routes>
          </MemoryRouter>
        </QueryClientProvider>
      )
    }

    await act(async () => {
      root.render(<Harness />)
    })

    await waitForAct(() => {
      expect(expireSpy).toHaveBeenCalledTimes(1)
    })
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 60))
    })

    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(s1)
    expect(expireSpy).toHaveBeenCalledExactlyOnceWith(s2)
  })
})

describe('ResultsDashboardPage FE-02 provenance & FE-03 scope-accurate CSV exports', () => {
  const provenanceRuns = [
    {
      id: 'run-l1-s1',
      project_id: 'proj-123',
      snapshot_id: 'snap-11111111',
      suite_name: 'L1 GPT Snap 1',
      dataset_id: 'ds-1',
      dataset_name: 'HumanEval',
      dataset_revision: 1,
      dataset_sha256: 'a'.repeat(64),
      source_name: 'solution.py',
      source_sha256: 'b'.repeat(64),
      frozen_parameters: { temperature: 0 },
      condition_key: 'cond-1',
      status: 'COMPLETED',
      model: 'GPT-4o',
      strategy: 'L1: Zero-shot',
      total_cases: 10,
      completed_cases: 10,
      passed_cases: 8,
      failed_cases: 2,
      metrics: { coverage: 75.0, mutation_score: 70.0, assertion_score: 80.0 },
      duration_ms: 10000,
      created_at: '2026-11-25T10:00:00Z',
    },
    {
      id: 'run-l2-s1',
      project_id: 'proj-123',
      snapshot_id: 'snap-11111111',
      suite_name: 'L2 GPT Snap 1',
      dataset_id: 'ds-1',
      dataset_name: 'HumanEval',
      dataset_revision: 1,
      dataset_sha256: 'a'.repeat(64),
      source_name: 'solution.py',
      source_sha256: 'b'.repeat(64),
      frozen_parameters: { temperature: 0 },
      condition_key: 'cond-1',
      status: 'COMPLETED',
      model: 'GPT-4o',
      strategy: 'L2: Few-shot',
      total_cases: 10,
      completed_cases: 10,
      passed_cases: 9,
      failed_cases: 1,
      metrics: { coverage: 85.0, mutation_score: 80.0, assertion_score: 90.0 },
      duration_ms: 12000,
      created_at: '2026-11-25T11:00:00Z',
    },
    {
      id: 'run-l3-s2',
      project_id: 'proj-123',
      snapshot_id: 'snap-22222222',
      suite_name: 'L3 Claude Snap 2',
      dataset_id: 'ds-1',
      dataset_name: 'HumanEval',
      dataset_revision: 2,
      dataset_sha256: 'c'.repeat(64),
      source_name: 'solution.py',
      source_sha256: 'b'.repeat(64),
      frozen_parameters: { temperature: 0.7 },
      condition_key: 'cond-2',
      status: 'FAILED',
      model: 'Claude 3.5 Sonnet',
      strategy: 'L3: Chain-of-thought',
      total_cases: 10,
      completed_cases: 10,
      passed_cases: 4,
      failed_cases: 6,
      metrics: { coverage: 50.0, mutation_score: 40.0, assertion_score: 60.0 },
      duration_ms: 15000,
      created_at: '2026-11-25T12:00:00Z',
    },
  ]

  it('fetches experiment-scoped strategy-summary, supports snapshot isolation, and refreshes on 401 (FE-02)', async () => {
    const requestedUrls = []
    let summaryAttempts = 0
    const s1 = { accessToken: 'token-1' }
    const s2 = { accessToken: 'token-2' }
    const onRefresh = vi.fn(async () => s2)

    fetchMock.mockImplementation(async (url, opts = {}) => {
      requestedUrls.push(url)
      if (url.includes('/reports/strategy-summary')) {
        summaryAttempts += 1
        if (opts.headers?.Authorization === 'Bearer token-1') {
          return { ok: false, status: 401, json: async () => ({ detail: { message: 'Expired' } }) }
        }
        const isSnap1 = url.includes('snapshot_id=snap-11111111')
        return {
          ok: true,
          json: async () => ({
            project_id: 'proj-123',
            snapshot_id: isSnap1 ? 'snap-11111111' : null,
            experiment_id: 'exp-1',
            snapshot_ids: null,
            methodology: 'provenance-grouped',
            total_runs: isSnap1 ? 2 : 3,
            provenance_conditions: [
              {
                condition_key: 'cond-1',
                snapshot_id: 'snap-11111111',
                source_sha256: 'b'.repeat(64),
                dataset_sha256: 'a'.repeat(64),
                dataset_revision: 1,
                frozen_parameters: { temperature: 0 },
              },
            ],
            missing_provenance_fields: isSnap1 ? [] : ['metric_records.provenance'],
            groups: [
              {
                provider: 'openai',
                model: 'GPT-4o',
                function_name: 'add',
                status: isSnap1 ? 'COMPARABLE' : 'INSUFFICIENT_EVIDENCE',
                reasons: isSnap1 ? [] : ['Missing provenance fields (metric_records.provenance)'],
                condition_keys: ['cond-1'],
                provenance_conditions: [
                  {
                    condition_key: 'cond-1',
                    snapshot_id: 'snap-11111111',
                    source_sha256: 'b'.repeat(64),
                    dataset_sha256: 'a'.repeat(64),
                    dataset_revision: 1,
                    frozen_parameters: { temperature: 0 },
                  },
                ],
                missing_provenance_fields: isSnap1 ? [] : ['metric_records.provenance'],
                strategies_with_valid_samples: ['L1', 'L2'],
                strategies: [],
              },
            ],
          }),
        }
      }
      if (url.includes('/experiments/exp-1/snapshots')) {
        return {
          ok: true,
          json: async () => [
            { id: 'snap-11111111', dataset_name: 'HumanEval', dataset_revision: 1 },
            { id: 'snap-22222222', dataset_name: 'HumanEval', dataset_revision: 2 },
          ],
        }
      }
      if (url.includes('/reports/results')) {
        return {
          ok: true,
          json: async () => ({
            project_id: 'proj-123',
            total_runs: provenanceRuns.length,
            runs: provenanceRuns,
          }),
        }
      }
      return { ok: true, json: async () => mockProject }
    })

    function Harness() {
      const [currentSession, setCurrentSession] = useState(s1)
      return (
        <QueryClientProvider client={client}>
          <MemoryRouter initialEntries={['/projects/proj-123/results?experiment=exp-1&tab=comparison']}>
            <Routes>
              <Route
                path="/projects/:projectId/results"
                element={
                  <ResultsDashboardPage
                    session={currentSession}
                    onRefresh={async (stale) => {
                      const next = await onRefresh(stale)
                      setCurrentSession(next)
                      return next
                    }}
                    onExpire={onExpire}
                  />
                }
              />
            </Routes>
          </MemoryRouter>
        </QueryClientProvider>
      )
    }

    await act(async () => {
      root.render(<Harness />)
    })

    await waitForAct(() => {
      expect(container.querySelector('[data-testid="strategy-comparison-view"]')).toBeTruthy()
      expect(summaryAttempts).toBe(2)
    })

    expect(onRefresh).toHaveBeenCalledTimes(1)
    expect(requestedUrls.some((u) => u.includes('/reports/strategy-summary?experiment_id=exp-1'))).toBe(true)

    // Across both snapshots, dataset_sha256/frozen_parameters diverge -> INCOMPARABLE
    expect(container.querySelector('[data-testid="comparability-status-badge"]').textContent).toBe(
      'Direct Comparison Inadvisable',
    )

    // Isolate snapshot 1 via snapshot filter
    const snapSelect = container.querySelector('[data-testid="strategy-snapshot-filter"]')
    expect(snapSelect).toBeTruthy()
    await act(async () => {
      const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, 'value').set
      nativeSetter.call(snapSelect, 'snap-11111111')
      snapSelect.dispatchEvent(new Event('change', { bubbles: true }))
    })

    await waitForAct(() => {
      expect(
        requestedUrls.some((u) =>
          u.includes('/reports/strategy-summary?snapshot_id=snap-11111111&experiment_id=exp-1'),
        ),
      ).toBe(true)
    })

    await waitForAct(() => {
      expect(container.querySelector('[data-testid="comparability-status-badge"]').textContent).toBe(
        'Fully Comparable Benchmark',
      )
    })
  })

  it('exports scope-accurate CSVs for both Comparison tab controls and History tab filters (FE-03)', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/reports/strategy-summary')) {
        return {
          ok: true,
          json: async () => ({
            project_id: 'proj-123',
            total_runs: provenanceRuns.length,
            provenance_conditions: [],
            missing_provenance_fields: [],
            groups: [],
          }),
        }
      }
      if (url.includes('/reports/results')) {
        return {
          ok: true,
          json: async () => ({
            project_id: 'proj-123',
            total_runs: provenanceRuns.length,
            runs: provenanceRuns,
          }),
        }
      }
      return { ok: true, json: async () => mockProject }
    })

    const capturedBlobs = []
    const origBlob = global.Blob
    const origCreate = global.URL.createObjectURL
    const origRevoke = global.URL.revokeObjectURL
    class MockBlob {
      constructor(parts, options) {
        capturedBlobs.push(parts.join(''))
        this.parts = parts
        this.options = options
      }
    }
    global.Blob = MockBlob
    global.URL.createObjectURL = vi.fn(() => 'blob:mock-url')
    global.URL.revokeObjectURL = vi.fn()

    try {
      await renderPage('/projects/proj-123/results')

      await waitForAct(() => {
        expect(container.textContent).toContain('L1 GPT Snap 1')
      })

      // 1) History tab: filter by COMPLETED (excludes L3 FAILED run) and export Filtered Strategy CSV
      const statusSelect = container.querySelector('[data-testid="filter-status-select"]')
      await act(async () => {
        const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, 'value').set
        nativeSetter.call(statusSelect, 'COMPLETED')
        statusSelect.dispatchEvent(new Event('change', { bubbles: true }))
      })

      const filteredCompBtn = container.querySelector('[data-testid="export-comparison-csv-filters-btn"]')
      expect(filteredCompBtn.textContent).toContain('Filtered Strategy CSV')
      await act(async () => {
        filteredCompBtn.click()
      })

      const historyCsv = capturedBlobs[0]
      expect(historyCsv).toContain('"L1"')
      expect(historyCsv).toContain('"L2"')
      // L3 had 0 runs after COMPLETED filter
      expect(historyCsv).toContain('"L3","L3: Chain-of-thought","NO","N/A","N/A","0"')
      expect(container.querySelector('[data-testid="dashboard-feedback"]').textContent).toContain(
        'filtered strategy comparison (2 runs)',
      )

      // 2) Comparison tab: filter model=GPT-4o, deselect L1 (baseline auto-shifts to L2), export CSV
      await act(async () => {
        container.querySelector('[data-testid="tab-comparison-btn"]').click()
      })
      await waitForAct(() => {
        expect(container.querySelector('[data-testid="strategy-comparison-matrix"]')).toBeTruthy()
      })

      const modelSelect = container.querySelector('[data-testid="strategy-model-filter"]')
      await act(async () => {
        const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, 'value').set
        nativeSetter.call(modelSelect, 'GPT-4o')
        modelSelect.dispatchEvent(new Event('change', { bubbles: true }))
      })

      // Deselect L1 -> baseline auto-shifts to L2 and L1 row disappears
      await act(async () => {
        container.querySelector('[data-testid="strategy-toggle-L1"]').click()
      })
      expect(container.querySelector('[data-testid="comparison-row-L1"]')).toBeNull()
      expect(container.querySelector('[data-testid="strategy-baseline-select"]').value).toBe('L2')

      // Deselect L4 and L5 as well so only L2 and L3 remain selected
      await act(async () => {
        container.querySelector('[data-testid="strategy-toggle-L4"]').click()
        container.querySelector('[data-testid="strategy-toggle-L5"]').click()
      })

      await act(async () => {
        container.querySelector('[data-testid="export-comparison-csv-top-btn"]').click()
      })

      const compCsv = capturedBlobs[1]
      expect(compCsv).toContain('# Model Filter: GPT-4o')
      expect(compCsv).toContain('# Baseline Strategy: L2: Few-shot (L2)')
      expect(compCsv).toContain('# Selected Strategies: L2, L3')
      expect(compCsv).toContain('"L2"')
      expect(compCsv).toContain('"L3"')
      expect(compCsv).not.toContain('"L1"')
      expect(compCsv).not.toContain('"L4"')
      expect(compCsv).not.toContain('"L5"')
    } finally {
      global.Blob = origBlob
      global.URL.createObjectURL = origCreate
      global.URL.revokeObjectURL = origRevoke
    }
  })

  it('renders strategy-summary error notice and recovers on retry-strategy-summary-btn click (FE-02)', async () => {
    let summaryCalls = 0
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/reports/strategy-summary')) {
        summaryCalls += 1
        if (summaryCalls === 1) {
          return {
            ok: false,
            status: 503,
            json: async () => ({ detail: { code: 'SERVICE_UNAVAILABLE', message: 'Summary service unavailable' } }),
          }
        }
        return {
          ok: true,
          json: async () => ({
            project_id: 'proj-123',
            snapshot_id: null,
            experiment_id: 'exp-1',
            snapshot_ids: null,
            methodology: 'provenance-grouped',
            total_runs: 2,
            provenance_conditions: [
              {
                condition_key: 'cond-1',
                snapshot_id: 'snap-11111111',
                source_sha256: 'b'.repeat(64),
                dataset_sha256: 'a'.repeat(64),
                dataset_revision: 1,
                frozen_parameters: { temperature: 0 },
              },
            ],
            missing_provenance_fields: [],
            groups: [
              {
                provider: 'openai',
                model: 'GPT-4o',
                function_name: 'add',
                status: 'COMPARABLE',
                reasons: [],
                condition_keys: ['cond-1'],
                provenance_conditions: [],
                missing_provenance_fields: [],
                strategies_with_valid_samples: ['L1', 'L2'],
                strategies: [],
              },
            ],
          }),
        }
      }
      if (url.includes('/experiments/exp-1/snapshots')) {
        return {
          ok: true,
          json: async () => [{ id: 'snap-11111111', dataset_name: 'HumanEval', dataset_revision: 1 }],
        }
      }
      if (url.includes('/reports/results')) {
        return {
          ok: true,
          json: async () => ({
            project_id: 'proj-123',
            total_runs: 2,
            runs: provenanceRuns.slice(0, 2),
          }),
        }
      }
      return { ok: true, json: async () => mockProject }
    })

    await renderPage('/projects/proj-123/results?experiment=exp-1&tab=comparison')

    await waitForAct(() => {
      expect(container.querySelector('[data-testid="strategy-summary-error-notice"]')).toBeTruthy()
    })
    expect(container.textContent).toContain('Summary service unavailable')

    const retryBtn = container.querySelector('[data-testid="retry-strategy-summary-btn"]')
    expect(retryBtn).toBeTruthy()
    await act(async () => {
      retryBtn.click()
    })

    await waitForAct(() => {
      expect(summaryCalls).toBe(2)
      expect(container.querySelector('[data-testid="strategy-summary-error-notice"]')).toBeNull()
      expect(container.querySelector('[data-testid="comparability-status-badge"]').textContent).toBe(
        'Fully Comparable Benchmark',
      )
    })
  })

  it('History Filtered Strategy CSV respects model/strategy filters, detects missing provenance, and labels Provenance Scope (FE-02/FE-03)', async () => {
    const historyRuns = [
      ...provenanceRuns.slice(0, 2),
      {
        ...provenanceRuns[1],
        id: 'run-l3-missing-prov',
        strategy: 'L3: Chain-of-thought',
        source_sha256: null,
        condition_key: null,
      },
    ]

    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/reports/results')) {
        return {
          ok: true,
          json: async () => ({
            project_id: 'proj-123',
            total_runs: historyRuns.length,
            runs: historyRuns,
          }),
        }
      }
      return { ok: true, json: async () => mockProject }
    })

    const capturedBlobs = []
    const origBlob = global.Blob
    const origCreate = global.URL.createObjectURL
    const origRevoke = global.URL.revokeObjectURL
    class MockBlob {
      constructor(parts, options) {
        capturedBlobs.push(parts.join(''))
        this.parts = parts
        this.options = options
      }
    }
    global.Blob = MockBlob
    global.URL.createObjectURL = vi.fn(() => 'blob:mock-url')
    global.URL.revokeObjectURL = vi.fn()

    try {
      await renderPage('/projects/proj-123/results')

      await waitForAct(() => {
        expect(container.textContent).toContain('L1 GPT Snap 1')
      })

      const modelSelect = container.querySelector('[data-testid="filter-model-select"]')
      await act(async () => {
        const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, 'value').set
        nativeSetter.call(modelSelect, 'GPT-4o')
        modelSelect.dispatchEvent(new Event('change', { bubbles: true }))
      })

      await act(async () => {
        container.querySelector('[data-testid="export-comparison-csv-filters-btn"]').click()
      })

      const modelFilteredCsv = capturedBlobs[0]
      expect(modelFilteredCsv).toContain('# Model Filter: GPT-4o')
      expect(modelFilteredCsv).toContain('# Provenance Scope: Client-side Run Provenance (History)')
      expect(modelFilteredCsv).toContain('[INSUFFICIENT_EVIDENCE]')
      expect(modelFilteredCsv).toContain('# Missing Provenance Fields: source_sha256, condition_key')

      // Narrow strategy filter to L2 -> single selected strategy scope
      const strategySelect = container.querySelector('[data-testid="filter-strategy-select"]')
      await act(async () => {
        const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, 'value').set
        nativeSetter.call(strategySelect, 'L2')
        strategySelect.dispatchEvent(new Event('change', { bubbles: true }))
      })

      await act(async () => {
        container.querySelector('[data-testid="export-comparison-csv-filters-btn"]').click()
      })

      const strategyFilteredCsv = capturedBlobs[1]
      expect(strategyFilteredCsv).toContain('# Baseline Strategy: L2: Few-shot (L2)')
      expect(strategyFilteredCsv).toContain('# Selected Strategies: L2')
      expect(strategyFilteredCsv).toContain('"L2"')
      expect(strategyFilteredCsv).not.toContain('"L1"')
      expect(strategyFilteredCsv).not.toContain('"L3"')
    } finally {
      global.Blob = origBlob
      global.URL.createObjectURL = origCreate
      global.URL.revokeObjectURL = origRevoke
    }
  })

  it('passes auth and projectId to ExecutionDetailModal on Inspect, refreshes 401, omits bogus execution_id when id === generation_run_id, and shows Not yet evaluated on 404 (GAP-3)', async () => {
    const s1 = { accessToken: 'tok-old' }
    const s2 = { accessToken: 'tok-fresh' }
    const refreshSpy = vi.fn(async () => s2)
    const dashboardRuns = [
      {
        ...mockRuns[0],
        id: 'gen-eval-1',
        generation_run_id: 'gen-eval-1',
        suite_name: 'Evaluated Gen Run',
        metrics: { coverage: 88.0, mutation_score: 'N/A', assertion_score: 70.0, validity: 'PASSED' },
      },
      {
        ...mockRuns[0],
        id: 'gen-uneval-2',
        generation_run_id: 'gen-uneval-2',
        suite_name: 'Unevaluated Gen Run',
        metrics: { coverage: 'N/A', mutation_score: 'N/A', assertion_score: 'N/A', validity: 'N/A' },
      },
    ]

    fetchMock.mockImplementation(async (url, opts) => {
      const auth = opts?.headers?.Authorization
      if (url.includes('/reports/results')) {
        return Response.json({ project_id: 'proj-123', total_runs: dashboardRuns.length, runs: dashboardRuns })
      }
      if (url.includes('/evaluations/runs/gen-eval-1') && !url.includes('/assertion-reviews')) {
        expect(url).not.toContain('execution_id=')
        if (auth === 'Bearer tok-old') {
          return Response.json({ detail: { message: 'Expired' } }, { status: 401 })
        }
        return Response.json({
          project_id: 'proj-123',
          run_id: 'gen-eval-1',
          execution_id: null,
          evaluation_scope: 'run',
          snapshot_id: 'snap-eval-1',
          source_sha256: 'sha-eval-1',
          metric_records: [
            { metric_name: 'line_coverage', state: 'MEASURED', numeric_value: 88.0 },
            { metric_name: 'assertion_quality', state: 'MEASURED', numeric_value: 70.0 },
          ],
          coverage_details: { covered_lines: 22, total_lines: 25, covered_ranges: ['1-22'], missed_ranges: ['23-25'] },
          mutation_details: null,
          assertion_details: { score: 70.0, summary: { total: 1 }, assertions: [], unavailable_reason: null },
        })
      }
      if (url.includes('/evaluations/runs/gen-uneval-2') && !url.includes('/assertion-reviews')) {
        expect(url).not.toContain('execution_id=')
        return Response.json({ detail: { message: 'Run evaluation not found' } }, { status: 404 })
      }
      if (url.includes('/assertion-reviews')) {
        return Response.json({ project_id: 'proj-123', run_id: 'gen-eval-1', reviews: [] })
      }
      if (url.includes('/api/v1/projects/proj-123')) {
        return Response.json(mockProject)
      }
      return Response.json({}, { status: 404 })
    })

    function Harness() {
      const [sess, setSess] = useState(s1)
      const handleRefresh = async (stale) => {
        const next = await refreshSpy(stale)
        setSess(next)
        return next
      }
      return (
        <QueryClientProvider client={client}>
          <MemoryRouter initialEntries={['/projects/proj-123/results']}>
            <Routes>
              <Route
                path="/projects/:projectId/results"
                element={<ResultsDashboardPage session={sess} onExpire={onExpire} onRefresh={handleRefresh} />}
              />
            </Routes>
          </MemoryRouter>
        </QueryClientProvider>
      )
    }

    await act(async () => {
      root.render(<Harness />)
    })

    await waitForAct(() => {
      expect(container.textContent).toContain('Evaluated Gen Run')
      expect(container.textContent).toContain('Unevaluated Gen Run')
    })

    // 1. Inspect evaluated run: triggers 401 -> refresh -> loads evaluation details
    await act(async () => {
      container.querySelector('[data-testid="inspect-run-btn-gen-eval-1"]').click()
    })

    await waitForAct(() => {
      const dialog = document.body.querySelector('[role="dialog"]')
      expect(dialog).toBeTruthy()
      expect(dialog.textContent).toContain('88.0%')
      expect(dialog.textContent).toContain('sha-eval-1')
    })
    expect(refreshSpy).toHaveBeenCalledExactlyOnceWith(s1)
    expect(onExpire).not.toHaveBeenCalled()

    await act(async () => {
      document.body.querySelector('[role="dialog"] button[aria-label="Close dialog"]').click()
    })

    // 2. Inspect unevaluated run: 404 -> displays Not yet evaluated banner
    await act(async () => {
      container.querySelector('[data-testid="inspect-run-btn-gen-uneval-2"]').click()
    })

    await waitForAct(() => {
      const dialog = document.body.querySelector('[role="dialog"]')
      expect(dialog).toBeTruthy()
      expect(dialog.querySelector('[data-testid="evaluation-not-evaluated"]')).not.toBeNull()
      expect(dialog.textContent).toContain('Not yet evaluated')
    })
  })
})
