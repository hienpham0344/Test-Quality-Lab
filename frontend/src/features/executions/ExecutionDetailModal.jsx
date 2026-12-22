import { summarizeCases } from './case-evidence'
import { OracleSummary } from '../evaluations/OracleProvenancePanel'
import { Modal } from '../../components/common/Modal'
import { useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertOctagon,
  AlertTriangle,
  Ban,
  CheckCircle2,
  Cpu,
  Dna,
  Eye,
  FileCode,
  HardDrive,
  Info,
  Layers,
  Network,
  RefreshCw,
  Search,
  ShieldCheck,
  Terminal,
  Timer,
  X,
  Slash,
} from 'lucide-react'
import {
  ApiError,
  getRunEvaluation,
  indexMetricsByCanonicalName,
  withSessionRefresh,
} from '../../services/api'
import { ExecutionStatusBadge } from './ExecutionStatusBadge'
import { ExecutionMetricBadge } from './ExecutionMetricBadge'
import { SafeLogViewer } from './SafeLogViewer'
import { TestCaseDetailModal } from './TestCaseDetailModal'
import { QualityEvaluationView } from './QualityEvaluationView'
import { formatDuration, isCancellable } from './execution-status'
import { BlockedRunNotice, RunErrorNotice } from './ExecutionCard'
import { formatDate } from '../../lib/format-date'

function isActiveExecutionStatus(status) {
  return isCancellable(status) || status === 'CANCELLING'
}

function metricRecordToDisplay(record) {
  if (!record) return 'N/A'
  if (record.state === 'MEASURED') {
    return typeof record.numeric_value === 'number' && Number.isFinite(record.numeric_value)
      ? record.numeric_value
      : 'N/A'
  }
  if (record.state === 'FAILED') return 'FAILED'
  if (record.state === 'TIMEOUT') return 'TIMEOUT'
  return 'N/A'
}

function mapEvaluationToMetrics(evaluation, snapshotSuccess) {
  const byName = indexMetricsByCanonicalName(evaluation?.metric_records || [])
  const syntaxValidity = metricRecordToDisplay(byName.syntax_validity)
  return {
    structural_validity: metricRecordToDisplay(byName.structural_validity),
    syntax_validity: syntaxValidity,
    // Preserve numeric zero (0.0% MEASURED) distinctly from FAILED!
    validity: syntaxValidity,
    pytest_collection: metricRecordToDisplay(byName.pytest_collection),
    runtime_pass_rate: metricRecordToDisplay(byName.runtime_pass_rate),
    coverage: metricRecordToDisplay(byName.line_coverage),
    line_coverage: metricRecordToDisplay(byName.line_coverage),
    branch_coverage: metricRecordToDisplay(byName.branch_coverage),
    mutation_score: metricRecordToDisplay(byName.mutation_score),
    assertion_score: metricRecordToDisplay(byName.assertion_quality),
    assertion_quality: metricRecordToDisplay(byName.assertion_quality),
    execution_duration: metricRecordToDisplay(byName.execution_duration),
    generation_success_rate: byName.generation_success_rate
      ? metricRecordToDisplay(byName.generation_success_rate)
      : snapshotSuccess ?? 'N/A',
  }
}

function detailErrorMessage(error) {
  if (error instanceof ApiError && error.status === 404) {
    return 'This run was not found, or you no longer have access to it.'
  }
  if (error instanceof ApiError && error.status >= 500) {
    return 'The server could not load the run details. Try again later.'
  }
  return error?.message || 'Could not load the full run details (test cases and logs).'
}

/**
 * `detailStatus` describes the GET /executions/{id} request made by the caller: 'loading' | 'error' | 'success'.
 * While it loads, or if it fails, the summary from the list is shown and cases/logs may be empty.
 */
export function ExecutionDetailModal({
  execution,
  projectId,
  session,
  onRefresh,
  onExpire,
  detailLoading = false,
  detailStatus = 'success',
  detailError = null,
  onRetryDetail,
  siblingExecutionCount = 1,
  onClose,
  onCancelClick,
  cancelLabel = 'Cancel Run',
}) {
  const [activeTab, setActiveTab] = useState('all') // 'all' | 'quality' | 'cases' | 'logs'
  const [testCaseFilter, setTestCaseFilter] = useState('all') // 'all' | 'PASSED' | 'FAILED' | 'TIMEOUT'
  const [testCaseSearch, setTestCaseSearch] = useState('')
  const [selectedTestCase, setSelectedTestCase] = useState(null)
  const [logCaseFilter, setLogCaseFilter] = useState(null)
  const [retryCount, setRetryCount] = useState(0)
  const [evalState, setEvalState] = useState({ status: 'idle', data: null, error: null })

  const hasAccessToken = Boolean(session?.accessToken)
  const effectiveProjectId = projectId || execution?.project_id
  const isExecutionScopedTarget = Boolean(
    execution?.id &&
    execution?.generation_run_id &&
    execution.id !== execution.generation_run_id,
  )
  const shouldFetchEvaluation = Boolean(
    execution?.generation_run_id && hasAccessToken && effectiveProjectId,
  )

  const sessionRef = useRef(session)
  const onRefreshRef = useRef(onRefresh)
  const onExpireRef = useRef(onExpire)
  const refreshInFlightRef = useRef(null)
  const expiredSessionRef = useRef(null)
  const hasExpiredRef = useRef(false)
  const prevExecutionRef = useRef({
    id: execution?.id ?? execution?.generation_run_id ?? null,
    status: execution?.status ?? null,
  })

  useEffect(() => {
    sessionRef.current = session
    onRefreshRef.current = onRefresh
    onExpireRef.current = onExpire
  })

  useEffect(() => {
    const expiredToken = expiredSessionRef.current?.accessToken
    if (session?.accessToken && session.accessToken !== expiredToken) {
      expiredSessionRef.current = null
      hasExpiredRef.current = false
    }
  }, [session?.accessToken])

  useEffect(() => {
    const prev = prevExecutionRef.current
    const currentId = execution?.id ?? execution?.generation_run_id ?? null
    const currentStatus = execution?.status ?? null
    if (
      prev.id === currentId &&
      isActiveExecutionStatus(prev.status) &&
      currentStatus &&
      !isActiveExecutionStatus(currentStatus)
    ) {
      setRetryCount((count) => count + 1)
    }
    prevExecutionRef.current = { id: currentId, status: currentStatus }
  }, [execution?.id, execution?.generation_run_id, execution?.status])

  useEffect(() => {
    if (!shouldFetchEvaluation) {
      setEvalState({ status: 'idle', data: null, error: null })
      return
    }

    const controller = new AbortController()
    let active = true
    setEvalState({ status: 'loading', data: null, error: null })

    async function fetchEvaluation() {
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
        const data = await withSessionRefresh(initialSession, refreshSession, (token) =>
          getRunEvaluation(
            token,
            effectiveProjectId,
            execution.generation_run_id,
            isExecutionScopedTarget ? { executionId: execution.id } : {},
            controller.signal,
          ),
        )
        if (!active || controller.signal.aborted) return
        if (!data || !Array.isArray(data.metric_records) || data.metric_records.length === 0) {
          setEvalState({ status: 'not_evaluated', data: data || null, error: null })
          return
        }
        if (isExecutionScopedTarget && data.execution_id && data.execution_id !== execution.id) {
          setEvalState({ status: 'not_evaluated', data: null, error: null })
          return
        }
        setEvalState({ status: 'loaded', data, error: null })
      } catch (error) {
        if (!active || controller.signal.aborted || error?.name === 'AbortError') return
        if (error instanceof ApiError && error.status === 404) {
          setEvalState({ status: 'not_evaluated', data: null, error: null })
          return
        }
        if (error instanceof ApiError && error.status === 401) {
          if (!hasExpiredRef.current && expiredSessionRef.current !== attemptedSession) {
            hasExpiredRef.current = true
            expiredSessionRef.current = attemptedSession
            onExpireRef.current?.(attemptedSession)
          }
          setEvalState({ status: 'idle', data: null, error: null })
          return
        }
        setEvalState({ status: 'error', data: null, error })
      }
    }

    void fetchEvaluation()

    return () => {
      active = false
      controller.abort()
    }
  }, [execution?.id, execution?.generation_run_id, effectiveProjectId, hasAccessToken, retryCount])

  const cases = useMemo(() => execution?.cases || [], [execution?.cases])
  const recordedCaseCount = cases.length || (execution?.total_cases === 0 ? 0 : 'N/A')
  const logs = execution?.logs || []
  const cancellable = Boolean(onCancelClick) && execution?.can_cancel !== false &&
    (isCancellable(execution?.status) || (execution?.job_id && !execution.execution_id && execution.status === 'PAUSED'))

  const caseCounts = useMemo(() => summarizeCases(execution), [execution])

  // Filter test cases based on status and search
  const filteredCases = useMemo(() => {
    const q = testCaseSearch.trim().toLowerCase()
    return cases.filter((c) => {
      // Status filter
      if (testCaseFilter !== 'all' && (c.status || '').toUpperCase() !== testCaseFilter) {
        return false
      }
      // Search query
      if (q) {
        const nameMatch = (c.name || '').toLowerCase().includes(q)
        const errorMatch = (c.error || '').toLowerCase().includes(q)
        if (!nameMatch && !errorMatch) return false
      }
      return true
    })
  }, [cases, testCaseFilter, testCaseSearch])

  const effectiveExecution = useMemo(() => {
    if (!execution) return null
    if (!shouldFetchEvaluation) return execution
    if (evalState.status !== 'loaded' || !evalState.data) {
      return {
        ...execution,
        // Older blocked executions may only have static metrics from the run.
        metrics: execution.status === 'BLOCKED' ? execution.metrics : {},
        coverage_details: null,
        mutation_details: null,
        assertion_details: null,
      }
    }
    const evaluation = evalState.data
    return {
      ...execution,
      metrics: mapEvaluationToMetrics(evaluation, execution.metrics?.generation_success_rate),
      coverage_details: evaluation.coverage_details ?? null,
      mutation_details: evaluation.mutation_details ?? null,
      assertion_details: evaluation.assertion_details ?? null,
      source_sha256: execution.source_sha256 || evaluation.source_sha256 || null,
      dataset_snapshot_id: execution.dataset_snapshot_id || evaluation.snapshot_id || null,
      evaluation,
    }
  }, [execution, shouldFetchEvaluation, evalState])

  if (!execution || !effectiveExecution) return null

  const summaryMetricValues = execution?.metrics
    ? [
        execution.metrics.coverage ?? execution.metrics.line_coverage,
        execution.metrics.mutation_score,
        execution.metrics.assertion_score ?? execution.metrics.assertion_quality,
        execution.metrics.structural_validity,
        execution.metrics.syntax_validity ?? execution.metrics.validity,
        execution.metrics.generation_success_rate,
      ]
    : []
  const hasSummaryMetrics = summaryMetricValues.some(
    (v) => v !== undefined && v !== null && v !== 'N/A',
  )

  const showNotEvaluated =
    (evalState.status === 'not_evaluated' && !(execution.status === 'BLOCKED' && hasSummaryMetrics)) ||
    (!shouldFetchEvaluation && execution.generation_run_id == null && !hasSummaryMetrics)
  const showAmbiguityWarning =
    evalState.status === 'loaded' &&
    siblingExecutionCount > 1 &&
    (evalState.data?.evaluation_scope === 'run' || !evalState.data?.execution_id)
  const showExecutionScopedBadge =
    isExecutionScopedTarget &&
    evalState.status === 'loaded' &&
    evalState.data?.evaluation_scope === 'execution' &&
    evalState.data?.execution_id === execution.id

  return (
    <>
      <Modal labelledBy="execution-detail-title" onClose={onClose} className="max-w-4xl border-carbon-700 bg-carbon-850">
        <div className="flex max-h-[calc(100dvh-2rem)] flex-col overflow-hidden">
          {/* Header */}
          <div className="flex items-center justify-between border-b border-carbon-700 px-5 py-3.5 bg-carbon-900">
            <div className="flex items-center gap-3">
              <h3 id="execution-detail-title" className="text-base font-semibold text-zinc-100">
                {execution.suite_name}
              </h3>
              <span className="font-mono text-xs text-zinc-400">({execution.id})</span>
              <ExecutionStatusBadge status={execution.status} />
            </div>
            <div className="flex items-center gap-3">
              {cancellable && (
                <button
                  type="button"
                  onClick={() => onCancelClick(execution)}
                  className="inline-flex items-center gap-1.5 px-3 py-1 rounded-md text-xs font-medium text-red-200 border border-red-800 bg-red-950 hover:bg-red-900 hover:text-white transition cursor-pointer"
                >
                  <Ban size={13} />
                  <span>{cancelLabel}</span>
                </button>
              )}
              <button
                type="button"
                onClick={onClose}
                aria-label="Close dialog" data-initial-focus
                className="text-zinc-400 hover:text-white transition p-1 rounded hover:bg-carbon-800"
              >
                <X size={20} />
              </button>
            </div>
          </div>

          {/* Navigation Sub-Tabs */}
          <div className="flex items-center gap-1 px-5 pt-2.5 border-b border-carbon-700 bg-carbon-900 text-xs">
            <button
              type="button"
              data-testid="tab-all-overview"
              onClick={() => setActiveTab('all')}
              className={`flex items-center gap-1.5 px-3 py-2 border-b-2 font-medium transition cursor-pointer ${
                activeTab === 'all'
                  ? 'border-zinc-100 text-zinc-100 bg-carbon-800/60'
                  : 'border-transparent text-zinc-400 hover:text-zinc-200 hover:bg-carbon-850'
              }`}
            >
              <Layers size={13} />
              <span>All Overview</span>
            </button>
            <button
              type="button"
              data-testid="tab-quality-evaluation"
              onClick={() => setActiveTab('quality')}
              className={`flex items-center gap-1.5 px-3 py-2 border-b-2 font-medium transition cursor-pointer ${
                activeTab === 'quality'
                  ? 'border-zinc-100 text-zinc-100 bg-carbon-800/60'
                  : 'border-transparent text-zinc-400 hover:text-zinc-200 hover:bg-carbon-850'
              }`}
            >
              <Dna size={13} className="text-zinc-300" />
              <span>Quality evaluation</span>
            </button>
            <button
              type="button"
              data-testid="tab-test-cases"
              onClick={() => setActiveTab('cases')}
              className={`flex items-center gap-1.5 px-3 py-2 border-b-2 font-medium transition cursor-pointer tabular-nums ${
                activeTab === 'cases'
                  ? 'border-zinc-100 text-zinc-100 bg-carbon-800/60'
                  : 'border-transparent text-zinc-400 hover:text-zinc-200 hover:bg-carbon-850'
              }`}
            >
              <FileCode size={13} className="text-emerald-400" />
              <span>Test Cases ({recordedCaseCount})</span>
            </button>
            <button
              type="button"
              data-testid="tab-safe-logs"
              onClick={() => setActiveTab('logs')}
              className={`flex items-center gap-1.5 px-3 py-2 border-b-2 font-medium transition cursor-pointer tabular-nums ${
                activeTab === 'logs'
                  ? 'border-zinc-100 text-zinc-100 bg-carbon-800/60'
                  : 'border-transparent text-zinc-400 hover:text-zinc-200 hover:bg-carbon-850'
              }`}
            >
              <Terminal size={13} className="text-amber-400" />
              <span>Safe Logs ({logs.length})</span>
            </button>
          </div>

          {/* Scrollable Content */}
          <div className="overflow-y-auto p-6 space-y-6">
            {(detailStatus === 'loading' || detailLoading) && (
              <p role="status" className="text-xs text-slate-400">Loading test cases and logs…</p>
            )}
            {(detailStatus === 'error' || Boolean(detailError)) && (
              <div
                data-testid="execution-detail-load-error"
                role="alert"
                className="flex items-center justify-between gap-3 rounded-lg border border-rose-800/80 bg-rose-950/40 p-3.5 text-xs text-rose-200"
              >
                <span>{detailErrorMessage(detailError)} The summary below comes from the run list.</span>
                {onRetryDetail && (
                  <button
                    type="button"
                    onClick={onRetryDetail}
                    className="inline-flex items-center gap-1.5 rounded border border-rose-700 bg-rose-900/50 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-rose-800 cursor-pointer shrink-0"
                  >
                    <RefreshCw size={12} />
                    <span>Retry</span>
                  </button>
                )}
              </div>
            )}

            {execution.status === 'BLOCKED' && <BlockedRunNotice execution={execution} />}
            <RunErrorNotice execution={execution} />

            {/* Cancellation Banner if cancelled */}
            {execution.status === 'CANCELLED' && (
              <div className="rounded-lg border border-zinc-700/80 bg-zinc-900/90 p-4">
                <div className="flex items-start gap-2.5">
                  <Ban size={18} className="text-zinc-400 mt-0.5 shrink-0" />
                  <div className="space-y-1">
                    <p className="text-xs font-semibold text-zinc-200">
                      Run was cancelled
                    </p>
                    <p className="text-xs text-zinc-300">
                      <span className="font-medium text-zinc-400">Reason: </span>
                      {execution.cancel_reason || 'Cancelled by user'}
                    </p>
                    {execution.cancelled_at && (
                      <p className="text-[11px] text-zinc-400">
                        Cancelled at: {formatDate(execution.cancelled_at)}
                      </p>
                    )}
                  </div>
                </div>
              </div>
            )}

            {/* Sandbox Security & Isolation Notice */}
            <div className="rounded-lg border border-amber-800/60 bg-amber-950/30 p-3.5 text-xs space-y-2">
              <div className="flex items-center gap-2 text-amber-300 font-semibold">
                <ShieldCheck size={16} />
                <span>Sandbox Isolation & Security Enforcement</span>
              </div>
              <p className="text-amber-200/90 leading-relaxed">
                Untrusted Python execution is disabled until the sandbox security review passes, so runs end as BLOCKED and nothing is executed.
                When it is approved, each run will use these isolation limits:
              </p>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1 text-[11px] text-slate-300">
                <div className="flex items-center gap-1.5 bg-slate-900/80 px-2 py-1 rounded border border-slate-800">
                  <Network size={12} className="text-slate-400" />
                  <span>Network: Disabled</span>
                </div>
                <div className="flex items-center gap-1.5 bg-slate-900/80 px-2 py-1 rounded border border-slate-800">
                  <HardDrive size={12} className="text-slate-400" />
                  <span>FS: Read-only Root</span>
                </div>
                <div className="flex items-center gap-1.5 bg-slate-900/80 px-2 py-1 rounded border border-slate-800">
                  <Cpu size={12} className="text-slate-400" />
                  <span>CPU / Mem: 1 core / 1 GiB</span>
                </div>
                <div className="flex items-center gap-1.5 bg-slate-900/80 px-2 py-1 rounded border border-slate-800">
                  <Timer size={12} className="text-slate-400" />
                  <span>Timeout: 60s hard limit</span>
                </div>
              </div>
            </div>

            {/* Evaluation State Banners (FE-06) */}
            {(evalState.status === 'loading' || detailLoading) && (
              <div
                data-testid="evaluation-loading-state"
                role="status"
                className="rounded-lg border border-carbon-600 bg-carbon-900 p-3 text-xs text-zinc-200 flex items-center gap-2"
              >
                <RefreshCw size={14} className="animate-spin text-sky-400 shrink-0" />
                <span>Loading evaluation results…</span>
              </div>
            )}

            {showNotEvaluated && (
              <div
                data-testid="evaluation-not-evaluated"
                className="rounded-lg border border-carbon-700 bg-carbon-900 p-3.5 text-xs text-zinc-300 flex items-start gap-2.5"
              >
                <Info size={15} className="text-zinc-400 shrink-0 mt-0.5" />
                <div className="space-y-0.5">
                  <p className="font-semibold text-zinc-100">Not yet evaluated</p>
                  <p className="text-zinc-400 leading-relaxed">
                    Evaluation metrics have not been recorded for this execution yet. Displayed metric badges reflect N/A rather than numeric zero or failure.
                  </p>
                </div>
              </div>
            )}

            {evalState.status === 'error' && (
              <div
                data-testid="evaluation-load-error"
                role="alert"
                className="rounded-lg border border-rose-800/80 bg-rose-950/40 p-3.5 text-xs text-rose-200 flex items-center justify-between gap-3"
              >
                <div className="space-y-0.5">
                  <p className="font-semibold text-rose-100">Failed to load evaluation results</p>
                  <p className="text-rose-300/90">
                    {evalState.error?.message || 'Unable to fetch evaluation metrics from the server.'}
                  </p>
                </div>
                <button
                  type="button"
                  data-testid="retry-evaluation-btn"
                  onClick={() => setRetryCount((c) => c + 1)}
                  className="inline-flex items-center gap-1.5 rounded border border-rose-700 bg-rose-900/50 px-3 py-1 text-[11px] font-medium text-white hover:bg-rose-800 cursor-pointer shrink-0"
                >
                  <RefreshCw size={12} />
                  <span>Retry</span>
                </button>
              </div>
            )}

            {showAmbiguityWarning && (
              <div
                data-testid="evaluation-ambiguity-warning"
                role="status"
                className="rounded-lg border border-amber-700/80 bg-amber-950/40 p-3.5 text-xs text-amber-200 flex items-start gap-2.5"
              >
                <AlertTriangle size={16} className="text-amber-400 shrink-0 mt-0.5" />
                <div className="space-y-1">
                  <p className="font-semibold text-amber-100">
                    Shared run-level evaluation (unconfirmed for this specific execution)
                  </p>
                  <p className="text-amber-200/90 leading-relaxed">
                    {siblingExecutionCount} executions share generation run{' '}
                    <span className="font-mono">{execution.generation_run_id}</span>. The evaluation returned by the API is scoped to the generation run rather than isolated to execution{' '}
                    <span className="font-mono">{execution.id}</span>, so these scores may originate from another execution of the same run.
                  </p>
                </div>
              </div>
            )}

            {showExecutionScopedBadge && (
              <div
                data-testid="evaluation-execution-scoped"
                className="rounded-lg border border-emerald-800/60 bg-emerald-950/20 px-3.5 py-2 text-xs text-emerald-300 flex items-center gap-2"
              >
                <CheckCircle2 size={14} className="shrink-0" />
                <span>
                  Execution-scoped evaluation verified for <span className="font-mono">{execution.id}</span>
                </span>
              </div>
            )}

            {/* Key Metrics Breakdown */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 p-4 rounded-lg border border-carbon-700 bg-carbon-900 tabular-nums">
              <ExecutionMetricBadge
                label="Line Coverage"
                value={effectiveExecution.metrics?.coverage}
                isRate={true}
              />
              <ExecutionMetricBadge
                label="Branch Coverage"
                value={effectiveExecution.metrics?.branch_coverage}
                isRate={true}
              />
              <ExecutionMetricBadge
                label="Mutation Score"
                value={effectiveExecution.metrics?.mutation_score}
                isRate={true}
              />
              <ExecutionMetricBadge
                label="Assertion Quality"
                value={effectiveExecution.metrics?.assertion_quality ?? effectiveExecution.metrics?.assertion_score}
                isRate={true}
              />
              <ExecutionMetricBadge
                label="Structural Validity"
                value={effectiveExecution.metrics?.structural_validity}
                isRate={true}
              />
              <ExecutionMetricBadge
                label="Syntax Validity"
                value={effectiveExecution.metrics?.syntax_validity ?? effectiveExecution.metrics?.validity}
                isRate={true}
              />
              <ExecutionMetricBadge
                label="Generation Success"
                value={effectiveExecution.metrics?.generation_success_rate}
                isRate={true}
              />
              <div className="flex flex-col gap-1">
                <span className="text-xs text-zinc-400">Total Cases</span>
                {(execution.passed_cases == null || execution.failed_cases == null) &&
                  <span className="text-xs text-zinc-400">N/A · Case counts not reported for {execution.status}</span>}
                <div className="flex flex-wrap items-center gap-1 text-xs font-mono text-zinc-100 pt-0.5 tabular-nums">
                  <span className="text-emerald-400 font-semibold">{execution.passed_cases ?? 'N/A'} passed</span>
                  <span className="text-zinc-500">/</span>
                  <span className="text-red-400">{execution.failed_cases ?? 'N/A'} failed</span>
                  {(execution.error_cases > 0 || caseCounts.error > 0) && (
                    <>
                      <span className="text-zinc-500">/</span>
                      <span className="text-rose-400">{execution.error_cases || caseCounts.error} error</span>
                    </>
                  )}
                  {execution.timeout_cases > 0 && (
                    <>
                      <span className="text-zinc-500">/</span>
                      <span className="text-amber-400">{execution.timeout_cases} timeout</span>
                    </>
                  )}
                  <span className="text-zinc-400">({execution.total_cases ?? 'N/A'} total)</span>
                </div>
              </div>
            </div>

            {execution.run_status && <p className="text-xs text-zinc-300">Generation run · {execution.run_status}
              {execution.execution_id && <> · Execution · {execution.status}</>}</p>}
            {execution.artifact_sha256 && <p className="break-all font-mono text-xs text-zinc-300">Artifact SHA-256 · {execution.artifact_sha256}</p>}
            {execution.oracle && <section aria-label="Oracle provenance" className="space-y-2">
              <h4 className="text-sm text-zinc-200">Oracle provenance</h4>
              <OracleSummary execution={execution} />
            </section>}

            {/* Metadata Grid */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs text-slate-300">
              <div className="rounded border border-slate-800 bg-slate-950/40 p-3 space-y-1">
                <p className="text-slate-400">Dataset Reference:</p>
                <p className="font-medium text-white">{execution.dataset_name || execution.dataset_id || 'N/A'}</p>
              </div>
              <div className="rounded border border-slate-800 bg-slate-950/40 p-3 space-y-1">
                <p className="text-slate-400">Source Reference:</p>
                <p className="font-medium text-white">{execution.source_name || execution.source_id || 'N/A'}</p>
              </div>
              <div className="rounded border border-slate-800 bg-slate-950/40 p-3 space-y-1">
                <p className="text-slate-400">Started At:</p>
                <p className="text-white">{execution.started_at ? formatDate(execution.started_at) : `N/A · ${execution.status} · Start time not recorded`}</p>
              </div>
              <div className="rounded border border-slate-800 bg-slate-950/40 p-3 space-y-1">
                <p className="text-slate-400">Completed / Closed At:</p>
                <p className="text-white">
                  {execution.completed_at
                    ? formatDate(execution.completed_at)
                    : execution.cancelled_at
                      ? `Cancelled at ${formatDate(execution.cancelled_at)}`
                      : `N/A · ${execution.status} · End time not recorded`}
                </p>
              </div>
            </div>

            {/* Quality Evaluation View (UC-10) */}
            {(activeTab === 'all' || activeTab === 'quality') && (
              <QualityEvaluationView
                execution={effectiveExecution}
                projectId={evalState.status === 'loaded' ? effectiveProjectId : undefined}
                runId={evalState.status === 'loaded' ? execution.generation_run_id : undefined}
                session={evalState.status === 'loaded' ? session : undefined}
                onRefresh={evalState.status === 'loaded' ? onRefresh : undefined}
                onExpire={evalState.status === 'loaded' ? onExpire : undefined}
                onInspectCase={(caseName) => {
                  const targetCase = cases.find((c) => c.name === caseName)
                  if (targetCase) setSelectedTestCase(targetCase)
                }}
              />
            )}

            {/* Test Cases Section with Pass/Fail UX (UC-09) */}
            {(activeTab === 'all' || activeTab === 'cases') && (
              <div className="space-y-3">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 tabular-nums">
                  <h4 className="text-xs font-semibold text-zinc-300 uppercase tracking-wider">
                    Executed Test Cases ({recordedCaseCount})
                  </h4>
                  <div data-testid="case-pass-rate" className="flex items-center gap-2 text-xs tabular-nums">
                      <span className="text-zinc-400">Pass Rate:</span>
                      {caseCounts.passRate !== null ? (
                        <>
                          <span className="font-mono font-semibold text-emerald-400">
                            {caseCounts.passRate}%
                          </span>
                          <span className="font-mono text-zinc-500">
                            ({caseCounts.passed}/{caseCounts.denominator})
                          </span>
                        </>
                      ) : (
                        <span className="rounded border border-carbon-600 bg-carbon-800 px-1.5 py-0.5 font-mono text-zinc-400">
                          {caseCounts.state} · {caseCounts.reason}
                        </span>
                      )}
                  </div>
                </div>

                {/* Pass/Fail Progress Bar */}
                {cases.length > 0 && (
                  <div className="h-2 w-full bg-carbon-900 border border-carbon-700 rounded-full overflow-hidden flex">
                    <div
                      style={{ width: `${(caseCounts.passed / caseCounts.total) * 100}%` }}
                      className="bg-emerald-500 h-full transition-all"
                      title={`Passed: ${caseCounts.passed}`}
                    />
                    <div
                      style={{ width: `${(caseCounts.failed / caseCounts.total) * 100}%` }}
                      className="bg-red-500 h-full transition-all"
                      title={`Failed: ${caseCounts.failed}`}
                    />
                    <div
                      style={{ width: `${(caseCounts.error / caseCounts.total) * 100}%` }}
                      className="bg-rose-600 h-full transition-all"
                      title={`Error: ${caseCounts.error}`}
                    />
                    <div
                      style={{ width: `${(caseCounts.timeout / caseCounts.total) * 100}%` }}
                      className="bg-amber-500 h-full transition-all"
                      title={`Timeout: ${caseCounts.timeout}`}
                    />
                  </div>
                )}

                {/* Filter Pills and Search for Test Cases */}
                {cases.length > 0 && (
                  <div className="flex flex-wrap items-center justify-between gap-2 p-2 rounded-lg bg-carbon-900 border border-carbon-700">
                    <div className="flex flex-wrap items-center gap-1 text-xs tabular-nums">
                      <button
                        type="button"
                        onClick={() => setTestCaseFilter('all')}
                        className={`px-2.5 py-1 rounded font-medium transition cursor-pointer ${
                          testCaseFilter === 'all'
                            ? 'bg-zinc-100 text-zinc-950'
                            : 'text-zinc-400 hover:text-white hover:bg-carbon-800'
                        }`}
                      >
                        All ({caseCounts.total})
                      </button>
                      <button
                        type="button"
                        onClick={() => setTestCaseFilter('PASSED')}
                        className={`px-2.5 py-1 rounded font-medium transition cursor-pointer ${
                          testCaseFilter === 'PASSED'
                            ? 'bg-emerald-800 text-white'
                            : 'text-zinc-400 hover:text-emerald-300 hover:bg-carbon-800'
                        }`}
                      >
                        Passed ({caseCounts.passed})
                      </button>
                      <button
                        type="button"
                        onClick={() => setTestCaseFilter('FAILED')}
                        className={`px-2.5 py-1 rounded font-medium transition cursor-pointer ${
                          testCaseFilter === 'FAILED'
                            ? 'bg-red-800 text-white'
                            : 'text-zinc-400 hover:text-red-300 hover:bg-carbon-800'
                        }`}
                      >
                        Failed ({caseCounts.failed})
                      </button>
                      {caseCounts.error > 0 && (
                        <button
                          type="button"
                          onClick={() => setTestCaseFilter('ERROR')}
                          className={`px-2.5 py-1 rounded font-medium transition cursor-pointer ${
                            testCaseFilter === 'ERROR'
                              ? 'bg-rose-800 text-white'
                              : 'text-zinc-400 hover:text-rose-300 hover:bg-carbon-800'
                          }`}
                        >
                          Error ({caseCounts.error})
                        </button>
                      )}
                      {caseCounts.timeout > 0 && (
                        <button
                          type="button"
                          onClick={() => setTestCaseFilter('TIMEOUT')}
                          className={`px-2.5 py-1 rounded font-medium transition cursor-pointer ${
                            testCaseFilter === 'TIMEOUT'
                              ? 'bg-amber-800 text-white'
                              : 'text-zinc-400 hover:text-amber-300 hover:bg-carbon-800'
                          }`}
                        >
                          Timeout ({caseCounts.timeout})
                        </button>
                      )}
                      {caseCounts.skipped > 0 && (
                        <button
                          type="button"
                          onClick={() => setTestCaseFilter('SKIPPED')}
                          className={`px-2.5 py-1 rounded font-medium transition cursor-pointer ${
                            testCaseFilter === 'SKIPPED'
                              ? 'bg-carbon-700 text-white'
                              : 'text-zinc-400 hover:text-zinc-200 hover:bg-carbon-800'
                          }`}
                        >
                          Skipped ({caseCounts.skipped})
                        </button>
                      )}
                    </div>

                    <div className="relative">
                      <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-zinc-400" />
                      <input
                        type="text"
                        placeholder="Filter test cases..."
                        value={testCaseSearch}
                        onChange={(e) => setTestCaseSearch(e.target.value)}
                        className="w-44 pl-8 pr-6 py-1 bg-carbon-950 border border-carbon-600 rounded text-xs text-zinc-100 placeholder-zinc-500 focus:outline-none focus:border-zinc-400"
                      />
                      {testCaseSearch && (
                        <button
                          type="button"
                          onClick={() => setTestCaseSearch('')}
                          className="absolute right-2 top-1/2 -translate-y-1/2 text-zinc-400 hover:text-white"
                          aria-label="Clear test case search"
                        >
                          <X size={12} />
                        </button>
                      )}
                    </div>
                  </div>
                )}

                {/* Test Cases Table */}
                {cases.length === 0 ? (
                  <div className="p-4 rounded-lg border border-carbon-700 bg-carbon-900 text-center text-xs text-zinc-500 italic">
                    No individual test cases recorded for this run.
                  </div>
                ) : filteredCases.length === 0 ? (
                  <div className="p-4 rounded-lg border border-carbon-700 bg-carbon-900 text-center text-xs text-zinc-500 italic">
                    No test cases match filter &quot;{testCaseFilter}&quot; / &quot;{testCaseSearch}&quot;.
                  </div>
                ) : (
                  <div className="rounded-lg border border-carbon-700 overflow-hidden">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-carbon-900 text-zinc-400 border-b border-carbon-700">
                        <tr>
                          <th className="px-3.5 py-2 font-medium">Test Case</th>
                          <th className="px-3 py-2 font-medium">Status</th>
                          <th className="px-3 py-2 font-medium">Duration</th>
                          <th className="px-3 py-2 font-medium">Coverage</th>
                          <th className="px-3 py-2 font-medium">Mutation</th>
                          <th className="px-3 py-2 font-medium">Details / Error</th>
                          <th className="px-3 py-2 font-medium text-right">Action</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-carbon-700/80 font-mono text-[11px] tabular-nums">
                        {filteredCases.map((c, index) => {
                          const rowStatus = (c.status || 'SKIPPED').toUpperCase()
                          return (
                            <tr
                              key={c.id ?? `${c.name}-${index}`}
                              className="hover:bg-carbon-800/70 transition group"
                            >
                              <td className="px-3.5 py-2 text-zinc-100 font-medium">
                                <span className="font-semibold">{c.name}</span>
                              </td>
                              <td className="px-3 py-2">
                                {rowStatus === 'PASSED' && (
                                  <span className="text-emerald-400 inline-flex items-center gap-1 font-semibold">
                                    <CheckCircle2 size={12} /> PASSED
                                  </span>
                                )}
                                {rowStatus === 'FAILED' && (
                                  <span className="text-red-400 inline-flex items-center gap-1 font-semibold">
                                    <AlertOctagon size={12} /> FAILED
                                  </span>
                                )}
                                {rowStatus === 'ERROR' && (
                                  <span className="text-rose-400 inline-flex items-center gap-1 font-semibold">
                                    <AlertTriangle size={12} /> ERROR
                                  </span>
                                )}
                                {rowStatus === 'TIMEOUT' && (
                                  <span className="text-amber-400 inline-flex items-center gap-1 font-semibold">
                                    <Timer size={12} /> TIMEOUT
                                  </span>
                                )}
                                {rowStatus !== 'PASSED' && rowStatus !== 'FAILED' && rowStatus !== 'ERROR' && rowStatus !== 'TIMEOUT' && (
                                  <span className="text-zinc-400 inline-flex items-center gap-1 font-semibold">
                                    <Slash size={12} /> {rowStatus}
                                  </span>
                                )}
                              </td>
                              <td className="px-3 py-2 text-zinc-300 tabular-nums">{formatDuration(c.duration_ms)}</td>
                              <td className="px-3 py-2">
                                <ExecutionMetricBadge value={c.coverage} isRate={true} />
                              </td>
                              <td className="px-3 py-2">
                                <ExecutionMetricBadge value={c.mutation_score} isRate={true} />
                              </td>
                              <td className="px-3 py-2 text-zinc-400 truncate max-w-[200px]" title={c.error || ''}>
                                {c.error ? <span className="text-red-300 font-sans">{c.error}</span> : '—'}
                              </td>
                              <td className="px-3 py-2 text-right">
                                <button
                                  type="button"
                                  onClick={() => setSelectedTestCase(c)}
                                  data-testid={`inspect-case-btn-${c.id ?? index}`}
                                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-carbon-600 bg-carbon-800 text-[11px] text-zinc-200 hover:text-white hover:bg-carbon-700 transition cursor-pointer"
                                  title="Inspect test case details, input/output, and traceback"
                                >
                                  <Eye size={11} />
                                  <span>Details</span>
                                </button>
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            {/* Safe Log Viewer with Diagnostic Explanations */}
            {(activeTab === 'all' || activeTab === 'logs') && (
              <SafeLogViewer
                logs={logs}
                activeCaseFilter={logCaseFilter}
                onClearCaseFilter={() => setLogCaseFilter(null)}
                title="Sandbox Execution Logs"
              />
            )}
          </div>

          {/* Footer */}
          <div className="border-t border-carbon-700 px-5 py-3 bg-carbon-900 flex justify-end">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-1.5 rounded-md border border-carbon-600 bg-carbon-800 text-xs font-medium text-zinc-200 hover:bg-carbon-700 hover:text-white transition cursor-pointer"
            >
              Close
            </button>
          </div>
        </div>
      </Modal>

      {/* Individual Test Case Detail Modal */}
      {selectedTestCase && (
        <TestCaseDetailModal
          testCase={selectedTestCase}
          executionStatus={execution.status}
          onClose={() => setSelectedTestCase(null)}
          onViewInLogs={(caseName) => {
            setLogCaseFilter(caseName)
            setSelectedTestCase(null)
          }}
        />
      )}
    </>
  )
}

