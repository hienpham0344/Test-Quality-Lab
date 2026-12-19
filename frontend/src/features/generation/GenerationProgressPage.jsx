import { ListSkeleton } from '../../components/common/ListSkeleton'
import { Activity, AlertCircle, Play, RefreshCw } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ProjectPageHeader } from '../../components/projects/ProjectPageHeader'
import { GlossaryHint } from '../onboarding/HelpHint'
import { formatDate } from '../../lib/format-date'
import { useRunOrdinals } from '../reports/use-run-ordinals'
import { ConfigurationReview, reviewablePrompt } from '../experiments/ConfigurationReview'
import { AuthApiError, cancelGenerationJob, getExperimentSnapshot, getGenerationProgress, startGeneration, withSessionRefresh } from '../../services/api'

const statuses = {
  PENDING: ['Pending', 'text-zinc-300'],
  QUEUED: ['Queued', 'text-zinc-300'],
  RUNNING: ['Running', 'text-sky-300'],
  PAUSED: ['Paused (quota cooldown)', 'text-amber-300'],
  CANCELLING: ['Cancelling', 'text-amber-300'],
  COMPLETED: ['Completed', 'text-emerald-300'],
  FAILED: ['Failed', 'text-red-300'],
  TIMEOUT: ['Timed out', 'text-amber-300'],
  CANCELLED: ['Cancelled', 'text-zinc-400'],
  UNKNOWN: ['Unconfirmed', 'text-amber-300'],
}
const terminal = new Set(['COMPLETED', 'FAILED', 'TIMEOUT', 'CANCELLED'])
const cancellableJobs = new Set(['QUEUED', 'RUNNING', 'PAUSED'])
const focusClass = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]'
const inputClass = `min-h-10 w-full rounded-lg border border-carbon-600 bg-carbon-900 px-3 text-sm text-zinc-100 ${focusClass}`
const buttonClass = `inline-flex min-h-10 items-center justify-center gap-2 rounded-lg px-4 text-sm font-medium ${focusClass} disabled:opacity-50`

function JobTime({ value }) {
  // Persisted generation timestamps are UTC even when the API omits the offset.
  const timestamp = /(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}Z`
  return <time dateTime={timestamp}>{formatDate(timestamp)}</time>
}

function GenerationJobs({ jobs, snapshots, projectId, requestAuthed, refetch, onViewSnapshot }) {
  const [confirmation, setConfirmation] = useState(null)
  const [pendingJobId, setPendingJobId] = useState(null)
  const [feedback, setFeedback] = useState(null)
  const cancelling = useRef(false)

  async function cancel(event, job) {
    event.preventDefault()
    if (cancelling.current || confirmation?.jobId !== job.id || confirmation.reason.length > 500) return
    cancelling.current = true
    setPendingJobId(job.id)
    setFeedback(null)
    try {
      await requestAuthed((token) => cancelGenerationJob(token, projectId, job.id, confirmation.reason))
      setConfirmation(null)
      setFeedback({ message: 'Generation job cancelled.' })
      await refetch()
    } catch (error) {
      if (error instanceof AuthApiError && error.status === 401) {
        // Session expiry already notified by requestAuthed.
      } else if (error instanceof AuthApiError && error.status === 409) {
        setConfirmation(null)
        setFeedback({ error: true, message: error.message })
        await refetch()
      } else {
        setFeedback({ error: true, message: 'Could not cancel the generation job. Try again.' })
      }
    } finally {
      cancelling.current = false
      setPendingJobId(null)
    }
  }

  return (
    <section aria-labelledby="generation-jobs" data-tour="generation-jobs" className="rounded-lg border border-carbon-700 bg-carbon-850">
      <h2 id="generation-jobs" className="border-b border-carbon-700 p-4 text-base font-semibold text-zinc-100 sm:px-5">Generation jobs</h2>
      {feedback && <p role={feedback.error ? 'alert' : 'status'} className={`px-4 pt-4 text-sm sm:px-5 ${feedback.error ? 'text-red-300' : 'text-emerald-300'}`}>{feedback.message}</p>}
      {!jobs.length ? <p className="p-5 text-sm text-zinc-400">No generation jobs yet.</p> : (
        <ul className="divide-y divide-carbon-700">
          {jobs.map((job) => {
            const snapshot = snapshots.find(({ id }) => id === job.snapshot_id)
            const snapshotNumber = snapshot?.snapshot_number == null ? '' : ` #${snapshot.snapshot_number}`
            const snapshotName = snapshot && !snapshot.name.endsWith(snapshotNumber)
              ? snapshot.name + snapshotNumber
              : snapshot?.name ?? job.snapshot_id
            const [label, color] = Object.hasOwn(statuses, job.status) ? statuses[job.status] : statuses.UNKNOWN
            const summary = job.error_summary
            const firstFailedOrdinal = summary?.first_failed_ordinal ?? summary?.first_failed_run_ordinal
            const isPaused = job.status === 'PAUSED'
            return (
              <li key={job.id} className="space-y-2 px-4 py-3 text-sm text-zinc-200 sm:px-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="break-words font-medium text-zinc-100">{snapshotName}</h3>
                    {snapshot?.experiment_id && (
                      <a href="#frozen-configuration" onClick={() => onViewSnapshot(snapshot.id)}
                        className="text-xs text-zinc-300 underline">View frozen snapshot</a>
                    )}
                    <span className={`rounded border border-current px-2 py-0.5 font-mono text-xs font-medium ${color}`}>{label}</span>
                  </div>
                  {cancellableJobs.has(job.status) && confirmation?.jobId !== job.id && (
                    <button type="button" disabled={pendingJobId !== null}
                      onClick={() => { setConfirmation({ jobId: job.id, reason: '' }); setFeedback(null) }}
                      className={buttonClass + ' border border-carbon-600 bg-carbon-900 text-zinc-200 enabled:hover:bg-carbon-800'}>Cancel job</button>
                  )}
                </div>
                <p className="break-all font-mono text-xs text-zinc-300">Request ID <code>{job.request_id}</code></p>
                <p className="flex flex-wrap gap-x-4 gap-y-1 font-mono text-xs tabular-nums text-zinc-400">
                  <span>Created <JobTime value={job.created_at} /></span>
                  <span>Updated <JobTime value={job.updated_at} /></span>
                </p>
                {job.cancel_reason && <p className="break-words text-sm text-zinc-300"><strong className="font-medium">Cancellation reason</strong> · {job.cancel_reason}</p>}
                {summary && (
                  <div className={`space-y-1 break-words rounded-lg border p-2.5 text-xs ${isPaused ? 'border-amber-800 bg-amber-950/40 text-amber-200' : 'border-red-800 bg-red-950/40 text-red-200'}`}>
                    <p className="font-mono font-semibold">{summary.code}{summary.provider && ` · ${summary.provider}`}</p>
                    {summary.message && <p>{summary.message}</p>}
                    {(firstFailedOrdinal != null || summary.first_failed_run_id) && (
                      <p className="font-mono tabular-nums">
                        {firstFailedOrdinal != null ? `First failed run #${firstFailedOrdinal}` : 'First failed run'}
                        {summary.first_failed_run_id ? ` (${summary.first_failed_run_id})` : ''}
                      </p>
                    )}
                    {summary.unsent_runs != null && <p className="tabular-nums">{summary.unsent_runs} unsent runs</p>}
                    {summary.retry_after_seconds != null && <p className="font-mono tabular-nums">Retry after {summary.retry_after_seconds}s</p>}
                  </div>
                )}
                {cancellableJobs.has(job.status) && confirmation?.jobId === job.id && (
                  <form onSubmit={(event) => cancel(event, job)} className="flex flex-wrap items-end gap-2">
                    <div className="min-w-0 flex-[1_1_16rem] space-y-1">
                      <label htmlFor={`cancel-reason-${job.id}`} className="block text-sm text-zinc-300">Cancellation reason (optional)</label>
                      <input id={`cancel-reason-${job.id}`} className={inputClass} maxLength={500} value={confirmation.reason}
                        disabled={pendingJobId !== null}
                        onChange={(event) => setConfirmation({ jobId: job.id, reason: event.target.value })} />
                    </div>
                    <button type="button" disabled={pendingJobId !== null} onClick={() => setConfirmation(null)}
                      className={buttonClass + ' border border-carbon-600 bg-carbon-900 text-zinc-200 enabled:hover:bg-carbon-800'}>Keep job</button>
                    <button type="submit" disabled={pendingJobId !== null}
                      className={buttonClass + ' border border-red-800 bg-red-950 text-red-100 enabled:hover:bg-red-900'}>
                      {pendingJobId === job.id ? 'Cancelling…' : 'Confirm cancellation'}
                    </button>
                  </form>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}

function GenerationDashboard({ projectId, session, onExpire, onRefresh }) {
  const [paused, setPaused] = useState(false)
  const [statusFilter, setStatusFilter] = useState('all')
  const [grouped, setGrouped] = useState(false)
  const [snapshotId, setSnapshotId] = useState(null)
  const [searchParams] = useSearchParams()
  const [starting, setStarting] = useState(false)
  const [feedback, setFeedback] = useState(null)
  const [expired, setExpired] = useState(false)
  const submitting = useRef(false)
  const [requestIds, setRequestIds] = useState(() => new Map())

  useEffect(() => {
    if (session?.accessToken) setExpired(false)
  }, [session?.accessToken])

  async function requestAuthed(call) {
    let attemptedSession = session
    const refreshSession = onRefresh && (async (staleSession) => {
      const refreshed = await onRefresh(staleSession)
      if (refreshed?.accessToken) attemptedSession = refreshed
      return refreshed
    })
    try {
      return await withSessionRefresh(session, refreshSession, call)
    } catch (error) {
      if (error instanceof AuthApiError && error.status === 401) {
        setExpired(true)
        onExpire?.(attemptedSession)
      }
      throw error
    }
  }

  const query = useQuery({
    queryKey: ['private', 'generation', projectId],
    queryFn: ({ signal }) => requestAuthed((token) => getGenerationProgress(token, projectId, signal)),
    enabled: Boolean(session?.accessToken && projectId) && !expired,
    refetchInterval: ({ state }) =>
      expired || paused || [401, 403, 404, 501].includes(state.error?.status) ? false : 5000,
    refetchOnWindowFocus: !expired && !paused,
    refetchOnReconnect: !expired && !paused,
    retry: false,
    gcTime: 0,
  })
  const isAuthExpired = expired || (query.error instanceof AuthApiError && query.error.status === 401)

  const dashboard = query.data
  const runs = dashboard?.runs ?? []
  const jobs = dashboard?.jobs ?? []
  const approvedSnapshots = dashboard?.approved_snapshots ?? []
  const retryableJobs = new Map(jobs.filter((job) =>
    job.status === 'QUEUED' && job.celery_task_id == null &&
    (job.error_summary?.code === 'BROKER_ENQUEUE_FAILED' || requestIds.get(job.snapshot_id) === job.request_id)
  ).map((job) => [job.snapshot_id, job]))
  const snapshots = approvedSnapshots.filter(({ id, can_start }) => can_start === true || retryableJobs.has(id))
  const linkedSnapshotId = searchParams.get('snapshot')
  const linkedSnapshot = snapshots.find(({ id }) => id === linkedSnapshotId)
  const snapshot = snapshots.find(({ id }) => id === (snapshotId ?? linkedSnapshot?.id))
  const retryJob = retryableJobs.get(snapshot?.id)
  const viewedSnapshot = snapshot ?? approvedSnapshots.find(({ id }) => id === (snapshotId ?? linkedSnapshotId))
  const detail = useQuery({
    queryKey: ['private', 'frozen-snapshot', projectId, viewedSnapshot?.experiment_id, viewedSnapshot?.id],
    enabled: Boolean(viewedSnapshot?.experiment_id) && !isAuthExpired,
    queryFn: async ({ signal }) => {
      const data = await requestAuthed((token) =>
        getExperimentSnapshot(token, projectId, viewedSnapshot.experiment_id, viewedSnapshot.id, signal))
      if (data?.id !== viewedSnapshot.id || (data.experiment_id && data.experiment_id !== viewedSnapshot.experiment_id) ||
        !/^[a-f0-9]{64}$/i.test(data.snapshot_sha256) || !Array.isArray(data.frozen_models) || !data.frozen_models.length ||
        data.frozen_models.some((model) => !model?.provider || !model.model) ||
        !Object.keys(data.frozen_parameters ?? {}).length || !Object.keys(data.frozen_prompts ?? {}).length) {
        throw new Error('Incomplete frozen snapshot')
      }
      return data
    },
    retry: false, staleTime: Infinity, gcTime: 0,
  })
  const frozen = detail.data
  const protocolReady = detail.isSuccess && Object.values(frozen.frozen_prompts).every(reviewablePrompt)
  const canStart = query.isSuccess && dashboard.launch_enabled && Boolean(snapshot) && protocolReady
  const ordinals = useRunOrdinals(projectId, requestAuthed,
    !isAuthExpired && runs.some((run) => run.job_id && run.ordinal == null), paused)
  const ordinal = (run) => run.ordinal ?? ordinals?.get(run.id)
  const queued = runs.filter((run) => run.status === 'QUEUED').length
  const cancelled = runs.filter((run) => run.status === 'CANCELLED').length
  const finished = runs.filter((run) => terminal.has(run.status)).length
  const completed = runs.filter((run) => run.status === 'COMPLETED').length
  const running = runs.filter((run) => run.status === 'RUNNING' || run.status === 'CANCELLING').length
  const pausedRuns = runs.filter((run) => run.status === 'PAUSED').length
  const errors = runs.filter((run) => run.status === 'FAILED' || run.status === 'TIMEOUT').length

  const filtered = runs.filter((run) => {
    if (statusFilter === 'active') return run.status === 'RUNNING' || run.status === 'QUEUED' || run.status === 'CANCELLING'
    if (statusFilter === 'paused') return run.status === 'PAUSED'
    if (statusFilter === 'errors') return run.status === 'FAILED' || run.status === 'TIMEOUT'
    return statusFilter === 'all' || run.status === 'COMPLETED'
  })
  const groups = new Map()
  for (const run of filtered) {
    const key = grouped ? (run.strategy || 'Other') : ''
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(run)
  }

  const firstFailure = runs.filter((run) => ['FAILED', 'TIMEOUT'].includes(run.status) && ordinal(run) != null)
    .sort((a, b) => ordinal(a) - ordinal(b))[0]

  async function launch(event) {
    event.preventDefault()
    if (!canStart || submitting.current) return
    submitting.current = true
    setStarting(true)
    setFeedback(null)
    setSnapshotId(snapshot.id)
    try {
      const previousRequestId = requestIds.get(snapshot.id)
      const requestId = retryJob?.request_id ?? (previousRequestId && !jobs.some((job) => job.request_id === previousRequestId)
        ? previousRequestId
        : crypto.randomUUID())
      setRequestIds(new Map(requestIds).set(snapshot.id, requestId))
      await requestAuthed((token) => startGeneration(token, projectId, snapshot.id, requestId))
      const remaining = new Map(requestIds)
      remaining.delete(snapshot.id)
      setRequestIds(remaining)
      setFeedback({ message: 'Generation job accepted. Run statuses are available below.' })
      await query.refetch()
    } catch (error) {
      if (error instanceof AuthApiError && error.status === 401) {
        // Session expiry already notified by requestAuthed.
      } else {
        const message = error instanceof AuthApiError && error.status < 500
          ? error.message
          : 'Could not confirm the start request. Try again to check the same request.'
        setFeedback({ error: true, message })
        if (error instanceof AuthApiError && [403, 404, 409, 422].includes(error.status)) await query.refetch()
      }
    } finally {
      submitting.current = false
      setStarting(false)
    }
  }

  return (
    <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-8">
      <ProjectPageHeader projectId={projectId} title="Generation progress"
        description="Dispatch an approved frozen snapshot to configured LLM providers and inspect per-run static validation and artifacts."
        actions={(
          <div data-tour="generation-refresh" className="flex flex-wrap items-center gap-2">
            {query.dataUpdatedAt > 0 && <time className="font-mono text-xs tabular-nums text-zinc-400" dateTime={new Date(query.dataUpdatedAt).toISOString()}>
              Updated {new Date(query.dataUpdatedAt).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' })}
            </time>}
            <button type="button" aria-pressed={paused} onClick={() => setPaused(!paused)}
              className={buttonClass + ' border border-carbon-600 bg-carbon-900 text-zinc-200 hover:bg-carbon-800'}>
              {paused ? 'Resume auto-refresh' : 'Pause auto-refresh'}
            </button>
            <button type="button" disabled={query.isFetching} onClick={() => void query.refetch()}
              className={buttonClass + ' border border-carbon-600 bg-carbon-900 text-zinc-200 enabled:hover:bg-carbon-800'}>
              <RefreshCw size={16} aria-hidden="true" /> {query.isFetching ? 'Refreshing…' : 'Refresh'}
            </button>
          </div>
        )} />

      {query.isPending && <ListSkeleton label="Loading generation progress…" columns={5} className="rounded-lg border border-carbon-700 bg-carbon-850" />}
      {query.isError && !isAuthExpired && (
        <p role="alert" className="flex items-start gap-2 rounded-lg border border-red-800 bg-red-950/60 p-3 text-sm text-red-200">
          <AlertCircle size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
          {dashboard ? 'Could not refresh progress. Showing last confirmed statuses.' :
            query.error instanceof AuthApiError && [404, 501].includes(query.error.status)
              ? 'The generation service is not available for this project.'
              : 'Could not load generation progress. Try refreshing.'}
        </p>
      )}

      {dashboard && !isAuthExpired && (
        <>
          <section id="frozen-configuration" className="grid gap-5 rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
            <form onSubmit={launch} data-tour="generation-start" className="min-w-0 space-y-3">
              <h2 className="text-base font-semibold text-zinc-100">Start generation</h2>
              <div className="flex flex-wrap items-end gap-3">
                <div className="min-w-0 flex-[1_1_14rem] space-y-1.5">
                  <label htmlFor="generation-snapshot" className="block text-sm text-zinc-300">Approved snapshot</label>
                  <select id="generation-snapshot" value={snapshot?.id ?? ''} disabled={starting || !query.isSuccess || !dashboard.launch_enabled}
                    onChange={(event) => { setSnapshotId(event.target.value); setFeedback(null) }} className={inputClass}>
                    <option value="">{snapshots.length ? 'Choose a snapshot' : 'No approved snapshots ready'}</option>
                    {snapshots.map((item) => <option key={item.id} value={item.id}>{item.name} · {item.run_count} runs</option>)}
                  </select>
                </div>
                <button type="submit" disabled={!canStart || starting} className={buttonClass + ' bg-zinc-100 text-zinc-950 enabled:hover:bg-white'}>
                  <Play size={16} aria-hidden="true" /> {starting ? 'Starting…' : retryJob ? 'Retry enqueue' : 'Start generation'}
                </button>
              </div>
              {viewedSnapshot && detail.isFetching && <p role="status">Loading frozen configuration…</p>}
              {viewedSnapshot && (detail.isError || !viewedSnapshot.experiment_id) && (
                <p role="alert" className="text-sm text-amber-300">Cannot verify the frozen configuration. Launch disabled.{' '}
                  {viewedSnapshot.experiment_id && <button type="button" className="underline" onClick={() => void detail.refetch()}>Retry</button>}
                </p>
              )}
              {frozen && !protocolReady && (
                <p role="alert" className="text-sm text-amber-300">Launch disabled. Each frozen prompt requires a valid USER_CUSTOM protocol and SHA-256.</p>
              )}
              {frozen && <ConfigurationReview snapshot={frozen} models={frozen.frozen_models}
                parameters={frozen.frozen_parameters} prompts={frozen.frozen_prompts} />}
              {!dashboard.launch_enabled && <p className="text-sm text-zinc-400">This service is not accepting starts.</p>}
              {feedback && <p role={feedback.error ? 'alert' : 'status'} className={`text-sm ${feedback.error ? 'text-red-300' : 'text-emerald-300'}`}>{feedback.message}</p>}
            </form>
            <div data-tour="generation-progress" className="space-y-3 border-t border-carbon-700 pt-4 lg:border-t-0 lg:border-l lg:pt-0 lg:pl-5">
              <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                <h2 className="flex items-center gap-1 font-semibold text-zinc-100">Run progress <GlossaryHint term="metricStates" /></h2>
                <p className="font-mono text-xs tabular-nums text-zinc-300">{finished} of {runs.length} finished</p>
              </div>
              {runs.length > 0 && (
                <div role="progressbar" aria-label="Finished runs" aria-valuemin={0} aria-valuemax={runs.length}
                  aria-valuenow={finished}
                  aria-valuetext={`${completed} completed, ${errors} failed or timed out, ${pausedRuns} paused, ${running} running`}
                  className="flex h-2 overflow-hidden rounded-full bg-carbon-700">
                  <div className="bg-emerald-500" style={{ width: `${completed / runs.length * 100}%` }} />
                  <div className="bg-red-500" style={{ width: `${errors / runs.length * 100}%` }} />
                  <div className="bg-amber-400" style={{ width: `${pausedRuns / runs.length * 100}%` }} />
                  <div className="bg-sky-400" style={{ width: `${running / runs.length * 100}%` }} />
                </div>
              )}
              <div className="flex flex-wrap gap-x-4 gap-y-1 font-mono text-xs tabular-nums">
                <span className="text-emerald-300">{completed} completed</span>
                <span className="text-red-300">{errors} failed or timed out</span>
                {pausedRuns > 0 && <span className="text-amber-300">{pausedRuns} paused</span>}
                <span className="text-sky-300">{running} running</span>
                <span>{queued} queued</span>
                <span>{cancelled} cancelled</span>
              </div>
              {firstFailure && (
                <p className="font-mono text-xs tabular-nums text-zinc-400">
                  First failed run: #{ordinal(firstFailure)} ({firstFailure.id})
                </p>
              )}
            </div>
          </section>

          <GenerationJobs jobs={jobs} snapshots={approvedSnapshots} projectId={projectId}
            requestAuthed={requestAuthed} refetch={query.refetch} onViewSnapshot={setSnapshotId} />

          <section aria-labelledby="generation-runs" data-tour="generation-runs" className="rounded-lg border border-carbon-700 bg-carbon-850">
            <h2 id="generation-runs" className="flex items-center gap-2 border-b border-carbon-700 p-4 text-base font-semibold text-zinc-100 sm:px-5">
              <Activity size={16} aria-hidden="true" className="text-zinc-300" /> Generation runs
            </h2>
            {runs.length > 0 && <div className="flex flex-wrap items-center gap-4 border-b border-carbon-700 px-4 py-3 sm:px-5">
              <label className="flex items-center gap-2 text-sm text-zinc-300">Status
                <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)} className={inputClass + ' w-auto min-h-9'}>
                  <option value="all">All statuses</option>
                  <option value="active">Queued, running, or cancelling</option>
                  <option value="paused">Paused (quota cooldown)</option>
                  <option value="errors">Failed or timed out</option>
                  <option value="completed">Completed</option>
                </select>
              </label>
              <label className="flex items-center gap-2 text-sm text-zinc-300">
                <input type="checkbox" checked={grouped} onChange={(event) => setGrouped(event.target.checked)} className="accent-zinc-200" />
                Group by strategy
              </label>
            </div>}
            {!filtered.length ? <p className="p-5 text-sm text-zinc-400">{runs.length ? 'No runs match this status.' : 'No generation runs yet.'}</p> : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[42rem] text-left text-sm">
                  <thead className="border-b border-carbon-700 bg-carbon-900 text-xs text-zinc-400">
                    <tr>{['Run', 'Configuration', 'Status', 'Error', 'Artifacts'].map((label) => <th key={label} scope="col" className="px-4 py-3 font-medium">{label}</th>)}</tr>
                  </thead>
                  {[...groups].map(([strategy, items]) => (
                  <tbody key={strategy} className="divide-y divide-carbon-700">
                    {strategy && <tr><th colSpan={5} scope="rowgroup" className="bg-carbon-900 px-4 py-2 font-mono text-xs text-zinc-200">{strategy}</th></tr>}
                    {items.map((run) => {
                      const [label, color] = Object.hasOwn(statuses, run.status) ? statuses[run.status] : statuses.UNKNOWN
                      return (
                        <tr key={run.id} className="align-top hover:bg-carbon-800/50">
                          <th scope="row" className="max-w-40 break-words px-4 py-3 font-mono text-xs font-medium text-zinc-200">{run.id}
                            <span className="block text-zinc-400">Ordinal {ordinal(run) ?? 'N/A'}</span>
                            {run.queue_position != null && <span>Queue position {run.queue_position}</span>}
                          </th>
                          <td className="max-w-56 break-words px-4 py-3 text-zinc-200">
                            <p className="font-mono text-xs">{run.function_name}</p>
                            <p className="mt-1 font-mono text-xs tabular-nums text-zinc-400">
                              {run.model} · {run.strategy} · Repeat {run.repeat}
                              {Number.isInteger(run.attempt_count) && run.attempt_count > 0 ? ` · ${run.attempt_count} ${run.attempt_count === 1 ? 'attempt' : 'attempts'}` : ''}
                            </p>
                          </td>
                          <td className={`whitespace-nowrap px-4 py-3 font-mono text-xs font-medium ${color}`}>{label}</td>
                          <td className="max-w-72 break-words px-4 py-3">
                            {run.error ? (
                              <details className="space-y-1">
                                <summary className={`cursor-pointer rounded font-mono text-xs font-medium text-red-300 ${focusClass}`}>
                                  <AlertCircle size={13} aria-hidden="true" className="mr-1 inline" />{run.error.code || 'Run error'}
                                </summary>
                                {run.error.stage && <p className="font-mono text-xs text-zinc-400">{run.error.stage}</p>}
                                <p className="text-xs text-zinc-200">{run.error.message}</p>
                                {run.error.occurred_at && <time dateTime={run.error.occurred_at} className="block font-mono text-xs tabular-nums text-zinc-400">{formatDate(run.error.occurred_at)}</time>}
                              </details>
                            ) : <span className="text-zinc-400">—</span>}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3">
                            <div className="flex flex-wrap items-center gap-3">
                              <Link to={`runs/${encodeURIComponent(run.id)}`} aria-label={`View artifacts for run ${run.id}`}
                                className={`inline-flex min-h-8 items-center rounded text-xs font-medium text-zinc-200 underline decoration-carbon-600 underline-offset-4 hover:text-white ${focusClass}`}>
                                View artifacts
                              </Link>
                              {run.status === 'COMPLETED' && run.artifact_eligible === true && (
                                <Link
                                  to={`/projects/${encodeURIComponent(projectId)}/executions?runId=${encodeURIComponent(run.id)}`}
                                  aria-label={`Run execution for run ${run.id}`}
                                  className={`inline-flex min-h-8 items-center rounded text-xs font-medium text-emerald-300 underline underline-offset-4 hover:text-emerald-200 ${focusClass}`}
                                >
                                  Run execution
                                </Link>
                              )}
                            </div>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                  ))}
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </section>
  )
}

export function GenerationProgressPage(props) {
  const { projectId } = useParams()
  return <GenerationDashboard key={projectId} projectId={projectId} {...props} />
}
