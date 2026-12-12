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

/** UI filters -> `GET /reports/exports/runs.csv` parameters: the same filter set as history, without paging. */
export function runsExportParams(filters = {}, { experimentId, snapshotId } = {}) {
  const { limit: _limit, offset: _offset, ...params } = historyQueryParams(filters, { experimentId, snapshotId })
  return params
}

/**
 * Calculate the arithmetic mean of an array of numeric values.
 * Strictly respects numeric zero (0 is valid), while ignoring null, undefined,
 * non-numbers, 'N/A', 'TIMEOUT', and 'FAILED'.
 */
export function calculateAverage(values) {
  if (!Array.isArray(values) || values.length === 0) return null

  const validNumbers = values.filter(
    (v) => typeof v === 'number' && !Number.isNaN(v) && Number.isFinite(v)
  )

  if (validNumbers.length === 0) return null

  const sum = validNumbers.reduce((acc, curr) => acc + curr, 0)
  return Math.round((sum / validNumbers.length) * 10) / 10
}

/**
 * Compute overall aggregate summary from execution runs list (FR-RPT-001).
 */
export function computeResultsSummary(runs = []) {
  const safeRuns = Array.isArray(runs) ? runs : []
  const totalRuns = safeRuns.length

  let completedRuns = 0
  let activeRuns = 0
  let failedRuns = 0
  let timeoutRuns = 0
  let cancelledRuns = 0

  let totalCases = 0
  let completedCases = 0
  let passedCases = 0
  let failedCases = 0
  let timeoutCases = 0

  const coverages = []
  const mutationScores = []
  const assertionScores = []
  const passRates = []

  const modelCounts = {}
  const strategyCounts = {}

  for (const run of safeRuns) {
    const status = (run.status || 'UNKNOWN').toUpperCase()

    if (status === 'COMPLETED') completedRuns++
    else if (['RUNNING', 'QUEUED', 'PENDING', 'CANCELLING'].includes(status)) activeRuns++
    else if (status === 'FAILED') failedRuns++
    else if (status === 'TIMEOUT') timeoutRuns++
    else if (status === 'CANCELLED') cancelledRuns++

    const runTotal = Number(run.total_cases) || 0
    const runCompleted = Number(run.completed_cases) || 0
    const runPassed = Number(run.passed_cases) || 0
    const runFailed = Number(run.failed_cases) || 0
    const runTimeout = Number(run.timeout_cases) || 0

    totalCases += runTotal
    completedCases += runCompleted
    passedCases += runPassed
    failedCases += runFailed
    timeoutCases += runTimeout

    if (runCompleted > 0) {
      passRates.push(Math.round((runPassed / runCompleted) * 1000) / 10)
    }

    const cov = run.metrics?.coverage
    if (typeof cov === 'number' && Number.isFinite(cov)) {
      coverages.push(cov)
    }

    const mut = run.metrics?.mutation_score
    if (typeof mut === 'number' && Number.isFinite(mut)) {
      mutationScores.push(mut)
    }

    const ast = run.metrics?.assertion_score ?? run.assertion_details?.score
    if (typeof ast === 'number' && Number.isFinite(ast)) {
      assertionScores.push(ast)
    }

    if (run.model) {
      modelCounts[run.model] = (modelCounts[run.model] || 0) + 1
    }
    if (run.strategy) {
      strategyCounts[run.strategy] = (strategyCounts[run.strategy] || 0) + 1
    }
  }

  const terminalRuns = completedRuns + failedRuns + timeoutRuns + cancelledRuns
  const completionProgress = totalRuns > 0 ? Math.round((terminalRuns / totalRuns) * 100) : 0
  const overallPassRate =
    completedCases > 0 ? Math.round((passedCases / completedCases) * 1000) / 10 : null

  return {
    totalRuns,
    completedRuns,
    activeRuns,
    failedRuns,
    timeoutRuns,
    cancelledRuns,
    completionProgress,
    totalCases,
    completedCases,
    passedCases,
    failedCases,
    timeoutCases,
    overallPassRate,
    avgCoverage: calculateAverage(coverages),
    avgMutationScore: calculateAverage(mutationScores),
    avgAssertionScore: calculateAverage(assertionScores),
    modelCounts,
    strategyCounts,
  }
}

/**
 * Filter results based on multi-dimensional filter criteria (FR-RPT-003).
 *
 * @param {Array<object>} runs
 * @param {object} filters
 * @returns {Array<object>}
 */
export function filterResults(runs = [], filters = {}) {
  const {
    searchQuery = '',
    status = 'ALL',
    strategy = 'ALL',
    model = 'ALL',
    qualityFilter = 'ALL',
    dateRange = 'ALL',
  } = filters

  return runs.filter((run) => {
    // 1. Status Filter
    const runStatus = (run.status || '').toUpperCase()
    if (status !== 'ALL') {
      if (status === 'ACTIVE') {
        if (!['RUNNING', 'QUEUED', 'PENDING', 'CANCELLING'].includes(runStatus)) return false
      } else if (status === 'FAILED') {
        if (!['FAILED', 'TIMEOUT'].includes(runStatus)) return false
      } else if (runStatus !== status) {
        return false
      }
    }

    // 2. Strategy Filter
    if (strategy !== 'ALL') {
      const runStrategy = run.strategy || ''
      if (!runStrategy.toLowerCase().includes(strategy.toLowerCase())) return false
    }

    // 3. Model Filter (exact trimmed case-insensitive match)
    if (model !== 'ALL') {
      const runModel = (run.model || '').trim().toLowerCase()
      if (runModel !== model.trim().toLowerCase()) return false
    }

    // 4. Quality Criteria Filter
    if (qualityFilter !== 'ALL') {
      const runPassed = Number(run.passed_cases) || 0
      const runFailed = Number(run.failed_cases) || 0
      const cov = typeof run.metrics?.coverage === 'number' ? run.metrics.coverage : null

      if (qualityFilter === 'ONLY_PASSING') {
        if (runStatus !== 'COMPLETED' || runFailed > 0 || runPassed === 0) return false
      } else if (qualityFilter === 'HAS_FAILURES') {
        if (runFailed === 0 && runStatus !== 'FAILED' && runStatus !== 'TIMEOUT') return false
      } else if (qualityFilter === 'HIGH_COVERAGE') {
        if (cov === null || cov < 80) return false
      }
    }

    // 5. Date Range Filter
    if (dateRange !== 'ALL') {
      const createdAt = run.created_at ? new Date(run.created_at).getTime() : 0
      const now = Date.now()
      if (dateRange === 'TODAY') {
        const oneDayMs = 24 * 60 * 60 * 1000
        if (now - createdAt > oneDayMs) return false
      } else if (dateRange === 'LAST_7_DAYS') {
        const sevenDaysMs = 7 * 24 * 60 * 60 * 1000
        if (now - createdAt > sevenDaysMs) return false
      } else if (dateRange === 'LAST_30_DAYS') {
        const thirtyDaysMs = 30 * 24 * 60 * 60 * 1000
        if (now - createdAt > thirtyDaysMs) return false
      }
    }

    // 6. Text Search Filter
    if (searchQuery && searchQuery.trim()) {
      const q = searchQuery.toLowerCase().trim()
      const matchName = run.suite_name?.toLowerCase().includes(q)
      const matchId = run.id?.toLowerCase().includes(q)
      const matchDataset = run.dataset_name?.toLowerCase().includes(q)
      const matchSource = run.source_name?.toLowerCase().includes(q)
      const matchModel = run.model?.toLowerCase().includes(q)
      const matchStrategy = run.strategy?.toLowerCase().includes(q)

      if (!matchName && !matchId && !matchDataset && !matchSource && !matchModel && !matchStrategy) {
        return false
      }
    }

    return true
  })
}

export function sortResults(runs = [], sortKey = 'date', direction = 'desc') {
  const factor = direction === 'asc' ? 1 : -1
  const copy = [...runs]

  return copy.sort((a, b) => {
    switch (sortKey) {
      case 'date': {
        const timeA = a.created_at ? new Date(a.created_at).getTime() : 0
        const timeB = b.created_at ? new Date(b.created_at).getTime() : 0
        return (timeA - timeB) * factor
      }
      case 'pass_rate': {
        const rateA =
          Number(a.completed_cases) > 0
            ? (Number(a.passed_cases) / Number(a.completed_cases)) * 100
            : -1
        const rateB =
          Number(b.completed_cases) > 0
            ? (Number(b.passed_cases) / Number(b.completed_cases)) * 100
            : -1
        return (rateA - rateB) * factor
      }
      case 'coverage': {
        const covA = typeof a.metrics?.coverage === 'number' ? a.metrics.coverage : -1
        const covB = typeof b.metrics?.coverage === 'number' ? b.metrics.coverage : -1
        return (covA - covB) * factor
      }
      case 'mutation': {
        const mutA = typeof a.metrics?.mutation_score === 'number' ? a.metrics.mutation_score : -1
        const mutB = typeof b.metrics?.mutation_score === 'number' ? b.metrics.mutation_score : -1
        return (mutA - mutB) * factor
      }
      case 'duration': {
        const durA = Number(a.duration_ms) || calculateDurationMs(a) || 0
        const durB = Number(b.duration_ms) || calculateDurationMs(b) || 0
        return (durA - durB) * factor
      }
      case 'suite_name': {
        const nameA = a.suite_name || ''
        const nameB = b.suite_name || ''
        return nameA.localeCompare(nameB) * factor
      }
      default:
        return 0
    }
  })
}

export function calculateDurationMs(run) {
  if (typeof run.duration_ms === 'number') return run.duration_ms
  if (!run.started_at) return null
  const end = run.completed_at || run.cancelled_at
  if (!end) return null
  return Math.max(0, new Date(end).getTime() - new Date(run.started_at).getTime())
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

const SIGNED_METRIC_DELTA_RE = /^[+-]\d+(?:\.\d+)?(?:\s*(?:pp|ms|%))?$/
const DANGEROUS_RAW_PREFIX_RE = /^[\t\r]/
const DANGEROUS_STRIPPED_PREFIX_RE = /^[=+\-@]/

function escapeCSVCell(val) {
  if (val === null || val === undefined) return '""'
  if (typeof val === 'number') {
    const str = Number.isFinite(val) ? String(val) : 'N/A'
    return `"${str}"`
  }
  let str = String(val)
  if (
    !SIGNED_METRIC_DELTA_RE.test(str) &&
    (DANGEROUS_RAW_PREFIX_RE.test(str) || DANGEROUS_STRIPPED_PREFIX_RE.test(str.trimStart()))
  ) {
    str = `'${str}`
  }
  return `"${str.replace(/"/g, '""')}"`
}

export function exportResultsToCSV(runs = []) {
  const headers = [
    'Run ID',
    'Suite Name',
    'Status',
    'Model',
    'Strategy',
    'Dataset',
    'Source',
    'Total Cases',
    'Passed Cases',
    'Failed Cases',
    'Pass Rate (%)',
    'Line Coverage (%)',
    'Mutation Score (%)',
    'Duration (ms)',
    'Created At',
  ]

  const escapeCSV = escapeCSVCell

  const rows = runs.map((run) => {
    const runTotal = Number(run.total_cases) || 0
    const runCompleted = Number(run.completed_cases) || 0
    const runPassed = Number(run.passed_cases) || 0
    const runFailed = Number(run.failed_cases) || 0
    const passRate = runCompleted > 0 ? ((runPassed / runCompleted) * 100).toFixed(1) : 'N/A'
    const cov = formatMetricPercent(run.metrics?.coverage)
    const mut = formatMetricPercent(run.metrics?.mutation_score)
    const dur = calculateDurationMs(run) ?? 'N/A'

    return [
      escapeCSV(run.id),
      escapeCSV(run.suite_name),
      escapeCSV(run.status),
      escapeCSV(run.model || 'N/A'),
      escapeCSV(run.strategy || 'N/A'),
      escapeCSV(run.dataset_name || 'N/A'),
      escapeCSV(run.source_name || 'N/A'),
      escapeCSV(runTotal),
      escapeCSV(runPassed),
      escapeCSV(runFailed),
      escapeCSV(passRate),
      escapeCSV(cov),
      escapeCSV(mut),
      escapeCSV(dur),
      escapeCSV(run.created_at || 'N/A'),
    ].join(',')
  })

  return [headers.join(','), ...rows].join('\r\n')
}

export function exportResultsToJSON(runs = []) {
  const exported = runs.map((run) => {
    const runCompleted = Number(run.completed_cases) || 0
    const runPassed = Number(run.passed_cases) || 0
    return {
      id: run.id,
      suite_name: run.suite_name,
      status: run.status,
      model: run.model || null,
      strategy: run.strategy || null,
      dataset_name: run.dataset_name || null,
      source_name: run.source_name || null,
      cases: {
        total: Number(run.total_cases) || 0,
        completed: runCompleted,
        passed: runPassed,
        failed: Number(run.failed_cases) || 0,
        pass_rate: runCompleted > 0 ? Math.round((runPassed / runCompleted) * 1000) / 10 : null,
      },
      metrics: {
        coverage: run.metrics?.coverage ?? null,
        mutation_score: run.metrics?.mutation_score ?? null,
      },
      duration_ms: calculateDurationMs(run),
      created_at: run.created_at,
    }
  })

  return JSON.stringify(exported, null, 2)
}

export function normalizeStrategyKey(strategyStr) {
  if (!strategyStr || typeof strategyStr !== 'string') return 'OTHER'
  const upper = strategyStr.toUpperCase()
  if (upper.includes('L1') || upper.includes('ZERO-SHOT') || upper.includes('ZERO SHOT')) return 'L1'
  if (upper.includes('L2') || upper.includes('FEW-SHOT') || upper.includes('FEW SHOT')) return 'L2'
  if (upper.includes('L3') || upper.includes('CHAIN-OF-THOUGHT') || upper.includes('CHAIN OF THOUGHT') || upper.includes('COT')) return 'L3'
  if (upper.includes('L4') || upper.includes('SELF-CONSISTENCY') || upper.includes('SELF CONSISTENCY')) return 'L4'
  if (upper.includes('L5') || upper.includes('HYBRID')) return 'L5'
  return 'OTHER'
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

/**
 * Validate a SHA-256 hex/digest value, rejecting nullish, blank, and all-zero sentinel strings.
 */
export function isValidSha256(val) {
  if (typeof val !== 'string') return false
  const trimmed = val.trim()
  return trimmed.length > 0 && !/^0{64}$/.test(trimmed)
}

/**
 * Derive a deterministic dataset identity and disambiguated display label from a run's provenance.
 * Primary key is dataset_sha256; fallback is dataset_id + dataset_revision (never display name alone).
 */
export function getDatasetIdentity(run) {
  const sha = isValidSha256(run?.dataset_sha256) ? run.dataset_sha256.trim() : null
  const hasRevision =
    run?.dataset_revision !== null &&
    run?.dataset_revision !== undefined &&
    String(run.dataset_revision).trim() !== ''
  const revisionStr = hasRevision ? String(run.dataset_revision).trim() : null
  const dsId =
    typeof run?.dataset_id === 'string'
      ? run.dataset_id.trim()
      : run?.dataset_id !== null && run?.dataset_id !== undefined
      ? String(run.dataset_id).trim()
      : ''
  const dsName = typeof run?.dataset_name === 'string' ? run.dataset_name.trim() : ''

  let identityKey = null
  let hasDatasetSha256 = false
  let hasFallbackIdentity = false

  if (sha) {
    identityKey = `sha256:${sha}`
    hasDatasetSha256 = true
  } else if (dsId && revisionStr !== null) {
    identityKey = `id_rev:${dsId}@v${revisionStr}`
    hasFallbackIdentity = true
  } else if (dsId) {
    identityKey = `id:${dsId}`
    hasFallbackIdentity = true
  }

  let displayLabel = null
  if (dsName) {
    if (revisionStr !== null && sha) {
      displayLabel = `${dsName} (rev ${revisionStr}, ${sha.slice(0, 8)})`
    } else if (revisionStr !== null) {
      displayLabel = `${dsName} (rev ${revisionStr})`
    } else if (sha) {
      displayLabel = `${dsName} (${sha.slice(0, 8)})`
    } else {
      displayLabel = dsName
    }
  } else if (dsId) {
    if (revisionStr !== null) {
      displayLabel = `${dsId} (rev ${revisionStr})`
    } else if (sha) {
      displayLabel = `${dsId} (${sha.slice(0, 8)})`
    } else {
      displayLabel = dsId
    }
  } else if (sha) {
    displayLabel = sha.slice(0, 8)
  }

  return {
    identityKey,
    displayLabel,
    hasDatasetSha256,
    hasFallbackIdentity,
    datasetName: dsName || null,
    revisionKey: revisionStr !== null ? `${dsId || dsName || ''}@${revisionStr}` : null,
  }
}

function canonicalizeValue(value) {
  if (value === null || value === undefined) return null
  if (Array.isArray(value)) {
    return value.map((item) => (item === undefined ? null : canonicalizeValue(item)))
  }
  if (typeof value === 'object') {
    const sorted = {}
    for (const key of Object.keys(value).sort()) {
      if (value[key] !== undefined) {
        sorted[key] = canonicalizeValue(value[key])
      }
    }
    return sorted
  }
  return value
}

/**
 * Deterministic key-sorted JSON serialization for frozen_parameters comparison.
 */
export function stableStringify(value) {
  if (value === null || value === undefined) return null
  if (typeof value === 'number' && !Number.isFinite(value)) return null
  try {
    return JSON.stringify(canonicalizeValue(value))
  } catch {
    return null
  }
}

/**
 * Compute Strategy Comparison Aggregations across runs (FR-RPT-004).
 *
 * @param {Array<object>} runs List of execution run objects
 * @param {object} options { model?: string, baselineKey?: string, selectedKeys?: string[] }
 * @returns {object} Comparison results { strategies, baselineKey, bestPerformers, modelFilter }
 */
export function computeStrategyComparison(runs = [], options = {}) {
  const {
    model = 'ALL',
    baselineKey = 'L1',
    selectedKeys = ['L1', 'L2', 'L3', 'L4', 'L5'],
  } = options

  // Filter runs by model if specified (exact trimmed case-insensitive match)
  const normalizedModelFilter = model !== 'ALL' ? model.trim().toLowerCase() : null
  const eligibleRuns = (runs || []).filter((r) => {
    if (normalizedModelFilter !== null) {
      const runModel = (r.model || '').trim().toLowerCase()
      if (runModel !== normalizedModelFilter) return false
    }
    return true
  })

  // Map each strategy to its bucket
  const strategyBuckets = {}
  for (const item of STRATEGY_TAXONOMY) {
    strategyBuckets[item.key] = {
      key: item.key,
      label: item.label,
      shortName: item.shortName,
      color: item.color,
      runs: [],
      models: new Set(),
      datasets: new Set(),
      datasetIdentities: new Set(),
      datasetNames: new Set(),
      datasetRevisions: new Set(),
      missingDatasetSha256Count: 0,
      missingDatasetIdentityCount: 0,
      sources: new Set(),
      sourceHashes: new Set(),
      missingSourceHashCount: 0,
      parameterSignatures: new Set(),
      missingFrozenParamsCount: 0,
      selectedRowSignatures: new Set(),
      conditionKeys: new Set(),
      unmatchedSnapshotConditionCount: 0,
      coverages: [],
      mutationScores: [],
      assertionScores: [],
      durations: [],
      totalCases: 0,
      completedCases: 0,
      passedCases: 0,
      failedCases: 0,
      timeoutCases: 0,
      activeRunCount: 0,
      completedRunCount: 0,
      failedRunCount: 0,
      timeoutRunCount: 0,
      cancelledRunCount: 0,
    }
  }

  // Populate buckets
  for (const run of eligibleRuns) {
    const key = normalizeStrategyKey(run.strategy)
    if (!strategyBuckets[key]) continue

    const bucket = strategyBuckets[key]
    bucket.runs.push(run)

    if (run.model) bucket.models.add(run.model)

    const dsInfo = getDatasetIdentity(run)
    if (dsInfo.displayLabel) bucket.datasets.add(dsInfo.displayLabel)
    if (dsInfo.identityKey) bucket.datasetIdentities.add(dsInfo.identityKey)
    else bucket.missingDatasetIdentityCount += 1
    if (!dsInfo.hasDatasetSha256) bucket.missingDatasetSha256Count += 1
    if (dsInfo.datasetName) bucket.datasetNames.add(dsInfo.datasetName)
    if (dsInfo.revisionKey) bucket.datasetRevisions.add(dsInfo.revisionKey)

    if (run.source_name) bucket.sources.add(run.source_name)
    if (isValidSha256(run.source_sha256)) {
      bucket.sourceHashes.add(run.source_sha256.trim())
    } else {
      bucket.missingSourceHashCount += 1
    }

    const paramSig = stableStringify(run.frozen_parameters)
    if (paramSig !== null) {
      bucket.parameterSignatures.add(paramSig)
    } else {
      bucket.missingFrozenParamsCount += 1
    }

    if (run.frozen_selected_rows !== undefined) {
      const rowsSig = Array.isArray(run.frozen_selected_rows)
        ? JSON.stringify([...run.frozen_selected_rows].sort((a, b) => a - b))
        : run.frozen_selected_rows === null
        ? 'ALL_ROWS'
        : null
      if (rowsSig !== null) {
        bucket.selectedRowSignatures.add(rowsSig)
      }
    }

    if (typeof run.condition_key === 'string' && run.condition_key.trim().length > 0) {
      bucket.conditionKeys.add(run.condition_key.trim())
    } else if (run.snapshot_id || run.frozen_parameters != null) {
      bucket.unmatchedSnapshotConditionCount += 1
    }

    const status = (run.status || 'UNKNOWN').toUpperCase()
    if (status === 'COMPLETED') bucket.completedRunCount++
    else if (['RUNNING', 'QUEUED', 'PENDING', 'CANCELLING'].includes(status)) bucket.activeRunCount++
    else if (status === 'FAILED') bucket.failedRunCount++
    else if (status === 'TIMEOUT') bucket.timeoutRunCount++
    else if (status === 'CANCELLED') bucket.cancelledRunCount++

    // Cases
    const runTotal = Number(run.total_cases) || 0
    const runCompleted = Number(run.completed_cases) || 0
    const runPassed = Number(run.passed_cases) || 0
    const runFailed = Number(run.failed_cases) || 0
    const runTimeout = Number(run.timeout_cases) || 0

    bucket.totalCases += runTotal
    bucket.completedCases += runCompleted
    bucket.passedCases += runPassed
    bucket.failedCases += runFailed
    bucket.timeoutCases += runTimeout

    const resolveAssertionScore = (r) =>
      r.metrics?.assertion_score ?? r.metrics?.assertion_quality ?? r.assertion_details?.score

    // Metrics
    const cov = run.metrics?.coverage
    if (typeof cov === 'number' && Number.isFinite(cov)) bucket.coverages.push(cov)

    const mut = run.metrics?.mutation_score
    if (typeof mut === 'number' && Number.isFinite(mut)) bucket.mutationScores.push(mut)

    const ast = resolveAssertionScore(run)
    if (typeof ast === 'number' && Number.isFinite(ast)) bucket.assertionScores.push(ast)

    const dur = calculateDurationMs(run)
    if (typeof dur === 'number' && dur > 0) bucket.durations.push(dur)
  }

  // Calculate final aggregated values for each strategy
  const strategies = STRATEGY_TAXONOMY.map((tax) => {
    const bucket = strategyBuckets[tax.key]
    const runCount = bucket.runs.length
    const isSelected = selectedKeys.includes(tax.key)

    // Pass rate: passed / completed (strictly null if no completed cases)
    const passRate = bucket.completedCases > 0
      ? Math.round((bucket.passedCases / bucket.completedCases) * 1000) / 10
      : null

    const avgCoverage = calculateAverage(bucket.coverages)
    const avgMutationScore = calculateAverage(bucket.mutationScores)
    const avgAssertionScore = calculateAverage(bucket.assertionScores)
    const avgDurationMs = calculateAverage(bucket.durations)

    const resolveMetricRawValue = (r, metricKey) => {
      if (metricKey === 'assertion_score') {
        return r.metrics?.assertion_score ?? r.metrics?.assertion_quality ?? r.assertion_details?.score
      }
      return r.metrics?.[metricKey]
    }

    // Metric States (distinguishing numeric zero from N/A, TIMEOUT, FAILED)
    const getMetricState = (avgVal, rawScores, runsList, metricKey) => {
      if (avgVal !== null) return avgVal // Number (including 0.0)
      if (runsList.length === 0) return 'N/A'
      // Only fall back to run.status when the metric value itself is omitted (undefined/null)
      const hasTimeout = runsList.some((r) => {
        const val = resolveMetricRawValue(r, metricKey)
        const runStatus = (r.status || '').toUpperCase()
        return val === 'TIMEOUT' || ((val === undefined || val === null) && runStatus === 'TIMEOUT')
      })
      if (hasTimeout) return 'TIMEOUT'
      const hasFailed = runsList.some((r) => {
        const val = resolveMetricRawValue(r, metricKey)
        const runStatus = (r.status || '').toUpperCase()
        return val === 'FAILED' || ((val === undefined || val === null) && runStatus === 'FAILED')
      })
      if (hasFailed) return 'FAILED'
      return 'N/A'
    }

    return {
      key: tax.key,
      label: tax.label,
      shortName: tax.shortName,
      color: tax.color,
      isSelected,
      runCount,
      completedRunCount: bucket.completedRunCount,
      activeRunCount: bucket.activeRunCount,
      failedRunCount: bucket.failedRunCount,
      timeoutRunCount: bucket.timeoutRunCount,
      cancelledRunCount: bucket.cancelledRunCount,
      totalCases: bucket.totalCases,
      completedCases: bucket.completedCases,
      passedCases: bucket.passedCases,
      failedCases: bucket.failedCases,
      timeoutCases: bucket.timeoutCases,
      passRate,
      avgCoverage,
      avgMutationScore,
      avgAssertionScore,
      avgDurationMs,
      coverageState: getMetricState(avgCoverage, bucket.coverages, bucket.runs, 'coverage'),
      mutationState: getMetricState(avgMutationScore, bucket.mutationScores, bucket.runs, 'mutation_score'),
      assertionState: getMetricState(avgAssertionScore, bucket.assertionScores, bucket.runs, 'assertion_score'),
      models: Array.from(bucket.models),
      datasets: Array.from(bucket.datasets),
      datasetIdentities: Array.from(bucket.datasetIdentities),
      datasetNames: Array.from(bucket.datasetNames),
      datasetRevisions: Array.from(bucket.datasetRevisions),
      missingDatasetSha256Count: bucket.missingDatasetSha256Count,
      missingDatasetIdentityCount: bucket.missingDatasetIdentityCount,
      sources: Array.from(bucket.sources),
      sourceHashes: Array.from(bucket.sourceHashes),
      missingSourceHashCount: bucket.missingSourceHashCount,
      parameterSignatures: Array.from(bucket.parameterSignatures),
      missingFrozenParamsCount: bucket.missingFrozenParamsCount,
      selectedRowSignatures: Array.from(bucket.selectedRowSignatures),
      conditionKeys: Array.from(bucket.conditionKeys),
      unmatchedSnapshotConditionCount: bucket.unmatchedSnapshotConditionCount,
      runs: bucket.runs,
    }
  })

  // Baseline Comparison Deltas (FR-RPT-004)
  const baseline =
    strategies.find((s) => s.key === baselineKey && s.isSelected !== false) ||
    strategies.find((s) => s.isSelected !== false) ||
    strategies[0]
  for (const s of strategies) {
    if (s.key === baseline.key) {
      s.isBaseline = true
      s.deltas = {
        passRate: 0,
        coverage: 0,
        mutationScore: 0,
        assertionScore: 0,
        durationMs: 0,
      }
    } else {
      s.isBaseline = false
      s.deltas = {
        passRate: typeof s.passRate === 'number' && typeof baseline.passRate === 'number'
          ? Math.round((s.passRate - baseline.passRate) * 10) / 10
          : null,
        coverage: typeof s.avgCoverage === 'number' && typeof baseline.avgCoverage === 'number'
          ? Math.round((s.avgCoverage - baseline.avgCoverage) * 10) / 10
          : null,
        mutationScore: typeof s.avgMutationScore === 'number' && typeof baseline.avgMutationScore === 'number'
          ? Math.round((s.avgMutationScore - baseline.avgMutationScore) * 10) / 10
          : null,
        assertionScore: typeof s.avgAssertionScore === 'number' && typeof baseline.avgAssertionScore === 'number'
          ? Math.round((s.avgAssertionScore - baseline.avgAssertionScore) * 10) / 10
          : null,
        durationMs: typeof s.avgDurationMs === 'number' && typeof baseline.avgDurationMs === 'number'
          ? Math.round(s.avgDurationMs - baseline.avgDurationMs)
          : null,
      }
    }
  }

  // Find Best Performers among selected evaluated strategies
  const evaluatedStrategies = strategies.filter((s) => s.isSelected !== false && s.runCount > 0)
  const bestPerformers = {
    passRate: null,
    coverage: null,
    mutationScore: null,
    assertionScore: null,
    duration: null,
  }

  if (evaluatedStrategies.length > 0) {
    // Highest pass rate
    const withPassRate = evaluatedStrategies.filter((s) => typeof s.passRate === 'number')
    if (withPassRate.length > 0) {
      bestPerformers.passRate = withPassRate.reduce((max, s) => (s.passRate > max.passRate ? s : max), withPassRate[0]).key
    }
    // Highest coverage
    const withCoverage = evaluatedStrategies.filter((s) => typeof s.avgCoverage === 'number')
    if (withCoverage.length > 0) {
      bestPerformers.coverage = withCoverage.reduce((max, s) => (s.avgCoverage > max.avgCoverage ? s : max), withCoverage[0]).key
    }
    // Highest mutation score
    const withMutation = evaluatedStrategies.filter((s) => typeof s.avgMutationScore === 'number')
    if (withMutation.length > 0) {
      bestPerformers.mutationScore = withMutation.reduce((max, s) => (s.avgMutationScore > max.avgMutationScore ? s : max), withMutation[0]).key
    }
    // Highest assertion score
    const withAssertion = evaluatedStrategies.filter((s) => typeof s.avgAssertionScore === 'number')
    if (withAssertion.length > 0) {
      bestPerformers.assertionScore = withAssertion.reduce((max, s) => (s.avgAssertionScore > max.avgAssertionScore ? s : max), withAssertion[0]).key
    }
    // Fastest duration
    const withDuration = evaluatedStrategies.filter((s) => typeof s.avgDurationMs === 'number' && s.avgDurationMs > 0)
    if (withDuration.length > 0) {
      bestPerformers.duration = withDuration.reduce((min, s) => (s.avgDurationMs < min.avgDurationMs ? s : min), withDuration[0]).key
    }
  }

  return {
    strategies,
    baselineKey: baseline.key,
    baselineLabel: baseline.label,
    bestPerformers,
    modelFilter: model,
    totalEligibleRuns: eligibleRuns.length,
  }
}

/**
 * Assess statistical and experimental comparability across compared strategies (FR-RPT-004).
 * Evaluates provenance (dataset digest/revision, source SHA-256, frozen parameters, condition keys),
 * optional backend strategy-summary audit, model confounding, sample size balance, and execution health.
 *
 * @param {Array<object>} _runs All runs in current context
 * @param {Array<object>} strategies List of strategy objects from computeStrategyComparison
 * @param {string} [modelFilter='ALL']
 * @param {object|null} [strategySummary=null] Optional backend StrategySummaryOutput
 * @returns {object} Comparability assessment object with status, checks list, and provenance metadata
 */
export function assessComparability(_runs = [], strategies = [], modelFilter = 'ALL', strategySummary = null) {
  const toValues = (val) => {
    if (Array.isArray(val)) return val
    if (val instanceof Set) return Array.from(val)
    return []
  }

  // Extract backend provenance summary metadata when available
  const hasBackendSummary = Boolean(
    strategySummary &&
    Array.isArray(strategySummary.groups) &&
    (strategySummary.total_runs > 0 || strategySummary.groups.length > 0),
  )

  const normalizedModelFilter = modelFilter !== 'ALL' ? modelFilter.trim().toLowerCase() : null
  const matchedGroups = hasBackendSummary
    ? strategySummary.groups.filter((g) => {
        if (normalizedModelFilter === null) return true
        return (g.model || '').trim().toLowerCase() === normalizedModelFilter
      })
    : []

  const conditionMap = new Map()
  const addCondition = (cond) => {
    if (!cond || !cond.condition_key) return
    const mapKey = `${cond.condition_key}::${cond.snapshot_id || ''}`
    if (!conditionMap.has(mapKey)) conditionMap.set(mapKey, cond)
  }
  if (hasBackendSummary) {
    for (const g of matchedGroups) {
      for (const c of g.provenance_conditions || []) addCondition(c)
    }
    if (matchedGroups.length === 0 && modelFilter === 'ALL') {
      for (const c of strategySummary.provenance_conditions || []) addCondition(c)
    }
  }
  const backendConditions = Array.from(conditionMap.values())

  const backendMissingSet = new Set()
  if (hasBackendSummary) {
    for (const g of matchedGroups) {
      for (const field of g.missing_provenance_fields || []) backendMissingSet.add(field)
    }
    if (matchedGroups.length === 0 && modelFilter === 'ALL') {
      for (const field of strategySummary.missing_provenance_fields || []) backendMissingSet.add(field)
    }
  }
  const backendMissingFields = Array.from(backendMissingSet)

  // Focus on active/evaluated strategies with at least 1 run
  const activeStrategies = (strategies || []).filter((s) => s.isSelected !== false && s.runCount > 0)

  const checks = []

  if (activeStrategies.length <= 1) {
    return {
      status: 'INSUFFICIENT_DATA',
      label: 'Insufficient Data for Comparison',
      badgeClass: 'border-slate-700 bg-slate-800 text-slate-300',
      summary: 'At least two prompt strategies with executed runs are required to perform a meaningful comparative evaluation.',
      checks: [
        {
          id: 'min_strategies',
          name: 'Strategy Count',
          status: 'INFO',
          message: `Currently ${activeStrategies.length} strategy evaluated. Select or execute more strategies.`,
          recommendation: 'Run test generation using additional prompt levels (e.g. L1 vs L2/L3).',
        },
      ],
      isComparable: false,
      provenanceConditions: backendConditions,
      missingProvenanceFields: backendMissingFields,
    }
  }

  // Supplement synthetic strategy inputs with raw _runs provenance when needed
  const needsRunSupplement =
    Array.isArray(_runs) &&
    _runs.length > 0 &&
    activeStrategies.every((s) => s.datasetIdentities === undefined && s.datasetHashes === undefined)

  const supplementedByKey = new Map()
  if (needsRunSupplement) {
    const derived = computeStrategyComparison(_runs, {
      model: modelFilter,
      selectedKeys: activeStrategies.map((s) => s.key),
    })
    for (const ds of derived.strategies) {
      supplementedByKey.set(ds.key, ds)
    }
  }

  const allDatasetsDisplay = new Set()
  const allDatasetIdentities = new Set()
  const allDatasetNames = new Set()
  const allDatasetRevisions = new Set()
  const allSourceHashes = new Set()
  const allParameterSignatures = new Set()
  const allSelectedRowSignatures = new Set()
  const allConditionKeys = new Set()

  let missingDatasetSha256Count = 0
  let missingDatasetIdentityCount = 0
  let missingSourceHashCount = 0
  let missingFrozenParamsCount = 0
  let unmatchedSnapshotConditionCount = 0

  for (const rawStrategy of activeStrategies) {
    const supp = supplementedByKey.get(rawStrategy.key)
    const s = supp ? { ...supp, ...rawStrategy } : rawStrategy

    for (const d of toValues(s.datasets)) allDatasetsDisplay.add(d)

    let sDatasetIdentities = toValues(s.datasetIdentities)
    if (sDatasetIdentities.length === 0 && s.datasetHashes !== undefined) {
      sDatasetIdentities = toValues(s.datasetHashes)
        .filter(isValidSha256)
        .map((h) => `sha256:${h.trim()}`)
    }
    for (const id of sDatasetIdentities) allDatasetIdentities.add(id)

    const sDatasetRevisions = toValues(s.datasetRevisions)
    for (const rev of sDatasetRevisions) allDatasetRevisions.add(rev)

    const sDatasetNames = s.datasetNames !== undefined ? toValues(s.datasetNames) : toValues(s.datasets)
    for (const name of sDatasetNames) allDatasetNames.add(name)

    const sSourceHashesRaw = toValues(s.sourceHashes)
    const sSourceHashes = sSourceHashesRaw.filter(isValidSha256).map((h) => h.trim())
    for (const h of sSourceHashes) allSourceHashes.add(h)

    let sParamSigs = toValues(s.parameterSignatures)
    if (sParamSigs.length === 0 && s.frozenParameters !== undefined) {
      sParamSigs = toValues(s.frozenParameters)
        .map((p) => (typeof p === 'string' ? p : stableStringify(p)))
        .filter((p) => p !== null)
    }
    for (const sig of sParamSigs) allParameterSignatures.add(sig)

    for (const rsig of toValues(s.selectedRowSignatures)) allSelectedRowSignatures.add(rsig)

    const sConditionKeys = toValues(s.conditionKeys).filter(
      (k) => typeof k === 'string' && k.trim().length > 0,
    )
    for (const ck of sConditionKeys) allConditionKeys.add(ck.trim())

    if (s.missingDatasetSha256Count !== undefined) {
      missingDatasetSha256Count += s.missingDatasetSha256Count
    } else if (sDatasetIdentities.length === 0) {
      missingDatasetSha256Count += s.runCount || 1
    }

    if (s.missingDatasetIdentityCount !== undefined) {
      missingDatasetIdentityCount += s.missingDatasetIdentityCount
    } else if (sDatasetIdentities.length === 0) {
      missingDatasetIdentityCount += s.runCount || 1
    }

    if (s.missingSourceHashCount !== undefined) {
      missingSourceHashCount += s.missingSourceHashCount
    } else if (sSourceHashes.length === 0 || sSourceHashes.length < sSourceHashesRaw.length) {
      missingSourceHashCount += s.runCount || 1
    }

    if (s.missingFrozenParamsCount !== undefined) {
      missingFrozenParamsCount += s.missingFrozenParamsCount
    } else if (sParamSigs.length === 0 && sConditionKeys.length === 0) {
      missingFrozenParamsCount += s.runCount || 1
    }

    unmatchedSnapshotConditionCount += s.unmatchedSnapshotConditionCount || 0
  }

  // 1. Dataset Consistency Check (by SHA-256 / dataset_id+revision, never display name alone)
  const datasetsList = Array.from(allDatasetsDisplay)
  const datasetIdentitiesList = Array.from(allDatasetIdentities)
  if (
    allDatasetIdentities.size > 1 ||
    allDatasetRevisions.size > 1 ||
    allDatasetNames.size > 1 ||
    allDatasetsDisplay.size > 1
  ) {
    const details = datasetsList.length > 0 ? datasetsList : datasetIdentitiesList
    checks.push({
      id: 'dataset_consistency',
      name: 'Benchmark Dataset Consistency',
      status: 'FAIL',
      message: `Compared strategies were evaluated across divergent datasets or revisions: [${details.join(', ')}].`,
      recommendation: 'Ensure all strategies are evaluated against the identical dataset snapshot and digest to avoid benchmark drift.',
    })
  } else if (
    missingDatasetSha256Count > 0 ||
    missingDatasetIdentityCount > 0 ||
    allDatasetIdentities.size === 0
  ) {
    checks.push({
      id: 'dataset_consistency',
      name: 'Benchmark Dataset Consistency',
      status: 'INSUFFICIENT_EVIDENCE',
      message: 'Dataset SHA-256 or snapshot provenance is missing on one or more runs; identical dataset content cannot be verified.',
      recommendation: 'Run experiments against a frozen dataset snapshot recording dataset_sha256 and dataset_revision.',
    })
  } else {
    checks.push({
      id: 'dataset_consistency',
      name: 'Benchmark Dataset Consistency',
      status: 'PASS',
      message: `All compared strategies evaluated the identical verified dataset: "${datasetsList[0] || datasetIdentitiesList[0]}".`,
      recommendation: null,
    })
  }

  // 2. Source Code Revision (SHA-256) Check
  const hashesList = Array.from(allSourceHashes)
  if (hashesList.length > 1) {
    checks.push({
      id: 'source_consistency',
      name: 'Source Code Revision (Provenance)',
      status: 'FAIL',
      message: `Compared strategies evaluated divergent source code revisions (${hashesList.length} distinct SHA-256 hashes detected).`,
      recommendation: 'Run evaluations against the exact same source code commit or snapshot to eliminate target divergence.',
    })
  } else if (missingSourceHashCount > 0 || hashesList.length === 0) {
    checks.push({
      id: 'source_consistency',
      name: 'Source Code Revision (Provenance)',
      status: 'INSUFFICIENT_EVIDENCE',
      message: 'Source SHA-256 provenance is missing or placeholder on one or more runs; identical source code cannot be verified.',
      recommendation: 'Freeze source code revisions with valid SHA-256 digests before running comparative evaluations.',
    })
  } else {
    checks.push({
      id: 'source_consistency',
      name: 'Source Code Revision (Provenance)',
      status: 'PASS',
      message: `All strategies evaluated against verified source revision: ${hashesList[0].slice(0, 10)}...`,
      recommendation: null,
    })
  }

  // 3. Frozen Experimental Conditions & Condition Key Check
  if (allParameterSignatures.size > 1 || allSelectedRowSignatures.size > 1 || allConditionKeys.size > 1) {
    checks.push({
      id: 'experimental_conditions',
      name: 'Frozen Parameters & Condition Key',
      status: 'FAIL',
      message: 'Compared strategies used divergent frozen generation parameters, selected dataset row subsets, or condition keys.',
      recommendation: 'Keep frozen generation parameters (temperature, token limits, seed), selected dataset rows, and condition keys identical across strategies.',
    })
  } else if (unmatchedSnapshotConditionCount > 0) {
    checks.push({
      id: 'experimental_conditions',
      name: 'Frozen Parameters & Condition Key',
      status: 'INSUFFICIENT_EVIDENCE',
      message: 'One or more runs reference a snapshot with a missing or unmatched condition_key; provenance integrity cannot be verified.',
      recommendation: 'Re-run against an active frozen snapshot whose source and dataset hashes match the recorded run.',
    })
  } else if (
    missingFrozenParamsCount > 0 ||
    (allParameterSignatures.size === 0 && allConditionKeys.size === 0)
  ) {
    checks.push({
      id: 'experimental_conditions',
      name: 'Frozen Parameters & Condition Key',
      status: 'INSUFFICIENT_EVIDENCE',
      message: 'Frozen generation parameters are missing on one or more runs; identical experimental conditions cannot be verified.',
      recommendation: 'Use frozen experiment snapshots recording generation parameters and condition keys.',
    })
  } else {
    checks.push({
      id: 'experimental_conditions',
      name: 'Frozen Parameters & Condition Key',
      status: 'PASS',
      message: 'Frozen generation parameters and condition keys are identical across evaluated runs.',
      recommendation: null,
    })
  }

  // 4. Backend Strategy Summary Audit (when provided)
  if (hasBackendSummary && (matchedGroups.length > 0 || backendMissingFields.length > 0 || backendConditions.length > 0)) {
    const incomparableGroups = matchedGroups.filter((g) => g.status === 'INCOMPARABLE')
    const insufficientGroups = matchedGroups.filter((g) => g.status === 'INSUFFICIENT_EVIDENCE')
    const comparableGroups = matchedGroups.filter((g) => g.status === 'COMPARABLE')

    if (incomparableGroups.length > 0) {
      const reasons = Array.from(new Set(incomparableGroups.flatMap((g) => g.reasons || [])))
      checks.push({
        id: 'backend_provenance_audit',
        name: 'Backend Strategy Summary Audit',
        status: 'FAIL',
        message: reasons.join(' ') || 'Backend provenance audit flagged divergent measurement conditions across snapshot groups.',
        recommendation: 'Isolate a single snapshot scope or re-run strategies under identical frozen snapshot conditions.',
      })
    } else if (backendMissingFields.length > 0 || (matchedGroups.length > 0 && comparableGroups.length === 0)) {
      const reasons = Array.from(new Set(insufficientGroups.flatMap((g) => g.reasons || [])))
      const missingText = backendMissingFields.length > 0
        ? `Missing provenance fields: ${backendMissingFields.join(', ')}.`
        : ''
      checks.push({
        id: 'backend_provenance_audit',
        name: 'Backend Strategy Summary Audit',
        status: 'INSUFFICIENT_EVIDENCE',
        message: [missingText, ...reasons].filter(Boolean).join(' ') || 'Backend provenance summary reports insufficient evidence for comparison.',
        recommendation: 'Ensure evaluations store complete metric_records.provenance and snapshot hashes.',
      })
    } else if (insufficientGroups.length > 0) {
      checks.push({
        id: 'backend_provenance_audit',
        name: 'Backend Strategy Summary Audit',
        status: 'WARNING',
        message: `${insufficientGroups.length} function group(s) have fewer than two strategies with valid measured samples.`,
        recommendation: 'Complete evaluations across at least two strategies per function group.',
      })
    } else {
      checks.push({
        id: 'backend_provenance_audit',
        name: 'Backend Strategy Summary Audit',
        status: 'PASS',
        message: `Backend provenance summary verified ${comparableGroups.length} comparable group(s).`,
        recommendation: null,
      })
    }
  }

  // 5. Model Confounding Check
  const allModels = new Set()
  for (const s of activeStrategies) {
    for (const m of toValues(s.models)) allModels.add(m)
  }
  const modelsList = Array.from(allModels)
  if (modelFilter === 'ALL' && modelsList.length > 1) {
    checks.push({
      id: 'model_consistency',
      name: 'LLM Model Confounding Factor',
      status: 'WARNING',
      message: `Mixed LLM models detected across runs (${modelsList.join(', ')}). Quality differences may stem from model capabilities rather than prompt engineering strategies alone.`,
      recommendation: 'Filter by a specific LLM model to isolate prompt strategy effects in controlled laboratory conditions.',
    })
  } else {
    checks.push({
      id: 'model_consistency',
      name: 'LLM Model Confounding Factor',
      status: 'PASS',
      message: modelFilter !== 'ALL'
        ? `Controlled under model filter "${modelFilter}".`
        : `Uniform model "${modelsList[0] || 'Default'}" across all compared strategies.`,
      recommendation: null,
    })
  }

  // 6. Sample Size Balance Check
  const caseCounts = activeStrategies.map((s) => s.totalCases || 0)
  const minCases = Math.min(...caseCounts)
  const maxCases = Math.max(...caseCounts)
  if (minCases === 0) {
    checks.push({
      id: 'sample_size_balance',
      name: 'Test Case Sample Balance',
      status: 'WARNING',
      message: `Some strategies have 0 executed test cases (range: ${minCases} to ${maxCases} cases).`,
      recommendation: 'Execute test suites for all selected strategies to gather sufficient sample cases.',
    })
  } else if (maxCases / minCases > 2.5) {
    checks.push({
      id: 'sample_size_balance',
      name: 'Test Case Sample Balance',
      status: 'WARNING',
      message: `Significant sample size disparity detected (ratio: ${(maxCases / minCases).toFixed(1)}x, ${minCases} vs ${maxCases} cases).`,
      recommendation: 'Use balanced test batches with equal test case numbers to prevent statistical skew.',
    })
  } else {
    checks.push({
      id: 'sample_size_balance',
      name: 'Test Case Sample Balance',
      status: 'PASS',
      message: `Sample sizes are balanced across strategies (range: ${minCases} to ${maxCases} cases).`,
      recommendation: null,
    })
  }

  // 7. Execution Health & Incomplete Runs
  const totalActive = activeStrategies.reduce((sum, s) => sum + (s.activeRunCount || 0), 0)
  const totalFailed = activeStrategies.reduce((sum, s) => sum + (s.failedRunCount || 0), 0)
  const totalTimeout = activeStrategies.reduce((sum, s) => sum + (s.timeoutRunCount || 0), 0)
  if (totalActive > 0 || totalFailed > 0 || totalTimeout > 0) {
    const issues = []
    if (totalActive > 0) issues.push(`${totalActive} active/running`)
    if (totalFailed > 0) issues.push(`${totalFailed} failed`)
    if (totalTimeout > 0) issues.push(`${totalTimeout} timed out`)
    checks.push({
      id: 'execution_health',
      name: 'Execution State Completeness',
      status: 'WARNING',
      message: `Some runs have incomplete or abnormal states: ${issues.join(', ')}.`,
      recommendation: 'Allow running executions to complete and investigate failed/timeout runs before finalizing benchmark comparisons.',
    })
  } else {
    checks.push({
      id: 'execution_health',
      name: 'Execution State Completeness',
      status: 'PASS',
      message: 'All runs in compared strategies completed normally.',
      recommendation: null,
    })
  }

  // Merge missing provenance fields for UI/CSV visibility
  const mergedMissingFields = new Set(backendMissingFields)
  if (missingSourceHashCount > 0 || hashesList.length === 0) mergedMissingFields.add('source_sha256')
  if (missingDatasetSha256Count > 0 || allDatasetIdentities.size === 0) mergedMissingFields.add('dataset_sha256')
  if (missingFrozenParamsCount > 0 || (allParameterSignatures.size === 0 && allConditionKeys.size === 0)) {
    mergedMissingFields.add('frozen_parameters')
  }
  if (unmatchedSnapshotConditionCount > 0) mergedMissingFields.add('condition_key')

  const missingProvenanceFields = Array.from(mergedMissingFields)

  // Overall Status Determination (Precedence: INCOMPARABLE > INSUFFICIENT_EVIDENCE > CAUTION > COMPATIBLE)
  const hasFail = checks.some((c) => c.status === 'FAIL')
  const hasInsufficientEvidence = checks.some((c) => c.status === 'INSUFFICIENT_EVIDENCE')
  const hasWarning = checks.some((c) => c.status === 'WARNING')

  if (hasFail) {
    return {
      status: 'INCOMPARABLE',
      label: 'Direct Comparison Inadvisable',
      badgeClass: 'border-rose-800/80 bg-rose-950/60 text-rose-300',
      summary: 'Critical experimental divergences detected (different datasets, source revisions, or frozen parameters). Comparative metrics may be misleading.',
      checks,
      isComparable: false,
      provenanceConditions: backendConditions,
      missingProvenanceFields,
    }
  }

  if (hasInsufficientEvidence) {
    return {
      status: 'INSUFFICIENT_EVIDENCE',
      label: 'Insufficient Provenance Evidence',
      badgeClass: 'border-amber-700/80 bg-amber-950/60 text-amber-200',
      summary: 'Provenance evidence is incomplete (missing source hash, dataset hash, frozen parameters, or evaluation provenance). Identical experimental conditions cannot be verified.',
      checks,
      isComparable: false,
      provenanceConditions: backendConditions,
      missingProvenanceFields,
    }
  }

  if (hasWarning) {
    return {
      status: 'CAUTION',
      label: 'Comparability Notice — Confounding Factors',
      badgeClass: 'border-amber-800/80 bg-amber-950/60 text-amber-300',
      summary: 'Potential confounding variables detected (mixed models, sample size imbalances, or pending runs). Review audit details.',
      checks,
      isComparable: true,
      provenanceConditions: backendConditions,
      missingProvenanceFields,
    }
  }

  return {
    status: 'COMPATIBLE',
    label: 'Fully Comparable Benchmark',
    badgeClass: 'border-emerald-800/80 bg-emerald-950/60 text-emerald-300',
    summary: 'All experimental controls verified: identical dataset, consistent source provenance, frozen parameters, uniform model, and balanced sample sizes.',
    checks,
    isComparable: true,
    provenanceConditions: backendConditions,
    missingProvenanceFields,
  }
}

/**
 * Export strategy comparison matrix to sanitized CSV string (FR-RPT-005).
 *
 * @param {object} comparison Computed comparison object from computeStrategyComparison
 * @param {object} comparability Comparability audit assessment
 * @returns {string} Sanitized RFC 4180 CSV
 */
export function exportStrategyComparisonToCSV(comparison, comparability, options = {}) {
  const {
    strategies = [],
    baselineKey = 'L1',
    baselineLabel = 'L1: Zero-shot',
    modelFilter = 'ALL',
  } = comparison || {}

  const snapshotScope = options?.snapshotScope ?? comparison?.snapshotScope ?? null
  const provenanceScope = options?.provenanceScope ?? comparability?.provenanceScope ?? null

  const escapeCSV = escapeCSVCell

  const formatDelta = (val) => {
    if (val === null || val === undefined) return 'N/A'
    if (val === 0) return '0.0 pp'
    return `${val > 0 ? '+' : ''}${val.toFixed(1)} pp`
  }

  const formatDurationDelta = (val) => {
    if (val === null || val === undefined) return 'N/A'
    if (val === 0) return '0 ms'
    return `${val > 0 ? '+' : ''}${val} ms`
  }

  const visibleStrategies = strategies.filter((s) => s.isSelected !== false)

  const metaRows = [
    ['# LLM Test Quality Lab — Strategy Comparison Benchmark Report (FR-RPT-004/005)'],
    [`# Generated At: ${new Date().toISOString()}`],
    [`# Baseline Strategy: ${baselineLabel} (${baselineKey})`],
    [`# Model Filter: ${modelFilter}`],
    ...(snapshotScope ? [[`# Snapshot Scope: ${snapshotScope}`]] : []),
    ...(provenanceScope ? [[`# Provenance Scope: ${provenanceScope}`]] : []),
    [`# Selected Strategies: ${visibleStrategies.map((s) => s.key).join(', ') || 'None'}`],
    [`# Comparability Status: ${comparability?.label || 'N/A'} [${comparability?.status || 'N/A'}]`],
    [`# Comparability Summary: ${comparability?.summary || 'N/A'}`],
    ...(comparability?.missingProvenanceFields?.length > 0
      ? [[`# Missing Provenance Fields: ${comparability.missingProvenanceFields.join(', ')}`]]
      : []),
    [''],
  ].map((r) => r.map(escapeCSV).join(','))

  const headers = [
    'Strategy Key',
    'Strategy Label',
    'Is Baseline',
    'Selected Models',
    'Selected Datasets',
    'Run Count',
    'Completed Runs',
    'Active Runs',
    'Failed Runs',
    'Timeout Runs',
    'Total Cases',
    'Completed Cases',
    'Passed Cases',
    'Pass Rate (%)',
    'Pass Rate Delta vs Baseline (pp)',
    'Line Coverage (%)',
    'Line Coverage Delta vs Baseline (pp)',
    'Mutation Score (%)',
    'Mutation Score Delta vs Baseline (pp)',
    'Assertion Quality Score (%)',
    'Assertion Score Delta vs Baseline (pp)',
    'Average Duration (ms)',
    'Duration Delta vs Baseline (ms)',
  ]

  const dataRows = visibleStrategies.map((s) => {
    const passRateStr = formatMetricPercent(s.passRate)
    const covStr = formatMetricPercent(s.avgCoverage ?? s.coverageState)
    const mutStr = formatMetricPercent(s.avgMutationScore ?? s.mutationState)
    const astStr = formatMetricPercent(s.avgAssertionScore ?? s.assertionState)
    const durStr = typeof s.avgDurationMs === 'number' ? Math.round(s.avgDurationMs) : 'N/A'

    return [
      escapeCSV(s.key),
      escapeCSV(s.label),
      escapeCSV(s.isBaseline ? 'YES' : 'NO'),
      escapeCSV(s.models.join('; ') || 'N/A'),
      escapeCSV(s.datasets.join('; ') || 'N/A'),
      escapeCSV(s.runCount),
      escapeCSV(s.completedRunCount),
      escapeCSV(s.activeRunCount),
      escapeCSV(s.failedRunCount),
      escapeCSV(s.timeoutRunCount ?? 0),
      escapeCSV(s.totalCases),
      escapeCSV(s.completedCases),
      escapeCSV(s.passedCases),
      escapeCSV(passRateStr),
      escapeCSV(formatDelta(s.deltas?.passRate)),
      escapeCSV(covStr),
      escapeCSV(formatDelta(s.deltas?.coverage)),
      escapeCSV(mutStr),
      escapeCSV(formatDelta(s.deltas?.mutationScore)),
      escapeCSV(astStr),
      escapeCSV(formatDelta(s.deltas?.assertionScore)),
      escapeCSV(durStr),
      escapeCSV(formatDurationDelta(s.deltas?.durationMs)),
    ].join(',')
  })

  // Add Comparability Audit Details at bottom
  const auditSection = [
    '',
    '# Comparability Audit Checks',
    'Check ID,Check Name,Status,Findings,Recommendation',
    ...(comparability?.checks || []).map((c) =>
      [
        escapeCSV(c.id),
        escapeCSV(c.name),
        escapeCSV(c.status),
        escapeCSV(c.message),
        escapeCSV(c.recommendation || 'None'),
      ].join(',')
    ),
  ]

  return [...metaRows, headers.join(','), ...dataRows, ...auditSection].join('\r\n')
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
