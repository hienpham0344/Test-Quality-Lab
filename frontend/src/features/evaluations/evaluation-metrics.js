/**
 * Evaluation metric helpers (SRS v1.2 §3.10, Appendix D, FR-EVL-001..007, NFR-REP-001).
 * A metric record has `state` MEASURED | N/A | FAILED | TIMEOUT. Only MEASURED carries a number, and a
 * measured 0.0 is a real result. Unmeasured states are never turned into 0.
 */
import { APPENDIX_D_METRIC_KEYS, canonicalMetricName, indexMetricsByCanonicalName } from '../../services/api'
import { formatMetricState } from '../executions/execution-status'

/** The 10 official SRS v1.2 Appendix D metrics, in specification order. */
export const METRIC_COLUMNS = [
  { name: 'structural_validity', label: 'Structural validity', short: 'Responses matching the output schema / responses received' },
  { name: 'syntax_validity', label: 'Syntax validity', short: 'Artifacts passing syntax / artifacts from parsed responses' },
  { name: 'pytest_collection', label: 'Pytest collection', short: 'Artifacts collected by pytest / artifacts passing syntax (needs execution)' },
  { name: 'runtime_pass_rate', label: 'Runtime pass rate', short: 'Passed / (Passed + Failed + Error); excludes Skipped and Timeout (needs execution)' },
  { name: 'line_coverage', label: 'Statement coverage', short: 'Executed statements / executable statements (needs execution)' },
  { name: 'branch_coverage', label: 'Branch coverage', short: 'Executed branches / feasible branches (needs execution)' },
  { name: 'mutation_score', label: 'Mutation score', short: 'Killed / (Killed + Survived); excludes Timeout, Error, Invalid, Equivalent (needs execution)' },
  { name: 'assertion_quality', label: 'Assertion quality', short: 'Meaningful reviewed assertions / reviewed assertions; N/A without assertions or review' },
  { name: 'execution_duration', label: 'Execution duration', short: 'Runner end - runner start, in seconds, excluding queue time (needs execution)', unit: 's' },
  { name: 'generation_success_rate', label: 'Generation success rate', short: 'Dispatched calls with an artifact passing syntax and collection / dispatched calls' },
]

export const METRIC_NAMES = METRIC_COLUMNS.map(({ name }) => name)

export const METRIC_LABELS = {
  ...Object.fromEntries(METRIC_COLUMNS.map(({ name, label }) => [name, label])),
  generation_success: 'Generation success rate',
}

/** Metrics that need the generated tests to run; they stay N/A while the sandbox is disabled. */
export const RUNTIME_METRICS = new Set([
  'pytest_collection',
  'runtime_pass_rate',
  'line_coverage',
  'branch_coverage',
  'mutation_score',
  'execution_duration',
])

/** Metrics measured in seconds rather than as a percentage. */
export const DURATION_METRICS = new Set(['execution_duration'])

export const METRIC_STATE_LEGEND = [
  { key: 'numeric', example: 87.5, title: 'Measured', text: 'The metric was computed. Rates are percentages; execution duration is in seconds.' },
  { key: 'zero', example: 0, title: 'Measured zero', text: 'The metric was computed and the result is really 0.0% (for example no valid test or no meaningful assertion).' },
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

/** Seconds with two decimals for execution duration; numeric zero stays distinct from N/A. */
export function formatDurationSeconds(value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return formatMetricState(value, { isRate: false })
  const base = formatMetricState(value, { isRate: false })
  return { ...base, text: `${value.toFixed(2)} s` }
}

/** Display info for one record: `{ text, state, badgeClass, raw }` plus the backend reason and fraction. */
export function describeMetric(record, metricName) {
  const name = canonicalMetricName(metricName ?? record?.metric_name ?? '')
  const value = metricValue(record)
  const display = DURATION_METRICS.has(name)
    ? formatDurationSeconds(value)
    : formatMetricState(value, { isRate: true })
  const fraction = record?.state === 'MEASURED' && Number.isInteger(record.numerator) && Number.isInteger(record.denominator)
    ? `${record.numerator} / ${record.denominator}`
    : null
  return { ...display, reason: record?.reason || null, fraction }
}

/**
 * `{ metric_name: record }` from an evaluation's `metric_records`, keyed by canonical Appendix D name
 * (`generation_success` is accepted as an alias for `generation_success_rate`).
 */
export function indexMetrics(evaluation) {
  const records = Array.isArray(evaluation?.metric_records) ? evaluation.metric_records : []
  const indexed = indexMetricsByCanonicalName(records)
  return Object.fromEntries(Object.entries(indexed).filter(([, record]) => record !== null))
}

/** Counts of each display state across the given records (a missing record counts as N/A). */
export function countStates(evaluations, metricNames = METRIC_NAMES) {
  const counts = { numeric: 0, zero: 0, na: 0, failed: 0, timeout: 0 }
  for (const evaluation of evaluations) {
    const metrics = indexMetrics(evaluation)
    for (const name of metricNames) {
      const { state } = describeMetric(metrics[name], name)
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

export { APPENDIX_D_METRIC_KEYS }
