import { useEffect, useMemo, useState } from 'react'
import { Link, useLocation, useParams, useSearchParams } from 'react-router-dom'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertCircle, BarChart3, CheckCircle2, Folder, History, RefreshCw, X } from 'lucide-react'
import { ProjectPageHeader } from '../../components/projects/ProjectPageHeader'
import {
  ApiError,
  deleteReportRun,
  downloadRunsCsv,
  downloadStrategyComparisonCsv,
  getProject,
  getProjectResults,
  getReportHistory,
  getReportProgress,
  getStrategySummary,
} from '../../services/api'
import {
  EMPTY_HISTORY_FILTERS,
  HISTORY_PAGE_SIZE,
  downloadBlob,
  hasActiveHistoryFilters,
  historyQueryParams,
  reportErrorMessage,
  runsExportParams,
} from './report-metrics'
import { ResultsProgressOverview } from './ResultsProgressOverview'
import { ResultsFiltersBar } from './ResultsFiltersBar'
import { ResultsHistoryTable } from './ResultsHistoryTable'
import { StrategyComparisonView } from './StrategyComparisonView'
import { DeleteRunDialog } from './DeleteRunDialog'
import { ExecutionDetailModal } from '../executions/ExecutionDetailModal'

const POLL_MS = 10000
const FILTER_DEBOUNCE_MS = 300

function useDebouncedValue(value, delay) {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay)
    return () => clearTimeout(timer)
  }, [value, delay])
  return debounced
}

const tabClass = (active) => `flex items-center gap-2 border-b-2 px-4 py-2.5 text-xs font-medium transition cursor-pointer ${
  active ? 'border-indigo-500 bg-indigo-950/20 font-semibold text-indigo-400' : 'border-transparent text-slate-400 hover:border-slate-700 hover:text-slate-200'
}`

/**
 * UC-11 / UC-13 Results & Reports. Data sources (all server-side, owner-scoped):
 * progress `GET /reports/progress` (FR-RPT-001), history `GET /reports/history` (FR-RPT-003),
 * strategy summary `GET /reports/strategy-summary` (FR-EVL-006 / FR-RPT-004), server CSV exports (FR-RPT-005),
 * delete `DELETE /reports/runs/{id}` (FR-RPT-006) and `GET /reports/results` for per-run metrics + KPI summary.
 */
export function ResultsDashboardPage({ session, onExpire }) {
  const { projectId } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const experimentId = searchParams.get('experiment')
  const { state } = useLocation()
  const experimentFilters = typeof state?.experimentsSearch === 'string' ? state.experimentsSearch : ''
  const activeTab = searchParams.get('tab') === 'comparison' ? 'comparison' : 'history'
  const token = session?.accessToken
  const enabled = Boolean(token && projectId)
  const queryClient = useQueryClient()

  const [filters, setFilters] = useState(EMPTY_HISTORY_FILTERS)
  const debouncedFilters = useDebouncedValue(filters, FILTER_DEBOUNCE_MS)
  const [offset, setOffset] = useState(0)
  const [inspectRun, setInspectRun] = useState(null)
  const [runToDelete, setRunToDelete] = useState(null)
  const [exporting, setExporting] = useState(null)
  const [feedback, setFeedback] = useState(null)

  useEffect(() => {
    if (!feedback) return undefined
    const timer = setTimeout(() => setFeedback(null), 5000)
    return () => clearTimeout(timer)
  }, [feedback])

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

  const projectQuery = useQuery({
    queryKey: ['private', 'project', projectId],
    queryFn: ({ signal }) => getProject(token, projectId, signal),
    enabled, retry: false, gcTime: 0,
  })

  const progressQuery = useQuery({
    queryKey: ['private', 'report-progress', projectId],
    queryFn: ({ signal }) => getReportProgress(token, projectId, {}, signal),
    enabled: enabled && activeTab === 'history', retry: false, gcTime: 0, refetchInterval: POLL_MS,
  })

  const historyParams = historyQueryParams(debouncedFilters, { experimentId, limit: HISTORY_PAGE_SIZE, offset })
  const historyQuery = useQuery({
    queryKey: ['private', 'report-history', projectId, historyParams],
    queryFn: ({ signal }) => getReportHistory(token, projectId, historyParams, signal),
    enabled: enabled && activeTab === 'history', retry: false, gcTime: 0,
    placeholderData: keepPreviousData, refetchInterval: POLL_MS,
  })

  // Per-run metric states and the server KPI summary (FR-RPT-001/002); also feeds the Inspect drilldown.
  const resultsQuery = useQuery({
    queryKey: ['private', 'report-results', projectId],
    queryFn: ({ signal }) => getProjectResults(token, projectId, signal),
    enabled: enabled && activeTab === 'history', retry: false, gcTime: 0, refetchInterval: POLL_MS,
  })

  const strategyQuery = useQuery({
    queryKey: ['private', 'report-strategy-summary', projectId],
    queryFn: ({ signal }) => getStrategySummary(token, projectId, {}, signal),
    enabled: enabled && activeTab === 'comparison', retry: false, gcTime: 0,
  })

  const deleteMutation = useMutation({
    mutationFn: (run) => deleteReportRun(token, projectId, run.run_id),
    onSuccess: (_summary, run) => {
      setRunToDelete(null)
      setFeedback({ type: 'success', message: `Deleted the results of run ${run.run_id.slice(0, 8)}.` })
      return queryClient.invalidateQueries({ queryKey: ['private'], predicate: ({ queryKey }) =>
        typeof queryKey[1] === 'string' && queryKey[1].startsWith('report-') && queryKey[2] === projectId })
    },
  })

  const errors = [projectQuery.error, progressQuery.error, historyQuery.error, resultsQuery.error, strategyQuery.error, deleteMutation.error]
  const expired = errors.some((error) => error instanceof ApiError && error.status === 401)
  useEffect(() => {
    if (expired && onExpire) onExpire(session)
  }, [expired, onExpire, session])

  const runs = useMemo(() => resultsQuery.data?.runs ?? [], [resultsQuery.data])
  const resultsById = useMemo(() => new Map(runs.map((run) => [run.id, run])), [runs])
  const availableModels = useMemo(() => [...new Set(runs.map((run) => run.model).filter(Boolean))].sort(), [runs])
  const availableProviders = useMemo(() => [...new Set(runs.map((run) => run.provider).filter(Boolean))].sort(), [runs])

  const historyTotal = historyQuery.data?.total ?? null
  // A page emptied by a delete moves back to the last page that still has runs.
  useEffect(() => {
    if (historyTotal !== null && historyTotal > 0 && offset >= historyTotal) {
      setOffset(Math.max(0, Math.floor((historyTotal - 1) / HISTORY_PAGE_SIZE) * HISTORY_PAGE_SIZE))
    }
  }, [historyTotal, offset])

  const fieldErrors = historyQuery.error instanceof ApiError && historyQuery.error.status === 422 ? historyQuery.error.fields ?? {} : {}

  async function handleExport(kind) {
    setExporting(kind)
    try {
      const file = kind === 'runs'
        ? await downloadRunsCsv(token, projectId, runsExportParams(filters, { experimentId }))
        : await downloadStrategyComparisonCsv(token, projectId)
      downloadBlob(file.blob, file.filename)
      setFeedback({ type: 'success', message: `Downloaded ${file.filename}.` })
    } catch (error) {
      if (error instanceof ApiError && error.status === 401 && onExpire) onExpire(session)
      setFeedback({ type: 'error', message: reportErrorMessage(error, 'create the CSV export') })
    } finally {
      setExporting(null)
    }
  }

  function retryHistoryTab() {
    void progressQuery.refetch()
    void historyQuery.refetch()
    void resultsQuery.refetch()
  }

  const refreshing = activeTab === 'history'
    ? progressQuery.isFetching || historyQuery.isFetching || resultsQuery.isFetching
    : strategyQuery.isFetching

  return (
    <div className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-9" data-testid="results-dashboard-page">
      <ProjectPageHeader projectId={projectId} projectName={projectQuery.data?.name} title="Results & Reports"
        description={experimentId ? 'Run history and quality metrics for the selected experiment.' : 'Run progress, history and quality metrics.'}
        actions={(
          <div className="flex items-center gap-2">
            <button type="button" data-testid="refresh-results-btn" disabled={refreshing}
              onClick={() => (activeTab === 'history' ? retryHistoryTab() : void strategyQuery.refetch())}
              className="inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-lg border border-slate-700 bg-slate-800/90 px-3.5 py-2 text-xs font-medium text-slate-200 transition hover:bg-slate-700 hover:text-white disabled:opacity-50">
              <RefreshCw size={14} className={refreshing ? 'animate-spin' : ''} aria-hidden="true" />
              <span>{refreshing ? 'Refreshing…' : 'Refresh'}</span>
            </button>
            {experimentId && (
              <Link to={{ pathname: `/projects/${encodeURIComponent(projectId)}/experiments`, search: experimentFilters }}
                className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-medium text-slate-300 transition hover:bg-slate-800 hover:text-white">
                <Folder size={14} aria-hidden="true" />
                <span>Back to experiments</span>
              </Link>
            )}
          </div>
        )} />

      <div className="flex gap-1 border-b border-slate-800" role="tablist" data-testid="dashboard-view-tabs">
        <button type="button" role="tab" aria-selected={activeTab === 'history'} data-testid="tab-history-btn"
          onClick={() => handleTabChange('history')} className={tabClass(activeTab === 'history')}>
          <History size={15} aria-hidden="true" />
          <span>Progress & history</span>
          {historyTotal !== null && (
            <span className="rounded-full bg-slate-800 px-1.5 font-mono text-[10px] text-slate-300">{historyTotal}</span>
          )}
        </button>
        <button type="button" role="tab" aria-selected={activeTab === 'comparison'} data-testid="tab-comparison-btn"
          onClick={() => handleTabChange('comparison')} className={tabClass(activeTab === 'comparison')}>
          <BarChart3 size={15} aria-hidden="true" />
          <span>Strategy comparison</span>
        </button>
      </div>

      {feedback && (
        <div role="status" data-testid="dashboard-feedback"
          className={`flex items-center justify-between rounded-xl border p-3.5 text-xs font-medium ${
            feedback.type === 'success' ? 'border-emerald-800/80 bg-emerald-950/60 text-emerald-200' : 'border-rose-800/80 bg-rose-950/60 text-rose-200'
          }`}>
          <div className="flex items-center gap-2">
            {feedback.type === 'success'
              ? <CheckCircle2 size={16} className="shrink-0 text-emerald-400" aria-hidden="true" />
              : <AlertCircle size={16} className="shrink-0 text-rose-400" aria-hidden="true" />}
            <span>{feedback.message}</span>
          </div>
          <button type="button" onClick={() => setFeedback(null)} className="rounded p-1 text-slate-400 hover:text-white" aria-label="Dismiss message">
            <X size={14} aria-hidden="true" />
          </button>
        </div>
      )}

      {activeTab === 'comparison' ? (
        <StrategyComparisonView
          summary={strategyQuery.data}
          isLoading={strategyQuery.isLoading}
          error={strategyQuery.error}
          errorMessage={reportErrorMessage(strategyQuery.error, 'load the strategy summary')}
          onRetry={() => void strategyQuery.refetch()}
          onExportCsv={() => handleExport('strategy')}
          exporting={exporting === 'strategy'}
        />
      ) : (
        <>
          <ResultsProgressOverview
            progress={progressQuery.data}
            summary={resultsQuery.data?.summary}
            isLoading={progressQuery.isLoading}
            error={progressQuery.error}
            errorMessage={reportErrorMessage(progressQuery.error, 'load run progress')}
            onRetry={() => void progressQuery.refetch()}
            activeStatusFilter={filters.status}
            onSelectStatusFilter={(status) => updateFilters({ ...filters, status: filters.status === status ? 'ALL' : status })}
          />

          {resultsQuery.error && (
            <p role="status" data-testid="results-metrics-error" className="rounded-lg border border-amber-800/70 bg-amber-950/30 p-2.5 text-xs text-amber-200">
              Per-run metrics are unavailable ({reportErrorMessage(resultsQuery.error, 'load run metrics')}). Metric columns show N/A until they load.
            </p>
          )}

          <ResultsFiltersBar
            filters={filters}
            onFilterChange={updateFilters}
            onResetFilters={() => updateFilters(EMPTY_HISTORY_FILTERS)}
            availableModels={availableModels}
            availableProviders={availableProviders}
            fieldErrors={fieldErrors}
            onExportRunsCsv={() => handleExport('runs')}
            onExportStrategyCsv={() => handleExport('strategy')}
            exporting={exporting}
            exportDisabled={historyTotal === 0}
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
            hasActiveFilters={hasActiveHistoryFilters(filters)}
            onResetFilters={() => updateFilters(EMPTY_HISTORY_FILTERS)}
            onPageChange={setOffset}
            resultsById={resultsById}
            onInspectRun={setInspectRun}
            onDeleteRun={(run) => { deleteMutation.reset(); setRunToDelete(run) }}
          />
        </>
      )}

      {inspectRun && (
        <ExecutionDetailModal execution={inspectRun} onClose={() => setInspectRun(null)} onCancelClick={() => setInspectRun(null)} />
      )}

      {runToDelete && (
        <DeleteRunDialog
          run={runToDelete}
          isDeleting={deleteMutation.isPending}
          errorMessage={deleteMutation.error ? reportErrorMessage(deleteMutation.error, 'delete the run') : ''}
          onConfirm={() => deleteMutation.mutate(runToDelete)}
          onCancel={() => { if (!deleteMutation.isPending) setRunToDelete(null) }}
        />
      )}
    </div>
  )
}

export default ResultsDashboardPage
