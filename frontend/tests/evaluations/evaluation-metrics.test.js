import { describe, expect, it } from 'vitest'
import {
  APPENDIX_D_METRIC_KEYS,
  METRIC_COLUMNS,
  METRIC_LABELS,
  RUNTIME_METRICS,
  countStates,
  describeMetric,
  indexMetrics,
  metricValue,
  runEligibility,
  toolLabel,
} from '../../src/features/evaluations/evaluation-metrics'

const record = (state, numeric_value = null, extra = {}) => ({
  metric_name: 'syntax_validity',
  state,
  numeric_value,
  reason: state === 'MEASURED' ? null : 'why',
  ...extra,
})

describe('evaluation metric states & 10 SRS v1.2 Appendix D metrics', () => {
  it('defines all 10 official SRS v1.2 Appendix D metrics in specification order', () => {
    expect(METRIC_COLUMNS).toHaveLength(10)
    expect(METRIC_COLUMNS.map((c) => c.name)).toEqual(APPENDIX_D_METRIC_KEYS)
    expect(METRIC_COLUMNS.map((c) => c.name)).toEqual([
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
    expect(METRIC_LABELS.generation_success).toBe('Generation success rate')
    expect(METRIC_LABELS.generation_success_rate).toBe('Generation success rate')
    expect([...RUNTIME_METRICS]).toEqual([
      'pytest_collection',
      'runtime_pass_rate',
      'line_coverage',
      'branch_coverage',
      'mutation_score',
      'execution_duration',
    ])
  })

  it('keeps a measured 0.0 numeric and distinct from N/A for both percentages and seconds', () => {
    expect(metricValue(record('MEASURED', 0))).toBe(0)
    expect(describeMetric(record('MEASURED', 0))).toMatchObject({ text: '0.0%', state: 'zero' })
    expect(describeMetric(record('MEASURED', 0, { metric_name: 'execution_duration' }), 'execution_duration'))
      .toMatchObject({ text: '0.00 s', state: 'zero' })
    expect(describeMetric(record('MEASURED', 1.456, { metric_name: 'execution_duration' }), 'execution_duration'))
      .toMatchObject({ text: '1.46 s', state: 'numeric' })
    expect(describeMetric(record('N/A'))).toMatchObject({ text: 'N/A', state: 'na', reason: 'why' })
  })

  it('maps FAILED and TIMEOUT to their own states, never 0', () => {
    expect(describeMetric(record('FAILED'))).toMatchObject({ text: 'FAILED', state: 'failed' })
    expect(describeMetric(record('TIMEOUT'))).toMatchObject({ text: 'TIMEOUT', state: 'timeout' })
  })

  it('treats a missing record or a MEASURED record without a finite number as N/A', () => {
    expect(metricValue(undefined)).toBe('N/A')
    expect(metricValue(record('MEASURED', null))).toBe('N/A')
    expect(metricValue(record('MEASURED', Number.NaN))).toBe('N/A')
  })

  it('shows the numerator / denominator only for measured values', () => {
    expect(describeMetric(record('MEASURED', 50, { numerator: 1, denominator: 2 })).fraction).toBe('1 / 2')
    expect(describeMetric(record('N/A', null, { numerator: 0, denominator: 0 })).fraction).toBeNull()
  })

  it('indexes generation_success alias under canonical generation_success_rate and counts states across all 10 metrics', () => {
    const evaluation = {
      metric_records: [
        record('MEASURED', 0),
        { ...record('MEASURED', 75), metric_name: 'assertion_quality' },
        { ...record('MEASURED', 80), metric_name: 'generation_success' },
      ],
    }
    const indexed = indexMetrics(evaluation)
    expect(indexed.generation_success_rate?.numeric_value).toBe(80)
    // 2 numeric (assertion_quality, generation_success_rate), 1 zero (syntax_validity), 7 missing -> N/A
    expect(countStates([evaluation])).toEqual({ numeric: 2, zero: 1, na: 7, failed: 0, timeout: 0 })
  })

  it('derives eligibility from the run status', () => {
    expect(runEligibility('COMPLETED').eligible).toBe(true)
    expect(runEligibility('RUNNING')).toMatchObject({ eligible: false, text: 'Not finished' })
    expect(runEligibility('TIMEOUT').text).toBe('Run timed out')
  })

  it('labels tool versions without inventing them', () => {
    expect(toolLabel({ tool: { name: 'python-ast', version: '3.12.4' } })).toBe('python-ast 3.12.4')
    expect(toolLabel({ tool: { name: 'coverage.py', version: null } })).toBe('coverage.py (version not reported)')
    expect(toolLabel(null)).toBe('Not recorded')
  })
})
