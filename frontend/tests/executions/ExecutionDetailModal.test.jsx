// @vitest-environment jsdom
import { act, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ExecutionDetailModal } from '../../src/features/executions/ExecutionDetailModal'

let container
let root

function setInputValue(element, value) {
  if (element instanceof HTMLSelectElement) {
    element.value = value
    element.dispatchEvent(new Event('change', { bubbles: true }))
    return
  }
  const isTextArea = element instanceof HTMLTextAreaElement
  const prototype = isTextArea ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
  const setter = Object.getOwnPropertyDescriptor(prototype, 'value').set
  setter.call(element, value)
  element.dispatchEvent(new Event('input', { bubbles: true }))
  element.dispatchEvent(new Event('change', { bubbles: true }))
}

const mockExecution = {
  id: 'exec-101',
  project_id: 'proj-1',
  suite_name: 'Regression Benchmark Run',
  dataset_name: 'HumanEval Python',
  source_name: 'solution.py',
  status: 'RUNNING',
  can_cancel: true,
  created_at: '2026-11-23T10:00:00Z',
  started_at: '2026-11-23T10:00:05Z',
  total_cases: 3,
  completed_cases: 2,
  passed_cases: 1,
  failed_cases: 1,
  timeout_cases: 1,
  metrics: {
    coverage: 65.0,
    mutation_score: 0, // numeric zero distinguishing from N/A
    assertion_score: 75.0,
    validity: 'PASSED',
  },
  logs: [
    '[10:00:05] Sandbox initialized with policy: read-only rootfs, network disabled, timeout 60s.',
    '[10:00:08] Case #1 (test_add): PASSED (12ms)',
    '[10:00:15] Case #2 (test_edge): FAILED (AssertionError: 0 != 1)',
    '[10:00:20] Case #3 (test_loop): TIMEOUT (Execution time exceeded 5000ms)',
  ],
  cases: [
    {
      id: 'c1',
      name: 'test_add',
      status: 'PASSED',
      duration_ms: 12,
      coverage: 100,
      mutation_score: 85.0,
      input: { a: 2, b: 3 },
      expected_output: 5,
      actual_output: 5,
    },
    {
      id: 'c2',
      name: 'test_edge',
      status: 'FAILED',
      duration_ms: 45,
      coverage: 0,
      mutation_score: 'FAILED',
      error: 'AssertionError: 0 != 1',
      input: { a: 0, b: 1 },
      expected_output: 1,
      actual_output: 0,
      traceback: 'AssertionError: 0 != 1',
    },
    {
      id: 'c3',
      name: 'test_loop',
      status: 'TIMEOUT',
      duration_ms: 5000,
      coverage: 0,
      mutation_score: 'TIMEOUT',
      error: 'TimeoutExpired: 5000ms exceeded',
      input: {},
      expected_output: 'Done',
      actual_output: 'TimeoutExpired',
    },
  ],
}

describe('ExecutionDetailModal component (UC-08 / UC-09)', () => {
  beforeEach(() => {
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
  })

  afterEach(() => {
    act(() => {
      root.unmount()
    })
    container.remove()
    container = null
  })

  it('renders pass/fail summary bar with pass rate and segment indicators', async () => {
    await act(async () => {
      root.render(<ExecutionDetailModal execution={mockExecution} onClose={vi.fn()} />)
    })

    expect(container.textContent).toContain('Pass Rate:')
    expect(container.querySelector('[data-testid="case-pass-rate"]').textContent).toContain('TIMEOUT')
    expect(container.querySelector('[data-testid="case-pass-rate"]').textContent).not.toContain('%')
    expect(container.textContent).toContain('Executed Test Cases (3)')
    expect(container.textContent).toContain('Assertion Quality')
    expect(container.textContent).toContain('75.0%')
  })

  it.each([
    [1, 1, '50.0%'], [1, 2, '33.3%'], [0, 1, '0.0%'], [2, 0, '100.0%'],
  ])('reports verified, complete results with %i passed and %i failed', async (passed, failed, rate) => {
    const execution = {
      ...mockExecution, status: 'COMPLETED', total_cases: passed + failed, completed_cases: passed + failed,
      passed_cases: passed, failed_cases: failed, error_cases: 0, timeout_cases: 0, skipped_cases: 0,
      oracle: { summary: { DATASET_VERIFIED: 1 } }, measurement_evidence: { verified: true },
      cases: Array.from({ length: passed + failed }, (_, i) => ({ id: String(i), name: 'case_' + i, status: i < passed ? 'PASSED' : 'FAILED' })),
    }
    await act(async () => root.render(<ExecutionDetailModal execution={execution} onClose={vi.fn()} />))
    const text = container.querySelector('[data-testid="case-pass-rate"]').textContent
    expect(text).toContain(rate)
    expect(text).toContain(`(${passed}/${passed + failed})`)
  })

  it.each(['COMPLETED', 'FAILED', 'BLOCKED'])('never invents counts or queue labels for %s', async (status) => {
    const execution = { id: 'e1', status, passed_cases: null, failed_cases: null, total_cases: null }
    await act(async () => root.render(<ExecutionDetailModal execution={execution} onClose={vi.fn()} />))
    expect(container.textContent).toContain('N/A · Case counts not reported for ' + status)
    expect(container.textContent).toContain('Executed Test Cases (N/A)')
    expect(container.textContent).not.toMatch(/0 passed|0 failed|In Queue|Active \/ Pending/)
    expect(container.textContent).not.toContain('Cancel Run')
  })

  it('preserves MEASURED 0.0% syntax_validity and withholds the rate for mixed error and timeout evidence', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      Response.json({
        project_id: 'proj-1',
        run_id: 'run-zero-syntax',
        execution_id: 'exec-zero-syntax',
        evaluation_scope: 'execution',
        snapshot_id: 'snap-z',
        source_sha256: 'sha-z',
        evaluated_at: '2026-12-01T12:00:00Z',
        metric_records: [
          { metric_name: 'syntax_validity', state: 'MEASURED', numeric_value: 0 },
          { metric_name: 'line_coverage', state: 'N/A', numeric_value: null },
        ],
      }),
    )

    const mixedExecution = {
      ...mockExecution,
      id: 'exec-zero-syntax',
      generation_run_id: 'run-zero-syntax',
      status: 'COMPLETED',
      cases: [
        { id: 'c1', name: 'test_ok', status: 'PASSED', duration_ms: 5 },
        { id: 'c2', name: 'test_fail', status: 'FAILED', duration_ms: 5 },
        { id: 'c3', name: 'test_err', status: 'ERROR', duration_ms: 5, error: 'RuntimeError: boom' },
        { id: 'c4', name: 'test_skip', status: 'SKIPPED', duration_ms: 0 },
        { id: 'c5', name: 'test_to', status: 'TIMEOUT', duration_ms: 60000 },
      ],
    }

    try {
      await act(async () => {
        root.render(
          <ExecutionDetailModal
            execution={mixedExecution}
            projectId="proj-1"
            session={{ accessToken: 'tok-z' }}
            onClose={vi.fn()}
          />,
        )
      })

      await vi.waitFor(() => {
        expect(container.querySelector('[data-testid="metric-syntax-validity"]')?.textContent).toBe('0.0%')
      })
      expect(container.querySelector('[data-testid="metric-syntax-validity"]').textContent).not.toBe('FAILED')
      expect(container.querySelector('[data-testid="case-pass-rate"]').textContent).toContain('TIMEOUT')
      expect(container.querySelector('[data-testid="case-pass-rate"]').textContent).not.toContain('%')
      expect(container.textContent).toContain('Error (1)')
      expect(container.textContent).toContain('Skipped (1)')
    } finally {
      fetchSpy.mockRestore()
    }
  })

  it('filters test cases by status pills (Passed, Failed, Timeout)', async () => {
    await act(async () => {
      root.render(<ExecutionDetailModal execution={mockExecution} onClose={vi.fn()} />)
    })

    expect(container.textContent).toContain('test_add')
    expect(container.textContent).toContain('test_edge')
    expect(container.textContent).toContain('test_loop')

    // Click 'Passed (1)'
    const passedBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent === 'Passed (1)'
    )
    expect(passedBtn).toBeDefined()

    await act(async () => {
      passedBtn.click()
    })

    const table = container.querySelector('table')
    expect(table.textContent).toContain('test_add')
    expect(table.textContent).not.toContain('test_edge')
    expect(table.textContent).not.toContain('test_loop')

    // Click 'Failed (1)'
    const failedBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent === 'Failed (1)'
    )
    await act(async () => {
      failedBtn.click()
    })

    expect(table.textContent).toContain('test_edge')
    expect(table.textContent).not.toContain('test_add')
  })

  it('searches test cases by name and error string', async () => {
    await act(async () => {
      root.render(<ExecutionDetailModal execution={mockExecution} onClose={vi.fn()} />)
    })

    const searchInput = container.querySelector('input[placeholder="Filter test cases..."]')
    expect(searchInput).not.toBeNull()

    await act(async () => {
      setInputValue(searchInput, 'test_loop')
    })

    const table = container.querySelector('table')
    expect(table.textContent).toContain('test_loop')
    expect(table.textContent).not.toContain('test_add')
    expect(table.textContent).not.toContain('test_edge')
  })

  it('opens TestCaseDetailModal on clicking Details button and allows navigating to safe logs', async () => {
    await act(async () => {
      root.render(<ExecutionDetailModal execution={mockExecution} onClose={vi.fn()} />)
    })

    const detailsBtn = container.querySelector('[data-testid="inspect-case-btn-c2"]')
    expect(detailsBtn).not.toBeNull()

    await act(async () => {
      detailsBtn.click()
    })

    // TestCaseDetailModal is open
    expect(container.textContent).toContain('Input Parameters / Invariant Arguments')
    expect(container.textContent).toContain('Expected Output / Assertion')
    expect(container.textContent).toContain('AssertionError: 0 != 1')

    // Click 'View in Safe Logs' inside TestCaseDetailModal
    const viewLogsBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent.includes('View in Safe Logs')
    )
    expect(viewLogsBtn).toBeDefined()

    await act(async () => {
      viewLogsBtn.click()
    })

    // Should return to ExecutionDetailModal with filter for test_edge active in SafeLogViewer
    expect(container.textContent).toContain('Filtered for test case:')
    expect(container.textContent).toContain('test_edge')
  })
})

describe('ExecutionDetailModal FE-06 Evaluation API & States', () => {
  let fetchMock

  beforeEach(() => {
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
    fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    act(() => {
      root.unmount()
    })
    container.remove()
    container = null
    vi.unstubAllGlobals()
  })

  const baseLinkedExecution = {
    id: 'exec-linked-1',
    project_id: 'proj-1',
    generation_run_id: 'run-gen-1',
    suite_name: 'Linked Eval Suite',
    status: 'COMPLETED',
    can_cancel: false,
    total_cases: 2,
    passed_cases: 2,
    failed_cases: 0,
    timeout_cases: 0,
    metrics: null,
    cases: [],
    logs: [],
  }

  it.each(['execution', 'legacy'])('keeps blocked static metrics visible for %s evaluations', async (scope) => {
    const execution = {
      ...baseLinkedExecution,
      status: 'BLOCKED',
      passed_cases: 0,
      metrics: {
        structural_validity: 100,
        syntax_validity: 100,
        assertion_quality: 0,
        generation_success_rate: 100,
        coverage: 'N/A',
        mutation_score: 'N/A',
      },
    }
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/assertion-reviews')) return Response.json({ reviews: [] })
      if (scope === 'legacy') return Response.json({}, { status: 404 })
      return Response.json({
        run_id: execution.generation_run_id,
        execution_id: execution.id,
        evaluation_scope: 'execution',
        metric_records: [
          { metric_name: 'structural_validity', state: 'MEASURED', numeric_value: 100 },
          { metric_name: 'syntax_validity', state: 'MEASURED', numeric_value: 100 },
          { metric_name: 'assertion_quality', state: 'MEASURED', numeric_value: 0 },
          { metric_name: 'generation_success_rate', state: 'N/A', numeric_value: null },
        ],
      })
    })

    await act(async () => {
      root.render(<ExecutionDetailModal execution={execution} session={{ accessToken: 'tok-1' }} onClose={vi.fn()} />)
    })
    const metric = (name) => container.querySelector(`[data-testid="metric-${name}"]`).textContent
    expect(metric('structural-validity')).toBe('100.0%')
    expect(metric('syntax-validity')).toBe('100.0%')
    expect(metric('assertion-quality')).toBe('0.0%')
    expect(metric('generation-success')).toBe(scope === 'legacy' ? '100.0%' : 'N/A')
    expect(metric('line-coverage')).toBe('N/A')
    expect(metric('mutation-score')).toBe('N/A')
    expect(container.querySelector('[data-testid="evaluation-not-evaluated"]')).toBeNull()
  })

  it('fetches evaluation results and distinctly renders numeric zero, N/A, FAILED, and TIMEOUT', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/assertion-reviews')) {
        return Response.json({ project_id: 'proj-1', run_id: 'run-gen-1', reviews: [] })
      }
      if (url.includes('/evaluations/runs/run-gen-1?execution_id=exec-linked-1')) {
        return Response.json({
          project_id: 'proj-1',
          run_id: 'run-gen-1',
          execution_id: 'exec-linked-1',
          evaluation_scope: 'execution',
          snapshot_id: 'snap-real-1',
          source_sha256: 'sha-real-1',
          evaluated_at: '2026-12-01T12:00:00Z',
          metric_records: [
            { metric_name: 'line_coverage', state: 'MEASURED', numeric_value: 0 },
            { metric_name: 'mutation_score', state: 'TIMEOUT', numeric_value: null },
            { metric_name: 'assertion_quality', state: 'FAILED', numeric_value: null },
            { metric_name: 'syntax_validity', state: 'N/A', numeric_value: null },
          ],
          coverage_details: { covered_lines: 0, total_lines: 10, covered_ranges: [], missed_ranges: ['L1-L10'] },
          mutation_details: null,
          assertion_details: { score: null, summary: {}, assertions: [], unavailable_reason: 'Syntax failed' },
        })
      }
      return Response.json({})
    })

    await act(async () => {
      root.render(
        <ExecutionDetailModal
          execution={baseLinkedExecution}
          projectId="proj-1"
          session={{ accessToken: 'tok-1' }}
          onClose={vi.fn()}
        />,
      )
    })

    await vi.waitFor(() => {
      expect(container.querySelector('[data-testid="evaluation-execution-scoped"]')).not.toBeNull()
    })

    expect(container.textContent).toContain('0.0%')
    expect(container.textContent).toContain('(zero)')
    expect(container.textContent).toContain('TIMEOUT')
    expect(container.textContent).toContain('FAILED')
    expect(container.textContent).toContain('N/A')
    expect(container.textContent).toContain('sha-real-1')
    expect(container.textContent).toContain('snap-real-1')
  })

  it('renders loading state, then not-yet-evaluated state on 404', async () => {
    let resolveEval
    fetchMock.mockReturnValueOnce(
      new Promise((resolve) => {
        resolveEval = resolve
      }),
    )

    await act(async () => {
      root.render(
        <ExecutionDetailModal
          execution={baseLinkedExecution}
          projectId="proj-1"
          session={{ accessToken: 'tok-1' }}
          onClose={vi.fn()}
        />,
      )
    })

    expect(container.querySelector('[data-testid="evaluation-loading-state"]')).not.toBeNull()

    await act(async () => {
      resolveEval(Response.json({ detail: { message: 'Not evaluated' } }, { status: 404 }))
    })

    await vi.waitFor(() => {
      expect(container.querySelector('[data-testid="evaluation-not-evaluated"]')).not.toBeNull()
    })
    expect(container.textContent).toContain('Not yet evaluated')
  })

  it('renders load error with retry button and recovers when retry succeeds', async () => {
    fetchMock
      .mockResolvedValueOnce(Response.json({ detail: { message: 'Evaluation service error' } }, { status: 500 }))
      .mockResolvedValueOnce(
        Response.json({
          project_id: 'proj-1',
          run_id: 'run-gen-1',
          execution_id: 'exec-linked-1',
          evaluation_scope: 'execution',
          snapshot_id: 'snap-1',
          source_sha256: 'sha-1',
          evaluated_at: '2026-12-01T12:00:00Z',
          metric_records: [{ metric_name: 'line_coverage', state: 'MEASURED', numeric_value: 88.0 }],
          coverage_details: null,
          mutation_details: null,
          assertion_details: { score: null, summary: {}, assertions: [], unavailable_reason: null },
        }),
      )
      .mockResolvedValueOnce(Response.json({ project_id: 'proj-1', run_id: 'run-gen-1', reviews: [] }))

    await act(async () => {
      root.render(
        <ExecutionDetailModal
          execution={baseLinkedExecution}
          projectId="proj-1"
          session={{ accessToken: 'tok-1' }}
          onClose={vi.fn()}
        />,
      )
    })

    await vi.waitFor(() => {
      expect(container.querySelector('[data-testid="evaluation-load-error"]')).not.toBeNull()
    })
    expect(container.textContent).toContain('Evaluation service error')

    await act(async () => {
      container.querySelector('[data-testid="retry-evaluation-btn"]').click()
    })

    await vi.waitFor(() => {
      expect(container.textContent).toContain('88.0%')
    })
    expect(container.querySelector('[data-testid="evaluation-load-error"]')).toBeNull()
  })

  it('displays multi-execution ambiguity warning for run-scoped evaluation when siblingExecutionCount > 1', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/assertion-reviews')) {
        return Response.json({ project_id: 'proj-1', run_id: 'run-gen-1', reviews: [] })
      }
      return Response.json({
        project_id: 'proj-1',
        run_id: 'run-gen-1',
        execution_id: null,
        evaluation_scope: 'run',
        snapshot_id: 'snap-1',
        source_sha256: 'sha-1',
        evaluated_at: '2026-12-01T12:00:00Z',
        metric_records: [{ metric_name: 'line_coverage', state: 'MEASURED', numeric_value: 70.0 }],
        coverage_details: null,
        mutation_details: null,
        assertion_details: { score: null, summary: {}, assertions: [], unavailable_reason: null },
      })
    })

    await act(async () => {
      root.render(
        <ExecutionDetailModal
          execution={baseLinkedExecution}
          projectId="proj-1"
          session={{ accessToken: 'tok-1' }}
          siblingExecutionCount={2}
          onClose={vi.fn()}
        />,
      )
    })

    await vi.waitFor(() => {
      expect(container.querySelector('[data-testid="evaluation-ambiguity-warning"]')).not.toBeNull()
    })
    expect(container.textContent).toContain('2 executions share generation run')
  })

  it('treats evaluation belonging to a different execution_id as not evaluated for the current execution', async () => {
    fetchMock.mockResolvedValueOnce(
      Response.json({
        project_id: 'proj-1',
        run_id: 'run-gen-1',
        execution_id: 'exec-OTHER-999',
        evaluation_scope: 'execution',
        snapshot_id: 'snap-1',
        source_sha256: 'sha-1',
        evaluated_at: '2026-12-01T12:00:00Z',
        metric_records: [{ metric_name: 'line_coverage', state: 'MEASURED', numeric_value: 99.0 }],
        coverage_details: null,
        mutation_details: null,
        assertion_details: { score: null, summary: {}, assertions: [], unavailable_reason: null },
      }),
    )

    await act(async () => {
      root.render(
        <ExecutionDetailModal
          execution={baseLinkedExecution}
          projectId="proj-1"
          session={{ accessToken: 'tok-1' }}
          siblingExecutionCount={2}
          onClose={vi.fn()}
        />,
      )
    })

    await vi.waitFor(() => {
      expect(container.querySelector('[data-testid="evaluation-not-evaluated"]')).not.toBeNull()
    })
    expect(container.textContent).not.toContain('99.0%')
  })

  it('refreshes session on 401 and calls onExpire with attemptedSession when retry fails', async () => {
    const s1 = { accessToken: 's1' }
    const s2 = { accessToken: 's2' }
    const onRefresh = vi.fn(async () => s2)
    const onExpire = vi.fn()
    fetchMock.mockResolvedValue(Response.json({ detail: { message: 'Expired' } }, { status: 401 }))

    await act(async () => {
      root.render(
        <ExecutionDetailModal
          execution={baseLinkedExecution}
          projectId="proj-1"
          session={s1}
          onRefresh={onRefresh}
          onExpire={onExpire}
          onClose={vi.fn()}
        />,
      )
    })

    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(s1)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(s2)
    })
  })

  it('does not fetch evaluation API when execution has no generation_run_id (ResultsDashboardPage compatibility)', async () => {
    await act(async () => {
      root.render(
        <ExecutionDetailModal
          execution={mockExecution}
          projectId="proj-1"
          session={{ accessToken: 'tok-1' }}
          onClose={vi.fn()}
        />,
      )
    })

    expect(fetchMock).not.toHaveBeenCalled()
    expect(container.textContent).toContain('65.0%')
  })

  it('keeps single onRefresh and onExpire(S2) on S1 -> S2 -> 401 with App-style setSession(S2) and recovers on re-login', async () => {
    const s1 = { accessToken: 's1' }
    const s2 = { accessToken: 's2' }
    const s3 = { accessToken: 's3' }
    const refreshSpy = vi.fn()
    const expireSpy = vi.fn()
    let setExternalSession

    fetchMock.mockImplementation(async (url, opts) => {
      const auth = opts?.headers?.Authorization
      if (url.includes('/evaluations/runs/run-gen-1') && auth === 'Bearer s3') {
        return Response.json({
          project_id: 'proj-1',
          run_id: 'run-gen-1',
          execution_id: 'exec-linked-1',
          evaluation_scope: 'execution',
          snapshot_id: 'snap-relogin',
          source_sha256: 'sha-relogin',
          metric_records: [{ metric_name: 'line_coverage', state: 'MEASURED', numeric_value: 91.5 }],
          assertion_details: { score: null, summary: {}, assertions: [], unavailable_reason: null },
        })
      }
      if (url.includes('/assertion-reviews')) {
        return Response.json({ project_id: 'proj-1', run_id: 'run-gen-1', reviews: [] })
      }
      return Response.json({ detail: { message: 'Expired' } }, { status: 401 })
    })

    function Harness() {
      const [session, setSession] = useState(s1)
      setExternalSession = setSession
      const handleRefresh = async (stale) => {
        refreshSpy(stale)
        setSession(s2)
        return s2
      }
      const handleExpire = (attempted) => {
        expireSpy(attempted)
        setSession(null)
      }
      return (
        <ExecutionDetailModal
          execution={baseLinkedExecution}
          projectId="proj-1"
          session={session}
          onRefresh={handleRefresh}
          onExpire={handleExpire}
          onClose={vi.fn()}
        />
      )
    }

    await act(async () => {
      root.render(<Harness />)
    })

    await vi.waitFor(() => {
      expect(refreshSpy).toHaveBeenCalledExactlyOnceWith(s1)
      expect(expireSpy).toHaveBeenCalledExactlyOnceWith(s2)
    })

    const evalCallsBeforeRelogin = fetchMock.mock.calls.filter(([url]) =>
      url.includes('/evaluations/runs/run-gen-1'),
    )
    expect(evalCallsBeforeRelogin).toHaveLength(2)

    await act(async () => {
      setExternalSession(s3)
    })

    await vi.waitFor(() => {
      expect(container.textContent).toContain('91.5%')
    })
  })

  it('does not wipe loaded evalState or re-fetch getRunEvaluation when getAssertionReviews refreshes S1 -> S2', async () => {
    const s1 = { accessToken: 's1' }
    const s2 = { accessToken: 's2' }
    const refreshSpy = vi.fn()
    const expireSpy = vi.fn()

    fetchMock.mockImplementation(async (url, opts) => {
      const auth = opts?.headers?.Authorization
      if (url.includes('/assertion-reviews')) {
        if (auth === 'Bearer s1') {
          return Response.json({ detail: { message: 'Token expired' } }, { status: 401 })
        }
        return Response.json({
          project_id: 'proj-1',
          run_id: 'run-gen-1',
          reviews: [
            { assertion_id: 'AST-01', rubric_label: 'EFFECTIVE', notes: 'Verified after refresh' },
          ],
        })
      }
      if (url.includes('/evaluations/runs/run-gen-1')) {
        return Response.json({
          project_id: 'proj-1',
          run_id: 'run-gen-1',
          execution_id: 'exec-linked-1',
          evaluation_scope: 'execution',
          snapshot_id: 'snap-1',
          source_sha256: 'sha-1',
          metric_records: [
            { metric_name: 'line_coverage', state: 'MEASURED', numeric_value: 72.5 },
            { metric_name: 'assertion_quality', state: 'MEASURED', numeric_value: 80.0 },
          ],
          assertion_details: {
            score: 80.0,
            summary: { total: 1, verified: 1, failed: 0, ineffective: 0 },
            assertions: [
              {
                id: 'AST-01',
                test_case: 'test_add',
                statement: 'assert add(1, 2) == 3',
                type: 'EQUALITY',
                line: 10,
                status: 'VERIFIED',
                strength: 'HIGH',
              },
            ],
            unavailable_reason: null,
          },
        })
      }
      return Response.json({})
    })

    function Harness() {
      const [session, setSession] = useState(s1)
      const handleRefresh = async (stale) => {
        refreshSpy(stale)
        setSession(s2)
        return s2
      }
      const handleExpire = (attempted) => {
        expireSpy(attempted)
        setSession(null)
      }
      return (
        <ExecutionDetailModal
          execution={baseLinkedExecution}
          projectId="proj-1"
          session={session}
          onRefresh={handleRefresh}
          onExpire={handleExpire}
          onClose={vi.fn()}
        />
      )
    }

    await act(async () => {
      root.render(<Harness />)
    })

    await vi.waitFor(() => {
      expect(container.querySelector('[data-testid="review-notes-AST-01"]')?.value).toBe(
        'Verified after refresh',
      )
    })

    expect(refreshSpy).toHaveBeenCalledExactlyOnceWith(s1)
    expect(expireSpy).not.toHaveBeenCalled()
    expect(container.textContent).toContain('72.5%')
    const evalCalls = fetchMock.mock.calls.filter(
      ([url]) => url.includes('/evaluations/runs/run-gen-1') && !url.includes('/assertion-reviews'),
    )
    expect(evalCalls).toHaveLength(1)
  })

  it('succeeds upsertAssertionReviews on S1 -> 401 -> setSession(S2) -> 200 without wiping parent ExecutionDetailModal', async () => {
    const s1 = { accessToken: 's1' }
    const s2 = { accessToken: 's2' }
    const refreshSpy = vi.fn()
    const expireSpy = vi.fn()

    fetchMock.mockImplementation(async (url, opts) => {
      const auth = opts?.headers?.Authorization
      if (url.includes('/assertion-reviews') && (!opts?.method || opts.method === 'GET')) {
        return Response.json({ project_id: 'proj-1', run_id: 'run-gen-1', reviews: [] })
      }
      if (url.includes('/assertion-reviews') && opts?.method === 'PUT') {
        if (auth === 'Bearer s1') {
          return Response.json({ detail: { message: 'Token expired' } }, { status: 401 })
        }
        const payload = JSON.parse(opts.body)
        return Response.json({
          project_id: 'proj-1',
          run_id: 'run-gen-1',
          reviews: payload.reviews,
        })
      }
      if (url.includes('/evaluations/runs/run-gen-1')) {
        return Response.json({
          project_id: 'proj-1',
          run_id: 'run-gen-1',
          execution_id: 'exec-linked-1',
          evaluation_scope: 'execution',
          snapshot_id: 'snap-1',
          source_sha256: 'sha-1',
          metric_records: [
            { metric_name: 'line_coverage', state: 'MEASURED', numeric_value: 64.0 },
            { metric_name: 'assertion_quality', state: 'MEASURED', numeric_value: 85.0 },
          ],
          assertion_details: {
            score: 85.0,
            summary: { total: 1, verified: 1, failed: 0, ineffective: 0 },
            assertions: [
              {
                id: 'AST-01',
                test_case: 'test_add',
                statement: 'assert add(1, 2) == 3',
                type: 'EQUALITY',
                line: 10,
                status: 'VERIFIED',
                strength: 'HIGH',
              },
            ],
            unavailable_reason: null,
          },
        })
      }
      return Response.json({})
    })

    function Harness() {
      const [session, setSession] = useState(s1)
      const handleRefresh = async (stale) => {
        refreshSpy(stale)
        setSession(s2)
        return s2
      }
      const handleExpire = (attempted) => {
        expireSpy(attempted)
        setSession(null)
      }
      return (
        <ExecutionDetailModal
          execution={baseLinkedExecution}
          projectId="proj-1"
          session={session}
          onRefresh={handleRefresh}
          onExpire={handleExpire}
          onClose={vi.fn()}
        />
      )
    }

    await act(async () => {
      root.render(<Harness />)
    })

    await vi.waitFor(() => {
      expect(container.querySelector('[data-testid="review-rubric-AST-01"]')).not.toBeNull()
    })

    await act(async () => {
      setInputValue(container.querySelector('[data-testid="review-rubric-AST-01"]'), 'WEAK')
      setInputValue(container.querySelector('[data-testid="review-notes-AST-01"]'), 'Needs edge case')
    })

    await act(async () => {
      container.querySelector('[data-testid="save-review-btn-AST-01"]').click()
    })

    await vi.waitFor(() => {
      expect(container.querySelector('[data-testid="review-status-AST-01"]')?.textContent).toContain(
        'Review saved',
      )
    })

    expect(refreshSpy).toHaveBeenCalledExactlyOnceWith(s1)
    expect(expireSpy).not.toHaveBeenCalled()
    expect(container.textContent).toContain('64.0%')
    const evalCalls = fetchMock.mock.calls.filter(
      ([url]) => url.includes('/evaluations/runs/run-gen-1') && !url.includes('/assertion-reviews'),
    )
    expect(evalCalls).toHaveLength(1)
    const putCalls = fetchMock.mock.calls.filter(([, o]) => o?.method === 'PUT')
    expect(putCalls).toHaveLength(2)
    expect(putCalls[1][1].headers.Authorization).toBe('Bearer s2')
  })

  it('omits ?execution_id when inspecting a ReportRunItemOutput where id === generation_run_id (GAP-3)', async () => {
    const reportRun = {
      ...mockExecution,
      id: 'run-gen-report-1',
      generation_run_id: 'run-gen-report-1',
      metrics: { coverage: 'N/A', mutation_score: 'N/A', assertion_score: 'N/A', validity: 'N/A' },
    }

    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/evaluations/runs/run-gen-report-1') && !url.includes('/assertion-reviews')) {
        expect(url).not.toContain('execution_id=')
        return Response.json({
          project_id: 'proj-1',
          run_id: 'run-gen-report-1',
          execution_id: 'exec-child-1',
          evaluation_scope: 'execution',
          snapshot_id: 'snap-1',
          source_sha256: 'sha-report-1',
          metric_records: [
            { metric_name: 'line_coverage', state: 'MEASURED', numeric_value: 84.5 },
            { metric_name: 'assertion_quality', state: 'MEASURED', numeric_value: 75.0 },
          ],
          coverage_details: { covered_lines: 17, total_lines: 20, covered_ranges: ['1-17'], missed_ranges: ['18-20'] },
          mutation_details: null,
          assertion_details: { score: 75.0, summary: { total: 1, verified: 1 }, assertions: [], unavailable_reason: null },
        })
      }
      if (url.includes('/assertion-reviews')) {
        return Response.json({ project_id: 'proj-1', run_id: 'run-gen-report-1', reviews: [] })
      }
      return Response.json({}, { status: 404 })
    })

    await act(async () => {
      root.render(
        <ExecutionDetailModal
          execution={reportRun}
          projectId="proj-1"
          session={{ accessToken: 'tok-1' }}
          onClose={vi.fn()}
        />,
      )
    })

    await vi.waitFor(() => {
      expect(container.textContent).toContain('84.5%')
    })
    expect(container.querySelector('[data-testid="evaluation-not-evaluated"]')).toBeNull()
    expect(container.querySelector('[data-testid="evaluation-execution-scoped"]')).toBeNull()
  })

  it('shows Not yet evaluated for all-N/A ReportRunItemOutput without generation_run_id while keeping 0/FAILED/TIMEOUT distinct (GAP-3)', async () => {
    const unevaluatedReportRun = {
      ...mockExecution,
      id: 'rep-na-1',
      generation_run_id: null,
      metrics: {
        coverage: 'N/A',
        line_coverage: 'N/A',
        mutation_score: 'N/A',
        assertion_score: 'N/A',
        assertion_quality: 'N/A',
        validity: 'N/A',
      },
    }

    await act(async () => {
      root.render(
        <ExecutionDetailModal
          execution={unevaluatedReportRun}
          projectId="proj-1"
          session={{ accessToken: 'tok-1' }}
          onClose={vi.fn()}
        />,
      )
    })

    expect(container.querySelector('[data-testid="evaluation-not-evaluated"]')).not.toBeNull()
    expect(container.textContent).toContain('Not yet evaluated')

    const zeroMetricRun = {
      ...unevaluatedReportRun,
      id: 'rep-zero-1',
      metrics: {
        coverage: 0,
        mutation_score: 'FAILED',
        assertion_score: 'TIMEOUT',
        validity: 'FAILED',
      },
    }

    await act(async () => {
      root.render(
        <ExecutionDetailModal
          execution={zeroMetricRun}
          projectId="proj-1"
          session={{ accessToken: 'tok-1' }}
          onClose={vi.fn()}
        />,
      )
    })

    expect(container.querySelector('[data-testid="evaluation-not-evaluated"]')).toBeNull()
    expect(container.textContent).toContain('0.0%')
    expect(container.textContent).toContain('FAILED')
    expect(container.textContent).toContain('TIMEOUT')
  })
})
