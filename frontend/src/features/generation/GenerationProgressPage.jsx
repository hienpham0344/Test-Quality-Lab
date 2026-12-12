import { ListSkeleton } from '../../components/common/ListSkeleton'
import { Activity, AlertCircle, Play, RefreshCw } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ProjectPageHeader } from '../../components/projects/ProjectPageHeader'
import { GlossaryHint } from '../onboarding/HelpHint'
import { formatDate } from '../../lib/format-date'
import { AuthApiError, cancelGenerationJob, getGenerationProgress, startGeneration, withSessionRefresh } from '../../services/api'

const statuses = {
  QUEUED: ['Queued', 'text-slate-300'],
  RUNNING: ['Running', 'text-indigo-300'],
  COMPLETED: ['Completed', 'text-emerald-300'],
  FAILED: ['Failed', 'text-rose-300'],
  TIMEOUT: ['Timed out', 'text-amber-300'],
  CANCELLED: ['Cancelled', 'text-slate-400'],
  UNKNOWN: ['Unconfirmed', 'text-amber-300'],
}
const terminal = new Set(['COMPLETED', 'FAILED', 'TIMEOUT', 'CANCELLED'])
const activeJobs = new Set(['QUEUED', 'RUNNING'])
const inputClass = 'min-h-11 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 text-sm text-slate-100 focus-visible:outline-2 focus-visible:outline-indigo-300'
const buttonClass = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg px-4 text-sm font-medium focus-visible:outline-2 focus-visible:outline-indigo-300 disabled:opacity-50'

function JobTime({ value }) {
  // Persisted generation timestamps are UTC even when the API omits the offset.
  const timestamp = /(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}Z`
  return <time dateTime={timestamp}>{formatDate(timestamp)}</time>
}

function GenerationJobs({ jobs, snapshots, projectId, requestAuthed, refetch }) {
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
    <section aria-labelledby="generation-jobs" data-tour="generation-jobs" className="rounded-xl border border-slate-800 bg-slate-900">
      <h2 id="generation-jobs" className="border-b border-slate-800 p-4 text-base font-semibold text-white sm:px-5">Generation jobs</h2>
      {feedback && <p role={feedback.error ? 'alert' : 'status'} className={`px-4 pt-4 text-sm sm:px-5 ${feedback.error ? 'text-rose-300' : 'text-emerald-300'}`}>{feedback.message}</p>}
      {!jobs.length ? <p className="p-5 text-sm text-slate-400">No generation jobs yet.</p> : (
        <ul className="divide-y divide-slate-800">
          {jobs.map((job) => {
            const snapshot = snapshots.find(({ id }) => id === job.snapshot_id)
            const snapshotNumber = snapshot?.snapshot_number == null ? '' : ` #${snapshot.snapshot_number}`
            const snapshotName = snapshot && !snapshot.name.endsWith(snapshotNumber)
              ? snapshot.name + snapshotNumber
              : snapshot?.name ?? job.snapshot_id
            const [label, color] = Object.hasOwn(statuses, job.status) ? statuses[job.status] : statuses.UNKNOWN
            const summary = job.error_summary
            return (
              <li key={job.id} className="space-y-2 px-4 py-3 text-sm text-slate-200 sm:px-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="break-words font-medium text-white">{snapshotName}</h3>
                    <span className={`rounded-full border border-current px-2 py-0.5 text-xs font-medium ${color}`}>{label}</span>
                  </div>
                  {activeJobs.has(job.status) && confirmation?.jobId !== job.id && (
                    <button type="button" disabled={pendingJobId !== null}
                      onClick={() => { setConfirmation({ jobId: job.id, reason: '' }); setFeedback(null) }}
                      className={buttonClass + ' border border-slate-700 text-slate-200 enabled:hover:bg-slate-800'}>Cancel job</button>
                  )}
                </div>
                <p className="break-all text-xs text-slate-300">Request ID <code>{job.request_id}</code></p>
                <p className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-400">
                  <span>Created <JobTime value={job.created_at} /></span>
                  <span>Updated <JobTime value={job.updated_at} /></span>
                </p>
                {job.cancel_reason && <p className="break-words text-sm text-slate-300"><strong className="font-medium">Cancellation reason</strong> · {job.cancel_reason}</p>}
                {summary && (
                  <div className="space-y-1 break-words text-sm text-rose-300">
                    <p>{summary.code}{summary.provider && ` · ${summary.provider}`}</p>
                    {summary.message && <p>{summary.message}</p>}
                    {summary.first_failed_run_ordinal != null && <p>First failed run #{summary.first_failed_run_ordinal}</p>}
                    {summary.unsent_runs != null && <p>{summary.unsent_runs} unsent runs</p>}
                    {summary.retry_after_seconds != null && <p>Retry after {summary.retry_after_seconds}s</p>}
                  </div>
                )}
                {activeJobs.has(job.status) && confirmation?.jobId === job.id && (
                  <form onSubmit={(event) => cancel(event, job)} className="flex flex-wrap items-end gap-2">
                    <div className="min-w-0 flex-[1_1_16rem] space-y-1">
                      <label htmlFor={`cancel-reason-${job.id}`} className="block text-sm text-slate-300">Cancellation reason (optional)</label>
                      <input id={`cancel-reason-${job.id}`} className={inputClass} maxLength={500} value={confirmation.reason}
                        disabled={pendingJobId !== null}
                        onChange={(event) => setConfirmation({ jobId: job.id, reason: event.target.value })} />
                    </div>
                    <button type="button" disabled={pendingJobId !== null} onClick={() => setConfirmation(null)}
                      className={buttonClass + ' border border-slate-700 text-slate-200 enabled:hover:bg-slate-800'}>Keep job</button>
                    <button type="submit" disabled={pendingJobId !== null}
                      className={buttonClass + ' bg-rose-700 text-white enabled:hover:bg-rose-600'}>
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
  const canStart = query.isSuccess && dashboard.launch_enabled && Boolean(snapshot)
  const finished = runs.filter((run) => terminal.has(run.status)).length
  const completed = runs.filter((run) => run.status === 'COMPLETED').length
  const running = runs.filter((run) => run.status === 'RUNNING').length
  const errors = runs.filter((run) => run.status === 'FAILED' || run.status === 'TIMEOUT').length

  const filtered = runs.filter((run) => {
    if (statusFilter === 'active') return run.status === 'RUNNING' || run.status === 'QUEUED'
    if (statusFilter === 'errors') return run.status === 'FAILED' || run.status === 'TIMEOUT'
    return statusFilter === 'all' || run.status === 'COMPLETED'
  })
  const groups = new Map()
  for (const run of filtered) {
    const key = grouped ? (run.strategy || 'Other') : ''
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(run)
  }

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
    <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-9">
      <ProjectPageHeader projectId={projectId} title="Generation progress"
        description="Start an approved snapshot and follow each generation run. The AI writes one pytest file per run; open a run to review what it produced."
        actions={(
          <div data-tour="generation-refresh" className="flex flex-wrap items-center gap-2">
            {query.dataUpdatedAt > 0 && <time className="text-xs text-slate-400" dateTime={new Date(query.dataUpdatedAt).toISOString()}>
              Updated {new Date(query.dataUpdatedAt).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' })}
            </time>}
            <button type="button" aria-pressed={paused} onClick={() => setPaused(!paused)}
              className={buttonClass + ' border border-slate-700 text-slate-200 hover:bg-slate-800'}>
              {paused ? 'Resume auto-refresh' : 'Pause auto-refresh'}
            </button>
            <button type="button" disabled={query.isFetching} onClick={() => void query.refetch()}
              className={buttonClass + ' border border-slate-700 text-slate-200 enabled:hover:bg-slate-800'}>
              <RefreshCw size={16} aria-hidden="true" /> {query.isFetching ? 'Refreshing…' : 'Refresh'}
            </button>
          </div>
        )} />

      {query.isPending && <ListSkeleton label="Loading generation progress…" columns={5} className="rounded-xl border border-slate-800 bg-slate-900" />}
      {query.isError && !isAuthExpired && (
        <p role="alert" className="flex items-start gap-2 rounded-lg border border-rose-800/70 bg-rose-950/40 p-3 text-sm text-rose-200">
          <AlertCircle size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
          {dashboard ? 'Could not refresh progress. Showing last confirmed statuses.' :
            query.error instanceof AuthApiError && [404, 501].includes(query.error.status)
              ? 'The generation service is not available for this project.'
              : 'Could not load generation progress. Try refreshing.'}
        </p>
      )}

      {dashboard && !isAuthExpired && (
        <>
          <section className="grid gap-5 rounded-xl border border-slate-800 bg-slate-900 p-4 sm:p-5 lg:grid-cols-[minmax(0,1fr)_19rem]">
            <form onSubmit={launch} data-tour="generation-start" className="min-w-0 space-y-3">
              <h2 className="text-base font-semibold text-white">Start generation</h2>
              <div className="flex flex-wrap items-end gap-3">
                <div className="min-w-0 flex-[1_1_14rem] space-y-1.5">
                  <label htmlFor="generation-snapshot" className="block text-sm text-slate-300">Approved snapshot</label>
                  <select id="generation-snapshot" value={snapshot?.id ?? ''} disabled={starting || !query.isSuccess || !dashboard.launch_enabled}
                    onChange={(event) => { setSnapshotId(event.target.value); setFeedback(null) }} className={inputClass}>
                    <option value="">{snapshots.length ? 'Choose a snapshot' : 'No approved snapshots ready'}</option>
                    {snapshots.map((item) => <option key={item.id} value={item.id}>{item.name} · {item.run_count} runs</option>)}
                  </select>
                </div>
                <button type="submit" disabled={!canStart || starting} className={buttonClass + ' bg-indigo-600 text-white enabled:hover:bg-indigo-500'}>
                  <Play size={16} aria-hidden="true" /> {starting ? 'Starting…' : retryJob ? 'Retry enqueue' : 'Start generation'}
                </button>
              </div>
              {!dashboard.launch_enabled && <p className="text-sm text-slate-400">This service is not accepting starts.</p>}
              {feedback && <p role={feedback.error ? 'alert' : 'status'} className={`text-sm ${feedback.error ? 'text-rose-300' : 'text-emerald-300'}`}>{feedback.message}</p>}
            </form>
            <div data-tour="generation-progress" className="space-y-3 border-t border-slate-800 pt-4 lg:border-t-0 lg:border-l lg:pt-0 lg:pl-5">
              <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                <h2 className="flex items-center gap-1 font-semibold text-white">Run progress <GlossaryHint term="metricStates" /></h2>
                <p className="tabular-nums text-slate-300">{finished} of {runs.length} finished</p>
              </div>
              {runs.length > 0 && (
                <div role="progressbar" aria-label="Finished runs" aria-valuemin={0} aria-valuemax={runs.length}
                  aria-valuenow={finished} aria-valuetext={`${completed} completed, ${errors} failed or timed out, ${running} running`}
                  className="flex h-2 overflow-hidden rounded-full bg-slate-700">
                  <div className="bg-emerald-500" style={{ width: `${completed / runs.length * 100}%` }} />
                  <div className="bg-rose-500" style={{ width: `${errors / runs.length * 100}%` }} />
                  <div className="bg-indigo-400" style={{ width: `${running / runs.length * 100}%` }} />
                </div>
              )}
              <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs tabular-nums">
                <span className="text-emerald-300">{completed} completed</span>
                <span className="text-rose-300">{errors} failed or timed out</span>
                <span className="text-indigo-300">{running} running</span>
              </div>
            </div>
          </section>

          <GenerationJobs jobs={jobs} snapshots={approvedSnapshots} projectId={projectId}
            requestAuthed={requestAuthed} refetch={query.refetch} />

          <section aria-labelledby="generation-runs" data-tour="generation-runs" className="rounded-xl border border-slate-800 bg-slate-900">
            <h2 id="generation-runs" className="flex items-center gap-2 border-b border-slate-800 p-4 text-base font-semibold text-white sm:px-5">
              <Activity size={17} aria-hidden="true" className="text-indigo-300" /> Generation runs
            </h2>
            {runs.length > 0 && <div className="flex flex-wrap items-center gap-4 border-b border-slate-800 px-4 py-3 sm:px-5">
              <label className="flex items-center gap-2 text-sm text-slate-300">Status
                <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)} className={inputClass + ' w-auto min-h-9'}>
                  <option value="all">All statuses</option><option value="active">Queued or running</option>
                  <option value="errors">Failed or timed out</option><option value="completed">Completed</option>
                </select>
              </label>
              <label className="flex items-center gap-2 text-sm text-slate-300">
                <input type="checkbox" checked={grouped} onChange={(event) => setGrouped(event.target.checked)} className="accent-indigo-500" />
                Group by strategy
              </label>
            </div>}
            {!filtered.length ? <p className="p-5 text-sm text-slate-400">{runs.length ? 'No runs match this status.' : 'No generation runs yet.'}</p> : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[42rem] text-left text-sm">
                  <thead className="border-b border-slate-800 text-xs text-slate-400">
                    <tr>{['Run', 'Configuration', 'Status', 'Error', 'Artifacts'].map((label) => <th key={label} scope="col" className="px-4 py-3 font-medium">{label}</th>)}</tr>
                  </thead>
                  {[...groups].map(([strategy, items]) => (
                  <tbody key={strategy} className="divide-y divide-slate-800">
                    {strategy && <tr><th colSpan={5} scope="rowgroup" className="bg-slate-950/50 px-4 py-2 text-sm text-indigo-200">{strategy}</th></tr>}
                    {items.map((run) => {
                      const [label, color] = Object.hasOwn(statuses, run.status) ? statuses[run.status] : statuses.UNKNOWN
                      return (
                        <tr key={run.id} className="align-top">
                          <th scope="row" className="max-w-40 break-words px-4 py-3 font-mono text-xs font-medium text-slate-200">{run.id}</th>
                          <td className="max-w-56 break-words px-4 py-3 text-slate-200">
                            <p className="font-mono">{run.function_name}</p>
                            <p className="mt-1 text-xs text-slate-400">{run.model} · {run.strategy} · Repeat {run.repeat}</p>
                          </td>
                          <td className={`whitespace-nowrap px-4 py-3 font-medium ${color}`}>{label}</td>
                          <td className="max-w-72 break-words px-4 py-3">
                            {run.error ? (
                              <details className="space-y-1">
                                <summary className="cursor-pointer rounded text-xs font-medium text-rose-300 focus-visible:outline-2">
                                  <AlertCircle size={13} aria-hidden="true" className="mr-1 inline" />{run.error.code || 'Run error'}
                                </summary>
                                {run.error.stage && <p className="text-xs text-slate-400">{run.error.stage}</p>}
                                <p className="text-sm text-slate-200">{run.error.message}</p>
                                {run.error.occurred_at && <time dateTime={run.error.occurred_at} className="block text-xs text-slate-400">{formatDate(run.error.occurred_at)}</time>}
                              </details>
                            ) : <span className="text-slate-400">—</span>}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3">
                            <div className="flex flex-wrap items-center gap-3">
                              <Link to={`runs/${encodeURIComponent(run.id)}`} aria-label={`View artifacts for run ${run.id}`}
                                className="inline-flex min-h-8 items-center rounded text-indigo-300 hover:underline focus-visible:outline-2 focus-visible:outline-indigo-300">
                                View artifacts
                              </Link>
                              {run.status === 'COMPLETED' && run.artifact_eligible === true && (
                                <Link
                                  to={`/projects/${encodeURIComponent(projectId)}/executions?runId=${encodeURIComponent(run.id)}`}
                                  aria-label={`Run execution for run ${run.id}`}
                                  className="inline-flex min-h-8 items-center rounded text-emerald-300 hover:underline focus-visible:outline-2 focus-visible:outline-indigo-300"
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
