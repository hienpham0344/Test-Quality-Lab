// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ResultsProgressOverview } from '../../src/features/reports/ResultsProgressOverview'

let container
let root

const progress = {
  project_id: 'p1', snapshot_id: null, updated_at: '2026-12-01T10:00:00Z', planned_runs: 8, total_runs: 6,
  by_status: { QUEUED: 1, RUNNING: 1, COMPLETED: 2, FAILED: 1, TIMEOUT: 1, CANCELLED: 0 },
  unconfirmed_jobs: ['job-stale-1'],
  mismatch_reason: 'Job job-stale-1 has not updated for 10 minutes (UNCONFIRMED).',
  runs: [],
}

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

const render = (props) => act(async () => root.render(<ResultsProgressOverview {...props} />))
const get = (selector) => container.querySelector(selector)

describe('ResultsProgressOverview (FR-RPT-001)', () => {
  it('shows a loading state', async () => {
    await render({ isLoading: true })
    expect(get('[data-testid="progress-loading"]').textContent).toContain('Loading run progress')
    expect(get('[data-tour="reports-progress"]')).not.toBeNull()
  })

  it('shows the error state with a retry action', async () => {
    const onRetry = vi.fn()
    await render({ error: { status: 500 }, errorMessage: 'The server could not load run progress.', onRetry })
    expect(get('[data-testid="progress-error"]').textContent).toContain('The server could not load run progress.')
    await act(async () => get('[data-testid="progress-error"] button').click())
    expect(onRetry).toHaveBeenCalledOnce()
  })

  it('shows the empty state when nothing is planned or created', async () => {
    await render({ progress: { ...progress, planned_runs: 0, total_runs: 0, by_status: {}, unconfirmed_jobs: [], mismatch_reason: null } })
    expect(get('[data-testid="progress-empty"]')).not.toBeNull()
  })

  it('shows planned vs actual, per-status counts and UNCONFIRMED jobs from the server', async () => {
    const onSelectStatusFilter = vi.fn()
    await render({ progress, onSelectStatusFilter, activeStatusFilter: 'FAILED' })
    expect(get('[data-testid="progress-planned-vs-actual"]').textContent).toBe('Planned runs: 8 · Created runs: 6 · Finished: 4')
    expect(get('[role="progressbar"]').getAttribute('aria-valuenow')).toBe('50')
    const warning = get('[data-testid="progress-unconfirmed"]')
    expect(warning.textContent).toContain('UNCONFIRMED')
    expect(warning.textContent).toContain('job-stale-1')
    expect(warning.textContent).toContain('not counted as completed')
    expect(get('[data-testid="progress-mismatch-reason"]').textContent).toBe(progress.mismatch_reason)
    expect(get('[data-testid="filter-status-card-timeout"]').textContent).toContain('1')
    expect(get('[data-testid="filter-status-card-failed"]').getAttribute('aria-pressed')).toBe('true')
    await act(async () => get('[data-testid="filter-status-card-queued"]').click())
    expect(onSelectStatusFilter).toHaveBeenCalledWith('QUEUED')
  })

  it('renders server KPI values keeping 0.0, N/A, FAILED and TIMEOUT visually distinct', async () => {
    await render({ progress, summary: { pass_rate: 0, avg_coverage: 'N/A', avg_mutation_score: 'FAILED', avg_assertion_quality: 'TIMEOUT' } })
    const kpi = (key) => get(`[data-testid="kpi-${key}"]`)
    expect(kpi('pass_rate').textContent).toBe('0.0%')
    expect(kpi('pass_rate').dataset.state).toBe('zero')
    expect(kpi('avg_coverage').dataset.state).toBe('na')
    expect(kpi('avg_mutation_score').dataset.state).toBe('failed')
    expect(kpi('avg_assertion_quality').dataset.state).toBe('timeout')
    const classes = ['pass_rate', 'avg_coverage', 'avg_mutation_score', 'avg_assertion_quality'].map((key) => kpi(key).className)
    expect(new Set(classes).size).toBe(4)
  })
})
