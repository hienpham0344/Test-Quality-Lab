import { ListSkeleton } from '../../components/common/ListSkeleton'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useInRouterContext, useSearchParams } from 'react-router-dom'
import {
  AlertCircle,
  Ban,
  CheckCircle2,
  Play,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  X,
} from 'lucide-react'
import {
  AuthApiError,
  cancelExecution,
  getExecution,
  getGenerationProgress,
  listDatasets,
  listExecutions,
  listPythonSources,
  triggerExecution,
  withSessionRefresh,
} from '../../services/api'
import { useRunOrdinals } from '../reports/use-run-ordinals'
import { ExecutionCard } from './ExecutionCard'
import { CancelExecutionModal } from './CancelExecutionModal'
import { ExecutionDetailModal } from './ExecutionDetailModal'
import { TriggerExecutionModal } from './TriggerExecutionModal'
import { describeExecutionError } from './execution-errors'

function ExecutionsManagerInner({ session, projectId, onExpire, onRefresh, linkedRunId = null }) {
  const queryClient = useQueryClient()

  // State
  const [filterTab, setFilterTab] = useState('ALL') // ALL | ACTIVE | COMPLETED | CANCELLED | FAILED
  const [searchQuery, setSearchQuery] = useState('')
  const [selectedForCancel, setSelectedForCancel] = useState(null)
  const [selectedForInspect, setSelectedForInspect] = useState(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState(null)
  const [isTriggerModalOpen, setIsTriggerModalOpen] = useState(false)
  const [preselectedRunId, setPreselectedRunId] = useState(null)
  const [isCancelling, setIsCancelling] = useState(false)
  const [isTriggering, setIsTriggering] = useState(false)
  const [feedback, setFeedback] = useState(null) // { type: 'success' | 'error', message: string }
  const [expired, setExpired] = useState(false)
  const refreshInFlightRef = useRef(null)
  const expiredSessionRef = useRef(null)
  const hasExpiredRef = useRef(false)
  const cancellingRef = useRef(false)
  const triggeringRef = useRef(false)
  const handledRunIdRef = useRef(null)
  const inspectAbortRef = useRef(null)
  const inspectReqIdRef = useRef(0)

  useEffect(() => {
    if (session?.accessToken) {
      setExpired(false)
      expiredSessionRef.current = null
      hasExpiredRef.current = false
    }
  }, [session?.accessToken])

  useEffect(() => {
    return () => {
      inspectAbortRef.current?.abort()
    }
  }, [])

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

  // Query executions
  const executionsQuery = useQuery({
    queryKey: ['private', 'executions', projectId],
    queryFn: ({ signal }) => requestAuthed((token) => listExecutions(token, projectId, signal)),
    enabled: Boolean(session?.accessToken && projectId) && !expired,
    retry: false,
    gcTime: 0,
    refetchInterval: ({ state }) =>
      expired || [401, 403, 404, 501].includes(state.error?.status) ? false : 5000,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })

  // Query datasets & sources for trigger modal
  const datasetsQuery = useQuery({
    queryKey: ['private', 'datasets', projectId],
    queryFn: ({ signal }) => requestAuthed((token) => listDatasets(token, projectId, signal)),
    enabled: Boolean(session?.accessToken && projectId) && !expired,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })

  const sourcesQuery = useQuery({
    queryKey: ['private', 'sources', projectId],
    queryFn: ({ signal }) => requestAuthed((token) => listPythonSources(token, projectId, signal)),
    enabled: Boolean(session?.accessToken && projectId) && !expired,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })

  const generationQuery = useQuery({
    queryKey: ['private', 'generation', projectId],
    queryFn: ({ signal }) => requestAuthed((token) => getGenerationProgress(token, projectId, signal)),
    enabled:
      Boolean(session?.accessToken && projectId) &&
      !expired &&
      (isTriggerModalOpen || Boolean(linkedRunId)),
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })

  useEffect(() => {
    if (!linkedRunId) {
      handledRunIdRef.current = null
      return
    }
    if (handledRunIdRef.current === linkedRunId) return

    if (generationQuery.isError) {
      if (generationQuery.error instanceof AuthApiError && generationQuery.error.status === 401) {
        return
      }
      handledRunIdRef.current = linkedRunId
      setFeedback({
        type: 'error',
        message: generationQuery.error?.message || 'Failed to load generation runs for the selected artifact.',
      })
      return
    }

    if (generationQuery.isSuccess) {
      handledRunIdRef.current = linkedRunId
      const target = (generationQuery.data?.runs || []).find((r) => r.id === linkedRunId)
      if (target?.status === 'COMPLETED' && target?.artifact_eligible === true) {
        setPreselectedRunId(linkedRunId)
        setIsTriggerModalOpen(true)
      } else if (target) {
        setFeedback({
          type: 'error',
          message: `Generation run ${linkedRunId} is not eligible for execution (status: ${target.status}).`,
        })
      } else {
        setFeedback({
          type: 'error',
          message: `Generation run ${linkedRunId} was not found in this project.`,
        })
      }
    }
  }, [
    linkedRunId,
    generationQuery.isSuccess,
    generationQuery.isError,
    generationQuery.data,
    generationQuery.error,
  ])

  const executions = useMemo(() => executionsQuery.data || [], [executionsQuery.data])
  const ordinals = useRunOrdinals(projectId, requestAuthed,
    !expired && executions.some((item) => item.generation_run_id && item.ordinal == null))

  const siblingExecutionCount = useMemo(() => {
    if (!selectedForInspect?.generation_run_id) return 1
    const count = executions.filter(
      (e) => e.generation_run_id === selectedForInspect.generation_run_id,
    ).length
    return count > 0 ? count : 1
  }, [executions, selectedForInspect?.generation_run_id])

  // Filtered list
  const filteredExecutions = useMemo(() => {
    return executions.filter((exec) => {
      // Tab filter
      if (filterTab === 'ACTIVE') {
        if (!['RUNNING', 'QUEUED', 'PENDING', 'PAUSED', 'CANCELLING'].includes(exec.status)) {
          return false
        }
      } else if (filterTab === 'COMPLETED') {
        if (exec.status !== 'COMPLETED') return false
      } else if (filterTab === 'CANCELLED') {
        if (exec.status !== 'CANCELLED') return false
      } else if (filterTab === 'FAILED') {
        if (!['FAILED', 'TIMEOUT'].includes(exec.status)) return false
      } else if (filterTab === 'BLOCKED') {
        if (exec.status !== 'BLOCKED') return false
      }

      // Text search
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase().trim()
        const matchesName = exec.suite_name?.toLowerCase().includes(q)
        const matchesId = exec.id?.toLowerCase().includes(q)
        const matchesDataset = exec.dataset_name?.toLowerCase().includes(q)
        if (!matchesName && !matchesId && !matchesDataset) return false
      }

      return true
    })
  }, [executions, filterTab, searchQuery])

  // Inspect handler (FE-06: fetch full ExecutionOutput detail=True)
  async function handleInspectClick(target) {
    if (!target) return
    inspectAbortRef.current?.abort()
    const controller = new AbortController()
    inspectAbortRef.current = controller
    const reqId = ++inspectReqIdRef.current

    setSelectedForInspect(target)
    setDetailError(null)
    setDetailLoading(true)

    try {
      const detail = await requestAuthed((token) =>
        getExecution(token, projectId, target.id, controller.signal),
      )
      if (reqId !== inspectReqIdRef.current || controller.signal.aborted) return
      if (detail && !Array.isArray(detail) && detail.id) {
        setSelectedForInspect(detail)
      }
    } catch (err) {
      if (err?.name === 'AbortError' || reqId !== inspectReqIdRef.current) return
      if (err instanceof AuthApiError && err.status === 401) return
      setDetailError(err)
    } finally {
      if (reqId === inspectReqIdRef.current) {
        setDetailLoading(false)
      }
    }
  }

  function handleCloseInspect() {
    inspectAbortRef.current?.abort()
    inspectReqIdRef.current += 1
    setSelectedForInspect(null)
    setDetailLoading(false)
    setDetailError(null)
  }

  // Cancellation handler
  async function handleConfirmCancel(reason) {
    if (!selectedForCancel || cancellingRef.current) return
    cancellingRef.current = true
    setIsCancelling(true)
    try {
      const updated = await requestAuthed((token) =>
        cancelExecution(
          token,
          projectId,
          selectedForCancel.id,
          { reason }
        )
      )
      // Invalidate queries to refresh list
      await queryClient.invalidateQueries({
        queryKey: ['private', 'executions', projectId],
      })
      // If inspect modal was open on this execution, preserve cases/logs if omitted
      if (selectedForInspect?.id === selectedForCancel.id) {
        setSelectedForInspect((prev) =>
          prev
            ? {
                ...prev,
                ...updated,
                cases: updated?.cases?.length ? updated.cases : prev.cases,
                logs: updated?.logs?.length ? updated.logs : prev.logs,
              }
            : updated,
        )
      }
      setSelectedForCancel(null)
      setFeedback({
        type: 'success',
        message:
          updated?.status === 'CANCELLING'
            ? `Cancellation requested for execution run ${selectedForCancel.id} (terminating runner…).`
            : `Execution run ${selectedForCancel.id} was cancelled successfully.`,
      })
    } catch (err) {
      if (err instanceof AuthApiError && err.status === 401) return
      setFeedback({ type: 'error', message: describeExecutionError(err, 'cancel the run') })
    } finally {
      cancellingRef.current = false
      setIsCancelling(false)
    }
  }

  // Trigger handler
  async function handleConfirmTrigger(formData) {
    if (triggeringRef.current) return
    triggeringRef.current = true
    setIsTriggering(true)
    try {
      const created = await requestAuthed((token) => triggerExecution(token, projectId, formData))
      await queryClient.invalidateQueries({
        queryKey: ['private', 'executions', projectId],
      })
      setIsTriggerModalOpen(false)
      setPreselectedRunId(null)
      setFeedback({
        type: 'success',
        message: `Execution run ${created.id} was recorded. While the sandbox is disabled it will end as BLOCKED and nothing is executed.`,
      })
    } catch (err) {
      if (err instanceof AuthApiError && err.status === 401) return
      // A 503 still records a FAILED run (BROKER_ENQUEUE_FAILED): refresh the list so it appears.
      if (err instanceof AuthApiError && err.status === 503) {
        setIsTriggerModalOpen(false)
        setPreselectedRunId(null)
        void queryClient.invalidateQueries({ queryKey: ['private', 'executions', projectId] })
      }
      setFeedback({ type: 'error', message: describeExecutionError(err, 'start the run') })
    } finally {
      triggeringRef.current = false
      setIsTriggering(false)
    }
  }

  const sandboxEnabled = useMemo(
    () => executions.some((e) => e.sandbox_policy?.execution_enabled === true),
    [executions],
  )

  return (
    <div className="space-y-6">
      {/* Sandbox Security Gate Notice (NFR-SEC-002) */}
      {sandboxEnabled ? (
        <section
          data-tour="executions-banner"
          aria-labelledby="sandbox-notice-title"
          className="rounded-lg border border-emerald-800/70 bg-emerald-950/25 p-4"
        >
          <div className="flex items-start gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-emerald-900/40 border border-emerald-700/60 text-emerald-300">
              <ShieldCheck size={20} aria-hidden="true" />
            </div>
            <div className="space-y-1.5">
              <h2 id="sandbox-notice-title" className="text-sm font-semibold text-emerald-200">
                Sandbox execution policy: Isolated Docker runtime active
              </h2>
              <ul className="list-disc pl-4 text-xs text-emerald-300/90 leading-relaxed space-y-0.5">
                <li>Runs execute via the authenticated host launcher inside a digest-pinned container (<span className="font-mono">network=none</span>, UID <span className="font-mono">65534</span>, read-only rootfs, custom seccomp).</li>
                <li>Resource limits enforce 1 CPU, 1 GiB RAM, 128 PIDs, <span className="font-mono">noexec</span> tmpfs, and a 60s deadline.</li>
                <li>Verified JUnit, statement/branch coverage, and AST mutation scores are recorded per execution.</li>
              </ul>
            </div>
          </div>
        </section>
      ) : (
        <section
          data-tour="executions-banner"
          aria-labelledby="sandbox-notice-title"
          className="rounded-lg border border-amber-800 bg-amber-950/30 p-4"
        >
          <div className="flex items-start gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-amber-900/50 border border-amber-700/60 text-amber-300">
              <ShieldAlert size={20} aria-hidden="true" />
            </div>
            <div className="space-y-1.5">
              <h2 id="sandbox-notice-title" className="text-sm font-semibold text-amber-200">
                Sandbox execution policy: Running generated tests is disabled
              </h2>
              <ul className="list-disc pl-4 text-xs text-amber-300/90 leading-relaxed space-y-0.5">
                <li>Execution of generated tests is disabled until the sandbox security review passes. Untrusted Python execution is currently disabled.</li>
                <li>Runs you start are recorded with the status <span className="font-semibold">BLOCKED</span>. No code is executed.</li>
                <li>Coverage and mutation metrics for these runs show <span className="font-mono">N/A</span>, not zero.</li>
              </ul>
            </div>
          </div>
        </section>
      )}

      {/* Feedback Alert */}
      {feedback && (
        <div
          role="alert"
          className={`flex items-center justify-between rounded-xl border p-4 text-xs ${
            feedback.type === 'success'
              ? 'border-emerald-800/80 bg-emerald-950/60 text-emerald-300'
              : 'border-rose-800/80 bg-rose-950/60 text-rose-300'
          }`}
        >
          <div className="flex items-center gap-2.5">
            {feedback.type === 'success' ? (
              <CheckCircle2 size={16} className="text-emerald-400 shrink-0" />
            ) : (
              <AlertCircle size={16} className="text-rose-400 shrink-0" />
            )}
            <span className="font-medium">{feedback.message}</span>
          </div>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="text-slate-400 hover:text-white transition p-1"
            aria-label="Dismiss feedback"
          >
            <X size={14} />
          </button>
        </div>
      )}

      {/* Action Header & Filter Controls */}
      <div className="rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h3 className="text-base font-semibold text-zinc-100">Execution Runs</h3>
            <p className="text-xs text-zinc-400 mt-0.5">
              Monitor real-time sandbox test execution status, view evaluation logs, and cancel running jobs.
            </p>
          </div>
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => {
                void executionsQuery.refetch()
              }}
              disabled={executionsQuery.isFetching}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border border-carbon-600 bg-carbon-800 text-xs font-medium text-zinc-200 hover:bg-carbon-700 hover:text-white transition cursor-pointer disabled:opacity-50"
            >
              <RefreshCw
                size={13}
                className={executionsQuery.isFetching ? 'animate-spin' : ''}
              />
              <span>Refresh</span>
            </button>
            <button
              type="button"
              data-testid="trigger-new-run-btn"
              data-tour="executions-trigger"
              onClick={() => {
                setPreselectedRunId(null)
                setIsTriggerModalOpen(true)
              }}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-md bg-zinc-100 text-xs font-medium text-zinc-950 hover:bg-white transition cursor-pointer"
            >
              <Play size={13} />
              <span>Launch Run</span>
            </button>
          </div>
        </div>

        {/* Filter Toolbar */}
        <div className="flex flex-col md:flex-row items-stretch md:items-center justify-between gap-3 pt-3 border-t border-carbon-700">
          {/* Status Tabs */}
          <div className="flex flex-wrap items-center gap-1.5">
            {[
              { id: 'ALL', label: 'All Runs' },
              { id: 'ACTIVE', label: 'Active' },
              { id: 'COMPLETED', label: 'Completed' },
              { id: 'CANCELLED', label: 'Cancelled' },
              { id: 'FAILED', label: 'Failed / Timeout' },
              { id: 'BLOCKED', label: 'Blocked' },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                data-testid={`filter-tab-${tab.id.toLowerCase()}`}
                onClick={() => setFilterTab(tab.id)}
                className={`px-3 py-1 rounded-md text-xs font-medium transition cursor-pointer ${
                  filterTab === tab.id
                    ? 'bg-carbon-800 text-zinc-100 border border-carbon-600'
                    : 'text-zinc-400 hover:text-zinc-100 hover:bg-carbon-900'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          {/* Search Box */}
          <div className="relative min-w-[240px]">
            <Search
              size={14}
              className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-400"
            />
            <input
              type="text"
              data-testid="execution-search-input"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search by suite, dataset or ID…"
              className="w-full rounded-md border border-carbon-600 bg-carbon-950 pl-8 pr-3 py-1.5 text-xs text-zinc-100 placeholder-zinc-500 focus:border-zinc-400 focus:outline-none"
            />
            {searchQuery && (
              <button
                type="button"
                onClick={() => setSearchQuery('')}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-zinc-400 hover:text-white"
              >
                <X size={12} />
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Loading state */}
      {(executionsQuery.isPending || expired) && (
        <ListSkeleton label="Loading execution runs…" columns={4} className="rounded-lg border border-carbon-700 bg-carbon-850" />
      )}

      {/* Error state */}
      {executionsQuery.isError && !expired && (
        <div className="rounded-lg border border-red-900 bg-red-950/40 p-6 text-center text-xs text-red-200">
          <AlertCircle size={24} className="mx-auto text-red-400 mb-2" />
          <p className="font-semibold">Failed to load execution runs.</p>
          <p className="mt-1 text-zinc-400">
            {executionsQuery.error?.message || 'Network error or server unavailable.'}
          </p>
        </div>
      )}

      {/* Empty State */}
      {!executionsQuery.isPending && !executionsQuery.isError && !expired && filteredExecutions.length === 0 && (
        <div className="rounded-lg border border-carbon-700 bg-carbon-850 p-10 text-center">
          <Ban size={28} className="mx-auto text-zinc-500 mb-2" />
          <h4 className="text-sm font-semibold text-zinc-100">No execution runs found</h4>
          <p className="text-xs text-zinc-400 mt-1 max-w-sm mx-auto">
            {searchQuery || filterTab !== 'ALL'
              ? 'No execution runs match your active filter or search query.'
              : 'No runs yet. You can start one, but while the sandbox is disabled it is recorded as BLOCKED and nothing is executed.'}
          </p>
          {searchQuery && (
            <button
              type="button"
              onClick={() => {
                setSearchQuery('')
                setFilterTab('ALL')
              }}
              className="mt-3 inline-flex items-center text-xs text-zinc-200 hover:text-white underline cursor-pointer"
            >
              Clear filters
            </button>
          )}
        </div>
      )}

      {executionsQuery.isSuccess && (
        <p className="font-mono text-xs text-zinc-400">
          {executions.filter((item) => item.status === 'QUEUED').length} queued · {' '}
          {executions.filter((item) => item.status === 'CANCELLED').length} cancelled
        </p>
      )}
      {/* Executions List */}
      <div data-tour="executions-list" className="space-y-4">
        {filteredExecutions.map((exec) => (
          <ExecutionCard
            key={exec.id}
            execution={exec}
            generationOrdinal={ordinals?.get(exec.generation_run_id)}
            onCancelClick={(target) => setSelectedForCancel(target)}
            onInspectClick={(target) => void handleInspectClick(target)}
          />
        ))}
      </div>

      {/* Cancellation Modal */}
      {selectedForCancel && (
        <CancelExecutionModal
          execution={selectedForCancel}
          onConfirm={handleConfirmCancel}
          onClose={() => setSelectedForCancel(null)}
          isSubmitting={isCancelling}
        />
      )}

      {/* Inspection Modal */}
      {selectedForInspect && (
        <ExecutionDetailModal
          execution={selectedForInspect}
          projectId={projectId}
          session={session}
          onRefresh={onRefresh}
          onExpire={onExpire}
          detailLoading={detailLoading}
          detailStatus={detailLoading ? 'loading' : detailError ? 'error' : 'success'}
          detailError={detailError}
          onRetryDetail={() => selectedForInspect && void handleInspectClick(selectedForInspect)}
          siblingExecutionCount={siblingExecutionCount}
          onClose={handleCloseInspect}
          onCancelClick={setSelectedForCancel}
        />
      )}

      {/* Trigger Modal */}
      {isTriggerModalOpen && (
        <TriggerExecutionModal
          runs={generationQuery.data?.runs || []}
          snapshots={generationQuery.data?.approved_snapshots || []}
          datasets={datasetsQuery.data || []}
          sources={sourcesQuery.data || []}
          initialRunId={preselectedRunId}
          isLoadingRuns={generationQuery.isPending || generationQuery.isFetching}
          runsError={generationQuery.isError ? generationQuery.error : null}
          onRetryRuns={() => void generationQuery.refetch()}
          onConfirm={handleConfirmTrigger}
          sandboxEnabled={sandboxEnabled}
          onClose={() => {
            setIsTriggerModalOpen(false)
            setPreselectedRunId(null)
          }}
          isSubmitting={isTriggering}
        />
      )}
    </div>
  )
}

function ExecutionsManagerWithRouter(props) {
  const [searchParams] = useSearchParams()
  return <ExecutionsManagerInner {...props} linkedRunId={searchParams.get('runId')} />
}

export function ExecutionsManager(props) {
  return useInRouterContext()
    ? <ExecutionsManagerWithRouter {...props} />
    : <ExecutionsManagerInner {...props} linkedRunId={null} />
}
