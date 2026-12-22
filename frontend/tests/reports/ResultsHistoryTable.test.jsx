// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ResultsHistoryTable } from '../../src/features/reports/ResultsHistoryTable'

let container
let root

const item = (runId, status, extra = {}) => ({
  run_id: runId, job_id: 'job-1', experiment_id: 'exp-1', experiment_name: 'Experiment A', snapshot_id: 'snap-1',
  snapshot_number: 2, function_name: 'add', provider: 'groq', model: 'model-a', strategy: 'L2', repeat_index: 1,
  status, artifact_eligible: true, error_code: null, created_at: '2026-12-01T10:00:00Z', finished_at: null, ...extra,
})

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  vi.unstubAllGlobals()
})

const render = (props) => act(async () => root.render(<ResultsHistoryTable {...props} />))
const get = (selector) => container.querySelector(selector)

describe('ResultsHistoryTable (FR-RPT-003, FR-RPT-006)', () => {
  it('shows loading, error, empty and no-match states', async () => {
    await render({ isLoading: true })
    expect(get('[data-testid="history-loading"]')).not.toBeNull()
    expect(get('[data-tour="reports-history"]')).not.toBeNull()

    const onRetry = vi.fn()
    await render({ error: { status: 500 }, errorMessage: 'The server could not load run history.', onRetry })
    expect(get('[data-testid="history-error"]').textContent).toContain('The server could not load run history.')
    await act(async () => get('[data-testid="history-error"] button').click())
    expect(onRetry).toHaveBeenCalledOnce()

    await render({ items: [], total: 0 })
    expect(get('[data-testid="results-empty-state"]')).not.toBeNull()

    const onResetFilters = vi.fn()
    await render({ items: [], total: 0, hasActiveFilters: true, onResetFilters })
    expect(get('[data-testid="results-no-matches-state"]')).not.toBeNull()
    await act(async () => get('[data-testid="no-matches-reset-btn"]').click())
    expect(onResetFilters).toHaveBeenCalledOnce()
  })

  it('renders server history rows with metric states joined by run id', async () => {
    const resultsById = new Map([
      ['r1', { id: 'r1', metrics: { line_coverage: 0, mutation_score: 'TIMEOUT' } }],
      ['r2', { id: 'r2', metrics: { line_coverage: 'FAILED', mutation_score: 'N/A' } }],
    ])
    const onInspectRun = vi.fn()
    await render({
      items: [item('r1', 'COMPLETED', { finished_at: '2026-12-01T10:05:00Z' }), item('r2', 'FAILED', { error_code: 'GEN_PARSE_FAILED' }), item('r3', 'COMPLETED')],
      total: 3, resultsById, onInspectRun,
    })
    const row1 = get('[data-testid="result-row-r1"]')
    expect(row1.textContent).toContain('add')
    expect(row1.textContent).toContain('Experiment A')
    expect(row1.textContent).toContain('Snapshot #2')
    expect(row1.textContent).toContain('model-a')
    expect(row1.textContent).toContain('L2')
    expect(row1.textContent).toContain('0.0%')
    expect(row1.textContent).toContain('(zero)')
    expect(row1.textContent).toContain('TIMEOUT')
    const row2 = get('[data-testid="result-row-r2"]')
    expect(row2.textContent).toContain('GEN_PARSE_FAILED')
    expect(row2.textContent).toContain('FAILED')
    expect(row2.textContent).toContain('N/A')
    expect(get('[data-testid="inspect-run-btn-r3"]')).toBeNull()
    await act(async () => get('[data-testid="inspect-run-btn-r1"]').click())
    expect(onInspectRun).toHaveBeenCalledWith(expect.objectContaining({ ...resultsById.get('r1'), job_id: 'job-1', run_id: 'r1' }))
  })

  it.each(['PENDING', 'QUEUED', 'RUNNING', 'PAUSED', 'CANCELLING'])('blocks deletion while %s', async (status) => {
    const onDeleteRun = vi.fn()
    await render({ items: [item('active', status)], total: 1, onDeleteRun })
    const button = get('[data-testid="delete-run-btn-active"]')
    expect(button.disabled).toBe(true)
    await act(async () => button.click())
    expect(onDeleteRun).not.toHaveBeenCalled()
  })

  it('pages with offset/limit against the server total', async () => {
    const onPageChange = vi.fn()
    await render({ items: [item('r26', 'COMPLETED')], total: 51, offset: 25, limit: 25, onPageChange })
    expect(get('[data-testid="history-page-range"]').textContent).toBe('Showing 26–26 of 51')
    await act(async () => get('[data-testid="history-next-page"]').click())
    expect(onPageChange).toHaveBeenLastCalledWith(50)
    await act(async () => get('[data-testid="history-prev-page"]').click())
    expect(onPageChange).toHaveBeenLastCalledWith(0)
    await render({ items: [item('r1', 'COMPLETED')], total: 1, offset: 0, limit: 25, onPageChange })
    expect(get('[data-testid="history-next-page"]').disabled).toBe(true)
    expect(get('[data-testid="history-prev-page"]').disabled).toBe(true)
  })

  it('asks for deletion of finished runs only (UC-13: active runs are refused)', async () => {
    const onDeleteRun = vi.fn()
    await render({ items: [item('r1', 'COMPLETED'), item('r2', 'RUNNING'), item('r3', 'QUEUED')], total: 3, onDeleteRun })
    expect(get('[data-testid="delete-run-btn-r2"]').disabled).toBe(true)
    expect(get('[data-testid="delete-run-btn-r3"]').disabled).toBe(true)
    await act(async () => get('[data-testid="delete-run-btn-r1"]').click())
    expect(onDeleteRun).toHaveBeenCalledWith(expect.objectContaining({ run_id: 'r1' }))
  })

  it('renders all 10 SRS v1.2 Appendix D metrics (including execution_duration in s and generation_success alias) and handles CSV_ONLY runs cleanly', async () => {
    const resultsById = new Map([
      ['r-csv', {
        id: 'r-csv',
        source_id: null,
        input_mode: 'CSV_ONLY',
        source_sha256: '0'.repeat(64),
        metrics: {
          structural_validity: 100,
          syntax_validity: 0,
          pytest_collection: 'N/A',
          runtime_pass_rate: 50,
          line_coverage: 75,
          branch_coverage: 'FAILED',
          mutation_score: 'TIMEOUT',
          assertion_quality: 'N/A',
          execution_duration: 1.5,
          generation_success: 80,
        },
      }],
    ])
    await render({
      items: [item('r-csv', 'COMPLETED', { source_id: null, input_mode: 'CSV_ONLY', source_sha256: '0'.repeat(64) })],
      total: 1,
      resultsById,
    })

    const row = get('[data-testid="result-row-r-csv"]')
    expect(get('[data-testid="csv-only-badge-r-csv"]').textContent).toBe('CSV_ONLY')
    expect(row.textContent).not.toContain('00000000')
    expect(row.querySelector('[data-testid="history-metric-structural_validity"]').textContent).toBe('100.0%')
    expect(row.querySelector('[data-testid="history-metric-syntax_validity"]').textContent).toBe('0.0%')
    expect(row.querySelector('[data-testid="history-metric-pytest_collection"]').textContent).toBe('N/A')
    expect(row.querySelector('[data-testid="history-metric-runtime_pass_rate"]').textContent).toBe('50.0%')
    expect(row.querySelector('[data-testid="history-metric-line_coverage"]').textContent).toBe('75.0%')
    expect(row.querySelector('[data-testid="history-metric-branch_coverage"]').textContent).toBe('FAILED')
    expect(row.querySelector('[data-testid="history-metric-mutation_score"]').textContent).toBe('TIMEOUT')
    expect(row.querySelector('[data-testid="history-metric-assertion_quality"]').textContent).toBe('N/A')
    expect(row.querySelector('[data-testid="history-metric-execution_duration"]').textContent).toBe('1.50 s')
    expect(row.querySelector('[data-testid="history-metric-generation_success_rate"]').textContent).toBe('80.0%')
  })
})
