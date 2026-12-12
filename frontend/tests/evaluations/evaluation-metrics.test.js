import { describe, expect, it } from 'vitest'
import {
  countStates,
  describeMetric,
  metricValue,
  runEligibility,
  toolLabel,
} from '../../src/features/evaluations/evaluation-metrics'

const record = (state, numeric_value = null, extra = {}) => ({ metric_name: 'syntax_validity', state, numeric_value, reason: state === 'MEASURED' ? null : 'why', ...extra })

describe('evaluation metric states', () => {
  it('keeps a measured 0.0 numeric and distinct from N/A', () => {
    expect(metricValue(record('MEASURED', 0))).toBe(0)
    expect(describeMetric(record('MEASURED', 0))).toMatchObject({ text: '0.0%', state: 'zero' })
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

  it('counts states across evaluations, counting missing metrics as N/A', () => {
    const evaluation = { metric_records: [record('MEASURED', 0), { ...record('MEASURED', 75), metric_name: 'assertion_quality' }] }
    expect(countStates([evaluation])).toEqual({ numeric: 1, zero: 1, na: 3, failed: 0, timeout: 0 })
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
