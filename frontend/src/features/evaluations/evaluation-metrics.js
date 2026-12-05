/**
 * Evaluation metric helpers (SRS §3.10, FR-EVL-001..007, NFR-REP-001).
 * A metric record has `state` MEASURED | N/A | FAILED | TIMEOUT. Only MEASURED carries a number, and a
 * measured 0.0 is a real result. Unmeasured states are never turned into 0.
 */
import { formatMetricState } from '../executions/execution-status'

export const METRIC_COLUMNS = [
  { name: 'syntax_validity', label: 'Validity', short: 'Generated test parses and has real test functions' },
  { name: 'assertion_quality', label: 'Assertion quality', short: 'Effective, non-trivial assertions per test case' },
  { name: 'line_coverage', label: 'Statement coverage', short: 'Needs test execution' },
  { name: 'branch_coverage', label: 'Branch coverage', short: 'Needs test execution' },
  { name: 'mutation_score', label: 'Mutation score', short: 'Needs test execution' },
]

export const METRIC_LABELS = {
  ...Object.fromEntries(METRIC_COLUMNS.map(({ name, label }) => [name, label])),
  generation_success: 'Generation success',
}

/** Metrics that need the generated tests to run; they stay N/A while the sandbox is disabled. */
export const RUNTIME_METRICS = new Set(['line_coverage', 'branch_coverage', 'mutation_score'])

export const METRIC_STATE_LEGEND = [
  { key: 'numeric', example: 87.5, title: 'Measured', text: 'The metric was computed. The value is a percentage.' },
  { key: 'zero', example: 0, title: 'Measured zero', text: 'The metric was computed and the result is really 0.0% (for example no valid test or no effective assertion).' },
  { key: 'na', example: 'N/A', title: 'N/A (not available)', text: 'The metric could not be measured: the run is not finished, there is nothing to count, or test execution is disabled.' },
  { key: 'failed', example: 'FAILED', title: 'FAILED', text: 'The run or its report failed before the metric could be measured.' },
  { key: 'timeout', example: 'TIMEOUT', title: 'TIMEOUT', text: 'The run or its report exceeded the time limit before the metric could be measured.' },
]

const STATE_VALUES = { 'N/A': 'N/A', FAILED: 'FAILED', TIMEOUT: 'TIMEOUT' }

/**
 * Value accepted by `formatMetricState`: a finite number for MEASURED, otherwise the state string.
 * A missing record is N/A. A MEASURED record without a finite number is shown as N/A, never as 0.
 */
export function metricValue(record) {
  if (!record) return 'N/A'
  if (record.state === 'MEASURED') {
    return typeof record.numeric_value === 'number' && Number.isFinite(record.numeric_value) ? record.numeric_value : 'N/A'
  }
  return STATE_VALUES[record.state] ?? 'N/A'
}

/** Display info for one record: `{ text, state, badgeClass, raw }` plus the backend reason and fraction. */
export function describeMetric(record) {
  const display = formatMetricState(metricValue(record), { isRate: true })
  const fraction = record?.state === 'MEASURED' && Number.isInteger(record.numerator) && Number.isInteger(record.denominator)
    ? `${record.numerator} / ${record.denominator}`
    : null
  return { ...display, reason: record?.reason || null, fraction }
}

/** `{ metric_name: record }` from an evaluation's `metric_records`. */
export function indexMetrics(evaluation) {
  const records = Array.isArray(evaluation?.metric_records) ? evaluation.metric_records : []
  return Object.fromEntries(records.map((record) => [record.metric_name, record]))
}

/** Counts of each display state across the given records (a missing record counts as N/A). */
export function countStates(evaluations, metricNames = METRIC_COLUMNS.map(({ name }) => name)) {
  const counts = { numeric: 0, zero: 0, na: 0, failed: 0, timeout: 0 }
  for (const evaluation of evaluations) {
    const metrics = indexMetrics(evaluation)
    for (const name of metricNames) {
      const { state } = describeMetric(metrics[name])
      if (state in counts) counts[state] += 1
    }
  }
  return counts
}

const ELIGIBILITY = {
  COMPLETED: { eligible: true, text: 'Eligible', detail: 'Finished run: static metrics can be measured.' },
  FAILED: { eligible: false, text: 'Run failed', detail: 'Metrics are recorded as FAILED.' },
  TIMEOUT: { eligible: false, text: 'Run timed out', detail: 'Metrics are recorded as TIMEOUT.' },
  CANCELLED: { eligible: false, text: 'Not eligible', detail: 'Cancelled runs are not measured (N/A).' },
}

/** FR-EVL-001 eligibility of a generation run, from its lifecycle status. */
export function runEligibility(status) {
  return ELIGIBILITY[status] ?? { eligible: false, text: 'Not finished', detail: 'Active runs are not measured yet (N/A).' }
}

/** Tool name and version used for a metric (NFR-REP-001); version null means the report did not state it. */
export function toolLabel(provenance) {
  const tool = provenance?.tool
  if (!tool?.name) return 'Not recorded'
  return tool.version ? `${tool.name} ${tool.version}` : `${tool.name} (version not reported)`
}
