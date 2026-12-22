import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertCircle, ShieldAlert, ShieldCheck } from 'lucide-react'
import { Link, useOutletContext, useParams } from 'react-router-dom'
import { ListSkeleton } from '../../components/common/ListSkeleton'
import { ProjectPageHeader } from '../../components/projects/ProjectPageHeader'
import {
  ApiError,
  computeSnapshotGenerationSuccess,
  evaluateRun,
  getGenerationProgress,
  getRunEvaluation,
  withSessionRefresh,
} from '../../services/api'
import { EvaluationDetail } from './EvaluationDetail'
import { METRIC_COLUMNS, countStates, indexMetrics, runEligibility } from './evaluation-metrics'
import { MetricStateBadge } from './MetricStateBadge'
import { MetricStateLegend } from './MetricStateLegend'

export const EVALUATION_PAGE_SIZE = 10

const buttonClass = 'inline-flex min-h-8 items-center justify-center gap-1.5 rounded-md px-2.5 text-xs font-medium focus-visible:outline-2 focus-visible:outline-[#e4e4e7] disabled:opacity-50'
const evaluationKey = (projectId, runId) => ['private', 'evaluations', projectId, 'run', runId]

/** User-facing message chosen by status + code (never by message text). */
export function evaluationErrorMessage(error) {
  if (!(error instanceof ApiError)) return 'Could not load evaluations. Check your connection and try again.'
  if (error.status === 401) return 'Your session expired. Sign in again to see evaluations.'
  if (error.status === 404) return 'This project or run was not found, or you do not have access to it.'
  if (error.status === 422) return 'The evaluation request was not valid for this run.'
  if (error.status === 409) return 'The run changed while it was being evaluated. Refresh and try again.'
  if (error.status === 429) return 'Too many requests. Wait a moment and try again.'
  return 'The evaluation service is not available right now. Try again later.'
}

const DYNAMIC_METRICS = new Set([
  'pytest_collection',
  'runtime_pass_rate',
  'line_coverage',
  'branch_coverage',
  'mutation_score',
  'execution_duration',
])

function SandboxNotice({ hasLiveRuntimeEvidence = false }) {
  if (hasLiveRuntimeEvidence) {
    return (
      <div role="note" className="flex items-start gap-3 rounded-lg border border-emerald-800/70 bg-emerald-950/25 p-4 text-xs text-emerald-100">
        <ShieldCheck size={17} aria-hidden="true" className="mt-0.5 shrink-0 text-emerald-300" />
        <div className="space-y-1">
          <p className="font-medium text-emerald-200">Verified sandbox runtime measurements available.</p>
          <p className="leading-relaxed text-emerald-100/80">
            Runs executed through the isolated Docker sandbox report verified pytest collection, runtime pass rate,
            statement and branch coverage, AST mutation score, and execution duration alongside static validity and
            human-reviewed assertion quality. Runs without a completed sandbox execution continue to show N/A.
          </p>
        </div>
      </div>
    )
  }
  return (
    <div role="note" className="flex items-start gap-3 rounded-lg border border-amber-800 bg-amber-950/30 p-4 text-xs text-amber-100">
      <ShieldAlert size={17} aria-hidden="true" className="mt-0.5 shrink-0 text-amber-300" />
      <div className="space-y-1">
        <p className="font-medium text-amber-200">Coverage and mutation score need test execution, which is disabled.</p>
        <p className="leading-relaxed text-amber-100/80">
          Pytest collection, runtime pass rate, statement coverage, branch coverage, mutation score and execution duration
          can only be measured by running the generated tests. Running untrusted Python code stays disabled until the
          sandbox security review passes, so runtime metrics remain N/A. Structural validity, syntax validity and
          reviewed assertion quality come from static inspection without executing untrusted code.
        </p>
      </div>
    </div>
  )
}

function EvaluationSummary({ runs, pageEvaluations }) {
  const finished = runs.filter((run) => run.status === 'COMPLETED').length
  const counts = countStates(pageEvaluations)
  const tiles = [
    ['Generation runs', runs.length],
    ['Finished runs (eligible)', finished],
    ['Evaluated on this page', pageEvaluations.length],
  ]
  const states = [
    ['Measured', counts.numeric],
    ['Measured zero', counts.zero],
    ['N/A', counts.na],
    ['FAILED', counts.failed],
    ['TIMEOUT', counts.timeout],
  ]
  return (
    <section aria-labelledby="evaluation-summary-title" data-tour="evaluations-summary" className="space-y-3 tabular-nums">
      <h2 id="evaluation-summary-title" className="sr-only">Evaluation summary</h2>
      <dl className="grid gap-3 sm:grid-cols-3">
        {tiles.map(([label, value]) => (
          <div key={label} className="rounded-lg border border-carbon-700 bg-carbon-850 p-4">
            <dt className="text-xs text-zinc-400">{label}</dt>
            <dd className="pt-1 font-mono text-2xl font-semibold text-zinc-100 tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      {pageEvaluations.length > 0 && (
        <dl aria-label="Metric states on this page" className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-zinc-400 tabular-nums">
          {states.map(([label, value]) => (
            <div key={label} className="flex gap-1"><dt>{label}:</dt><dd className="font-mono text-zinc-200 tabular-nums">{value}</dd></div>
          ))}
        </dl>
      )}
    </section>
  )
}

function SnapshotGenerationSuccess({ snapshotIds, projectId, requestAuthed }) {
  const [results, setResults] = useState({})
  const [busy, setBusy] = useState(null)

  async function compute(snapshotId) {
    setBusy(snapshotId)
    try {
      const data = await requestAuthed((token) => computeSnapshotGenerationSuccess(token, projectId, snapshotId))
      setResults((current) => ({ ...current, [snapshotId]: { data } }))
    } catch (error) {
      setResults((current) => ({ ...current, [snapshotId]: { error: evaluationErrorMessage(error) } }))
    } finally {
      setBusy(null)
    }
  }

  if (!snapshotIds.length) return null
  return (
    <section aria-labelledby="generation-success-title" className="space-y-3 rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5">
      <div>
        <h2 id="generation-success-title" className="text-sm font-semibold text-zinc-100">Generation success rate by snapshot</h2>
        <p className="mt-1 text-xs text-zinc-400">
          Dispatched runs yielding at least one valid artifact divided by dispatched runs (SRS v1.2 Appendix D, FR-EVL-005).
        </p>
      </div>
      <ul className="divide-y divide-carbon-700">
        {snapshotIds.map((snapshotId) => {
          const result = results[snapshotId]
          const dispatchedCount = result?.data?.dispatched_runs ?? result?.data?.total_planned_runs
          const denominatorLabel = result?.data?.dispatched_runs !== undefined ? 'dispatched' : 'planned'
          return (
            <li key={snapshotId} className="flex flex-wrap items-center justify-between gap-3 py-2.5 text-sm">
              <span className="font-mono text-xs text-zinc-300 [overflow-wrap:anywhere]">Snapshot {snapshotId}</span>
              <span className="flex flex-wrap items-center gap-3 tabular-nums" aria-live="polite">
                {result?.data && (
                  <>
                    <MetricStateBadge record={result.data.metric} label="Generation success rate" metricName="generation_success_rate" showReason />
                    <span className="font-mono text-xs text-zinc-400 tabular-nums">
                      {result.data.valid_runs} valid of {dispatchedCount} {denominatorLabel} ({result.data.evaluated_runs} evaluated)
                    </span>
                  </>
                )}
                {result?.error && <span role="alert" className="text-xs text-red-300">{result.error}</span>}
                <button type="button" onClick={() => compute(snapshotId)} disabled={busy !== null}
                  className={buttonClass + ' cursor-pointer border border-carbon-600 bg-carbon-800 text-zinc-200 hover:bg-carbon-700 hover:text-white'}>
                  {busy === snapshotId ? 'Computing…' : 'Compute'}
                </button>
              </span>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function RunsTable({ runs, evaluationQueries, selectedId, onSelect, onEvaluate, evaluatingIds }) {
  return (
    <div data-tour="evaluations-table" className="overflow-x-auto rounded-lg border border-carbon-700 bg-carbon-850">
      <table className="w-full min-w-[92rem] text-left text-xs">
        <caption className="sr-only">Per-run evaluation metrics (10 SRS v1.2 Appendix D metrics)</caption>
        <thead className="border-b border-carbon-700 bg-carbon-900 text-xs text-zinc-400">
          <tr>
            <th scope="col" className="px-3.5 py-2.5 font-medium">Run</th>
            <th scope="col" className="px-3.5 py-2.5 font-medium">Eligibility</th>
            {METRIC_COLUMNS.map(({ name, label, short }) => (
              <th key={name} scope="col" className="px-3 py-2.5 font-medium whitespace-nowrap"><span title={short}>{label}</span></th>
            ))}
            <th scope="col" className="px-3.5 py-2.5 font-medium"><span className="sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody className="divide-y divide-carbon-700">
          {runs.map((run, index) => {
            const query = evaluationQueries[index]
            const eligibility = runEligibility(run.status)
            const metrics = indexMetrics(query?.data)
            const evaluated = Boolean(query?.data)
            return (
              <tr key={run.id} data-run-id={run.id} className={selectedId === run.id ? 'bg-carbon-800' : 'hover:bg-carbon-800/50'}>
                <th scope="row" className="px-3.5 py-2.5 align-top font-normal">
                  <span className="block font-mono font-medium text-zinc-100">{run.function_name}</span>
                  <span className="block text-[11px] text-zinc-400">{run.strategy} · {run.model} · repeat <span className="tabular-nums">{run.repeat}</span></span>
                </th>
                <td className="px-3.5 py-2.5 align-top text-xs">
                  <span className={eligibility.eligible ? 'font-medium text-emerald-300' : 'text-zinc-300'}>{eligibility.text}</span>
                  <span className="block text-[11px] text-zinc-500">{eligibility.detail}</span>
                </td>
                {query?.isPending && <td colSpan={METRIC_COLUMNS.length} className="px-3.5 py-2.5 text-xs text-zinc-400" role="status">Loading evaluation…</td>}
                {query?.isError && <td colSpan={METRIC_COLUMNS.length} className="px-3.5 py-2.5 text-xs text-red-300">{evaluationErrorMessage(query.error)}</td>}
                {query?.isSuccess && !evaluated && (
                  <td colSpan={METRIC_COLUMNS.length} className="px-3.5 py-2.5 text-xs text-zinc-400">Not evaluated yet. No metric values exist for this run.</td>
                )}
                {evaluated && METRIC_COLUMNS.map(({ name, label }) => (
                  <td key={name} className="px-3 py-2.5 align-top tabular-nums">
                    <MetricStateBadge record={metrics[name]} label={label} metricName={name} />
                  </td>
                ))}
                <td className="whitespace-nowrap px-3.5 py-2.5 align-top">
                  {evaluated ? (
                    <button type="button" onClick={() => onSelect(run.id)} aria-expanded={selectedId === run.id}
                      aria-label={`${selectedId === run.id ? 'Hide' : 'View'} evaluation details for ${run.function_name} ${run.strategy} repeat ${run.repeat}`}
                      className={buttonClass + ' cursor-pointer border border-carbon-600 bg-carbon-800 text-zinc-200 hover:bg-carbon-700 hover:text-white'}>
                      {selectedId === run.id ? 'Hide details' : 'View details'}
                    </button>
                  ) : query?.isSuccess && (
                    <button type="button" onClick={() => onEvaluate(run)} disabled={evaluatingIds.has(run.id)}
                      aria-label={`Evaluate run ${run.function_name} ${run.strategy} repeat ${run.repeat}`}
                      className={buttonClass + ' cursor-pointer bg-zinc-100 text-zinc-950 hover:bg-white'}>
                      {evaluatingIds.has(run.id) ? 'Evaluating…' : 'Evaluate'}
                    </button>
                  )}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function EvaluationsDashboard({ projectId, session, onExpire, onRefresh }) {
  const queryClient = useQueryClient()
  const [page, setPage] = useState(0)
  const [selectedId, setSelectedId] = useState(null)
  const [evaluatingIds, setEvaluatingIds] = useState(() => new Set())
  const [pendingReevals, setPendingReevals] = useState({})
  const [feedback, setFeedback] = useState(null)
  const [expired, setExpired] = useState(false)
  const evaluating = useRef(new Map())
  const pageController = useRef(null)
  const sessionRef = useRef(session)
  const onRefreshRef = useRef(onRefresh)
  const onExpireRef = useRef(onExpire)
  const refreshInFlightRef = useRef(null)
  const expiredSessionRef = useRef(null)
  const hasExpiredRef = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    pageController.current = controller
    return () => controller.abort()
  }, [])

  useEffect(() => {
    sessionRef.current = session
    onRefreshRef.current = onRefresh
    onExpireRef.current = onExpire
  }, [session, onRefresh, onExpire])

  useEffect(() => {
    if (session?.accessToken && expiredSessionRef.current !== session) {
      setExpired(false)
      expiredSessionRef.current = null
      hasExpiredRef.current = false
    }
  }, [session])

  const enabled = Boolean(projectId && session?.accessToken) && !expired

  const requestAuthed = useCallback(async (call, signal) => {
    const currentSession = sessionRef.current
    let attemptedSession = currentSession
    const callWithToken = (token) => {
      signal?.throwIfAborted?.()
      return call(token)
    }
    const refreshHandler = onRefreshRef.current
    const refreshSession = refreshHandler && (async (staleSession) => {
      if (signal?.aborted || !staleSession?.accessToken || hasExpiredRef.current || expiredSessionRef.current) return null
      if (sessionRef.current && sessionRef.current !== staleSession && sessionRef.current.accessToken) {
        attemptedSession = sessionRef.current
        return sessionRef.current
      }
      if (!refreshInFlightRef.current) {
        const inFlight = Promise.resolve(refreshHandler(staleSession)).finally(() => {
          Promise.resolve().then(() => {
            if (refreshInFlightRef.current === inFlight) {
              refreshInFlightRef.current = null
            }
          })
        })
        refreshInFlightRef.current = inFlight
      }
      const refreshed = await refreshInFlightRef.current
      if (refreshed?.accessToken) {
        sessionRef.current = refreshed
        attemptedSession = refreshed
      }
      return refreshed
    })
    try {
      return await withSessionRefresh(currentSession, refreshSession, callWithToken)
    } catch (error) {
      if (!signal?.aborted && error instanceof ApiError && error.status === 401) {
        setExpired(true)
        if (!hasExpiredRef.current && expiredSessionRef.current !== attemptedSession) {
          hasExpiredRef.current = true
          expiredSessionRef.current = attemptedSession
          onExpireRef.current?.(attemptedSession)
        }
      }
      throw error
    }
  }, [])

  const runsQuery = useQuery({
    queryKey: ['private', 'evaluations', projectId, 'runs'],
    queryFn: ({ signal }) => requestAuthed((token) => getGenerationProgress(token, projectId, signal), signal),
    enabled,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })
  const runs = runsQuery.data?.runs ?? []
  const pageCount = Math.max(1, Math.ceil(runs.length / EVALUATION_PAGE_SIZE))
  const currentPage = Math.min(page, pageCount - 1)
  const pageRuns = runs.slice(currentPage * EVALUATION_PAGE_SIZE, (currentPage + 1) * EVALUATION_PAGE_SIZE)

  const evaluationQueries = useQueries({
    queries: pageRuns.map((run) => ({
      queryKey: evaluationKey(projectId, run.id),
      queryFn: async ({ signal }) => {
        try {
          return await requestAuthed((token) => getRunEvaluation(token, projectId, run.id, signal), signal)
        } catch (error) {
          // 404 on an owned run means "not evaluated yet": shown as such, never as 0.
          if (error instanceof ApiError && error.status === 404) return null
          throw error
        }
      },
      enabled,
      retry: false,
      gcTime: 0,
      refetchOnWindowFocus: !expired,
      refetchOnReconnect: !expired,
    })),
  })
  const pageEvaluations = evaluationQueries.map((query) => query.data).filter(Boolean)
  const snapshotIds = [...new Set(runs.map((run) => run.snapshot_id).filter(Boolean))]
  const selectedIndex = pageRuns.findIndex((run) => run.id === selectedId)
  const selectedEvaluation = selectedIndex >= 0 ? evaluationQueries[selectedIndex]?.data : null
  const selectedScopeKey = selectedEvaluation?.execution_id ?? 'run'
  const selectedPendingScopes = pendingReevals[selectedId]
  const pendingReeval = selectedPendingScopes?.[selectedScopeKey] ?? Object.values(selectedPendingScopes ?? {})[0]

  // Table evaluations and the whole review PUT → POST cycle share one owner per run.
  function acquireEvaluation(runId, signal) {
    const owners = evaluating.current
    if (signal.aborted || owners.has(runId)) return null
    function release() {
      if (owners.get(runId) !== release) return
      signal.removeEventListener('abort', release)
      owners.delete(runId)
      setEvaluatingIds(new Set(owners.keys()))
    }
    owners.set(runId, release)
    signal.addEventListener('abort', release, { once: true })
    setEvaluatingIds(new Set(owners.keys()))
    return release
  }

  async function evaluateAndCache(runId, executionId, signal) {
    const scopeKey = executionId ?? 'run'
    const payload = executionId ? { execution_id: executionId } : undefined
    const data = await requestAuthed((token) => evaluateRun(token, projectId, runId, payload, signal), signal)
    if (signal.aborted) return
    const queryKey = evaluationKey(projectId, runId)
    // An older background GET must not replace the freshly evaluated metrics.
    await queryClient.cancelQueries({ queryKey, exact: true })
    if (signal.aborted) return
    queryClient.setQueryData(queryKey, data)
    setPendingReevals((current) => {
      const scopes = current[runId]
      if (!scopes?.[scopeKey]) return current
      const nextScopes = { ...scopes }
      delete nextScopes[scopeKey]
      const next = { ...current }
      if (Object.keys(nextScopes).length) next[runId] = nextScopes
      else delete next[runId]
      return next
    })
  }

  async function reevaluateReview(runId, executionId, signal) {
    const scopeKey = executionId ?? 'run'
    try {
      await evaluateAndCache(runId, executionId, signal)
    } catch {
      if (signal.aborted) return
      setPendingReevals((current) => ({
        ...current,
        [runId]: {
          ...current[runId],
          [scopeKey]: { executionId, message: 'Review saved, but re-evaluation failed. The score may be out of date.' },
        },
      }))
    }
  }

  async function evaluate(run) {
    const { signal } = pageController.current
    const release = acquireEvaluation(run.id, signal)
    if (!release) return
    const runIndex = pageRuns.findIndex((item) => item.id === run.id)
    const executionId = (runIndex >= 0 ? evaluationQueries[runIndex]?.data?.execution_id : null)
      ?? run.latest_execution_id
      ?? null
    setFeedback(null)
    try {
      await evaluateAndCache(run.id, executionId, signal)
      if (signal.aborted) return
      setFeedback({ message: `Run ${run.function_name} (${run.strategy}, repeat ${run.repeat}) evaluated.` })
    } catch (error) {
      if (!signal.aborted) setFeedback({ error: true, message: evaluationErrorMessage(error) })
    } finally {
      release()
    }
  }

  function changePage(next) {
    setPage(next)
    setSelectedId(null)
  }

  return (
    <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-8">
      <ProjectPageHeader projectId={projectId} title="Evaluations"
        description="Per-run quality metrics across all 10 SRS v1.2 Appendix D indicators with state, reason and tool provenance." />
      <SandboxNotice
        hasLiveRuntimeEvidence={pageEvaluations.some((ev) =>
          (ev?.metric_records || []).some(
            (m) => DYNAMIC_METRICS.has(m.metric_name) && m.state === 'MEASURED',
          ),
        )}
      />
      <MetricStateLegend />

      {runsQuery.isPending && <ListSkeleton label="Loading evaluations…" columns={6} className="rounded-lg border border-carbon-700 bg-carbon-850" />}
      {runsQuery.isError && (
        <p role="alert" className="flex items-start gap-2 rounded-lg border border-red-800 bg-red-950/40 p-3 text-sm text-red-200">
          <AlertCircle size={17} aria-hidden="true" className="mt-0.5 shrink-0" />
          {evaluationErrorMessage(runsQuery.error)}
        </p>
      )}
      {runsQuery.isSuccess && runs.length === 0 && (
        <div className="rounded-lg border border-dashed border-carbon-600 bg-carbon-850 p-6 text-sm text-zinc-300">
          <p className="font-medium text-zinc-100">No generation runs yet.</p>
          <p className="mt-1 text-zinc-400">Evaluations are computed for generated test suites. Start a generation first.</p>
          <Link to={`/projects/${encodeURIComponent(projectId)}/generation`} className="mt-3 inline-flex min-h-9 items-center rounded-md bg-zinc-100 px-3 text-xs font-medium text-zinc-950 hover:bg-white">
            Go to generation
          </Link>
        </div>
      )}
      {runsQuery.isSuccess && runs.length > 0 && (
        <>
          <EvaluationSummary runs={runs} pageEvaluations={pageEvaluations} />
          <p aria-live="polite" role={feedback?.error ? 'alert' : 'status'}
            className={`text-sm ${feedback?.error ? 'text-red-300' : 'text-emerald-300'}`}>{feedback?.message ?? ''}</p>
          <RunsTable runs={pageRuns} evaluationQueries={evaluationQueries} selectedId={selectedId}
            onSelect={(id) => setSelectedId((current) => (current === id ? null : id))}
            onEvaluate={evaluate} evaluatingIds={evaluatingIds} />
          {pageCount > 1 && (
            <nav aria-label="Evaluation pages" className="flex items-center justify-between gap-3 text-xs text-zinc-300 tabular-nums">
              <button type="button" onClick={() => changePage(currentPage - 1)} disabled={currentPage === 0}
                className={buttonClass + ' cursor-pointer border border-carbon-600 bg-carbon-800 hover:bg-carbon-700'}>Previous</button>
              <span className="font-mono">Page {currentPage + 1} of {pageCount}</span>
              <button type="button" onClick={() => changePage(currentPage + 1)} disabled={currentPage >= pageCount - 1}
                className={buttonClass + ' cursor-pointer border border-carbon-600 bg-carbon-800 hover:bg-carbon-700'}>Next</button>
            </nav>
          )}
          {selectedEvaluation && (
            <EvaluationDetail key={selectedId} run={pageRuns[selectedIndex]} evaluation={selectedEvaluation}
              projectId={projectId} requestAuthed={requestAuthed}
              evaluationLock={{
                busy: evaluatingIds.has(selectedId),
                // Bind to the page signal so closing Details mid-POST keeps the lock until POST settles.
                acquire: () => acquireEvaluation(selectedId, pageController.current.signal),
              }}
              onReviewSaved={() => reevaluateReview(selectedId, selectedEvaluation.execution_id ?? null, pageController.current.signal)}
              pendingReeval={pendingReeval && {
                message: pendingReeval.message,
                onRetry: () => reevaluateReview(selectedId, pendingReeval.executionId, pageController.current.signal),
              }} />
          )}
          <SnapshotGenerationSuccess snapshotIds={snapshotIds} projectId={projectId} requestAuthed={requestAuthed} />
        </>
      )}
    </section>
  )
}

export function EvaluationsPage({ session, onExpire, onRefresh, ...rest }) {
  const { projectId } = useParams()
  const auth = useOutletContext()
  return (
    <EvaluationsDashboard
      key={projectId}
      projectId={projectId}
      session={session ?? auth?.session}
      onExpire={onExpire ?? auth?.onExpire}
      onRefresh={onRefresh ?? auth?.onRefresh}
      {...rest}
    />
  )
}
