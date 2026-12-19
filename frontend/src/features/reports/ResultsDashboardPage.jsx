import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation, useParams, useSearchParams } from 'react-router-dom'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertCircle, BarChart3, CheckCircle2, Folder, History, RefreshCw, X } from 'lucide-react'
import { ProjectPageHeader } from '../../components/projects/ProjectPageHeader'
import {
  ApiError,
  cancelExecution,
  cancelGenerationJob,
  getExecution,
  deleteReportRun,
  downloadRunsCsv,
  downloadStrategyComparisonCsv,
  getProject,
  getProjectResults,
  getReportHistory,
  getReportProgress,
  getStrategySummary,
  listExperimentSnapshots,
  withSessionRefresh,
} from '../../services/api'
import {
  ACTIVE_RUN_STATUSES,
  EMPTY_HISTORY_FILTERS,
  HISTORY_PAGE_SIZE,
  downloadBlob,
  hasActiveHistoryFilters,
  historyQueryParams,
  isCsvOnlyRun,
  isValidSha256,
  reportErrorMessage,
  resultsScopeParams,
  runsExportParams,
} from './report-metrics'
import { ResultsProgressOverview } from './ResultsProgressOverview'
import { ResultsFiltersBar } from './ResultsFiltersBar'
import { ResultsHistoryTable } from './ResultsHistoryTable'
import { StrategyComparisonView } from './StrategyComparisonView'
import { DeleteRunDialog } from './DeleteRunDialog'
import { ExecutionDetailModal } from '../executions/ExecutionDetailModal'

const POLL_MS = 5000
const FILTER_DEBOUNCE_MS = 300

function useDebouncedValue(value, delay) {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay)
    return () => clearTimeout(timer)
  }, [value, delay])
  return debounced
}

const tabClass = (active) =>
  `flex items-center gap-2 border-b-2 px-4 py-2.5 text-xs font-medium transition cursor-pointer ${
    active
      ? 'border-zinc-100 bg-carbon-850 font-semibold text-zinc-100'
      : 'border-transparent text-zinc-400 hover:border-carbon-600 hover:text-zinc-200'
  }`

/**
 * UC-11 / UC-13 Results & Reports. Data sources (all server-side, owner-scoped):
 * progress `GET /reports/progress` (FR-RPT-001), history `GET /reports/history` (FR-RPT-003),
 * strategy summary `GET /reports/strategy-summary` (FR-EVL-006 / FR-RPT-004), server CSV exports (FR-RPT-005),
 * delete `DELETE /reports/runs/{id}` (FR-RPT-006) and `GET /reports/results` for per-run metrics + filtered KPI summary (M21).
 */
export function ResultsDashboardPage({ session, onExpire, onRefresh }) {
  const { projectId } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const experimentId = searchParams.get('experiment')
  const { state } = useLocation()
  const experimentFilters = typeof state?.experimentsSearch === 'string' ? state.experimentsSearch : ''
  const activeTab = searchParams.get('tab') === 'comparison' ? 'comparison' : 'history'
  const queryClient = useQueryClient()

  const [filters, setFilters] = useState(EMPTY_HISTORY_FILTERS)
  const debouncedFilters = useDebouncedValue(filters, FILTER_DEBOUNCE_MS)
  const [selectedSnapshotId, setSelectedSnapshotId] = useState('ALL')
  const [offset, setOffset] = useState(0)
  const [inspectRun, setInspectRun] = useState(null)
  const [runToDelete, setRunToDelete] = useState(null)
  const [exporting, setExporting] = useState(null)
  const [feedback, setFeedback] = useState(null)

  const [expired, setExpired] = useState(false)
  const refreshInFlightRef = useRef(null)
  const expiredSessionRef = useRef(null)
  const hasExpiredRef = useRef(false)
  const deletingRef = useRef(false)

  useEffect(() => {
    setSelectedSnapshotId('ALL')
    setOffset(0)
    setInspectRun(null)
    setRunToDelete(null)
  }, [projectId, experimentId])

  useEffect(() => {
    if (session?.accessToken) {
      setExpired(false)
      expiredSessionRef.current = null
      hasExpiredRef.current = false
    }
  }, [session?.accessToken])

  useEffect(() => {
    if (!feedback) return undefined
    const timer = setTimeout(() => setFeedback(null), 5000)
    return () => clearTimeout(timer)
  }, [feedback])

  async function requestAuthed(call) {
    let attemptedSession = session
    const refreshSession =
      onRefresh &&
      (async (staleSession) => {
        if (!staleSession?.accessToken || hasExpiredRef.current || expiredSessionRef.current) return null
        if (!refreshInFlightRef.current) {
          const inFlight = Promise.resolve(onRefresh(staleSession)).finally(() => {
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
      return await withSessionRefresh(session, refreshSession, call)
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setExpired(true)
        if (!hasExpiredRef.current && expiredSessionRef.current !== attemptedSession) {
          hasExpiredRef.current = true
          expiredSessionRef.current = attemptedSession
          onExpire?.(attemptedSession)
        }
      }
      throw error
    }
  }

  const enabled = Boolean(session?.accessToken && projectId) && !expired
  const activeSnapshotId = selectedSnapshotId !== 'ALL' ? selectedSnapshotId : undefined

  function handleTabChange(tab) {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      if (tab === 'comparison') next.set('tab', 'comparison')
      else next.delete('tab')
      return next
    })
  }

  function updateFilters(next) {
    setFilters(next)
    setOffset(0)
  }

  function handleSnapshotChange(nextSnapshotId) {
    setSelectedSnapshotId(nextSnapshotId)
    setOffset(0)
  }

  function handleResetFilters() {
    setFilters(EMPTY_HISTORY_FILTERS)
    setSelectedSnapshotId('ALL')
    setOffset(0)
  }

  const projectQuery = useQuery({
    queryKey: ['private', 'project', projectId],
    queryFn: ({ signal }) => requestAuthed((token) => getProject(token, projectId, signal)),
    enabled,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })

  // FE-02: resolve all snapshots of the selected experiment without collapsing multi-snapshot experiments to 1.
  const snapshotsQuery = useQuery({
    queryKey: ['private', 'experiment-snapshots', projectId, experimentId],
    queryFn: async ({ signal }) => {
      try {
        return await requestAuthed((token) => listExperimentSnapshots(token, projectId, experimentId, signal))
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) throw error
        return []
      }
    },
    enabled: enabled && Boolean(experimentId),
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })

  const resolvedSnapshotIds = useMemo(
    () => (snapshotsQuery.data ?? []).map((snap) => snap?.id).filter(Boolean),
    [snapshotsQuery.data],
  )

  const progressQuery = useQuery({
    queryKey: ['private', 'report-progress', projectId, activeSnapshotId ?? null, experimentId],
    queryFn: ({ signal }) =>
      requestAuthed((token) =>
        getReportProgress(token, projectId, { snapshotId: activeSnapshotId, experimentId }, signal),
      ),
    enabled: enabled && activeTab === 'history',
    retry: false,
    gcTime: 0,
    refetchInterval: ({ state }) => (expired || [401, 403, 404, 501].includes(state.error?.status) ? false : POLL_MS),
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })

  const historyParams = historyQueryParams(debouncedFilters, {
    experimentId,
    snapshotId: activeSnapshotId,
    limit: HISTORY_PAGE_SIZE,
    offset,
  })
  const historyQuery = useQuery({
    queryKey: ['private', 'report-history', projectId, historyParams],
    queryFn: ({ signal }) => requestAuthed((token) => getReportHistory(token, projectId, historyParams, signal)),
    enabled: enabled && activeTab === 'history',
    retry: false,
    gcTime: 0,
    placeholderData: keepPreviousData,
    refetchInterval: ({ state }) => (expired || [401, 403, 404, 501].includes(state.error?.status) ? false : POLL_MS),
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })

  // M21: forward active history filters to GET /reports/results so summary KPI cards match the filtered scope.
  const resultsParams = useMemo(
    () => resultsScopeParams(debouncedFilters, { experimentId, snapshotId: activeSnapshotId }),
    [debouncedFilters, experimentId, activeSnapshotId],
  )
  const hasResultsScope = useMemo(
    () => Object.values(resultsParams).some((v) => v !== undefined),
    [resultsParams],
  )
  const resultsQuery = useQuery({
    queryKey: ['private', 'report-results', projectId, resultsParams],
    queryFn: ({ signal }) =>
      requestAuthed((token) =>
        hasResultsScope ? getProjectResults(token, projectId, resultsParams, signal) : getProjectResults(token, projectId, signal),
      ),
    enabled: enabled && activeTab === 'history',
    retry: false,
    gcTime: 0,
    placeholderData: keepPreviousData,
    refetchInterval: ({ state }) => (expired || [401, 403, 404, 501].includes(state.error?.status) ? false : POLL_MS),
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })

  const strategyScopeParams = useMemo(
    () => ({
      experimentId: experimentId || undefined,
      snapshotId: activeSnapshotId,
      snapshotIds: !activeSnapshotId && resolvedSnapshotIds.length > 0 ? resolvedSnapshotIds : undefined,
    }),
    [experimentId, activeSnapshotId, resolvedSnapshotIds],
  )

  const strategyQuery = useQuery({
    queryKey: ['private', 'report-strategy-summary', projectId, strategyScopeParams],
    queryFn: ({ signal }) =>
      requestAuthed((token) => getStrategySummary(token, projectId, strategyScopeParams, signal)),
    enabled: enabled && activeTab === 'comparison',
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })

  const deleteMutation = useMutation({
    mutationFn: async (run) => {
      if (deletingRef.current || ACTIVE_RUN_STATUSES.includes(run.status)) return null
      deletingRef.current = true
      try {
        return await requestAuthed((token) => deleteReportRun(token, projectId, run.run_id))
      } finally {
        deletingRef.current = false
      }
    },
    onSuccess: (result, run) => {
      if (result === null) return undefined
      setRunToDelete(null)
      setFeedback({ type: 'success', message: `Deleted the results of run ${run.run_id.slice(0, 8)}.` })
      return queryClient.invalidateQueries({
        queryKey: ['private'],
        predicate: ({ queryKey }) =>
          typeof queryKey[1] === 'string' && queryKey[1].startsWith('report-') && queryKey[2] === projectId,
      })
    },
  })

  const runs = useMemo(() => resultsQuery.data?.runs ?? [], [resultsQuery.data])
  const resultsById = useMemo(() => new Map(runs.map((run) => [run.id, run])), [runs])

  const knownModelsRef = useRef(new Set())
  const knownProvidersRef = useRef(new Set())
  useEffect(() => {
    knownModelsRef.current = new Set()
    knownProvidersRef.current = new Set()
  }, [projectId])

  const availableModels = useMemo(() => {
    const next = new Set(knownModelsRef.current)
    for (const run of runs) {
      if (run?.model) next.add(run.model)
    }
    for (const item of historyQuery.data?.items ?? []) {
      if (item?.model) next.add(item.model)
    }
    knownModelsRef.current = next
    return [...next].sort()
  }, [runs, historyQuery.data?.items])

  const availableProviders = useMemo(() => {
    const next = new Set(knownProvidersRef.current)
    for (const run of runs) {
      if (run?.provider) next.add(run.provider)
    }
    for (const item of historyQuery.data?.items ?? []) {
      if (item?.provider) next.add(item.provider)
    }
    knownProvidersRef.current = next
    return [...next].sort()
  }, [runs, historyQuery.data?.items])

  const availableSnapshots = useMemo(() => {
    const byId = new Map()
    for (const snap of snapshotsQuery.data ?? []) {
      if (snap?.id) byId.set(snap.id, snap)
    }
    if (byId.size === 0 && !experimentId) {
      for (const item of historyQuery.data?.items ?? []) {
        if (item?.snapshot_id && !byId.has(item.snapshot_id)) {
          byId.set(item.snapshot_id, { id: item.snapshot_id, snapshot_number: item.snapshot_number })
        }
      }
    }
    return Array.from(byId.values())
  }, [snapshotsQuery.data, experimentId, historyQuery.data?.items])

  const historyTotal = historyQuery.data?.total ?? null
  useEffect(() => {
    if (historyTotal !== null && historyTotal > 0 && offset >= historyTotal) {
      setOffset(Math.max(0, Math.floor((historyTotal - 1) / HISTORY_PAGE_SIZE) * HISTORY_PAGE_SIZE))
    }
  }, [historyTotal, offset])

  const fieldErrors =
    historyQuery.error instanceof ApiError && historyQuery.error.status === 422
      ? historyQuery.error.fields ?? {}
      : {}

  const exportDisabled = filters !== debouncedFilters || !historyQuery.isSuccess || historyQuery.isFetching ||
    historyQuery.isPlaceholderData || !historyTotal

  async function handleExport(kind, strategyOpts = {}) {
    if (exporting !== null || (kind === 'runs' && exportDisabled)) return
    setExporting(kind)
    try {
      const file =
        kind === 'runs'
          ? await requestAuthed((token) =>
              downloadRunsCsv(token, projectId, runsExportParams(filters, { experimentId, snapshotId: activeSnapshotId })),
            )
          : await requestAuthed((token) =>
              downloadStrategyComparisonCsv(token, projectId, {
                ...strategyScopeParams,
                model: strategyOpts.model,
                baselineStrategy: strategyOpts.baselineStrategy,
                strategies: strategyOpts.strategies,
              }),
            )
      downloadBlob(file.blob, file.filename)
      setFeedback({ type: 'success', message: `Downloaded ${file.filename}.` })
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) return
      const message = reportErrorMessage(error, 'create the CSV export')
      setFeedback({ type: 'error', message: error instanceof ApiError && error.message
        ? [message, error.message].join(' ') : message })
    } finally {
      setExporting(null)
    }
  }

  function retryHistoryTab() {
    void progressQuery.refetch()
    void historyQuery.refetch()
    void resultsQuery.refetch()
  }

  const refreshing =
    activeTab === 'history'
      ? progressQuery.isFetching || historyQuery.isFetching || resultsQuery.isFetching
      : strategyQuery.isFetching

  const executionId = inspectRun?.execution_id
  const executionDetail = useQuery({
    queryKey: ['private', 'report-execution', projectId, executionId],
    enabled: enabled && Boolean(executionId),
    queryFn: async ({ signal }) => {
      const data = await requestAuthed((token) => getExecution(token, projectId, executionId, signal))
      if (data.id !== executionId || (data.generation_run_id && data.generation_run_id !== inspectRun.generation_run_id &&
        data.generation_run_id !== inspectRun.run_id)) throw new Error('Execution does not match this run.')
      return data
    },
    retry: false, gcTime: 0,
    refetchInterval: ({ state }) => ACTIVE_RUN_STATUSES.includes(state.data?.status) ? POLL_MS : false,
  })
  const cancelMutation = useMutation({
    mutationFn: ({ executionId, jobId }) => requestAuthed((token) => executionId
      ? cancelExecution(token, projectId, executionId)
      : cancelGenerationJob(token, projectId, jobId)),
    onSuccess: (_, target) => {
      setFeedback({ type: 'success', message: target.executionId
        ? 'Execution cancellation requested.' : 'Generation job cancellation requested.' })
      setInspectRun(null)
      return queryClient.invalidateQueries({
        predicate: ({ queryKey }) => queryKey[2] === projectId && typeof queryKey[1] === 'string' &&
          (queryKey[1].startsWith('report-') || ['generation', 'executions'].includes(queryKey[1])),
      })
    },
    onError: (error) => {
      setFeedback({ type: 'error', message: error instanceof ApiError ? error.message : 'Could not cancel the run.' })
      setInspectRun(null)
    },
  })
  const canCancel = executionId
    ? executionDetail.isSuccess && executionDetail.data.can_cancel !== false
    : Boolean(inspectRun?.job_id && ['QUEUED', 'RUNNING', 'PAUSED'].includes(inspectRun.run_status))
  const inspectedExecution = useMemo(() => {
    if (!inspectRun) return null
    const csvOnly = isCsvOnlyRun(inspectRun)
    return {
      ...inspectRun,
      id: executionId ?? inspectRun.id,
      status: executionId ? inspectRun.status : inspectRun.run_status ?? inspectRun.status,
      generation_run_id: inspectRun.generation_run_id ?? inspectRun.run_id ?? inspectRun.id ?? null,
      source_id: csvOnly ? null : (inspectRun.source_id ?? null),
      source_name: csvOnly ? 'CSV-only inline target (no separate Python source)' : inspectRun.source_name,
      source_sha256: isValidSha256(inspectRun.source_sha256) ? inspectRun.source_sha256 : null,
      ...executionDetail.data,
    }
  }, [inspectRun, executionId, executionDetail.data])

  return (
    <div className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-8" data-testid="results-dashboard-page">
      <ProjectPageHeader
        projectId={projectId}
        projectName={projectQuery.data?.name}
        title="Results & Reports"
        description={
          experimentId
            ? 'Run history and 10-metric SRS v1.2 quality summaries for the selected experiment.'
            : 'Run progress, history and 10-metric SRS v1.2 quality summaries.'
        }
        actions={
          <div className="flex items-center gap-2">
            <button
              type="button"
              data-testid="refresh-results-btn"
              disabled={refreshing}
              onClick={() => (activeTab === 'history' ? retryHistoryTab() : void strategyQuery.refetch())}
              className="inline-flex min-h-9 cursor-pointer items-center gap-2 rounded-md border border-carbon-600 bg-carbon-800 px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-carbon-700 hover:text-white disabled:opacity-50"
            >
              <RefreshCw size={13} className={refreshing ? 'animate-spin' : ''} aria-hidden="true" />
              <span>{refreshing ? 'Refreshing…' : 'Refresh'}</span>
            </button>
            {experimentId && (
              <Link
                to={{ pathname: `/projects/${encodeURIComponent(projectId)}/experiments`, search: experimentFilters }}
                className="inline-flex min-h-9 items-center gap-2 rounded-md border border-carbon-600 bg-carbon-900 px-3 py-1.5 text-xs font-medium text-zinc-300 transition hover:bg-carbon-800 hover:text-white"
              >
                <Folder size={13} aria-hidden="true" />
                <span>Back to experiments</span>
              </Link>
            )}
          </div>
        }
      />

      <div className="flex gap-1 border-b border-carbon-700" role="tablist" aria-label="Report views" data-testid="dashboard-view-tabs"
        onKeyDown={(event) => {
          const tabs = [...event.currentTarget.querySelectorAll('[role="tab"]')]
          const index = tabs.indexOf(event.target)
          const next = { ArrowRight: (index + 1) % tabs.length, ArrowLeft: (index + tabs.length - 1) % tabs.length,
            Home: 0, End: tabs.length - 1 }[event.key]
          if (next == null) return
          event.preventDefault()
          tabs[next].focus()
          tabs[next].click()
        }}>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'history'}
          id="tab-history" aria-controls="panel-history" tabIndex={activeTab === 'history' ? 0 : -1}
          data-testid="tab-history-btn"
          onClick={() => handleTabChange('history')}
          className={tabClass(activeTab === 'history')}
        >
          <History size={15} aria-hidden="true" />
          <span>Progress &amp; history</span>
          {historyTotal !== null && (
            <span className="rounded border border-carbon-600 bg-carbon-800 px-1.5 font-mono text-[10px] text-zinc-200 tabular-nums">
              {historyTotal}
            </span>
          )}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'comparison'}
          id="tab-comparison" aria-controls="panel-comparison" tabIndex={activeTab === 'comparison' ? 0 : -1}
          data-testid="tab-comparison-btn"
          onClick={() => handleTabChange('comparison')}
          className={tabClass(activeTab === 'comparison')}
        >
          <BarChart3 size={15} aria-hidden="true" />
          <span>Strategy comparison</span>
        </button>
      </div>

      {feedback && (
        <div
          role="status"
          data-testid="dashboard-feedback"
          className={`flex items-center justify-between rounded-lg border p-3.5 text-xs font-medium ${
            feedback.type === 'success'
              ? 'border-emerald-800 bg-emerald-950/60 text-emerald-200'
              : 'border-red-800 bg-red-950/60 text-red-200'
          }`}
        >
          <div className="flex items-center gap-2">
            {feedback.type === 'success' ? (
              <CheckCircle2 size={16} className="shrink-0 text-emerald-400" aria-hidden="true" />
            ) : (
              <AlertCircle size={16} className="shrink-0 text-red-400" aria-hidden="true" />
            )}
            <span>{feedback.message}</span>
          </div>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="rounded p-1 text-zinc-400 hover:text-white"
            aria-label="Dismiss message"
          >
            <X size={14} aria-hidden="true" />
          </button>
        </div>
      )}

      <div id="panel-comparison" role="tabpanel" aria-labelledby="tab-comparison" hidden={activeTab !== 'comparison'}>
        {activeTab === 'comparison' && (
          <StrategyComparisonView
            summary={strategyQuery.data}
            isLoading={strategyQuery.isLoading}
            error={strategyQuery.error}
            errorMessage={reportErrorMessage(strategyQuery.error, 'load the strategy summary')}
            onRetry={() => void strategyQuery.refetch()}
            onExportCsv={(opts) => handleExport('strategy', opts)}
            exporting={exporting === 'strategy'}
            snapshots={availableSnapshots}
            selectedSnapshotId={selectedSnapshotId}
            onSnapshotChange={availableSnapshots.length > 0 ? handleSnapshotChange : null}
          />
        )}
      </div>
      <div id="panel-history" role="tabpanel" aria-labelledby="tab-history" hidden={activeTab !== 'history'} className="space-y-5">
        {activeTab === 'history' && (
          <>
            <ResultsProgressOverview
              progress={progressQuery.data}
              summary={resultsQuery.data?.summary}
              isFilteredScope={hasActiveHistoryFilters(filters) || Boolean(activeSnapshotId) || Boolean(experimentId)}
              isLoading={progressQuery.isLoading}
              error={progressQuery.error}
              errorMessage={reportErrorMessage(progressQuery.error, 'load run progress')}
              onRetry={() => void progressQuery.refetch()}
              activeStatusFilter={filters.status}
              onSelectStatusFilter={(status) =>
                updateFilters({ ...filters, status: filters.status === status ? 'ALL' : status })
              }
            />

            {resultsQuery.error && (
              <p
                role="status"
                data-testid="results-metrics-error"
                className="rounded-lg border border-amber-800 bg-amber-950/30 p-2.5 text-xs text-amber-200"
              >
                Per-run metrics are unavailable ({reportErrorMessage(resultsQuery.error, 'load run metrics')}). Metric
                columns show N/A until they load.
              </p>
            )}

            <ResultsFiltersBar
              filters={filters}
              onFilterChange={updateFilters}
              onResetFilters={handleResetFilters}
              availableModels={availableModels}
              availableProviders={availableProviders}
              snapshots={availableSnapshots}
              selectedSnapshotId={selectedSnapshotId}
              onSnapshotChange={availableSnapshots.length > 0 ? handleSnapshotChange : null}
              fieldErrors={fieldErrors}
              onExportRunsCsv={() => handleExport('runs')}
              onExportStrategyCsv={() => handleExport('strategy')}
              exporting={exporting}
              exportDisabled={exportDisabled}
              total={historyTotal}
            />

            <ResultsHistoryTable
              items={historyQuery.data?.items ?? []}
              total={historyTotal ?? 0}
              offset={offset}
              limit={HISTORY_PAGE_SIZE}
              isLoading={historyQuery.isLoading}
              error={historyQuery.error}
              errorMessage={reportErrorMessage(historyQuery.error, 'load run history')}
              onRetry={() => void historyQuery.refetch()}
              hasActiveFilters={hasActiveHistoryFilters(filters) || Boolean(activeSnapshotId)}
              onResetFilters={handleResetFilters}
              onPageChange={setOffset}
              resultsById={resultsById}
              onInspectRun={setInspectRun}
              onDeleteRun={(run) => {
                deleteMutation.reset()
                setRunToDelete(run)
              }}
            />
          </>
        )}
      </div>
      {inspectedExecution && (
        <ExecutionDetailModal
          execution={inspectedExecution}
          projectId={projectId}
          session={session}
          onRefresh={onRefresh}
          onExpire={onExpire}
          onClose={() => setInspectRun(null)}
          detailLoading={Boolean(executionId) && executionDetail.isLoading}
          detailStatus={executionId ? executionDetail.status : 'success'}
          detailError={executionDetail.error}
          onRetryDetail={() => void executionDetail.refetch()}
          cancelLabel={executionId ? 'Cancel Run' : 'Cancel generation job'}
          onCancelClick={canCancel && !cancelMutation.isPending
            ? () => cancelMutation.mutate({ executionId, jobId: inspectRun.job_id }) : undefined}
        />
      )}

      {runToDelete && (
        <DeleteRunDialog
          run={runToDelete}
          isDeleting={deleteMutation.isPending}
          errorMessage={deleteMutation.error ? reportErrorMessage(deleteMutation.error, 'delete the run') : ''}
          onConfirm={() => deleteMutation.mutate(runToDelete)}
          onCancel={() => {
            if (!deleteMutation.isPending) setRunToDelete(null)
          }}
        />
      )}
    </div>
  )
}

export default ResultsDashboardPage
