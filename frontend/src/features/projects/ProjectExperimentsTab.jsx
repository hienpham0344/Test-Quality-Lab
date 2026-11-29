import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ArrowUpRight, FlaskConical } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Badge } from '../../components/common'
import { formatDate } from '../../lib/format-date'
import { AuthApiError, listProjectExperiments, withSessionRefresh } from '../../services/api'

const PAGE_SIZE = 20
const statuses = {
  DRAFT: ['Draft', 'neutral'],
  READY: ['Ready', 'info'],
  QUEUED: ['Queued', 'neutral'],
  RUNNING: ['Running', 'info'],
  COMPLETED: ['Completed', 'success'],
  FAILED: ['Failed', 'warning'],
  CANCELLED: ['Cancelled', 'neutral'],
}
const control = 'min-h-10 rounded-lg border border-slate-700 bg-slate-950 px-3 text-sm text-slate-200 focus-visible:outline-2 focus-visible:outline-indigo-300 disabled:opacity-50'
const link = 'inline-flex min-h-8 items-center gap-1 rounded text-sm font-medium text-indigo-300 hover:underline focus-visible:outline-2 focus-visible:outline-indigo-300'

export function ProjectExperimentsTab({ projectId, session, onRefresh, onExpire }) {
  const [status, setStatus] = useState('')
  const [order, setOrder] = useState('desc')
  const [page, setPage] = useState(1)
  const offset = (page - 1) * PAGE_SIZE
  const projectPath = `/projects/${encodeURIComponent(projectId)}`
  const query = useQuery({
    queryKey: ['private', 'project-experiments', projectId, status, order, page],
    queryFn: ({ signal }) => withSessionRefresh(session, onRefresh, (accessToken) =>
      listProjectExperiments(accessToken, projectId, { status, order, limit: PAGE_SIZE, offset }, signal)),
    retry: false,
    gcTime: 0,
  })
  const expired = query.error instanceof AuthApiError && query.error.status === 401
  useEffect(() => {
    if (expired) onExpire(session)
  }, [expired, onExpire, session])

  const items = query.data?.items ?? []
  const total = query.data?.total ?? 0
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE))

  return (
    <section aria-labelledby="project-experiments-heading" className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-4 py-4 sm:px-5">
        <h1 id="project-experiments-heading" className="flex items-center gap-2.5 text-xl font-semibold text-white">
          <FlaskConical size={17} aria-hidden="true" className="text-indigo-300" /> Experiments
        </h1>
        <Link className={link} to={projectPath + '/experiments/new'}>Set up experiment <ArrowUpRight size={14} aria-hidden="true" /></Link>
      </header>

      <div className="flex flex-wrap items-end gap-3 border-b border-slate-800 px-4 py-4 sm:px-5">
        <label className="grid gap-1 text-xs font-medium text-slate-300">
          Status
          <select className={control} value={status} onChange={(event) => { setStatus(event.target.value); setPage(1) }}>
            <option value="">All statuses</option>
            {Object.entries(statuses).map(([value, [label]]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label className="grid gap-1 text-xs font-medium text-slate-300">
          Sort by creation time
          <select className={control} value={order} onChange={(event) => { setOrder(event.target.value); setPage(1) }}>
            <option value="desc">Newest first</option>
            <option value="asc">Oldest first</option>
          </select>
        </label>
      </div>

      {(query.isPending || expired || (query.isError && query.isFetching)) && (
        <p role="status" className="p-5 text-sm text-slate-300">Loading experiments…</p>
      )}
      {query.isError && !expired && !query.isFetching && (
        <div className="flex flex-wrap items-center gap-3 p-5">
          <p role="alert" className="text-sm text-rose-300">Could not load experiments.</p>
          <button type="button" className={control + ' hover:bg-slate-800'} onClick={() => void query.refetch()}>Try again</button>
        </div>
      )}
      {query.isSuccess && (
        <>
          {items.length === 0 ? (
            <p role="status" className="p-5 text-sm text-slate-300">
              {page > 1 ? 'No experiments on this page' : status ? 'No experiments match this status' : 'No experiments yet'}
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[38rem] text-left text-sm">
                <caption className="sr-only">Experiments and run counts</caption>
                <thead className="bg-slate-950/45 text-xs text-slate-300">
                  <tr>
                    <th scope="col" className="px-4 py-3 font-medium sm:pl-5">Name</th>
                    <th scope="col" className="px-4 py-3 font-medium">Status</th>
                    <th scope="col" className="px-4 py-3 font-medium">Created</th>
                    <th scope="col" className="px-4 py-3 font-medium text-right">Total</th>
                    <th scope="col" className="px-4 py-3 font-medium text-right">Done</th>
                    <th scope="col" className="px-4 py-3 font-medium text-right sm:pr-5">Failed</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800">
                  {items.map((item) => {
                    const [label, variant] = Object.hasOwn(statuses, item.status) ? statuses[item.status] : ['Unknown', 'neutral']
                    return (
                      <tr key={item.id}>
                        <th scope="row" className="max-w-72 px-4 py-3 font-medium [overflow-wrap:anywhere] sm:pl-5">
                          {item.runs_total > 0 ? (
                            <Link className={link} to={projectPath + '/results?' + new URLSearchParams({ experiment: item.id })}>
                              {item.name}<ArrowUpRight size={14} className="shrink-0" aria-hidden="true" />
                            </Link>
                          ) : item.name}
                        </th>
                        <td className="px-4 py-3"><Badge variant={variant}>{label}</Badge></td>
                        <td className="whitespace-nowrap px-4 py-3 text-slate-300">
                          <time dateTime={item.created_at}>{formatDate(item.created_at)}</time>
                        </td>
                        <td className="px-4 py-3 text-right tabular-nums">{item.runs_total}</td>
                        <td className="px-4 py-3 text-right tabular-nums">{item.runs_done}</td>
                        <td className="px-4 py-3 text-right tabular-nums sm:pr-5">{item.runs_failed}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
          {(total > PAGE_SIZE || page > 1) && (
            <nav aria-label="Experiments pagination" className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-800 px-4 py-3 sm:px-5">
              <p className="text-sm text-slate-300">{total} experiments · Page {page} of {Math.max(page, pageCount)}</p>
              <div className="flex gap-2">
                <button type="button" className={control} disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
                <button type="button" className={control} disabled={page >= pageCount} onClick={() => setPage(page + 1)}>Next</button>
              </div>
            </nav>
          )}
        </>
      )}
    </section>
  )
}
