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

const runPath = '/projects/demo-project/evaluations/runs/run-1'
const runKey = ['private', 'evaluations', 'demo-project', 'run', 'run-1']
const review = (rubric_label, notes = null, assertion_id = 'AST-01') => ({ assertion_id, rubric_label, notes })

function withAssertions(label = null, score = null, executionId = null) {
  return {
    ...evaluation,
    execution_id: executionId,
    metric_records: evaluation.metric_records.map((item) => item.metric_name === 'assertion_quality'
      ? metric('assertion_quality', score === null ? 'N/A' : 'MEASURED', score)
      : item),
    assertion_details: {
      score,
      summary: { total: 2, reviewed: score === null ? 0 : 1, meaningful_reviewed: score === 100 ? 1 : 0 },
      assertions: [
        { id: 'AST-01', test_case: 'test_add', statement: 'assert add(1, 2) == 3', type: 'EQUALITY', line: 4, status: label ?? 'UNCHECKED', rubric_label: label },
        { id: 'AST-02', test_case: 'test_zero', statement: 'assert add(0, 0) == 0', type: 'EQUALITY', line: 7, status: 'UNCHECKED' },
      ],
      unavailable_reason: score !== null ? null : label ? 'All reviewed assertions were marked N/A' : 'Unreviewed',
    },
  }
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

async function renderPage(onRefresh) {
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/projects/demo-project/evaluations']}>
        <Routes>
          <Route path="/projects/:projectId/evaluations" element={<EvaluationsPage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  ))
}

const get = (selector) => container.querySelector(selector)
const text = () => container.textContent
const button = (label) => [...container.querySelectorAll('button')].find((b) => b.textContent.trim() === label)
const rubric = (id = 'AST-01') => get(`[data-testid="review-rubric-${id}"]`)
const notes = (id = 'AST-01') => get(`[data-testid="review-notes-${id}"]`)
const save = (id = 'AST-01') => get(`[data-testid="save-review-btn-${id}"]`)
const scorePill = () => get('[data-testid="assertion-status-pill"]').textContent
const requests = (suffix) => fetchMock.mock.calls.filter(([url]) => url.endsWith(runPath + suffix)).map(([, opts]) => opts)
const reviewResponse = (opts) => Response.json(opts.method === 'PUT' ? JSON.parse(opts.body) : { reviews: [] })

async function openReviews({
  initial = withAssertions(), reviews = reviewResponse, evaluate = () => Response.json(initial),
  runs = [run('run-1')], onRefresh,
} = {}) {
  routes.push(
    ['/generation', dashboard(runs)],
    [runPath + '/assertion-reviews', reviews],
    [runPath + '/evaluate', evaluate],
    [runPath, () => Response.json(initial)],
    ['/executions/exec-1', () => Response.json({ id: 'exec-1', generation_run_id: 'run-1' })],
  )
  await renderPage(onRefresh)
  await vi.waitFor(() => expect(get('[data-run-id="run-1"] button')).not.toBeNull())
  await act(async () => get('[data-run-id="run-1"] button').click())
}

async function editReview(label, value = '', id = 'AST-01') {
  await act(async () => {
    rubric(id).value = label
    rubric(id).dispatchEvent(new Event('change', { bubbles: true }))
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(notes(id), value)
    notes(id).dispatchEvent(new Event('input', { bubbles: true }))
  })
}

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
    expect(get('[data-testid="assertion-unavailable-banner"]').textContent).toContain('Invalid syntax')
    expect(get('[data-testid^="save-review-btn-"]')).toBeNull()
    expect(requests('/assertion-reviews')).toHaveLength(0)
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

  describe('inline assertion reviews', () => {
    it('loads the saved rubric and treats reviewer notes as text', async () => {
      const value = '<b>Check the boundary</b>'
      await openReviews({ reviews: () => Response.json({ reviews: [review('TRIVIAL', value)] }) })
      await vi.waitFor(() => expect(rubric().value).toBe('TRIVIAL'))
      expect(notes().value).toBe(value)
      expect(notes().maxLength).toBe(4000)
      expect(rubric().closest('tr').textContent).toContain('Human review · TRIVIAL')
      expect(rubric().closest('tr').querySelector('b')).toBeNull()
      expect(scorePill()).toBe('N/A')
    })

    it.each([404, 503, 200])('protects unloaded notes after a failed or malformed GET (%s) until retry succeeds', async (status) => {
      let finishRetry
      const reviews = vi.fn(reviewResponse)
        .mockImplementationOnce(() => Response.json({}, { status }))
        .mockImplementationOnce(() => new Promise((resolve) => { finishRetry = resolve }))
      await openReviews({ initial: withAssertions('WEAK', 0), reviews })
      await vi.waitFor(() => expect(button('Retry loading reviews')).toBeDefined())
      expect(button('Retry loading reviews').closest('[role="alert"]').textContent).toContain('Saving is disabled')
      expect(rubric().value).toBe('WEAK')
      expect(save().disabled).toBe(true)
      await act(async () => {
        rubric().value = 'INCORRECT'
        rubric().dispatchEvent(new Event('change', { bubbles: true }))
        save().click()
      })
      expect(requests('/assertion-reviews').map((o) => o.method)).toEqual(['GET'])
      await act(async () => button('Retry loading reviews').click())
      expect(save().disabled).toBe(true)
      await act(async () => finishRetry(Response.json({ reviews: [review('WEAK', 'Existing DB note')] })))
      await vi.waitFor(() => expect(save().disabled).toBe(false))
      expect(button('Retry loading reviews')).toBeUndefined()
      expect(rubric().value).toBe('INCORRECT')
      expect(notes().value).toBe('Existing DB note')
      await act(async () => save().click())
      const calls = requests('/assertion-reviews')
      expect(calls.map((o) => o.method)).toEqual(['GET', 'GET', 'PUT'])
      expect(JSON.parse(calls[2].body)).toEqual({ reviews: [review('INCORRECT', 'Existing DB note')] })
    })

    it.each([
      ['EFFECTIVE', 100, '100.0%', 'numeric', 'exec-1', 'Measured:4', 'Measured zero:1'],
      ['WEAK', 0, '0.0%', 'zero', null, 'Measured:3', 'Measured zero:2'],
      ['N/A', null, 'N/A', 'na', null, 'Measured:3', 'Measured zero:1'],
    ])('saves %s and updates the scoped cache, table, summary and details', async (
      label, score, display, state, executionId, measured, zero,
    ) => {
      const updated = withAssertions(label, score, executionId)
      await openReviews({
        initial: withAssertions(null, null, executionId),
        evaluate: () => Response.json(updated),
      })
      const tableMetric = () => get('[data-run-id="run-1"] [aria-label^="Assertion quality:"]')
      const summary = () => get('[data-tour="evaluations-summary"]').textContent
      expect(tableMetric().dataset.metricState).toBe('na')
      expect(summary()).toContain('N/A:4')
      expect(scorePill()).toBe('N/A')
      await editReview(label, '  Check bounds  ')
      await act(async () => save().click())
      await vi.waitFor(() => expect(client.getQueryData(runKey)).toEqual(updated))
      await vi.waitFor(() => expect(scorePill()).toBe(display))
      expect(requests('/assertion-reviews').map((o) => o.method)).toEqual(['GET', 'PUT'])
      expect(JSON.parse(requests('/assertion-reviews')[1].body)).toEqual({ reviews: [review(label, 'Check bounds')] })
      const posts = requests('/evaluate')
      expect(posts).toHaveLength(1)
      expect(posts[0].method).toBe('POST')
      if (executionId) expect(JSON.parse(posts[0].body)).toEqual({ execution_id: executionId })
      else expect(posts[0].body).toBeUndefined()
      expect(tableMetric().dataset.metricState).toBe(state)
      expect(tableMetric().textContent).toBe(display)
      expect(summary()).toContain(measured)
      expect(summary()).toContain(zero)
      expect(summary()).toContain(score === null ? 'N/A:4' : 'N/A:3')
      expect(get('[data-testid="provenance-assertion_quality"] [data-metric-state]').textContent).toBe(display)
      expect(rubric().closest('tr').textContent).toContain(`Human review · ${label}`)
      if (score === null) {
        await vi.waitFor(() => expect(text()).toContain('All reviewed assertions were marked N/A'))
      }
    })

    it('keeps the saved review on evaluation failure and retries only the scoped POST', async () => {
      const evaluate = vi.fn()
        .mockImplementationOnce(() => Response.json({}, { status: 503 }))
        .mockImplementationOnce(() => Response.json(withAssertions('INCORRECT', 0, 'exec-1')))
      await openReviews({ initial: withAssertions(null, null, 'exec-1'), evaluate })
      await editReview('INCORRECT', 'Wrong expected result')
      await act(async () => save().click())
      await vi.waitFor(() => expect(button('Retry evaluation')).toBeDefined())
      expect(button('Retry evaluation').closest('[role="alert"]').textContent).toContain('Review saved, but re-evaluation failed')
      expect(rubric().closest('tr').textContent).toContain('Human review · INCORRECT')
      expect(notes().value).toBe('Wrong expected result')
      expect(scorePill()).toBe('N/A')
      const retry = button('Retry evaluation')
      await act(async () => {
        retry.click()
        retry.click()
      })
      await vi.waitFor(() => expect(scorePill()).toBe('0.0%'))
      expect(button('Retry evaluation')).toBeUndefined()
      expect(requests('/assertion-reviews').map((o) => o.method)).toEqual(['GET', 'PUT'])
      expect(requests('/evaluate').map((o) => [o.method, JSON.parse(o.body)])).toEqual([
        ['POST', { execution_id: 'exec-1' }], ['POST', { execution_id: 'exec-1' }],
      ])
    })

    it('keeps retry with the original execution across closing details, refetching and switching runs', async () => {
      const initial = withAssertions(null, null, 'exec-1')
      const evaluate = vi.fn()
        .mockImplementationOnce(() => Response.json({}, { status: 503 }))
        .mockImplementationOnce(() => Response.json(withAssertions('WEAK', 0, 'exec-1')))
      routes.push(
        ['/runs/run-2/assertion-reviews', reviewResponse],
        ['/runs/run-2', () => Response.json({ ...withAssertions(), run_id: 'run-2' })],
      )
      await openReviews({
        initial, evaluate, runs: [run('run-1'), run('run-2', 'COMPLETED', { repeat: 2 })],
        reviews: () => Response.json({ reviews: [review('WEAK', 'Saved note')] }),
      })
      await vi.waitFor(() => expect(save().disabled).toBe(false))
      await act(async () => save().click())
      await vi.waitFor(() => expect(button('Retry evaluation')).toBeDefined())
      await act(async () => button('Hide details').click())
      expect(button('Retry evaluation')).toBeUndefined()

      initial.execution_id = null
      await act(async () => { await client.refetchQueries({ queryKey: runKey, exact: true }) })
      await act(async () => get('[data-run-id="run-1"] button').click())
      await vi.waitFor(() => expect(text()).toContain('Run-level evaluation'))
      expect(button('Retry evaluation').closest('[role="alert"]').textContent).toContain('Review saved')
      await act(async () => get('[data-run-id="run-2"] button').click())
      expect(button('Retry evaluation')).toBeUndefined()
      await act(async () => get('[data-run-id="run-1"] button').click())
      expect(button('Retry evaluation').closest('[role="alert"]').textContent).toContain('re-evaluation failed')
      await act(async () => button('Retry evaluation').click())
      await vi.waitFor(() => expect(scorePill()).toBe('0.0%'))
      expect(button('Retry evaluation')).toBeUndefined()
      expect(requests('/assertion-reviews').filter((o) => o.method === 'PUT')).toHaveLength(1)
      expect(requests('/evaluate').map((o) => JSON.parse(o.body))).toEqual([
        { execution_id: 'exec-1' }, { execution_id: 'exec-1' },
      ])
    })

    it('preserves a failed evaluation through another row’s failed PUT and clears it on successful save and POST', async () => {
      const reviews = vi.fn(reviewResponse)
        .mockImplementationOnce(reviewResponse)
        .mockImplementationOnce(reviewResponse)
        .mockImplementationOnce(() => Response.json({}, { status: 422 }))
      const updated = withAssertions('WEAK', 0)
      updated.assertion_details.assertions[1].status = 'TRIVIAL'
      updated.assertion_details.summary.reviewed = 2
      const evaluate = vi.fn()
        .mockImplementationOnce(() => Response.json({}, { status: 503 }))
        .mockImplementationOnce(() => Response.json(updated))
      await openReviews({ reviews, evaluate })
      await editReview('WEAK')
      await act(async () => save().click())
      await vi.waitFor(() => expect(button('Retry evaluation')).toBeDefined())
      await editReview('TRIVIAL', 'Second draft', 'AST-02')
      await act(async () => save('AST-02').click())
      expect(rubric('AST-02').closest('tr').textContent).toContain('Failed to save review')
      expect(button('Retry evaluation')).toBeDefined()
      expect(requests('/evaluate')).toHaveLength(1)
      await act(async () => save('AST-02').click())
      await vi.waitFor(() => expect(scorePill()).toBe('0.0%'))
      expect(button('Retry evaluation')).toBeUndefined()
      expect(requests('/evaluate')).toHaveLength(2)
      expect(requests('/assertion-reviews').map((o) => o.method)).toEqual(['GET', 'PUT', 'PUT', 'PUT'])
    })

    it.each([null, 'exec-1'])('shares the table lock with Save and Retry and clears only matching scope (%s)', async (executionId) => {
      let finishTable
      const initial = withAssertions(null, null, executionId)
      const evaluate = vi.fn()
        .mockImplementationOnce(() => Response.json({}, { status: 503 }))
        .mockImplementationOnce(() => new Promise((resolve) => { finishTable = resolve }))
        .mockImplementationOnce(() => Response.json(withAssertions('WEAK', 0, executionId)))
      await openReviews({
        initial, evaluate, reviews: () => Response.json({ reviews: [review('WEAK')] }),
      })
      await vi.waitFor(() => expect(save().disabled).toBe(false))
      await act(async () => save().click())
      await vi.waitFor(() => expect(button('Retry evaluation')).toBeDefined())

      // A refetch can expose the table action, then restore details while its POST is still pending.
      await act(async () => { client.setQueryData(runKey, null) })
      await vi.waitFor(() => expect(button('Evaluate')).toBeDefined())
      await act(async () => button('Evaluate').click())
      expect(button('Evaluating…').disabled).toBe(true)
      await act(async () => { client.setQueryData(runKey, initial) })
      await vi.waitFor(() => expect(rubric()?.value).toBe('WEAK'))
      expect(save().disabled).toBe(true)
      expect(button('Retry evaluation').disabled).toBe(true)
      await act(async () => {
        save().click()
        button('Retry evaluation').click()
      })
      expect(requests('/assertion-reviews').filter((o) => o.method === 'PUT')).toHaveLength(1)
      expect(requests('/evaluate')).toHaveLength(2)
      expect(requests('/evaluate')[1].body).toBeUndefined()
      await act(async () => finishTable(Response.json(withAssertions('WEAK', 0))))
      await vi.waitFor(() => expect(scorePill()).toBe('0.0%'))
      expect(save().disabled).toBe(false)
      if (executionId) {
        expect(button('Retry evaluation').disabled).toBe(false)
        await act(async () => button('Retry evaluation').click())
        await vi.waitFor(() => expect(client.getQueryData(runKey).execution_id).toBe(executionId))
        expect(JSON.parse(requests('/evaluate')[2].body)).toEqual({ execution_id: executionId })
      }
      expect(button('Retry evaluation')).toBeUndefined()
    })

    it('keeps a post-PUT POST alive and locked across closing details, recording retry on failure', async () => {
      let finishCard
      const evaluate = vi.fn().mockImplementationOnce(() => new Promise((resolve) => { finishCard = resolve }))
      await openReviews({ evaluate })
      await editReview('EFFECTIVE')
      await act(async () => save().click())
      await vi.waitFor(() => expect(requests('/evaluate')).toHaveLength(1))
      await act(async () => button('Hide details').click())
      expect(requests('/evaluate')[0].signal.aborted).toBe(false)
      await act(async () => { client.setQueryData(runKey, null) })
      await vi.waitFor(() => expect(button('Evaluating…')?.disabled).toBe(true))
      await act(async () => finishCard(Response.json({ detail: 'boom' }, { status: 500 })))
      await act(async () => { client.setQueryData(runKey, withAssertions()) })
      await vi.waitFor(() => expect(button('View details')).toBeDefined())
      await act(async () => button('View details').click())
      await vi.waitFor(() => expect(button('Retry evaluation')).toBeDefined())
      expect(button('Retry evaluation').closest('[role="alert"]').textContent).toContain('Review saved, but re-evaluation failed')
      expect(button('Retry evaluation').disabled).toBe(false)
      expect(requests('/evaluate')).toHaveLength(1)
    })

    it('keeps execution A retry isolated when execution B fails or succeeds on the same run', async () => {
      const evaluate = vi.fn()
        .mockResolvedValueOnce(Response.json({ detail: 'boom A' }, { status: 500 }))
        .mockResolvedValueOnce(Response.json({ detail: 'boom B' }, { status: 500 }))
        .mockResolvedValueOnce(Response.json(withAssertions('WEAK', 0, 'exec-2')))
        .mockResolvedValueOnce(Response.json(withAssertions('EFFECTIVE', 100, 'exec-1')))
      await openReviews({ initial: withAssertions(null, null, 'exec-1'), evaluate })
      await editReview('EFFECTIVE')
      await act(async () => save().click())
      await vi.waitFor(() => expect(button('Retry evaluation')).toBeDefined())
      expect(JSON.parse(requests('/evaluate')[0].body)).toEqual({ execution_id: 'exec-1' })

      // Refetch shifts the run to exec-2; saving exec-2 must not overwrite or clear exec-1's pending retry.
      await act(async () => { client.setQueryData(runKey, withAssertions(null, null, 'exec-2')) })
      await editReview('WEAK')
      await act(async () => save().click())
      await vi.waitFor(() => expect(requests('/evaluate')).toHaveLength(2))
      expect(JSON.parse(requests('/evaluate')[1].body)).toEqual({ execution_id: 'exec-2' })

      await act(async () => button('Retry evaluation').click())
      await vi.waitFor(() => expect(requests('/evaluate')).toHaveLength(3))
      expect(JSON.parse(requests('/evaluate')[2].body)).toEqual({ execution_id: 'exec-2' })

      // With exec-2 cleared, exec-1's pending retry remains visible and retries with exec-1.
      await vi.waitFor(() => expect(button('Retry evaluation')).toBeDefined())
      await act(async () => button('Retry evaluation').click())
      await vi.waitFor(() => expect(requests('/evaluate')).toHaveLength(4))
      expect(JSON.parse(requests('/evaluate')[3].body)).toEqual({ execution_id: 'exec-1' })
      expect(button('Retry evaluation')).toBeUndefined()
    })

    it('locks all saves synchronously through both PUT and POST, preserving the other draft', async () => {
      let finishPut
      let finishPost
      await openReviews({
        reviews: (opts) => opts.method === 'PUT'
          ? new Promise((resolve) => { finishPut = () => resolve(reviewResponse(opts)) })
          : reviewResponse(opts),
        evaluate: () => new Promise((resolve) => { finishPost = resolve }),
      })
      await editReview('EFFECTIVE')
      await editReview('WEAK', 'Other draft', 'AST-02')
      await act(async () => {
        save().click()
        save().click()
        save('AST-02').click()
      })
      expect(requests('/assertion-reviews').map((o) => o.method)).toEqual(['GET', 'PUT'])
      expect(requests('/evaluate')).toHaveLength(0)
      expect(save().disabled).toBe(true)
      expect(save('AST-02').disabled).toBe(true)
      await act(async () => finishPut())
      expect(requests('/evaluate')).toHaveLength(1)
      expect(save().disabled).toBe(true)
      expect(save('AST-02').disabled).toBe(true)
      await act(async () => save('AST-02').click())
      // Simulate a focus refetch that began before POST finished.
      let finishRefetch
      routes.unshift([runPath, () => new Promise((resolve) => { finishRefetch = resolve })])
      await act(async () => { void client.refetchQueries({ queryKey: runKey, exact: true }) })
      await act(async () => finishPost(Response.json(withAssertions('EFFECTIVE', 100))))
      await vi.waitFor(() => expect(scorePill()).toBe('100.0%'))
      await act(async () => finishRefetch(Response.json(withAssertions())))
      expect(client.getQueryData(runKey)).toEqual(withAssertions('EFFECTIVE', 100))
      expect(save('AST-02').disabled).toBe(false)
      expect(notes('AST-02').value).toBe('Other draft')
      expect(requests('/assertion-reviews')).toHaveLength(2)
    })

    it('merges a late review GET without replacing edited fields', async () => {
      let resolveGet
      await openReviews({ reviews: () => new Promise((resolve) => { resolveGet = resolve }) })
      await editReview('WEAK', 'Local draft')
      expect(save().disabled).toBe(true)
      await act(async () => {
        rubric('AST-02').value = 'INCORRECT'
        rubric('AST-02').dispatchEvent(new Event('change', { bubbles: true }))
      })
      await act(async () => resolveGet(Response.json({
        reviews: [review('EFFECTIVE', 'Older note'), review('TRIVIAL', 'Existing note', 'AST-02')],
      })))
      expect(save().disabled).toBe(false)
      expect(rubric().value).toBe('WEAK')
      expect(notes().value).toBe('Local draft')
      expect(rubric().closest('tr').textContent).toContain('Human review · EFFECTIVE')
      expect(rubric('AST-02').value).toBe('INCORRECT')
      expect(notes('AST-02').value).toBe('Existing note')
    })

    it.each(['GET', 'PUT', 'POST'])('ignores a late %s after switching runs', async (stage) => {
      let finish
      let signal
      const defer = (opts) => new Promise((resolve) => {
        signal = opts.signal
        finish = () => resolve(Response.json(stage === 'POST'
          ? withAssertions('EFFECTIVE', 100)
          : { reviews: [review('EFFECTIVE', 'Previous run')] }))
      })
      routes.push(
        ['/runs/run-2/assertion-reviews', () => Response.json({ reviews: [] })],
        ['/runs/run-2', () => Response.json({ ...withAssertions(), run_id: 'run-2' })],
      )
      await openReviews({
        runs: [run('run-1'), run('run-2', 'COMPLETED', { repeat: 2 })],
        reviews: (opts) => opts.method === stage ? defer(opts) : reviewResponse(opts),
        evaluate: defer,
      })
      if (stage !== 'GET') {
        await editReview('EFFECTIVE')
        await act(async () => save().click())
      }
      await vi.waitFor(() => expect(get('[data-run-id="run-2"] button')).not.toBeNull())
      await act(async () => get('[data-run-id="run-2"] button').click())
      expect(signal.aborted).toBe(stage !== 'POST')
      await act(async () => finish())
      expect(rubric().value).toBe('')
      expect(notes().value).toBe('')
      expect(scorePill()).toBe('N/A')
      expect(client.getQueryData(runKey)).toEqual(stage === 'POST' ? withAssertions('EFFECTIVE', 100) : withAssertions())
      expect(requests('/evaluate')).toHaveLength(stage === 'POST' ? 1 : 0)
      expect(button('Retry evaluation')).toBeUndefined()
    })

    it.each(['GET', 'PUT', 'POST'])('uses the page session refresh on a review %s 401', async (stage) => {
      const onRefresh = vi.fn(async () => ({ accessToken: 'refreshed-token' }))
      const guarded = (handler) => (opts) => opts.method === stage && opts.headers.Authorization !== 'Bearer refreshed-token'
        ? Response.json({}, { status: 401 }) : handler(opts)
      await openReviews({
        onRefresh,
        reviews: guarded(reviewResponse),
        evaluate: guarded(() => Response.json(withAssertions('WEAK', 0))),
      })
      await vi.waitFor(() => expect(get('[data-testid="assertion-reviews-loading"]')).toBeNull())
      await editReview('WEAK')
      await act(async () => save().click())
      await vi.waitFor(() => expect(scorePill()).toBe('0.0%'))
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(onExpire).not.toHaveBeenCalled()
      expect(requests('/evaluate').at(-1).headers.Authorization).toBe('Bearer refreshed-token')
      expect(requests('/assertion-reviews').filter((o) => o.method === 'PUT')).toHaveLength(stage === 'PUT' ? 2 : 1)
    })

    it('expires the refreshed session once if the review GET remains unauthorized', async () => {
      const refreshed = { accessToken: 'refreshed-token' }
      const onRefresh = vi.fn(async () => refreshed)
      await openReviews({ onRefresh, reviews: () => Response.json({}, { status: 401 }) })
      await vi.waitFor(() => expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed))
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(requests('/assertion-reviews')).toHaveLength(2)
    })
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

    await renderPage(onRefresh)

    await vi.waitFor(() => expect(get('[data-tour="evaluations-summary"]')?.textContent).toContain('Evaluated on this page2'))
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
    expect(onExpire).not.toHaveBeenCalled()
  })
})
