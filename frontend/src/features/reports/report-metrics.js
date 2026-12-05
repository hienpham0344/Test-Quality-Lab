/**
 * Presentation helpers for the Reports feature (FR-RPT-001..006, FR-EVL-006, UC-11, UC-13).
 *
 * Every number shown here comes from the server: progress counts (`/reports/progress`), history
 * (`/reports/history`), the comparable strategy summary (`/reports/strategy-summary`) and the run summary
 * (`/reports/results`). Nothing in this module aggregates metrics, compares strategies or ranks them (BR-11).
 */

/**
 * Prompt strategy levels. SRS TBD-04: no official template is approved for any level, so the levels carry
 * neutral labels only (no technique names).
 */
export const STRATEGY_KEYS = ['L1', 'L2', 'L3', 'L4', 'L5']
export const STRATEGY_TAXONOMY = STRATEGY_KEYS.map((key) => ({ key, label: key, shortName: key }))

/** Generation run statuses, in the order of the SRS 3.13 state machine. */
export const RUN_STATUSES = ['QUEUED', 'RUNNING', 'COMPLETED', 'FAILED', 'TIMEOUT', 'CANCELLED']
export const ACTIVE_RUN_STATUSES = ['QUEUED', 'RUNNING']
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
  return Object.entries(EMPTY_HISTORY_FILTERS).some(([key, empty]) => (filters[key] ?? empty).trim?.() !== empty)
}

const selected = (value) => (value && value !== 'ALL' ? value : undefined)

/** UI filters -> `GET /reports/history` query parameters (only the ones that are set). */
export function historyQueryParams(filters = {}, { experimentId, limit = HISTORY_PAGE_SIZE, offset = 0 } = {}) {
  return {
    experimentId: experimentId || undefined,
    status: selected(filters.status),
    strategy: selected(filters.strategy),
    provider: selected(filters.provider),
    model: selected(filters.model),
    functionName: filters.functionName?.trim() || undefined,
    from: filters.from || undefined,
    to: filters.to || undefined,
    limit,
    offset,
  }
}

/** UI filters -> `GET /reports/exports/runs.csv` parameters. That endpoint accepts status, strategy and model only. */
export function runsExportParams(filters = {}) {
  return { status: selected(filters.status), strategy: selected(filters.strategy), model: selected(filters.model) }
}

/** History filters that the runs CSV endpoint cannot apply (shown to the user beside the export button). */
export function filtersIgnoredByExport(filters = {}) {
  const ignored = []
  if (selected(filters.provider)) ignored.push('provider')
  if (filters.functionName?.trim()) ignored.push('function')
  if (filters.from || filters.to) ignored.push('date range')
  return ignored
}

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

/** Display a metric value from the server: numeric zero stays `0.0%`, the states stay literal. */
export function formatMetricPercent(value) {
  if (value === 0) return '0.0%'
  if (typeof value === 'number' && Number.isFinite(value)) return `${value.toFixed(1)}%`
  if (value === 'TIMEOUT') return 'TIMEOUT'
  if (value === 'FAILED') return 'FAILED'
  return 'N/A'
}

// --- Strategy summary (FR-EVL-006 / FR-RPT-004) ---

export const SUMMARY_METRIC_LABELS = {
  syntax_validity: 'Syntax validity',
  line_coverage: 'Line coverage',
  branch_coverage: 'Branch coverage',
  mutation_score: 'Mutation score',
  assertion_quality: 'Assertion quality',
}

export const EXCLUSION_REASONS = ['N/A', 'FAILED', 'TIMEOUT', 'NOT_EVALUATED']

/** Server group statuses, shown verbatim. The descriptions explain them; none of them names a winner. */
export const GROUP_STATUS_META = {
  COMPARABLE: {
    description: 'All runs in this group share the same measurement conditions, so values are pooled per strategy.',
    className: 'border-emerald-800/80 bg-emerald-950/50 text-emerald-200',
  },
  INCOMPARABLE: {
    description: 'Runs in this group were measured under different conditions, so no values are pooled.',
    className: 'border-rose-800/80 bg-rose-950/50 text-rose-200',
  },
  INSUFFICIENT_EVIDENCE: {
    description: 'Fewer than two strategies have valid samples, so there is not enough evidence to compare.',
    className: 'border-amber-800/80 bg-amber-950/50 text-amber-200',
  },
}

export function metricLabel(metric) {
  return SUMMARY_METRIC_LABELS[metric] ?? metric
}

/** Metric names in the order the server returns them for a group (first strategy row that has metrics). */
export function groupMetrics(group) {
  const row = group?.strategies?.find((strategy) => strategy.metrics?.length)
  return row ? row.metrics.map((cell) => cell.metric) : []
}

/**
 * One summary cell for display. `kind`: `value` (a number, zero included), `not_pooled` (group INCOMPARABLE:
 * the server withholds values) or `na` (no valid samples).
 */
export function describeSummaryCell(cell, groupStatus) {
  if (cell && typeof cell.mean === 'number' && Number.isFinite(cell.mean)) {
    return { kind: 'value', text: formatMetricPercent(cell.mean) }
  }
  if (groupStatus === 'INCOMPARABLE') return { kind: 'not_pooled', text: 'Not pooled' }
  return { kind: 'na', text: 'N/A' }
}

export function formatRange(cell) {
  if (typeof cell?.min !== 'number' || typeof cell?.max !== 'number') return null
  return `${formatMetricPercent(cell.min)} – ${formatMetricPercent(cell.max)}`
}

export function formatPooled(cell) {
  if (typeof cell?.pooled_value !== 'number') return null
  return `${formatMetricPercent(cell.pooled_value)} (${cell.pooled_numerator}/${cell.pooled_denominator})`
}

/** Excluded sample counts by reason, only the reasons with a count, in a fixed order. */
export function exclusionEntries(cell) {
  const excluded = cell?.excluded ?? {}
  const known = EXCLUSION_REASONS.filter((reason) => excluded[reason] > 0).map((reason) => [reason, excluded[reason]])
  const other = Object.entries(excluded).filter(([reason, count]) => !EXCLUSION_REASONS.includes(reason) && count > 0)
  return [...known, ...other]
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
