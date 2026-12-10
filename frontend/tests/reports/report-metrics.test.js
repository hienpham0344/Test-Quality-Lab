import { describe, expect, it } from 'vitest'
import * as metrics from '../../src/features/reports/report-metrics'
import { STRATEGY_TAXONOMY as MATRIX_TAXONOMY } from '../../src/features/experiments/matrix-calculator'

const {
  EMPTY_HISTORY_FILTERS,
  STRATEGY_TAXONOMY,
  describeSummaryCell,
  exclusionEntries,
  formatMetricPercent,
  formatPooled,
  formatRange,
  groupMetrics,
  hasActiveHistoryFilters,
  historyQueryParams,
  progressFigures,
  reportErrorMessage,
  runsExportParams,
} = metrics

const TECHNIQUE_NAMES = /zero.?shot|few.?shot|chain.?of.?thought|self.?consistency|hybrid/i

describe('report-metrics helpers', () => {
  it('uses neutral L1-L5 labels only (TBD-04)', () => {
    expect(STRATEGY_TAXONOMY.map(({ key, label }) => [key, label])).toEqual([
      ['L1', 'L1'], ['L2', 'L2'], ['L3', 'L3'], ['L4', 'L4'], ['L5', 'L5'],
    ])
    expect(JSON.stringify(STRATEGY_TAXONOMY)).not.toMatch(TECHNIQUE_NAMES)
    expect(JSON.stringify(MATRIX_TAXONOMY)).not.toMatch(TECHNIQUE_NAMES)
    expect(Object.values(MATRIX_TAXONOMY).map(({ name, label }) => `${name}|${label}`))
      .toEqual(['L1|L1', 'L2|L2', 'L3|L3', 'L4|L4', 'L5|L5'])
  })

  it('exposes no client-side strategy comparison or "best" computation (BR-11)', () => {
    for (const removed of ['computeStrategyComparison', 'assessComparability', 'exportStrategyComparisonToCSV', 'exportResultsToCSV']) {
      expect(metrics[removed]).toBeUndefined()
    }
  })

  it('maps UI filters to history query params, dropping ALL and blanks', () => {
    expect(historyQueryParams(EMPTY_HISTORY_FILTERS, { offset: 25 })).toEqual({
      experimentId: undefined, status: undefined, strategy: undefined, provider: undefined, model: undefined,
      functionName: undefined, from: undefined, to: undefined, limit: 25, offset: 25,
    })
    expect(historyQueryParams({ ...EMPTY_HISTORY_FILTERS, status: 'FAILED', strategy: 'L3', functionName: ' add ', from: '2026-01-01' },
      { experimentId: 'e1' })).toMatchObject({ experimentId: 'e1', status: 'FAILED', strategy: 'L3', functionName: 'add', from: '2026-01-01' })
  })

  it('detects active filters and sends the history filter set to the runs CSV', () => {
    expect(hasActiveHistoryFilters(EMPTY_HISTORY_FILTERS)).toBe(false)
    expect(hasActiveHistoryFilters({ ...EMPTY_HISTORY_FILTERS, model: 'm' })).toBe(true)
    const filters = { ...EMPTY_HISTORY_FILTERS, status: 'COMPLETED', provider: 'groq', functionName: 'f', to: '2026-01-01' }
    expect(runsExportParams(filters, { experimentId: 'e1' })).toEqual({
      experimentId: 'e1', status: 'COMPLETED', strategy: undefined, provider: 'groq', model: undefined,
      functionName: 'f', from: undefined, to: '2026-01-01',
    })
    expect(runsExportParams({ ...EMPTY_HISTORY_FILTERS, status: 'ALL' }).status).toBeUndefined()
  })

  it('reads progress figures from the server counts without counting active runs as finished', () => {
    const figures = progressFigures({
      planned_runs: 10, total_runs: 6,
      by_status: { QUEUED: 1, RUNNING: 2, COMPLETED: 1, FAILED: 1, TIMEOUT: 1, CANCELLED: 0 },
    })
    expect(figures).toMatchObject({ planned: 10, total: 6, finished: 3, active: 3, percent: 30, mismatch: true })
    expect(progressFigures({ planned_runs: 0, total_runs: 0, by_status: {} }).percent).toBe(0)
  })

  it('keeps 0.0, N/A, FAILED and TIMEOUT distinct', () => {
    expect(formatMetricPercent(0)).toBe('0.0%')
    expect(formatMetricPercent(null)).toBe('N/A')
    expect(formatMetricPercent('FAILED')).toBe('FAILED')
    expect(formatMetricPercent('TIMEOUT')).toBe('TIMEOUT')
    expect(formatMetricPercent(42.25)).toBe('42.3%')
  })

  it('describes summary cells: value (incl. zero), not pooled for INCOMPARABLE, N/A without samples', () => {
    expect(describeSummaryCell({ mean: 0 }, 'COMPARABLE')).toEqual({ kind: 'value', text: '0.0%' })
    expect(describeSummaryCell({ mean: null }, 'INCOMPARABLE')).toEqual({ kind: 'not_pooled', text: 'Not pooled' })
    expect(describeSummaryCell({ mean: null }, 'INSUFFICIENT_EVIDENCE')).toEqual({ kind: 'na', text: 'N/A' })
    const cell = { min: 0, max: 80, pooled_value: 50, pooled_numerator: 5, pooled_denominator: 10, excluded: { TIMEOUT: 1, 'N/A': 2, FAILED: 0 } }
    expect(formatRange(cell)).toBe('0.0% – 80.0%')
    expect(formatPooled(cell)).toBe('50.0% (5/10)')
    expect(exclusionEntries(cell)).toEqual([['N/A', 2], ['TIMEOUT', 1]])
    expect(groupMetrics({ strategies: [{ metrics: [] }, { metrics: [{ metric: 'line_coverage' }] }] })).toEqual(['line_coverage'])
  })

  it('maps errors by status and code, never by message text', () => {
    const fake = (status, code, fields) => ({ status, code, fields, message: 'Invalid filter from' })
    expect(reportErrorMessage(fake(401))).toMatch(/session has expired/)
    expect(reportErrorMessage(fake(404, 'NOT_FOUND'))).toMatch(/not found/)
    expect(reportErrorMessage(fake(403, 'ACCESS_DENIED'))).toMatch(/refused/)
    expect(reportErrorMessage(fake(422, 'INPUT_INVALID', { from: 'x', to: 'y' }))).toBe('Invalid filter: from, to. Check the highlighted values.')
    expect(reportErrorMessage(fake(500), 'delete the run')).toBe('The server could not delete the run. Try again later.')
    expect(reportErrorMessage(new Error('Invalid history response'), 'load run history')).toMatch(/^Could not load run history/)
  })
})
