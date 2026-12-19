// @vitest-environment jsdom
import { QueryClient, QueryClientProvider, notifyManager } from '@tanstack/react-query'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { EvaluationsPage } from '../../src/features/evaluations/EvaluationsPage'

const session = { accessToken: 'test-token' }
const onExpire = vi.fn()
const run = (id, status = 'COMPLETED', extra = {}) => ({
  id, job_id: 'job-1', snapshot_id: 'snap-1', function_name: 'add', provider: 'mock', model: 'example-model',
  strategy: 'L1', repeat: 1, status, attempt_count: 1, artifact_sha256: null, error: null, ...extra,
})
const metric = (name, state, value = null, extra = {}) => ({
  id: `m-${name}`, project_id: 'demo-project', snapshot_id: 'snap-1', run_id: 'run-1', metric_name: name, state,
  numeric_value: value, numerator: null, denominator: null, reason: state === 'MEASURED' ? null : `${name} reason`,
  source_sha256: 'a'.repeat(64), details: {},
  provenance: { evaluator_version: 'tql-evaluator/1.1.0', formula: `${name} formula`, tool: { name: name.includes('coverage') ? 'coverage.py' : 'python-ast', version: name.includes('coverage') ? null : '3.12.4' } },
  evaluated_at: '2026-11-27T09:00:00', ...extra,
})
const evaluation = {
  project_id: 'demo-project', run_id: 'run-1', snapshot_id: 'snap-1', source_sha256: 'a'.repeat(64), evaluated_at: '2026-11-27T09:00:00',
  metric_records: [
    metric('structural_validity', 'MEASURED', 100, { numerator: 1, denominator: 1 }),
    metric('syntax_validity', 'MEASURED', 0, { numerator: 0, denominator: 1 }),
    metric('pytest_collection', 'N/A'),
    metric('runtime_pass_rate', 'N/A'),
    metric('line_coverage', 'N/A'),
    metric('branch_coverage', 'FAILED'),
    metric('mutation_score', 'TIMEOUT'),
    metric('assertion_quality', 'N/A'),
    metric('execution_duration', 'MEASURED', 1.25),
    metric('generation_success', 'MEASURED', 50, { numerator: 1, denominator: 2 }),
  ],
  assertion_details: { score: null, summary: { total: 0, pass_rate: null }, assertions: [], unavailable_reason: 'Invalid syntax' },
  mutation_details: null,
  coverage_details: null,
}

let root
let container
let client
let fetchMock
let routes

function respond(url, options) {
  for (const [pattern, handler] of routes) {
    if (url.includes(pattern)) return Promise.resolve(handler(options))
  }
  return Promise.resolve(Response.json({ detail: { code: 'NOT_FOUND', message: 'x', fields: {} } }, { status: 404 }))
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  notifyManager.setNotifyFunction((notify) => act(notify))
  routes = []
  fetchMock = vi.fn((url, options) => respond(url, options))
  vi.stubGlobal('fetch', fetchMock)
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
  client = new QueryClient()
  onExpire.mockClear()
})

afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
  notifyManager.setNotifyFunction((notify) => notify())
  container.remove()
  vi.unstubAllGlobals()
})

const dashboard = (runs) => () => Response.json({ launch_enabled: true, approved_snapshots: [], jobs: [], runs })

async function renderPage() {
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/projects/demo-project/evaluations']}>
        <Routes>
          <Route path="/projects/:projectId/evaluations" element={<EvaluationsPage session={session} onExpire={onExpire} />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  ))
}

const get = (selector) => container.querySelector(selector)
const text = () => container.textContent
const button = (label) => [...container.querySelectorAll('button')].find((b) => b.textContent.trim() === label)

describe('EvaluationsPage', () => {
  it('shows a loading state, then the legend, sandbox explanation and tour anchors', async () => {
    let resolve
    routes.push(['/generation', () => new Promise((r) => { resolve = r })])
    await renderPage()
    expect(get('[role="status"]').textContent).toContain('Loading evaluations')
    expect(get('[data-tour="evaluations-legend"]')).not.toBeNull()
    expect(text()).toContain('Coverage and mutation score need test execution, which is disabled.')
    expect(text()).toContain('sandbox security review')
    await act(async () => resolve(dashboard([])()))
    await vi.waitFor(() => expect(text()).toContain('No generation runs yet.'))
  })

  it('renders all 10 Appendix D metrics with measured 0.0 distinct from N/A, FAILED and TIMEOUT in the runs table', async () => {
    routes.push(['/generation', dashboard([run('run-1')])], ['/evaluations/runs/run-1', () => Response.json(evaluation)])
    await renderPage()
    await vi.waitFor(() => expect(get('[data-tour="evaluations-table"] [data-metric-state="zero"]')).not.toBeNull())
    const table = get('[data-tour="evaluations-table"]')
    const states = [...table.querySelectorAll('[data-metric-state]')].map((el) => [el.dataset.metricState, el.textContent])
    expect(states).toEqual([
      ['numeric', '100.0%'],
      ['zero', '0.0%'],
      ['na', 'N/A'],
      ['na', 'N/A'],
      ['na', 'N/A'],
      ['failed', 'FAILED'],
      ['timeout', 'TIMEOUT'],
      ['na', 'N/A'],
      ['numeric', '1.25 s'],
      ['numeric', '50.0%'],
    ])
    expect(table.textContent).toContain('0 / 1')
    expect(get('[data-tour="evaluations-summary"]').textContent).toContain('Evaluated on this page1')
    expect(get('[data-tour="evaluations-table"] [data-metric-state="na"]').getAttribute('title')).toBe('pytest_collection reason')
  })

  it('shows "not evaluated" instead of 0 when the evaluation is missing, and evaluates on demand', async () => {
    let evaluated = false
    routes.push(
      ['/generation', dashboard([run('run-1')])],
      ['/evaluations/runs/run-1/evaluate', () => { evaluated = true; return Response.json(evaluation) }],
      ['/evaluations/runs/run-1', () => Response.json({ detail: { code: 'NOT_FOUND', message: 'x', fields: {} } }, { status: 404 })],
    )
    await renderPage()
    await vi.waitFor(() => expect(text()).toContain('Not evaluated yet. No metric values exist for this run.'))
    expect(get('[data-tour="evaluations-table"] [data-metric-state]')).toBeNull()
    await act(async () => button('Evaluate').click())
    await vi.waitFor(() => expect(evaluated).toBe(true))
    await vi.waitFor(() => expect(text()).toContain('evaluated.'))
    expect(get('[data-tour="evaluations-table"] [data-metric-state="zero"]')).not.toBeNull()
  })

  it('opens details with tool-version provenance, reused metric cards and oracle N/A', async () => {
    routes.push(
      ['/generation', dashboard([run('run-1')])],
      ['/evaluations/runs/run-1', () => Response.json(evaluation)],
      ['/executions', () => Response.json([])],
    )
    await renderPage()
    await vi.waitFor(() => expect(button('View details')).toBeDefined())
    await act(async () => button('View details').click())
    await vi.waitFor(() => expect(text()).toContain('No test execution is linked to this run'))
    expect(text()).toContain('Run-level evaluation')
    expect(fetchMock.mock.calls.some(([url]) => url.includes('/executions'))).toBe(false)
    expect(get('[data-testid="provenance-structural_validity"]').textContent).toContain('100.0%')
    expect(get('[data-testid="provenance-syntax_validity"]').textContent).toContain('python-ast 3.12.4')
    expect(get('[data-testid="provenance-line_coverage"]').textContent).toContain('coverage.py (version not reported)')
    expect(get('[data-testid="provenance-execution_duration"]').textContent).toContain('1.25 s')
    expect(get('[data-testid="provenance-generation_success_rate"]').textContent).toContain('50.0%')
    expect(get('[data-testid="coverage-visualization-card"]')).not.toBeNull()
    expect(get('[data-testid="coverage-status-pill"]').textContent).toBe('N/A')
    expect(get('[data-testid="mutation-status-pill"]').textContent).toBe('TIMEOUT')
    expect(get('[data-testid="assertion-quality-card"]')).not.toBeNull()
  })

  it('shows the oracle summary of the linked execution', async () => {
    const oracle = { summary: { DATASET_VERIFIED: 2, DATASET_UNVERIFIED: 0, REFERENCE_OBSERVED: 1, QUARANTINED: 0, UNAVAILABLE: 1 }, reference_run: true, rows: [] }
    routes.push(
      ['/generation', dashboard([run('run-1')])],
      ['/evaluations/runs/run-1', () => Response.json({ ...evaluation, execution_id: 'exec-1', evaluation_scope: 'execution' })],
      ['/executions/exec-1', () => Response.json({ id: 'exec-1', status: 'BLOCKED', oracle, dataset_sha256: 'b'.repeat(64) })],
      ['/executions', () => Response.json([{ id: 'exec-1', generation_run_id: 'run-1', created_at: '2026-11-27T09:00:00' }])],
    )
    await renderPage()
    await vi.waitFor(() => expect(button('View details')).toBeDefined())
    await act(async () => button('View details').click())
    await vi.waitFor(() => expect(text()).toContain('Reference function run: yes'))
    expect(text()).toContain('Dataset, verified2')
    expect(text()).toContain('reference-observed')
    expect(text()).toContain('Execution-level evaluation · exec-1')
    expect(fetchMock.mock.calls.some(([url]) => url.endsWith('/executions'))).toBe(false)
  })

  it('maps a 404 on the project to an access message', async () => {
    routes.push(['/generation', () => Response.json({ detail: { code: 'NOT_FOUND', message: 'x', fields: {} } }, { status: 404 })])
    await renderPage()
    await vi.waitFor(() => expect(get('[role="alert"]').textContent).toContain('was not found, or you do not have access'))
  })

  it('calls onExpire on 401', async () => {
    routes.push(['/generation', () => Response.json({ detail: { code: 'UNAUTHORIZED', message: 'x', fields: {} } }, { status: 401 })])
    await renderPage()
    await vi.waitFor(() => expect(get('[role="alert"]')?.textContent).toContain('session expired'))
    expect(onExpire).toHaveBeenCalledWith(session)
  })

  it('pages the runs table ten at a time', async () => {
    const runs = Array.from({ length: 12 }, (_, i) => run(`run-${i + 1}`, 'COMPLETED', { repeat: i + 1 }))
    routes.push(['/generation', dashboard(runs)])
    await renderPage()
    await vi.waitFor(() => expect(text()).toContain('Page 1 of 2'))
    expect(container.querySelectorAll('[data-tour="evaluations-table"] tbody tr')).toHaveLength(10)
    await act(async () => button('Next').click())
    expect(container.querySelectorAll('[data-tour="evaluations-table"] tbody tr')).toHaveLength(2)
  })

  it('computes snapshot generation success and keeps a measured 0.0', async () => {
    routes.push(
      ['/generation-success', () => Response.json({ snapshot_id: 'snap-1', total_planned_runs: 1, evaluated_runs: 1, valid_runs: 0, metric: metric('generation_success', 'MEASURED', 0) })],
      ['/generation', dashboard([run('run-1')])],
      ['/evaluations/runs/run-1', () => Response.json(evaluation)],
    )
    await renderPage()
    await vi.waitFor(() => expect(button('Compute')).toBeDefined())
    await act(async () => button('Compute').click())
    await vi.waitFor(() => expect(text()).toContain('0 valid of 1 planned'))
    const section = get('[aria-labelledby="generation-success-title"]')
    expect(section.querySelector('[data-metric-state="zero"]').textContent).toBe('0.0%')
  })

  it('coalesces concurrent 401s across run evaluation queries into a single onRefresh call', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    routes.push(
      ['/generation', dashboard([run('run-1'), run('run-2', 'COMPLETED', { repeat: 2 })])],
      ['/evaluations/runs/', (opts) => (
        opts?.headers?.Authorization === 'Bearer refreshed-token'
          ? Response.json(evaluation)
          : Response.json({ detail: { code: 'UNAUTHORIZED', message: 'expired', fields: {} } }, { status: 401 })
      )],
    )

    await act(async () => root.render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/projects/demo-project/evaluations']}>
          <Routes>
            <Route path="/projects/:projectId/evaluations" element={<EvaluationsPage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    ))

    await vi.waitFor(() => expect(get('[data-tour="evaluations-summary"]')?.textContent).toContain('Evaluated on this page2'))
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
    expect(onExpire).not.toHaveBeenCalled()
  })
})
