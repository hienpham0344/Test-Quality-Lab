/**
 * Presentation helpers for the Reports feature (FR-RPT-001..006, FR-EVL-006, UC-11, UC-13, SRS v1.2 Appendix D).
 *
 * Every number shown here comes from the server: progress counts (`GET /reports/progress`), history
 * (`GET /reports/history`), the comparable strategy summary (`GET /reports/strategy-summary`), the run summary
 * (`GET /reports/results`), and formula-safe server CSV blobs (`GET /reports/exports/*.csv`).
 * Nothing in this module aggregates metrics, computes strategy comparison pools, generates CSVs, or ranks strategies (BR-11).
 */
import { APPENDIX_D_METRIC_KEYS, canonicalMetricName } from '../../services/api'

/**
 * Prompt strategy levels. SRS TBD-04: no official template is approved for any level, so the levels carry
 * neutral labels only (no technique names).
 */
export const STRATEGY_KEYS = ['L1', 'L2', 'L3', 'L4', 'L5']
export const STRATEGY_TAXONOMY = STRATEGY_KEYS.map((key) => ({ key, label: key, shortName: key }))

/** Generation run statuses, in the order of the SRS 3.13 state machine. */
export const RUN_STATUSES = ['QUEUED', 'RUNNING', 'COMPLETED', 'FAILED', 'TIMEOUT', 'CANCELLED']
export const ACTIVE_RUN_STATUSES = ['PENDING', 'QUEUED', 'RUNNING', 'PAUSED', 'CANCELLING']
const TERMINAL_RUN_STATUSES = ['COMPLETED', 'FAILED', 'TIMEOUT', 'CANCELLED']

export const HISTORY_PAGE_SIZE = 25

export const EMPTY_HISTORY_FILTERS = Object.freeze({
  status: 'ALL',
  strategy: 'ALL',
  provider: 'ALL',
  model: 'ALL',
  functionName: '',
  from: '',
  to: '',
})

export function hasActiveHistoryFilters(filters = {}) {
  if (typeof filters.search === 'string' && filters.search.trim() !== '') return true
  return Object.entries(EMPTY_HISTORY_FILTERS).some(([key, empty]) => (filters[key] ?? empty).trim?.() !== empty)
}

const selected = (value) => (value && value !== 'ALL' ? value : undefined)

/** UI filters -> `GET /reports/history` query parameters (only the ones that are set). */
export function historyQueryParams(
  filters = {},
  { experimentId, snapshotId, limit = HISTORY_PAGE_SIZE, offset = 0 } = {},
) {
  const search = filters.search?.trim() || undefined
  return {
    experimentId: experimentId || undefined,
    ...(snapshotId ? { snapshotId } : {}),
    status: selected(filters.status),
    strategy: selected(filters.strategy),
    provider: selected(filters.provider),
    model: selected(filters.model),
    functionName: filters.functionName?.trim() || undefined,
    from: filters.from || undefined,
    to: filters.to || undefined,
    ...(search ? { search } : {}),
    limit,
    offset,
  }
}

/** UI filters -> `GET /reports/exports/runs.csv` and `GET /reports/results` parameters (same filter set, without paging). */
export function runsExportParams(filters = {}, { experimentId, snapshotId } = {}) {
  const { limit: _limit, offset: _offset, ...params } = historyQueryParams(filters, { experimentId, snapshotId })
  return params
}

/** Alias of `runsExportParams` for scoping `GET /reports/results` KPI summary cards to active filters (M21). */
export const resultsScopeParams = runsExportParams

/**
 * Progress figures straight from `/reports/progress`. `finished` = terminal runs; the bar is measured against the
 * planned matrix size (or the created runs when no plan is known). Unconfirmed jobs are never counted as done.
 */
export function progressFigures(progress) {
  const byStatus = progress?.by_status ?? {}
  const count = (status) => (Number.isInteger(byStatus[status]) ? byStatus[status] : 0)
  const finished = TERMINAL_RUN_STATUSES.reduce((sum, status) => sum + count(status), 0)
  const active = ACTIVE_RUN_STATUSES.reduce((sum, status) => sum + count(status), 0)
  const planned = progress?.planned_runs ?? 0
  const total = progress?.total_runs ?? 0
  const base = planned > 0 ? planned : total
  const percent = base > 0 ? Math.min(100, Math.round((finished / base) * 100)) : 0
  return { planned, total, finished, active, percent, count, mismatch: planned !== total }
}

/** Display a percentage metric value from the server: numeric zero stays `0.0%`, non-numeric states stay literal. */
export function formatMetricPercent(value) {
  if (value === 0) return '0.0%'
  if (typeof value === 'number' && Number.isFinite(value)) return `${value.toFixed(1)}%`
  if (value === 'TIMEOUT') return 'TIMEOUT'
  if (value === 'FAILED') return 'FAILED'
  return 'N/A'
}

/** Display a duration metric value in seconds (`s`): numeric zero stays `0.00 s`, non-numeric states stay literal. */
export function formatMetricSeconds(value) {
  if (value === 0) return '0.00 s'
  if (typeof value === 'number' && Number.isFinite(value)) return `${value.toFixed(2)} s`
  if (value === 'TIMEOUT') return 'TIMEOUT'
  if (value === 'FAILED') return 'FAILED'
  return 'N/A'
}

export function normalizeStrategyKey(strategyStr) {
  if (!strategyStr || typeof strategyStr !== 'string') return 'OTHER'
  const upper = strategyStr.trim().toUpperCase()
  for (const key of STRATEGY_KEYS) {
    if (upper === key || upper.startsWith(`${key} `) || upper.startsWith(`${key}:`) || upper.startsWith(`${key}-`)) {
      return key
    }
  }
  return 'OTHER'
}

// --- All 10 official SRS v1.2 Appendix D metrics (FR-EVL-006 / FR-RPT-003 / FR-RPT-004) ---

export const REPORT_METRIC_COLUMNS = Object.freeze([
  { key: 'structural_validity', label: 'Structural Validity', shortLabel: 'Structural', unit: 'percent' },
  { key: 'syntax_validity', label: 'Syntax Validity', shortLabel: 'Syntax', unit: 'percent' },
  { key: 'pytest_collection', label: 'Pytest Collection', shortLabel: 'Collection', unit: 'percent' },
  { key: 'runtime_pass_rate', label: 'Runtime Pass Rate', shortLabel: 'Pass Rate', unit: 'percent' },
  { key: 'line_coverage', label: 'Statement Coverage', shortLabel: 'Stmt Cov', unit: 'percent' },
  { key: 'branch_coverage', label: 'Branch Coverage', shortLabel: 'Branch Cov', unit: 'percent' },
  { key: 'mutation_score', label: 'Mutation Score', shortLabel: 'Mutation', unit: 'percent' },
  { key: 'assertion_quality', label: 'Assertion Quality', shortLabel: 'Assertions', unit: 'percent' },
  { key: 'execution_duration', label: 'Execution Duration', shortLabel: 'Duration', unit: 'seconds' },
  { key: 'generation_success_rate', label: 'Generation Success Rate', shortLabel: 'Gen Success', unit: 'percent' },
])

export const SUMMARY_METRIC_LABELS = Object.freeze({
  ...Object.fromEntries(REPORT_METRIC_COLUMNS.map(({ key, label }) => [key, label])),
  generation_success: 'Generation Success Rate',
})

const DURATION_METRIC_KEYS = new Set(['execution_duration'])

export function isDurationMetric(metric, unit) {
  if (unit === 'seconds' || unit === 's') return true
  return DURATION_METRIC_KEYS.has(canonicalMetricName(metric))
}

export function metricUnitSymbol(metric, unit) {
  return isDurationMetric(metric, unit) ? 's' : '%'
}

export function metricLabel(metric) {
  const canonical = canonicalMetricName(metric)
  return SUMMARY_METRIC_LABELS[canonical] ?? SUMMARY_METRIC_LABELS[metric] ?? metric
}

/** Format a report metric value according to its Appendix D unit (`%` vs `s`), keeping 0 / N/A / FAILED / TIMEOUT distinct. */
export function formatReportMetricValue(value, metric, unit) {
  return isDurationMetric(metric, unit) ? formatMetricSeconds(value) : formatMetricPercent(value)
}

/** Extract a metric value from a `/reports/results` run object, supporting canonical and alias keys (`generation_success`). */
export function resolveRunMetricValue(metrics, key) {
  if (!metrics || typeof metrics !== 'object') return null
  const canonical = canonicalMetricName(key)
  if (Object.hasOwn(metrics, canonical) && metrics[canonical] !== undefined) return metrics[canonical]
  if (canonical === 'generation_success_rate' && Object.hasOwn(metrics, 'generation_success')) {
    return metrics.generation_success
  }
  if (canonical === 'line_coverage' && Object.hasOwn(metrics, 'coverage')) {
    return metrics.coverage
  }
  if (canonical === 'assertion_quality' && Object.hasOwn(metrics, 'assertion_score')) {
    return metrics.assertion_score
  }
  return null
}

export const EXCLUSION_REASONS = ['N/A', 'FAILED', 'TIMEOUT', 'NOT_EVALUATED']

/** Server group statuses, shown verbatim. The descriptions explain them; none of them names a winner. */
export const GROUP_STATUS_META = {
  COMPARABLE: {
    description: 'All runs in this group share the same measurement conditions, so values are pooled per strategy.',
    className: 'border-emerald-800 bg-emerald-950/50 text-emerald-200',
  },
  INCOMPARABLE: {
    description: 'Runs in this group were measured under different conditions, so no values are pooled.',
    className: 'border-red-800 bg-red-950/50 text-red-200',
  },
  INSUFFICIENT_EVIDENCE: {
    description: 'Fewer than two strategies have valid samples, so there is not enough evidence to compare.',
    className: 'border-amber-800 bg-amber-950/50 text-amber-200',
  },
}

/** Metric names in the order the server returns them for a group (first strategy row that has metrics). */
export function groupMetrics(group) {
  const row = group?.strategies?.find((strategy) => strategy.metrics?.length)
  return row ? row.metrics.map((cell) => cell.metric) : []
}

/** Find a strategy row's summary cell by metric name (matching canonical `generation_success_rate` / `generation_success`). */
export function findStrategyMetricCell(row, metricName) {
  const target = canonicalMetricName(metricName)
  return (row?.metrics ?? []).find((cell) => canonicalMetricName(cell?.metric) === target)
}

/**
 * One summary cell for display. `kind`: `value` (a number, zero included), `not_pooled` (group INCOMPARABLE:
 * the server withholds values) or `na` (no valid samples).
 */
export function describeSummaryCell(cell, groupStatus, metricName) {
  if (cell && typeof cell.mean === 'number' && Number.isFinite(cell.mean)) {
    return {
      kind: 'value',
      text: formatReportMetricValue(cell.mean, metricName ?? cell.metric, cell.unit),
    }
  }
  if (groupStatus === 'INCOMPARABLE') return { kind: 'not_pooled', text: 'Not pooled' }
  return { kind: 'na', text: 'N/A' }
}

export function formatRange(cell, metricName) {
  if (typeof cell?.min !== 'number' || typeof cell?.max !== 'number') return null
  if (!Number.isFinite(cell.min) || !Number.isFinite(cell.max)) return null
  const metric = metricName ?? cell.metric
  return `${formatReportMetricValue(cell.min, metric, cell.unit)} – ${formatReportMetricValue(cell.max, metric, cell.unit)}`
}

export function formatPooled(cell, metricName) {
  if (typeof cell?.pooled_value !== 'number' || !Number.isFinite(cell.pooled_value)) return null
  const metric = metricName ?? cell.metric
  const formatted = formatReportMetricValue(cell.pooled_value, metric, cell.unit)
  if (cell.pooled_numerator !== null && cell.pooled_numerator !== undefined &&
      cell.pooled_denominator !== null && cell.pooled_denominator !== undefined) {
    return `${formatted} (${cell.pooled_numerator}/${cell.pooled_denominator})`
  }
  return formatted
}

/** Excluded sample counts by reason, only the reasons with a count, in a fixed order. */
export function exclusionEntries(cell) {
  const excluded = cell?.excluded ?? {}
  const known = EXCLUSION_REASONS.filter((reason) => excluded[reason] > 0).map((reason) => [reason, excluded[reason]])
  const other = Object.entries(excluded).filter(([reason, count]) => !EXCLUSION_REASONS.includes(reason) && count > 0)
  return [...known, ...other]
}

/**
 * Validate a SHA-256 hex/digest value, rejecting nullish, blank, and all-zero sentinel strings.
 */
export function isValidSha256(val) {
  if (typeof val !== 'string') return false
  const trimmed = val.trim()
  return trimmed.length > 0 && !/^0{64}$/.test(trimmed)
}

/** True when a run belongs to a CSV_ONLY experiment without a separate Python source file (`source_id == null`). */
export function isCsvOnlyRun(run) {
  if (!run || typeof run !== 'object') return false
  if (run.input_mode === 'CSV_ONLY') return true
  return run.source_id === null && !run.source_name && !isValidSha256(run.source_sha256)
}

// --- Errors (mapped by status + code, never by message text) ---

export function reportErrorMessage(error, action = 'load the report') {
  if (!error) return ''
  const { status, code, fields } = error
  if (status === 401) return 'Your session has expired. Sign in again to continue.'
  if (status === 404 && code === 'NOT_FOUND') return 'The project or run was not found, or you do not have access to it.'
  if (status === 403 && code === 'ACCESS_DENIED') return 'The server refused this action for security reasons.'
  if (status === 409) return 'This run is still active and cannot be changed yet.'
  if (status === 422 && code === 'INPUT_INVALID') {
    const names = Object.keys(fields ?? {})
    return names.length ? `Invalid filter: ${names.join(', ')}. Check the highlighted values.` : 'The request was rejected as invalid.'
  }
  if (status === 429) return 'Too many requests. Wait a moment and try again.'
  if (typeof status === 'number' && status >= 500) return `The server could not ${action}. Try again later.`
  return `Could not ${action}. Check your connection and try again.`
}

/** Trigger a browser download for a Blob (server exports) or a string. */
export function downloadBlob(content, filename, mimeType = 'text/plain;charset=utf-8;') {
  const blob = typeof content === 'string' ? new Blob([content], { type: mimeType }) : content
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.setAttribute('href', url)
  link.setAttribute('download', filename)
  link.style.visibility = 'hidden'
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  URL.revokeObjectURL(url)
}

export { APPENDIX_D_METRIC_KEYS }
