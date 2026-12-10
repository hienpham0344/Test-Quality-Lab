import { ListSkeleton } from '../../components/common/ListSkeleton'
import { ProjectPageHeader } from '../../components/projects/ProjectPageHeader'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useParams, useSearchParams, Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  AlertCircle,
  BarChart3,
  CheckCircle2,
  Folder,
  History,
  RefreshCw,
  X,
} from 'lucide-react'
import { AuthApiError, getProject, getProjectResults, getStrategySummary, listExperimentSnapshots, withSessionRefresh } from '../../services/api'
import {
  assessComparability,
  computeStrategyComparison,
  downloadBlob,
  exportResultsToCSV,
  exportResultsToJSON,
  exportStrategyComparisonToCSV,
  filterResults,
  sortResults,
} from './report-metrics'
import { ResultsProgressOverview } from './ResultsProgressOverview'
import { ResultsFiltersBar } from './ResultsFiltersBar'
import { ResultsHistoryTable } from './ResultsHistoryTable'
import { StrategyComparisonView } from './StrategyComparisonView'
import { ExecutionDetailModal } from '../executions/ExecutionDetailModal'

export function ResultsDashboardPage({ session, onExpire, onRefresh }) {
  const { projectId } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const experimentId = searchParams.get('experiment')
  const { state } = useLocation()
  const experimentFilters = typeof state?.experimentsSearch === 'string' ? state.experimentsSearch : ''

  // Tab State: 'history' (FR-RPT-001/002/003) or 'comparison' (FR-RPT-004/005)
  const activeTab = searchParams.get('tab') === 'comparison' ? 'comparison' : 'history'

  const handleTabChange = (newTab) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      if (newTab === 'comparison') next.set('tab', 'comparison')
      else next.delete('tab')
      return next
    })
  }

  // Filters State (FR-RPT-003)
  const [filters, setFilters] = useState({
    searchQuery: '',
    status: 'ALL',
    strategy: 'ALL',
    model: 'ALL',
    qualityFilter: 'ALL',
    dateRange: 'ALL',
  })

  // Sorting State
  const [sortKey, setSortKey] = useState('date')
  const [sortDirection, setSortDirection] = useState('desc')

  // Snapshot scope for Strategy Comparison tab
  const [selectedSnapshotId, setSelectedSnapshotId] = useState('ALL')

  useEffect(() => {
    setSelectedSnapshotId('ALL')
  }, [projectId, experimentId])

  // Selected run for full inspection modal (FR-RPT-002)
  const [selectedRunForInspect, setSelectedRunForInspect] = useState(null)

  // Notification / Toast Feedback
  const [feedback, setFeedback] = useState(null) // { type: 'success' | 'error', message: string }

  // Clear feedback after 4 seconds
  useEffect(() => {
    if (!feedback) return
    const timer = setTimeout(() => setFeedback(null), 4000)
    return () => clearTimeout(timer)
  }, [feedback])

  const [expired, setExpired] = useState(false)
  const refreshInFlightRef = useRef(null)
  const expiredSessionRef = useRef(null)
  const hasExpiredRef = useRef(false)

  useEffect(() => {
    if (session?.accessToken) {
      setExpired(false)
      expiredSessionRef.current = null
      hasExpiredRef.current = false
    }
  }, [session?.accessToken])

  async function requestAuthed(call) {
    let attemptedSession = session
    const refreshSession = onRefresh && (async (staleSession) => {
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
      if (error instanceof AuthApiError && error.status === 401) {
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

  // Query Project Info
  const projectQuery = useQuery({
    queryKey: ['private', 'project', projectId],
    queryFn: ({ signal }) => requestAuthed((token) => getProject(token, projectId, signal)),
    enabled: Boolean(session?.accessToken && projectId) && !expired,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })

  // Query project results (FR-RPT-001/002/003): every generation run with its evaluated metrics.
  const resultsQuery = useQuery({
    queryKey: ['private', 'report-results', projectId, experimentId],
    queryFn: async ({ signal }) => {
      const resultsPromise = requestAuthed((token) => getProjectResults(token, projectId, signal))
      if (!experimentId) return resultsPromise
      const [data, snapshots] = await Promise.all([
        resultsPromise,
        requestAuthed((token) => listExperimentSnapshots(token, projectId, experimentId, signal)),
      ])
      const snapshotIds = new Set(snapshots.map(({ id }) => id))
      return {
        ...data,
        runs: data.runs.filter((run) => snapshotIds.has(run.snapshot_id)),
        experimentSnapshots: snapshots,
      }
    },
    enabled: Boolean(session?.accessToken && projectId) && !expired,
    retry: false,
    gcTime: 0,
    refetchInterval: ({ state }) =>
      expired || [401, 403, 404, 501].includes(state.error?.status) ? false : 10000, // Background poll every 10s for active runs
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })

  // Query backend strategy summary only when Comparison tab is active (preserves History-tab mount invariants)
  const strategySummaryQuery = useQuery({
    queryKey: ['private', 'strategy-summary', projectId, experimentId, selectedSnapshotId],
    queryFn: ({ signal }) =>
      requestAuthed((token) =>
        getStrategySummary(
          token,
          projectId,
          {
            experimentId: experimentId || undefined,
            snapshotId: selectedSnapshotId !== 'ALL' ? selectedSnapshotId : undefined,
          },
          signal,
        ),
      ),
    enabled: Boolean(session?.accessToken && projectId) && !expired && activeTab === 'comparison',
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })

  const isAuthExpired =
    expired ||
    (projectQuery.error instanceof AuthApiError && projectQuery.error.status === 401) ||
    (resultsQuery.error instanceof AuthApiError && resultsQuery.error.status === 401) ||
    (activeTab === 'comparison' &&
      strategySummaryQuery.error instanceof AuthApiError &&
      strategySummaryQuery.error.status === 401)

  const runs = useMemo(() => resultsQuery.data?.runs ?? [], [resultsQuery.data])
  const availableSnapshots = useMemo(() => {
    const byId = new Map()
    for (const snap of resultsQuery.data?.experimentSnapshots || []) {
      if (snap?.id) byId.set(snap.id, snap)
    }
    for (const r of runs) {
      if (r?.snapshot_id && !byId.has(r.snapshot_id)) {
        byId.set(r.snapshot_id, {
          id: r.snapshot_id,
          dataset_name: r.dataset_name,
          dataset_revision: r.dataset_revision,
        })
      }
    }
    return Array.from(byId.values())
  }, [resultsQuery.data, runs])
  const projectName = projectQuery.data?.name || 'Project'

  // Filter options come only from models that actually ran (no placeholder model names).
  const availableModels = useMemo(() => {
    const set = new Set()
    for (const r of runs) {
      if (r.model) set.add(r.model)
    }
    return Array.from(set).sort()
  }, [runs])

  // Filtered and Sorted runs
  const filteredRuns = useMemo(() => {
    return filterResults(runs, filters)
  }, [runs, filters])

  const sortedAndFilteredRuns = useMemo(() => {
    return sortResults(filteredRuns, sortKey, sortDirection)
  }, [filteredRuns, sortKey, sortDirection])

  // Handlers
  function handleResetFilters() {
    setFilters({
      searchQuery: '',
      status: 'ALL',
      strategy: 'ALL',
      model: 'ALL',
      qualityFilter: 'ALL',
      dateRange: 'ALL',
    })
  }

  function handleExportCSV() {
    try {
      const csv = exportResultsToCSV(sortedAndFilteredRuns)
      const filename = `results-${projectId}-${new Date().toISOString().slice(0, 10)}.csv`
      downloadBlob(csv, filename, 'text/csv;charset=utf-8;')
      setFeedback({
        type: 'success',
        message: `Successfully exported ${sortedAndFilteredRuns.length} runs to ${filename}.`,
      })
    } catch (err) {
      setFeedback({
        type: 'error',
        message: `Failed to export CSV: ${err.message}`,
      })
    }
  }

  function handleExportJSON() {
    try {
      const json = exportResultsToJSON(sortedAndFilteredRuns)
      const filename = `results-${projectId}-${new Date().toISOString().slice(0, 10)}.json`
      downloadBlob(json, filename, 'application/json;charset=utf-8;')
      setFeedback({
        type: 'success',
        message: `Successfully exported ${sortedAndFilteredRuns.length} runs to ${filename}.`,
      })
    } catch (err) {
      setFeedback({
        type: 'error',
        message: `Failed to export JSON: ${err.message}`,
      })
    }
  }

  function handleExportComparisonCSV() {
    try {
      const selectedKeys = filters.strategy !== 'ALL' ? [filters.strategy] : undefined
      const baselineKey = filters.strategy !== 'ALL' ? filters.strategy : 'L1'
      const hasHistoryRowFilters =
        filters.status !== 'ALL' ||
        filters.qualityFilter !== 'ALL' ||
        filters.searchQuery.trim() !== '' ||
        filters.dateRange !== 'ALL'
      const canUseLoadedSummary =
        !hasHistoryRowFilters &&
        filters.strategy === 'ALL' &&
        selectedSnapshotId === 'ALL' &&
        Boolean(strategySummaryQuery.data)
      const comp = computeStrategyComparison(sortedAndFilteredRuns, {
        model: filters.model,
        baselineKey,
        ...(selectedKeys ? { selectedKeys } : {}),
      })
      const audit = assessComparability(
        sortedAndFilteredRuns,
        comp.strategies,
        filters.model,
        canUseLoadedSummary ? strategySummaryQuery.data : null,
      )
      const provenanceScope = canUseLoadedSummary
        ? 'Backend Strategy Summary + Run Provenance (History unfiltered)'
        : hasHistoryRowFilters
        ? 'Client-side Run Provenance (History filtered)'
        : 'Client-side Run Provenance (History)'
      const csv = exportStrategyComparisonToCSV(comp, audit, {
        ...(experimentId && availableSnapshots.length > 0
          ? { snapshotScope: `Experiment Snapshots (${availableSnapshots.length})` }
          : {}),
        provenanceScope,
      })
      const filename = `strategy-comparison-${projectId}-${new Date().toISOString().slice(0, 10)}.csv`
      downloadBlob(csv, filename, 'text/csv;charset=utf-8;')
      setFeedback({
        type: 'success',
        message: `Successfully exported filtered strategy comparison (${sortedAndFilteredRuns.length} runs) to ${filename}.`,
      })
    } catch (err) {
      setFeedback({
        type: 'error',
        message: `Failed to export strategy comparison CSV: ${err.message}`,
      })
    }
  }

  return (
    <div className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-9" data-testid="results-dashboard-page">
      <ProjectPageHeader projectId={projectId} projectName={projectQuery.data?.name} title="Results & Reports"
        description={experimentId ? 'Run history and quality metrics for the selected experiment.' : 'Run history and quality metrics.'}
        actions={(
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                void resultsQuery.refetch()
                void projectQuery.refetch()
                if (activeTab === 'comparison') {
                  void strategySummaryQuery.refetch()
                }
              }}
              disabled={resultsQuery.isFetching}
              data-testid="refresh-results-btn"
              className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-slate-700 bg-slate-800/90 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700 hover:text-white disabled:opacity-50 transition cursor-pointer"
              title="Refresh results history"
            >
              <RefreshCw size={14} className={resultsQuery.isFetching ? 'animate-spin' : ''} />
              <span>{resultsQuery.isFetching ? 'Refreshing...' : 'Refresh'}</span>
            </button>
            {experimentId && (
              <Link
                to={{ pathname: `/projects/${encodeURIComponent(projectId)}/experiments`, search: experimentFilters }}
                className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800 hover:text-white transition"
              >
                <Folder size={14} />
                <span>Back to experiments</span>
              </Link>
            )}
          </div>
        )} />

      {/* Navigation Tabs: History & Runs vs Strategy Comparison */}
      <div className="flex border-b border-slate-800 gap-1" data-testid="dashboard-view-tabs">
        <button
          type="button"
          data-testid="tab-history-btn"
          onClick={() => handleTabChange('history')}
          className={`flex items-center gap-2 border-b-2 px-4 py-2.5 text-xs font-medium transition cursor-pointer ${
            activeTab === 'history'
              ? 'border-indigo-500 text-indigo-400 font-semibold bg-indigo-950/20'
              : 'border-transparent text-slate-400 hover:border-slate-700 hover:text-slate-200'
          }`}
        >
          <History size={15} />
          <span>Execution History & Runs</span>
          <span className="rounded-full bg-slate-800 px-1.5 py-0.2 text-[10px] font-mono text-slate-300">
            {runs.length}
          </span>
        </button>

        <button
          type="button"
          data-testid="tab-comparison-btn"
          onClick={() => handleTabChange('comparison')}
          className={`flex items-center gap-2 border-b-2 px-4 py-2.5 text-xs font-medium transition cursor-pointer ${
            activeTab === 'comparison'
              ? 'border-indigo-500 text-indigo-400 font-semibold bg-indigo-950/20'
              : 'border-transparent text-slate-400 hover:border-slate-700 hover:text-slate-200'
          }`}
        >
          <BarChart3 size={15} />
          <span>Strategy comparison</span>
        </button>
      </div>

      {/* Toast Feedback Notification */}
      {feedback && (
        <div
          role="status"
          data-testid="dashboard-feedback"
          className={`flex items-center justify-between rounded-xl border p-3.5 text-xs font-medium animate-in fade-in duration-200 ${
            feedback.type === 'success'
              ? 'border-emerald-800/80 bg-emerald-950/60 text-emerald-200'
              : 'border-rose-800/80 bg-rose-950/60 text-rose-200'
          }`}
        >
          <div className="flex items-center gap-2">
            {feedback.type === 'success' ? (
              <CheckCircle2 size={16} className="text-emerald-400 shrink-0" />
            ) : (
              <AlertCircle size={16} className="text-rose-400 shrink-0" />
            )}
            <span>{feedback.message}</span>
          </div>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="rounded p-1 text-slate-400 hover:text-white"
            aria-label="Dismiss message"
          >
            <X size={14} />
          </button>
        </div>
      )}

      {/* Loading & Error States */}
      {(resultsQuery.isLoading || isAuthExpired) ? (
        <ListSkeleton label="Loading results history and metrics…" columns={5}
          className="rounded-xl border border-slate-800 bg-slate-900" testId="results-loading-state" />
      ) : resultsQuery.isError ? (
        <div data-testid="results-error-state" className="rounded-xl border border-rose-800/80 bg-rose-950/30 p-6 text-center">
          <AlertCircle size={32} className="mx-auto text-rose-400 mb-2" />
          <h3 className="text-sm font-semibold text-white">Failed to load execution results</h3>
          <p className="mt-1 text-xs text-rose-300 max-w-md mx-auto">
            {resultsQuery.error?.message || 'An unexpected error occurred while loading results.'}
          </p>
          <button
            type="button"
            onClick={() => resultsQuery.refetch()}
            className="mt-4 inline-flex items-center gap-2 rounded-lg bg-slate-800 px-4 py-2 text-xs font-medium text-white hover:bg-slate-700"
          >
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      ) : activeTab === 'comparison' ? (
        /* FR-RPT-004 & FR-RPT-005: Strategy Comparison Charts, Matrix & Export View */
        <StrategyComparisonView
          runs={runs}
          projectId={projectId}
          projectName={projectName}
          onFeedback={setFeedback}
          strategySummary={strategySummaryQuery.data ?? null}
          strategySummaryLoading={strategySummaryQuery.isLoading}
          strategySummaryError={strategySummaryQuery.error}
          onRetryStrategySummary={() => strategySummaryQuery.refetch()}
          snapshots={availableSnapshots}
          selectedSnapshotId={selectedSnapshotId}
          onSelectSnapshotId={setSelectedSnapshotId}
        />
      ) : (
        <>
          {/* FR-RPT-001: Progress and KPI Summary Overview */}
          <ResultsProgressOverview
            runs={runs}
            activeStatusFilter={filters.status}
            onSelectStatusFilter={(newStatus) =>
              setFilters((prev) => ({
                ...prev,
                status: prev.status === newStatus ? 'ALL' : newStatus,
              }))
            }
          />

          {/* FR-RPT-003: Filters, Search, Sorting, and Export Bar */}
          <ResultsFiltersBar
            filters={filters}
            onFilterChange={setFilters}
            sortKey={sortKey}
            sortDirection={sortDirection}
            onSortChange={(key, dir) => {
              setSortKey(key)
              setSortDirection(dir)
            }}
            availableModels={availableModels}
            onResetFilters={handleResetFilters}
            onExportCSV={handleExportCSV}
            onExportJSON={handleExportJSON}
            onExportComparisonCSV={handleExportComparisonCSV}
            totalFiltered={sortedAndFilteredRuns.length}
            totalUnfiltered={runs.length}
          />

          {/* FR-RPT-002: History Data Table with Inspection Action */}
          <ResultsHistoryTable
            runs={sortedAndFilteredRuns}
            unfilteredCount={runs.length}
            onInspectRun={(targetRun) => setSelectedRunForInspect(targetRun)}
            onResetFilters={handleResetFilters}
          />
        </>
      )}

      {/* Drilldown Inspection Modal (Reusing UC-08/UC-09/UC-10 ExecutionDetailModal) */}
      {selectedRunForInspect && (
        <ExecutionDetailModal
          execution={selectedRunForInspect}
          projectId={projectId}
          session={session}
          onRefresh={onRefresh}
          onExpire={onExpire}
          onClose={() => setSelectedRunForInspect(null)}
          onCancelClick={() => {
            // Cancellation in results dashboard is disabled or informational
            setSelectedRunForInspect(null)
          }}
        />
      )}
    </div>
  )
}

export default ResultsDashboardPage
