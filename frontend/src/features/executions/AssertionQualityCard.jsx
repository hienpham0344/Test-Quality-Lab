import { useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  FileCheck,
  HelpCircle,
  Info,
  Search,
  Timer,
  X,
  XCircle,
} from 'lucide-react'
import {
  ApiError,
  getAssertionReviews,
  upsertAssertionReviews,
  withSessionRefresh,
} from '../../services/api'
import {
  ASSERTION_STATUS_DEFINITIONS,
  ASSERTION_TYPES,
  calculateAssertionDensity,
  calculateAssertionPassRate,
  formatMetricState,
} from './execution-status'

const ASSERTION_TYPE_ALIASES = {
  TYPE: 'TYPE_INSTANCE',
  IDENTITY: 'IDENTITY_BOOLEAN',
}

const ALL_ASSERTION_TYPES = {
  ...ASSERTION_TYPES,
  TRIVIAL: {
    name: 'Trivial / Tautology',
    symbol: 'const',
    description: 'Validates a constant or tautological expression (e.g. assert True)',
  },
}

const RUBRIC_LABELS = ['EFFECTIVE', 'WEAK', 'TRIVIAL', 'INCORRECT', 'N/A']
const MAX_REVIEW_NOTES_LENGTH = 4000

function normalizeAssertionType(type) {
  return ASSERTION_TYPE_ALIASES[type] || type
}

export function AssertionQualityCard({
  assertionScore,
  assertionDetails,
  testCases = [],
  projectId,
  runId,
  session,
  onRefresh,
  onExpire,
  onInspectCase,
}) {
  const [statusFilter, setStatusFilter] = useState('all') // 'all' | 'VERIFIED' | 'FAILED' | 'INEFFECTIVE' | 'UNCHECKED'
  const [typeFilter, setTypeFilter] = useState('all')
  const [searchQuery, setSearchQuery] = useState('')
  const [showEquationInfo, setShowEquationInfo] = useState(false)

  const hasAccessToken = Boolean(session?.accessToken)
  const canReview = Boolean(projectId && runId && hasAccessToken)
  const [expired, setExpired] = useState(false)
  const sessionRef = useRef(session)
  const onRefreshRef = useRef(onRefresh)
  const onExpireRef = useRef(onExpire)
  const refreshInFlightRef = useRef(null)
  const expiredSessionRef = useRef(null)
  const hasExpiredRef = useRef(false)
  const runGenerationRef = useRef(0)

  const [reviewsLoading, setReviewsLoading] = useState(false)
  const [reviewsError, setReviewsError] = useState(null)
  const [reviewsById, setReviewsById] = useState({})
  const [draftsById, setDraftsById] = useState({})
  const [savingIds, setSavingIds] = useState({})
  const [rowStatusById, setRowStatusById] = useState({})
  const savingIdsRef = useRef(new Set())

  useEffect(() => {
    sessionRef.current = session
    onRefreshRef.current = onRefresh
    onExpireRef.current = onExpire
  })

  useEffect(() => {
    const expiredToken = expiredSessionRef.current?.accessToken
    if (session?.accessToken && session.accessToken !== expiredToken) {
      setExpired(false)
      expiredSessionRef.current = null
      hasExpiredRef.current = false
    }
  }, [session?.accessToken])

  useEffect(() => {
    runGenerationRef.current += 1
    savingIdsRef.current.clear()
    setSavingIds({})
    setReviewsById({})
    setDraftsById({})
    setRowStatusById({})
    setReviewsError(null)
    if (!canReview) {
      setReviewsLoading(false)
    }
  }, [projectId, runId, canReview])

  async function requestAuthed(call) {
    const initialSession = sessionRef.current
    let attemptedSession = initialSession
    const refreshHandler = onRefreshRef.current
    const refreshSession = refreshHandler && (async (staleSession) => {
      if (!staleSession?.accessToken || hasExpiredRef.current || expiredSessionRef.current) return null
      const activeRefresh = onRefreshRef.current || refreshHandler
      if (!refreshInFlightRef.current) {
        const inFlight = Promise.resolve(activeRefresh(staleSession)).finally(() => {
          Promise.resolve().then(() => {
            if (refreshInFlightRef.current === inFlight) {
              refreshInFlightRef.current = null
            }
          })
        })
        refreshInFlightRef.current = inFlight
      }
      const refreshed = await refreshInFlightRef.current
      if (refreshed?.accessToken) attemptedSession = refreshed
      return refreshed
    })
    try {
      return await withSessionRefresh(initialSession, refreshSession, call)
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setExpired(true)
        if (!hasExpiredRef.current && expiredSessionRef.current !== attemptedSession) {
          hasExpiredRef.current = true
          expiredSessionRef.current = attemptedSession
          onExpireRef.current?.(attemptedSession)
        }
      }
      throw error
    }
  }

  useEffect(() => {
    if (!canReview || expired) {
      setReviewsLoading(false)
      return
    }
    const controller = new AbortController()
    let active = true
    setReviewsLoading(true)
    setReviewsError(null)

    requestAuthed((token) => getAssertionReviews(token, projectId, runId, controller.signal))
      .then((data) => {
        if (!active || controller.signal.aborted) return
        const nextReviews = {}
        const nextDrafts = {}
        for (const review of data?.reviews || []) {
          nextReviews[review.assertion_id] = review
          nextDrafts[review.assertion_id] = {
            rubric_label: review.rubric_label || 'EFFECTIVE',
            notes: review.notes || '',
          }
        }
        setReviewsById(nextReviews)
        setDraftsById(nextDrafts)
      })
      .catch((error) => {
        if (!active || controller.signal.aborted || error?.name === 'AbortError') return
        if (error instanceof ApiError && error.status === 404) {
          setReviewsById({})
          setDraftsById({})
          return
        }
        if (error instanceof ApiError && error.status === 401) return
        setReviewsError(error?.message || 'Failed to load assertion reviews.')
      })
      .finally(() => {
        if (active) setReviewsLoading(false)
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [canReview, projectId, runId, hasAccessToken, expired])

  function getDraft(assertionId) {
    if (draftsById[assertionId]) return draftsById[assertionId]
    const saved = reviewsById[assertionId]
    return {
      rubric_label: saved?.rubric_label || '',
      notes: saved?.notes || '',
    }
  }

  function updateDraft(assertionId, patch) {
    setDraftsById((prev) => {
      const current = prev[assertionId] ?? {
        rubric_label: reviewsById[assertionId]?.rubric_label || '',
        notes: reviewsById[assertionId]?.notes || '',
      }
      return {
        ...prev,
        [assertionId]: { ...current, ...patch },
      }
    })
    setRowStatusById((prev) => {
      if (!prev[assertionId]) return prev
      const next = { ...prev }
      delete next[assertionId]
      return next
    })
  }

  async function handleSaveReview(assertionId) {
    if (!canReview || !assertionId || savingIdsRef.current.has(assertionId)) return
    const draft = getDraft(assertionId)
    if (!draft.rubric_label) {
      setRowStatusById((prev) => ({
        ...prev,
        [assertionId]: { type: 'error', message: 'Select a rubric label before saving.' },
      }))
      return
    }
    const notesText = draft.notes || ''
    if (notesText.length > MAX_REVIEW_NOTES_LENGTH) {
      setRowStatusById((prev) => ({
        ...prev,
        [assertionId]: {
          type: 'error',
          message: `Notes must be ${MAX_REVIEW_NOTES_LENGTH} characters or fewer (${notesText.length}/${MAX_REVIEW_NOTES_LENGTH}).`,
        },
      }))
      return
    }

    const requestRunGeneration = runGenerationRef.current
    savingIdsRef.current.add(assertionId)
    setSavingIds((prev) => ({ ...prev, [assertionId]: true }))
    setRowStatusById((prev) => ({ ...prev, [assertionId]: null }))
    try {
      const result = await requestAuthed((token) =>
        upsertAssertionReviews(token, projectId, runId, [
          {
            assertion_id: assertionId,
            rubric_label: draft.rubric_label,
            notes: notesText.trim() ? notesText.trim() : null,
          },
        ]),
      )
      if (runGenerationRef.current !== requestRunGeneration) return
      setReviewsById((prev) => {
        const nextReviews = { ...prev }
        for (const review of result?.reviews || []) {
          nextReviews[review.assertion_id] = review
        }
        return nextReviews
      })
      setRowStatusById((prev) => ({
        ...prev,
        [assertionId]: { type: 'success', message: 'Review saved' },
      }))
    } catch (error) {
      if (runGenerationRef.current !== requestRunGeneration) return
      if (error instanceof ApiError && error.status === 401) return
      setRowStatusById((prev) => ({
        ...prev,
        [assertionId]: { type: 'error', message: error?.message || 'Failed to save review.' },
      }))
    } finally {
      if (runGenerationRef.current === requestRunGeneration) {
        savingIdsRef.current.delete(assertionId)
        setSavingIds((prev) => {
          const next = { ...prev }
          delete next[assertionId]
          return next
        })
      }
    }
  }

  const assertions = useMemo(() => assertionDetails?.assertions || [], [assertionDetails?.assertions])
  const summary = assertionDetails?.summary || {}
  const unavailableReason = assertionDetails?.unavailable_reason

  const totalAssertions = summary.total ?? assertions.length
  const reviewedAssertions = Object.hasOwn(summary, 'reviewed') ? summary.reviewed : null
  const isAssertionLessSuite =
    (Object.hasOwn(summary, 'total') && summary.total === 0 && assertions.length === 0) ||
    (summary.total === undefined && assertions.length === 0 && testCases.length > 0)
  const isUnreviewedSuite = reviewedAssertions !== null && reviewedAssertions <= 0
  const effectiveAssertionScore =
    typeof assertionScore === 'number' && (isAssertionLessSuite || isUnreviewedSuite)
      ? 'N/A'
      : assertionScore
  const metric = formatMetricState(effectiveAssertionScore, { isRate: true })
  const verifiedCount = summary.verified ?? assertions.filter((a) => a.status === 'VERIFIED').length
  const failedCount = summary.failed ?? assertions.filter((a) => a.status === 'FAILED').length
  const ineffectiveCount =
    summary.ineffective ?? assertions.filter((a) => a.status === 'INEFFECTIVE').length
  const uncheckedCount =
    summary.unchecked ?? assertions.filter((a) => a.status === 'UNCHECKED').length

  const evaluatedTotal = verifiedCount + failedCount + ineffectiveCount
  const passRate =
    summary.pass_rate ??
    (evaluatedTotal > 0 ? calculateAssertionPassRate(verifiedCount, evaluatedTotal) : 'N/A')
  const density =
    summary.density ??
    (testCases.length > 0 ? calculateAssertionDensity(totalAssertions, testCases.length) : 'N/A')

  // Identify assertion-less test cases
  const assertionLessCases = useMemo(() => {
    if (!testCases || testCases.length === 0) return []
    return testCases.filter((tc) => {
      if (Array.isArray(tc.assertions)) return tc.assertions.length === 0
      if (typeof tc.assertions_count === 'number') return tc.assertions_count === 0
      const matched = assertions.some((a) => a.test_case === tc.name)
      return !matched
    })
  }, [testCases, assertions])

  const assertionLessCount =
    assertionLessCases.length > 0 ? assertionLessCases.length : (summary.assertion_less_cases ?? 0)

  const isNumeric = metric.state === 'numeric' || metric.state === 'zero'

  // Filter assertions for the supporting evidence table
  const filteredAssertions = useMemo(() => {
    return assertions.filter((item) => {
      if (statusFilter !== 'all' && item.status !== statusFilter) return false
      if (typeFilter !== 'all' && normalizeAssertionType(item.type) !== typeFilter) return false
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase().trim()
        const idMatch = (item.id || '').toLowerCase().includes(q)
        const caseMatch = (item.test_case || '').toLowerCase().includes(q)
        const stmtMatch = (item.statement || '').toLowerCase().includes(q)
        const explMatch = (item.explanation || '').toLowerCase().includes(q)
        if (!idMatch && !caseMatch && !stmtMatch && !explMatch) return false
      }
      return true
    })
  }, [assertions, statusFilter, typeFilter, searchQuery])

  return (
    <div
      data-testid="assertion-quality-card"
      className="rounded-lg border border-carbon-700 bg-carbon-850 p-5 space-y-4"
    >
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-carbon-700 pb-3">
        <div className="flex items-center gap-2.5">
          <FileCheck size={18} className="text-emerald-400" />
          <h4 className="text-sm font-semibold text-zinc-100 tracking-tight">
            Assertion quality &amp; invariant checks
          </h4>
          <span
            data-testid="assertion-status-pill"
            className={`px-2 py-0.5 rounded text-xs border tabular-nums ${metric.badgeClass}`}
          >
            {metric.text}
          </span>
          {metric.state === 'zero' && (
            <span className="text-[11px] text-zinc-400 font-mono">(zero distinct from N/A)</span>
          )}
        </div>

        <button
          type="button"
          onClick={() => setShowEquationInfo((v) => !v)}
          className="inline-flex items-center gap-1 text-xs text-zinc-400 hover:text-zinc-100 transition cursor-pointer"
          title="Verify assertion metric equations and calculation semantics"
        >
          <Info size={13} />
          <span>{showEquationInfo ? 'Hide Equation' : 'Metric Equation'}</span>
        </button>
      </div>

      {/* Metric Equation Explanation Drawer */}
      {showEquationInfo && (
        <div
          data-testid="assertion-equation-drawer"
          className="rounded-lg border border-carbon-700 bg-carbon-900 p-3.5 text-xs text-zinc-200 space-y-2.5"
        >
          <div className="flex items-center gap-1.5 font-semibold text-zinc-100">
            <Info size={14} />
            <span>Assertion quality formulas &amp; sources (SRS v1.2 Appendix D)</span>
          </div>
          <div className="space-y-1.5 font-mono text-[11px] text-zinc-100">
            <div className="p-2 rounded bg-carbon-950 border border-carbon-700">
              <span className="text-emerald-400">Assertion Quality Score (%)</span> = (Meaningful
              Reviewed Assertions / Reviewed Assertions) &times; 100
            </div>
            <div className="p-2 rounded bg-carbon-950 border border-carbon-700">
              <span className="text-sky-400">Assertion Pass Rate (%)</span> = (Verified Assertions /
              Total Evaluated Assertions) &times; 100
            </div>
            <div className="p-2 rounded bg-carbon-950 border border-carbon-700">
              <span className="text-zinc-300">Assertion Density</span> = Total Assertions / Total
              Test Cases
            </div>
          </div>
          <p className="text-[11px] text-zinc-300 leading-relaxed">
            Per SRS v1.2 Appendix D, Assertion Quality equals{' '}
            <code className="px-1 py-0.5 rounded bg-carbon-950 text-zinc-100">
              Meaningful reviewed assertions / Reviewed assertions &times; 100
            </code>
            . When a test suite contains <code className="font-mono">0</code> assertions or has not been
            reviewed yet, Assertion Quality is strictly <code className="font-mono">N/A</code> (never a
            fabricated <code className="font-mono">0.0%</code>). AST assertion extraction and dynamic trace
            classifications (including{' '}
            <code className="px-1 py-0.5 rounded bg-carbon-950 text-amber-300">assert True</code> marked{' '}
            <strong>INEFFECTIVE</strong>) are preserved below as supporting evidence for review.
          </p>
        </div>
      )}

      {/* State-specific unavailable reasons / error notices */}
      {!isNumeric ? (
        <div
          data-testid="assertion-unavailable-banner"
          className="rounded-lg border border-carbon-700 bg-carbon-900 p-4 text-xs text-zinc-400 space-y-1.5"
        >
          <div className="flex items-center gap-2 text-zinc-200 font-medium">
            {metric.state === 'timeout' ? (
              <Timer size={15} className="text-amber-400 shrink-0" />
            ) : metric.state === 'failed' ? (
              <XCircle size={15} className="text-red-400 shrink-0" />
            ) : (
              <HelpCircle size={15} className="text-zinc-400 shrink-0" />
            )}
            <span>Assertion Quality Evaluation Unavailable</span>
          </div>
          <p className="text-[11px] leading-relaxed">
            {unavailableReason ||
              (metric.state === 'timeout'
                ? 'Execution exceeded the 60s sandbox hard timeout boundary before assertion verification completed. No fabricated metrics are computed.'
                : metric.state === 'failed'
                  ? 'Assertion analysis failed due to a syntax error or execution exception during AST profiling.'
                  : isAssertionLessSuite
                    ? 'Suite contains 0 assertions; per SRS v1.2 Appendix D, Assertion Quality is N/A rather than 0.0%.'
                    : isUnreviewedSuite
                      ? 'Assertions have not been reviewed yet; per SRS v1.2 Appendix D, Assertion Quality remains N/A until reviewed.'
                      : 'Assertion quality is N/A (run has 0 assertions, has not been reviewed yet, or is pending evaluation).')}
          </p>
        </div>
      ) : (
        unavailableReason && (
          <div
            data-testid="assertion-custom-reason"
            className="rounded-lg border border-amber-900/60 bg-amber-950/20 p-3 text-xs text-amber-300 flex items-start gap-2"
          >
            <AlertTriangle size={15} className="shrink-0 mt-0.5 text-amber-400" />
            <p className="text-[11px] leading-relaxed">{unavailableReason}</p>
          </div>
        )
      )}

      {/* Assertion-less Test Warning if any */}
      {assertionLessCount > 0 && (
        <div
          data-testid="assertion-less-warning"
          className="rounded-lg border border-amber-800/80 bg-amber-950/30 p-3.5 text-xs text-amber-200 space-y-1.5"
        >
          <div className="flex items-center gap-1.5 font-semibold text-amber-300">
            <AlertTriangle size={14} className="shrink-0" />
            <span>
              Assertion-less Tests Detected ({assertionLessCount} case
              {assertionLessCount > 1 ? 's' : ''})
            </span>
          </div>
          <p className="text-[11px] text-amber-200/90 leading-relaxed">
            The test suite contains test cases that execute program logic without verifying any
            output assertions. These cases yield pseudo-coverage but fail to catch regressions or
            mutants.
          </p>
          {assertionLessCases.length > 0 && (
            <div className="flex flex-wrap gap-1.5 pt-1">
              {assertionLessCases.map((tc) => (
                <button
                  key={tc.id || tc.name}
                  type="button"
                  onClick={() => onInspectCase && onInspectCase(tc.name)}
                  className="px-2 py-0.5 rounded text-[11px] font-mono bg-amber-900/60 text-amber-200 hover:bg-amber-800 border border-amber-700 transition cursor-pointer flex items-center gap-1"
                >
                  <span>{tc.name}</span>
                  <ExternalLink size={10} />
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Segmented Quality Progress Bar */}
      {isNumeric && totalAssertions > 0 && (
        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="text-slate-300 font-medium">Assertion Health Distribution</span>
            <span className="font-mono text-emerald-300 font-semibold">
              {verifiedCount} / {totalAssertions} verified ({metric.text} quality score)
            </span>
          </div>
          <div className="h-3 w-full bg-slate-950 rounded-full overflow-hidden border border-slate-800 flex">
            {verifiedCount > 0 && (
              <div
                className="bg-emerald-500 h-full transition-all duration-500"
                style={{ width: `${(verifiedCount / totalAssertions) * 100}%` }}
                title={`Verified: ${verifiedCount}`}
              />
            )}
            {ineffectiveCount > 0 && (
              <div
                className="bg-amber-500 h-full transition-all duration-500"
                style={{ width: `${(ineffectiveCount / totalAssertions) * 100}%` }}
                title={`Ineffective / Trivial: ${ineffectiveCount}`}
              />
            )}
            {failedCount > 0 && (
              <div
                className="bg-rose-500 h-full transition-all duration-500"
                style={{ width: `${(failedCount / totalAssertions) * 100}%` }}
                title={`Failed: ${failedCount}`}
              />
            )}
            {uncheckedCount > 0 && (
              <div
                className="bg-slate-700 h-full transition-all duration-500"
                style={{ width: `${(uncheckedCount / totalAssertions) * 100}%` }}
                title={`Unchecked: ${uncheckedCount}`}
              />
            )}
          </div>
          <div className="flex flex-wrap items-center gap-4 text-[11px] pt-0.5">
            <span className="inline-flex items-center gap-1 text-slate-300">
              <span className="w-2 h-2 rounded-full bg-emerald-500 inline-block" />
              <span>Verified ({verifiedCount})</span>
            </span>
            <span className="inline-flex items-center gap-1 text-slate-300">
              <span className="w-2 h-2 rounded-full bg-amber-500 inline-block" />
              <span>Ineffective ({ineffectiveCount})</span>
            </span>
            <span className="inline-flex items-center gap-1 text-slate-300">
              <span className="w-2 h-2 rounded-full bg-rose-500 inline-block" />
              <span>Failed ({failedCount})</span>
            </span>
            {uncheckedCount > 0 && (
              <span className="inline-flex items-center gap-1 text-slate-300">
                <span className="w-2 h-2 rounded-full bg-slate-700 inline-block" />
                <span>Unchecked ({uncheckedCount})</span>
              </span>
            )}
          </div>
        </div>
      )}

      {/* Breakdown Metrics Grid */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs tabular-nums">
        <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-3">
          <span className="text-zinc-400 text-[11px]">Pass / Verified Rate</span>
          <p className="font-mono text-emerald-400 font-semibold pt-0.5 tabular-nums">
            {typeof passRate === 'number' ? `${passRate.toFixed(1)}%` : passRate}
          </p>
          {summary.pass_rate_reason && <p className="mt-1 text-zinc-400">{summary.pass_rate_reason}</p>}
        </div>
        <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-3">
          <span className="text-zinc-400 text-[11px]">Assertion Density</span>
          <p className="font-mono text-sky-300 font-semibold pt-0.5 tabular-nums">
            {typeof density === 'number' ? `${density.toFixed(1)} / test` : density}
          </p>
        </div>
        <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-3">
          <span className="text-zinc-400 text-[11px]">Total Assertions</span>
          <p className="font-mono text-zinc-100 font-semibold pt-0.5 tabular-nums">
            {isNumeric || assertions.length > 0 ? `${totalAssertions} checks` : 'N/A'}
          </p>
        </div>
        <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-3">
          <span className="text-zinc-400 text-[11px]">Assertion-less Cases</span>
          <p
            className={`font-mono font-semibold pt-0.5 tabular-nums ${
              assertionLessCount > 0 ? 'text-amber-400' : 'text-zinc-300'
            }`}
          >
            {assertionLessCount}
          </p>
        </div>
      </div>

      {/* Supporting Evidence — Filterable Assertions Table */}
      <div className="space-y-3 pt-2">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <h5 className="text-xs font-semibold text-zinc-300 uppercase tracking-wider flex items-center gap-1.5">
            <span>Supporting Evidence &amp; Assertion Traces</span>
            <span className="text-zinc-500 font-mono tabular-nums">({filteredAssertions.length})</span>
          </h5>

          {/* Quick Filters */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-lg border border-carbon-700 bg-carbon-900 p-0.5 text-xs">
              {['all', 'VERIFIED', 'FAILED', 'INEFFECTIVE'].map((st) => (
                <button
                  key={st}
                  type="button"
                  onClick={() => setStatusFilter(st)}
                  className={`px-2.5 py-1 rounded text-[11px] font-medium transition cursor-pointer ${
                    statusFilter === st
                      ? 'bg-zinc-100 text-zinc-950'
                      : 'text-zinc-400 hover:text-zinc-100'
                  }`}
                >
                  {st === 'all'
                    ? 'All Statuses'
                    : ASSERTION_STATUS_DEFINITIONS[st]?.label || st}
                </button>
              ))}
            </div>

            <select
              aria-label="Filter assertions by type"
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
              className="rounded-lg border border-carbon-600 bg-carbon-900 px-2.5 py-1 text-xs text-zinc-200 focus:outline-none focus:border-zinc-400 cursor-pointer"
            >
              <option value="all">All Types</option>
              {Object.entries(ALL_ASSERTION_TYPES).map(([k, v]) => (
                <option key={k} value={k}>
                  {v.name}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* Review Load Status / Error */}
        {canReview && reviewsLoading && (
          <p data-testid="assertion-reviews-loading" className="text-xs text-slate-400">
            Loading assertion reviews…
          </p>
        )}
        {canReview && reviewsError && (
          <div
            data-testid="assertion-reviews-error"
            role="alert"
            className="rounded-lg border border-rose-800/70 bg-rose-950/40 px-3 py-2 text-xs text-rose-200"
          >
            {reviewsError}
          </div>
        )}

        {/* Search Bar */}
        <div className="relative">
          <Search size={14} className="absolute left-3 top-2.5 text-zinc-500" />
          <input
            type="text"
            placeholder="Search assertions by statement, test case, explanation, or ID..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full rounded-lg border border-carbon-600 bg-carbon-950 pl-9 pr-8 py-2 text-xs text-zinc-100 placeholder-zinc-500 focus:outline-none focus:border-zinc-400"
          />
          {searchQuery && (
            <button
              type="button"
              onClick={() => setSearchQuery('')}
              className="absolute right-2.5 top-2.5 text-zinc-400 hover:text-white"
            >
              <X size={14} />
            </button>
          )}
        </div>

        {/* Assertions Table */}
        {filteredAssertions.length === 0 ? (
          <div className="p-4 rounded-lg border border-carbon-700 bg-carbon-900 text-center text-xs text-zinc-500 italic font-sans">
            {assertions.length === 0
              ? 'No assertion records available for this execution.'
              : 'No assertions match the active filters or search query.'}
          </div>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-carbon-700 bg-carbon-900">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="border-b border-carbon-700 bg-carbon-950 text-zinc-400">
                  <th className="py-2.5 px-3 font-medium">ID & Test Case</th>
                  <th className="py-2.5 px-3 font-medium">Assertion Expression</th>
                  <th className="py-2.5 px-3 font-medium">Type</th>
                  <th className="py-2.5 px-3 font-medium">Strength</th>
                  <th className="py-2.5 px-3 font-medium">Status</th>
                  <th className="py-2.5 px-3 font-medium">Location</th>
                  {canReview && <th className="py-2.5 px-3 font-medium">Review</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60 font-mono">
                {filteredAssertions.map((ast, index) => {
                  const statusMeta =
                    ASSERTION_STATUS_DEFINITIONS[ast.status] || ASSERTION_STATUS_DEFINITIONS.UNCHECKED
                  const normalizedType = normalizeAssertionType(ast.type)
                  const typeMeta = ALL_ASSERTION_TYPES[normalizedType] || { name: ast.type || 'Generic' }
                  const draft = canReview && ast.id ? getDraft(ast.id) : null
                  const rowStatus = ast.id ? rowStatusById[ast.id] : null
                  const isRowSaving = Boolean(ast.id && savingIds[ast.id])
                  const notesTooLong = Boolean(draft && draft.notes.length > MAX_REVIEW_NOTES_LENGTH)
                  return (
                    <tr key={ast.id || `${ast.test_case}-${ast.line}-${index}`} className="hover:bg-slate-900/60 transition">
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        <div className="flex flex-col">
                          <span className="text-slate-400 text-[10px]">{ast.id || 'AST'}</span>
                          {onInspectCase ? (
                            <button
                              type="button"
                              onClick={() => onInspectCase(ast.test_case)}
                              className="text-left text-emerald-400 hover:text-emerald-300 hover:underline font-semibold flex items-center gap-1 cursor-pointer"
                              title={`Inspect ${ast.test_case}`}
                            >
                              <span>{ast.test_case}</span>
                              <ExternalLink size={10} className="shrink-0" />
                            </button>
                          ) : (
                            <span className="text-white font-medium">{ast.test_case}</span>
                          )}
                        </div>
                      </td>
                      <td className="py-2.5 px-3 max-w-xs sm:max-w-md">
                        <div className="space-y-0.5">
                          <div className="p-1 rounded bg-slate-900 border border-slate-800 text-slate-200 text-[11px] overflow-x-auto">
                            <code>{ast.statement}</code>
                          </div>
                          {ast.explanation && (
                            <p className="text-[10px] text-slate-400 font-sans truncate" title={ast.explanation}>
                              {ast.explanation}
                            </p>
                          )}
                        </div>
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap font-sans">
                        <span
                          className="px-2 py-0.5 rounded text-[10px] bg-slate-900 text-slate-300 border border-slate-800 font-mono"
                          title={typeMeta.description}
                        >
                          {typeMeta.name}
                        </span>
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap font-sans">
                        <span
                          className={`px-1.5 py-0.5 rounded text-[10px] font-semibold ${
                            ast.strength === 'HIGH'
                              ? 'bg-emerald-950/60 text-emerald-300 border border-emerald-800'
                              : ast.strength === 'MEDIUM'
                                ? 'bg-cyan-950/60 text-cyan-300 border border-cyan-800'
                                : 'bg-amber-950/60 text-amber-300 border border-amber-800'
                          }`}
                        >
                          {ast.strength || 'MEDIUM'}
                        </span>
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap font-sans">
                        <span
                          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] border ${statusMeta.badgeClass}`}
                        >
                          <span className={`w-1.5 h-1.5 rounded-full ${statusMeta.dotClass}`} />
                          <span>{statusMeta.label}</span>
                        </span>
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap text-slate-400 text-[11px]">
                        L{ast.line || '?'}
                      </td>
                      {canReview && (
                        <td className="py-2.5 px-3 font-sans min-w-[220px]">
                          {ast.id ? (
                            <div className="space-y-1.5">
                              <div className="flex items-center gap-1.5">
                                <select
                                  aria-label={`Rubric for ${ast.id}`}
                                  data-testid={`review-rubric-${ast.id}`}
                                  value={draft.rubric_label}
                                  onChange={(e) => updateDraft(ast.id, { rubric_label: e.target.value })}
                                  disabled={isRowSaving}
                                  className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-200 focus:border-emerald-500 focus:outline-none"
                                >
                                  <option value="">Select rubric…</option>
                                  {RUBRIC_LABELS.map((label) => (
                                    <option key={label} value={label}>
                                      {label}
                                    </option>
                                  ))}
                                </select>
                                <button
                                  type="button"
                                  data-testid={`save-review-btn-${ast.id}`}
                                  onClick={() => void handleSaveReview(ast.id)}
                                  disabled={isRowSaving || !draft.rubric_label}
                                  className="px-2 py-1 rounded bg-emerald-700 text-[11px] font-medium text-white hover:bg-emerald-600 disabled:opacity-50 cursor-pointer"
                                >
                                  {isRowSaving ? 'Saving…' : 'Save'}
                                </button>
                              </div>
                              <input
                                type="text"
                                aria-label={`Review notes for ${ast.id}`}
                                data-testid={`review-notes-${ast.id}`}
                                value={draft.notes}
                                onChange={(e) => updateDraft(ast.id, { notes: e.target.value })}
                                placeholder="Reviewer notes (max 4000 chars)"
                                disabled={isRowSaving}
                                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-200 placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                              />
                              {notesTooLong && (
                                <p
                                  data-testid={`review-notes-limit-error-${ast.id}`}
                                  className="text-[10px] text-rose-300"
                                >
                                  Notes must be {MAX_REVIEW_NOTES_LENGTH} characters or fewer ({draft.notes.length}/{MAX_REVIEW_NOTES_LENGTH}).
                                </p>
                              )}
                              {rowStatus && (
                                <p
                                  data-testid={`review-status-${ast.id}`}
                                  className={`text-[10px] flex items-center gap-1 ${
                                    rowStatus.type === 'success' ? 'text-emerald-300' : 'text-rose-300'
                                  }`}
                                >
                                  {rowStatus.type === 'success' && <CheckCircle2 size={10} />}
                                  <span>{rowStatus.message}</span>
                                </p>
                              )}
                            </div>
                          ) : (
                            <span className="text-[10px] text-slate-500">Unavailable</span>
                          )}
                        </td>
                      )}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
