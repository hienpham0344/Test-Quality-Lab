import { describe, expect, it } from 'vitest'
import {
  APPENDIX_D_METRIC_KEYS,
  EMPTY_HISTORY_FILTERS,
  EXCLUSION_REASONS,
  GROUP_STATUS_META,
  REPORT_METRIC_COLUMNS,
  STRATEGY_KEYS,
  STRATEGY_TAXONOMY,
  SUMMARY_METRIC_LABELS,
  describeSummaryCell,
  downloadBlob,
  exclusionEntries,
  findStrategyMetricCell,
  formatMetricPercent,
  formatMetricSeconds,
  formatPooled,
  formatRange,
  formatReportMetricValue,
  groupMetrics,
  hasActiveHistoryFilters,
  historyQueryParams,
  isCsvOnlyRun,
  isDurationMetric,
  isValidSha256,
  metricLabel,
  metricUnitSymbol,
  normalizeStrategyKey,
  progressFigures,
  reportErrorMessage,
  resolveRunMetricValue,
  resultsScopeParams,
  runsExportParams,
} from '../../src/features/reports/report-metrics'
import * as reportMetricsModule from '../../src/features/reports/report-metrics'

const TECHNIQUE_NAMES = /zero.?shot|few.?shot|chain.?of.?thought|self.?consistency|hybrid/i

describe('report-metrics helpers (SRS v1.2 Appendix D, FR-RPT-001..006, BR-11)', () => {
  it('uses neutral L1-L5 labels only without unapproved TBD-04 technique names', () => {
    expect(STRATEGY_KEYS).toEqual(['L1', 'L2', 'L3', 'L4', 'L5'])
    expect(STRATEGY_TAXONOMY.map(({ key, label, shortName }) => [key, label, shortName])).toEqual([
      ['L1', 'L1', 'L1'],
      ['L2', 'L2', 'L2'],
      ['L3', 'L3', 'L3'],
      ['L4', 'L4', 'L4'],
      ['L5', 'L5', 'L5'],
    ])
    expect(JSON.stringify(STRATEGY_TAXONOMY)).not.toMatch(TECHNIQUE_NAMES)
    expect(normalizeStrategyKey('L1')).toBe('L1')
    expect(normalizeStrategyKey('l4: custom')).toBe('L4')
    expect(normalizeStrategyKey('unknown')).toBe('OTHER')
    expect(normalizeStrategyKey(null)).toBe('OTHER')
  })

  it('removes divergent client-side strategy pooling and client-side CSV builders', () => {
    expect(reportMetricsModule.computeStrategyComparison).toBeUndefined()
    expect(reportMetricsModule.assessComparability).toBeUndefined()
    expect(reportMetricsModule.exportStrategyComparisonToCSV).toBeUndefined()
    expect(reportMetricsModule.exportResultsToCSV).toBeUndefined()
    expect(reportMetricsModule.computeResultsSummary).toBeUndefined()
  })

  it('covers all 10 official SRS v1.2 Appendix D metrics with canonical labels, units, and aliases', () => {
    expect(APPENDIX_D_METRIC_KEYS).toEqual([
      'structural_validity',
      'syntax_validity',
      'pytest_collection',
      'runtime_pass_rate',
      'line_coverage',
      'branch_coverage',
      'mutation_score',
      'assertion_quality',
      'execution_duration',
      'generation_success_rate',
    ])
    expect(REPORT_METRIC_COLUMNS.map((c) => c.key)).toEqual(APPENDIX_D_METRIC_KEYS)

    for (const key of APPENDIX_D_METRIC_KEYS) {
      expect(SUMMARY_METRIC_LABELS[key]).toBeTruthy()
      expect(metricLabel(key)).toBe(SUMMARY_METRIC_LABELS[key])
    }
    expect(metricLabel('generation_success')).toBe('Generation Success Rate')
    expect(metricLabel('line_coverage')).toBe('Statement Coverage')

    expect(isDurationMetric('execution_duration')).toBe(true)
    expect(isDurationMetric('line_coverage')).toBe(false)
    expect(metricUnitSymbol('execution_duration')).toBe('s')
    expect(metricUnitSymbol('mutation_score')).toBe('%')
  })

  it('resolves per-run metric values across canonical and legacy alias keys without coercing missing values to 0', () => {
    const runMetrics = {
      structural_validity: 100,
      syntax_validity: 0,
      pytest_collection: 'N/A',
      runtime_pass_rate: 75,
      coverage: 60.5,
      branch_coverage: 'FAILED',
      mutation_score: 'TIMEOUT',
      assertion_score: 'N/A',
      execution_duration: 1.25,
      generation_success: 50,
    }

    expect(resolveRunMetricValue(runMetrics, 'structural_validity')).toBe(100)
    expect(resolveRunMetricValue(runMetrics, 'syntax_validity')).toBe(0)
    expect(resolveRunMetricValue(runMetrics, 'pytest_collection')).toBe('N/A')
    expect(resolveRunMetricValue(runMetrics, 'runtime_pass_rate')).toBe(75)
    expect(resolveRunMetricValue(runMetrics, 'line_coverage')).toBe(60.5)
    expect(resolveRunMetricValue(runMetrics, 'branch_coverage')).toBe('FAILED')
    expect(resolveRunMetricValue(runMetrics, 'mutation_score')).toBe('TIMEOUT')
    expect(resolveRunMetricValue(runMetrics, 'assertion_quality')).toBe('N/A')
    expect(resolveRunMetricValue(runMetrics, 'execution_duration')).toBe(1.25)
    expect(resolveRunMetricValue(runMetrics, 'generation_success_rate')).toBe(50)
    expect(resolveRunMetricValue({}, 'mutation_score')).toBeNull()
  })

  it('maps UI filters identically for history, KPI results scope, and server runs CSV export', () => {
    expect(historyQueryParams(EMPTY_HISTORY_FILTERS, { offset: 25 })).toEqual({
      experimentId: undefined,
      status: undefined,
      strategy: undefined,
      provider: undefined,
      model: undefined,
      functionName: undefined,
      from: undefined,
      to: undefined,
      limit: 25,
      offset: 25,
    })

    const filters = {
      ...EMPTY_HISTORY_FILTERS,
      status: 'COMPLETED',
      strategy: 'L3',
      provider: 'groq',
      model: 'llama-3',
      functionName: ' add ',
      from: '2026-01-01',
      to: '2026-01-31',
      search: ' calc ',
    }
    expect(hasActiveHistoryFilters(EMPTY_HISTORY_FILTERS)).toBe(false)
    expect(hasActiveHistoryFilters(filters)).toBe(true)

    const exportScope = runsExportParams(filters, { experimentId: 'e1', snapshotId: 's2' })
    const kpiScope = resultsScopeParams(filters, { experimentId: 'e1', snapshotId: 's2' })
    expect(kpiScope).toEqual(exportScope)
    expect(kpiScope).toEqual({
      experimentId: 'e1',
      snapshotId: 's2',
      status: 'COMPLETED',
      strategy: 'L3',
      provider: 'groq',
      model: 'llama-3',
      functionName: 'add',
      from: '2026-01-01',
      to: '2026-01-31',
      search: 'calc',
    })
  })

  it('reads progress figures from server counts without counting active runs as finished', () => {
    const figures = progressFigures({
      planned_runs: 10,
      total_runs: 6,
      by_status: { QUEUED: 1, RUNNING: 2, COMPLETED: 1, FAILED: 1, TIMEOUT: 1, CANCELLED: 0 },
    })
    expect(figures).toMatchObject({ planned: 10, total: 6, finished: 3, active: 3, percent: 30, mismatch: true })
    expect(progressFigures({ planned_runs: 0, total_runs: 0, by_status: {} }).percent).toBe(0)
  })

  it('keeps 0.0% / 0.00 s, N/A, FAILED, and TIMEOUT strictly distinct for rate and duration metrics', () => {
    expect(formatMetricPercent(0)).toBe('0.0%')
    expect(formatMetricPercent(null)).toBe('N/A')
    expect(formatMetricPercent('FAILED')).toBe('FAILED')
    expect(formatMetricPercent('TIMEOUT')).toBe('TIMEOUT')
    expect(formatMetricPercent(42.25)).toBe('42.3%')

    expect(formatMetricSeconds(0)).toBe('0.00 s')
    expect(formatMetricSeconds(null)).toBe('N/A')
    expect(formatMetricSeconds('FAILED')).toBe('FAILED')
    expect(formatMetricSeconds('TIMEOUT')).toBe('TIMEOUT')
    expect(formatMetricSeconds(1.876)).toBe('1.88 s')

    expect(formatReportMetricValue(0, 'execution_duration')).toBe('0.00 s')
    expect(formatReportMetricValue(0, 'syntax_validity')).toBe('0.0%')
  })

  it('describes strategy summary cells for both percentage and duration metrics without ranking', () => {
    expect(describeSummaryCell({ mean: 0 }, 'COMPARABLE', 'line_coverage')).toEqual({ kind: 'value', text: '0.0%' })
    expect(describeSummaryCell({ mean: 1.5, unit: 'seconds' }, 'COMPARABLE', 'execution_duration')).toEqual({
      kind: 'value',
      text: '1.50 s',
    })
    expect(describeSummaryCell({ mean: null }, 'INCOMPARABLE')).toEqual({ kind: 'not_pooled', text: 'Not pooled' })
    expect(describeSummaryCell({ mean: null }, 'INSUFFICIENT_EVIDENCE')).toEqual({ kind: 'na', text: 'N/A' })

    const rateCell = {
      metric: 'line_coverage',
      min: 0,
      max: 80,
      pooled_value: 50,
      pooled_numerator: 5,
      pooled_denominator: 10,
      excluded: { TIMEOUT: 1, 'N/A': 2, FAILED: 0 },
    }
    expect(formatRange(rateCell)).toBe('0.0% – 80.0%')
    expect(formatPooled(rateCell)).toBe('50.0% (5/10)')
    expect(exclusionEntries(rateCell)).toEqual([['N/A', 2], ['TIMEOUT', 1]])

    const durationCell = {
      metric: 'execution_duration',
      unit: 'seconds',
      min: 0.4,
      max: 2.1,
      pooled_value: 1.25,
      pooled_numerator: null,
      pooled_denominator: null,
    }
    expect(formatRange(durationCell)).toBe('0.40 s – 2.10 s')
    expect(formatPooled(durationCell)).toBe('1.25 s')

    const row = {
      strategy: 'L1',
      metrics: [{ metric: 'generation_success', mean: 80 }],
    }
    expect(findStrategyMetricCell(row, 'generation_success_rate')).toEqual({ metric: 'generation_success', mean: 80 })
    expect(groupMetrics({ strategies: [{ metrics: [] }, { metrics: [{ metric: 'line_coverage' }] }] })).toEqual(['line_coverage'])
    expect(EXCLUSION_REASONS).toEqual(['N/A', 'FAILED', 'TIMEOUT', 'NOT_EVALUATED'])
    expect(Object.keys(GROUP_STATUS_META)).toEqual(['COMPARABLE', 'INCOMPARABLE', 'INSUFFICIENT_EVIDENCE'])
  })

  it('validates SHA-256 digests and identifies CSV_ONLY runs without placeholder hashes', () => {
    expect(isValidSha256('a'.repeat(64))).toBe(true)
    expect(isValidSha256('0'.repeat(64))).toBe(false)
    expect(isValidSha256('')).toBe(false)
    expect(isValidSha256(null)).toBe(false)

    expect(isCsvOnlyRun({ input_mode: 'CSV_ONLY', source_id: null })).toBe(true)
    expect(isCsvOnlyRun({ source_id: null, source_name: null, source_sha256: null })).toBe(true)
    expect(isCsvOnlyRun({ source_id: 'src-1', source_name: 'math.py', source_sha256: 'a'.repeat(64) })).toBe(false)
  })

  it('maps API errors by status and code and triggers blob downloads cleanly', () => {
    expect(reportErrorMessage({ status: 401 })).toContain('session has expired')
    expect(reportErrorMessage({ status: 404, code: 'NOT_FOUND' })).toContain('not found')
    expect(reportErrorMessage({ status: 409 })).toContain('still active')
    expect(reportErrorMessage({ status: 422, code: 'INPUT_INVALID', fields: { status: 'bad' } })).toContain('status')

    if (typeof document !== 'undefined') {
      const origCreate = URL.createObjectURL
      const origRevoke = URL.revokeObjectURL
      URL.createObjectURL = () => 'blob:test'
      URL.revokeObjectURL = () => {}
      try {
        expect(() => downloadBlob('a,b\n1,2', 'export.csv')).not.toThrow()
      } finally {
        URL.createObjectURL = origCreate
        URL.revokeObjectURL = origRevoke
      }
    }
  })
})
