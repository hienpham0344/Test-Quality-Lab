import { ListSkeleton } from '../../components/common/ListSkeleton'
import { ProjectPageHeader } from '../../components/projects/ProjectPageHeader'
import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ArrowUpRight } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { Badge } from '../../components/common'
import { formatDate } from '../../lib/format-date'
import { AuthApiError, listProjectExperiments, withSessionRefresh } from '../../services/api'

const PAGE_SIZE = 20
const statuses = {
  DRAFT: ['Draft', 'neutral'],
  READY: ['Ready', 'info'],
  QUEUED: ['Queued', 'neutral'],
  RUNNING: ['Running', 'info'],
  PAUSED: ['Paused', 'warning'],
  CANCELLING: ['Cancelling', 'warning'],
  COMPLETED: ['Completed', 'success'],
  FAILED: ['Failed', 'danger'],
  CANCELLED: ['Cancelled', 'neutral'],
}
const control = 'min-h-10 rounded-lg border border-carbon-600 bg-carbon-900 px-3 text-sm text-zinc-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7] disabled:opacity-50'
const link = 'inline-flex min-h-8 items-center gap-1 rounded text-sm font-medium text-zinc-200 underline decoration-carbon-600 underline-offset-4 hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]'
const primaryLink = 'inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-zinc-100 px-3.5 text-sm font-medium text-zinc-950 hover:bg-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]'

export function ProjectExperimentsTab({ projectId, session, onRefresh, onExpire }) {
  const [params, setParams] = useSearchParams()
  const status = Object.hasOwn(statuses, params.get('status')) ? params.get('status') : ''
  const order = params.get('order') === 'asc' ? 'asc' : 'desc'
  const page = Math.max(1, Number.parseInt(params.get('page'), 10) || 1)
  function updateFilter(key, value) {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    if (key !== 'page') next.delete('page')
    setParams(next)
  }
  const navigationState = { experimentsSearch: params.toString() }
  const offset = (page - 1) * PAGE_SIZE
  const projectPath = `/projects/${encodeURIComponent(projectId)}`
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

  const query = useQuery({
    queryKey: ['private', 'project-experiments', projectId, status, order, page],
    queryFn: async ({ signal }) => {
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
        return await withSessionRefresh(session, refreshSession, (accessToken) =>
          listProjectExperiments(accessToken, projectId, { status, order, limit: PAGE_SIZE, offset }, signal))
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
    },
    enabled: Boolean(session?.accessToken && projectId) && !expired,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })
  const isAuthExpired = expired || (query.error instanceof AuthApiError && query.error.status === 401)

  const items = query.data?.items ?? []
  const total = query.data?.total ?? 0
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE))

  return (
    <>
      <ProjectPageHeader projectId={projectId} title="Experiments"
        description="Compare L1–L5 user prompt strategies and LLM providers across frozen inputs."
        actions={<Link className={primaryLink} data-tour="experiments-new" to={projectPath + '/experiments/new'}>Set up experiment <ArrowUpRight size={14} aria-hidden="true" /></Link>} />
      <section aria-label="Experiment list" data-tour="experiments-list" className="overflow-hidden rounded-lg border border-carbon-700 bg-carbon-850">
        <div data-tour="experiments-filters" className="flex flex-wrap items-end gap-3 border-b border-carbon-700 px-4 py-3.5 sm:px-5">
          <label className="grid gap-1 text-xs font-medium text-zinc-300">
            Status
            <select className={control} value={status} onChange={(event) => { updateFilter('status', event.target.value) }}>
              <option value="">All statuses</option>
              {Object.entries(statuses).map(([value, [label]]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          <label className="grid gap-1 text-xs font-medium text-zinc-300">
            Sort by creation time
            <select className={control} value={order} onChange={(event) => { updateFilter('order', event.target.value === 'asc' ? 'asc' : '') }}>
              <option value="desc">Newest first</option>
              <option value="asc">Oldest first</option>
            </select>
          </label>
        </div>

        {(query.isPending || isAuthExpired || (query.isError && query.isFetching)) && (
          <ListSkeleton label="Loading experiments…" columns={6} />
        )}
        {query.isError && !isAuthExpired && !query.isFetching && (
          <div className="flex flex-wrap items-center gap-3 p-5">
            <p role="alert" className="text-sm text-red-300">Could not load experiments.</p>
            <button type="button" className={control + ' hover:bg-carbon-800'} onClick={() => void query.refetch()}>Try again</button>
          </div>
        )}
        {query.isSuccess && (
          <>
            {items.length === 0 ? (
              <p role="status" className="p-5 text-sm text-zinc-300">
                {page > 1 ? 'No experiments on this page' : status ? 'No experiments match this status' : 'No experiments yet'}
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[55rem] text-left text-sm">
                  <caption className="sr-only">Experiments and run counts</caption>
                  <thead className="border-b border-carbon-700 bg-carbon-900 text-xs text-zinc-300">
                    <tr>
                      <th scope="col" className="px-4 py-3 font-medium sm:pl-5">Name</th>
                      <th scope="col" className="px-4 py-3 font-medium">Status</th>
                      <th scope="col" className="px-4 py-3 font-medium">Created</th>
                      <th scope="col" className="px-4 py-3 font-medium">Models / strategies</th>
                      <th scope="col" className="px-4 py-3 font-medium" data-tour="experiments-progress">Run progress</th>
                      <th scope="col" className="px-4 py-3 font-medium">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-carbon-700">
                    {items.map((item) => {
                      const [label, variant] = Object.hasOwn(statuses, item.status) ? statuses[item.status] : ['Unknown', 'neutral']
                      return (
                        <tr key={item.id} className="hover:bg-carbon-800/60">
                          <th scope="row" className="max-w-72 px-4 py-3 font-medium text-zinc-100 [overflow-wrap:anywhere] sm:pl-5">
                            {item.name}
                          </th>
                          <td className="px-4 py-3"><Badge variant={variant}>{label}</Badge></td>
                          <td className="whitespace-nowrap px-4 py-3 font-mono text-xs tabular-nums text-zinc-300">
                            <time dateTime={item.created_at}>{formatDate(item.created_at)}</time>
                          </td>
                          <td className="max-w-52 px-4 py-3 font-mono text-xs text-zinc-300 [overflow-wrap:anywhere]">
                            <p>{item.config?.models?.map(({ model }) => model).join(', ') || '—'}</p>
                            <p className="mt-1 text-zinc-400">{item.config?.strategies?.join(', ') || '—'}</p>
                          </td>
                          <td className="min-w-28 px-4 py-3 font-mono text-xs tabular-nums text-zinc-300">
                          <span>{item.runs_done} / {item.runs_total} done</span>
                          {item.runs_total > 0 && <progress className="mt-1 h-1.5 w-full accent-emerald-400" aria-label={`Completed runs for ${item.name}`} max={item.runs_total} value={item.runs_done} />}
                          {item.runs_failed > 0 && <p className="mt-1 text-red-300">{item.runs_failed} failed</p>}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3">
                          {item.runs_total > 0 ? (
                            <Link className={link} state={navigationState} to={projectPath + '/results?' + new URLSearchParams({ experiment: item.id })}>View results</Link>
                          ) : item.status === 'DRAFT' ? (
                            <Link className={link} state={navigationState} to={projectPath + '/experiments/new?' + new URLSearchParams({ experiment: item.id })}>Continue setup</Link>
                          ) : <span className="text-xs text-zinc-400">No runs yet</span>}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
            {(total > PAGE_SIZE || page > 1) && (
              <nav aria-label="Experiments pagination" className="flex flex-wrap items-center justify-between gap-3 border-t border-carbon-700 px-4 py-3 sm:px-5">
                <p className="text-sm tabular-nums text-zinc-300">{total} experiments · Page {page} of {Math.max(page, pageCount)}</p>
                <div className="flex gap-2">
                  <button type="button" className={control} disabled={page === 1} onClick={() => updateFilter('page', page > 2 ? page - 1 : '')}>Previous</button>
                  <button type="button" className={control} disabled={page >= pageCount} onClick={() => updateFilter('page', page + 1)}>Next</button>
                </div>
              </nav>
            )}
          </>
        )}
      </section>
    </>
  )
}
