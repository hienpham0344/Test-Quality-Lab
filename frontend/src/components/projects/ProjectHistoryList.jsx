import { ListSkeleton } from '../common/ListSkeleton'
import { useState } from 'react'
import { RotateCcw } from 'lucide-react'
import { Badge } from '../common'
import { formatDate } from '../../lib/format-date'

const pageSize = 5
const controlClass = 'min-h-10 rounded-lg border border-carbon-600 bg-carbon-900 px-3 text-sm text-zinc-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7] disabled:opacity-50'
const localDay = new Intl.DateTimeFormat('sv-SE', { year: 'numeric', month: '2-digit', day: '2-digit' })

function HistoryField({ label, changed, children }) {
  return (
    <div className="min-w-0 space-y-1">
      <dt className="flex flex-wrap items-center gap-2 text-xs font-medium text-zinc-400">
        {label}
        {changed && <Badge variant="warning">Changed</Badge>}
      </dt>
      <dd className="whitespace-pre-wrap [overflow-wrap:anywhere] text-sm text-zinc-200">{children}</dd>
    </div>
  )
}

export function ProjectHistoryList({ history = [], isLoading, isError, onRetry }) {
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [page, setPage] = useState(1)

  if (isLoading) {
    return <ListSkeleton label="Loading revision history…" columns={2} />
  }

  if (isError) {
    return (
      <div className="space-y-2 rounded-lg border border-carbon-700 bg-carbon-900 p-4">
        <p role="alert" className="text-sm text-red-300">Could not load revision history.</p>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex items-center gap-2 text-xs font-medium text-zinc-200 underline hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]"
          >
            <RotateCcw size={16} aria-hidden="true" className="shrink-0" />
            Try again
          </button>
        )}
      </div>
    )
  }

  if (!history.length) {
    return <p className="text-sm text-zinc-400">No revision history found.</p>
  }

  const invalidRange = Boolean(from && to && from > to)
  const hasFilter = Boolean(from || to)
  const sorted = [...history].sort((a, b) => b.revision - a.revision)
  const filtered = sorted.map((item, index) => ({ item, previous: sorted[index + 1] }))
    .filter(({ item }) => {
      if (!hasFilter) return true
      const date = new Date(item.changed_at)
      if (!item.changed_at || !Number.isFinite(date.getTime())) return false
      const day = localDay.format(date)
      return (!from || day >= from) && (!to || day <= to)
    })
  const pageCount = Math.ceil(filtered.length / pageSize)
  const currentPage = Math.min(page, Math.max(1, pageCount))
  const offset = (currentPage - 1) * pageSize

  return (
    <div className="space-y-4">
      <fieldset className="flex flex-wrap items-end gap-3">
        <legend className="mb-2 text-sm font-medium text-zinc-200">Filter by date</legend>
        <label className="grid gap-1 text-xs text-zinc-300">
          From
          <input type="date" value={from} onChange={(event) => { setFrom(event.target.value); setPage(1) }}
            aria-invalid={invalidRange} aria-describedby={invalidRange ? 'history-date-error' : undefined}
            className={controlClass + ' font-mono tabular-nums [color-scheme:dark]'} />
        </label>
        <label className="grid gap-1 text-xs text-zinc-300">
          To
          <input type="date" value={to} onChange={(event) => { setTo(event.target.value); setPage(1) }}
            aria-invalid={invalidRange} aria-describedby={invalidRange ? 'history-date-error' : undefined}
            className={controlClass + ' font-mono tabular-nums [color-scheme:dark]'} />
        </label>
        {hasFilter && (
          <button type="button" className={controlClass + ' hover:bg-carbon-800'}
            onClick={() => { setFrom(''); setTo(''); setPage(1) }}>Clear dates</button>
        )}
      </fieldset>

      {invalidRange ? (
        <p id="history-date-error" role="alert" className="text-sm text-red-300">The From date must be on or before the To date.</p>
      ) : filtered.length === 0 ? (
        <p role="status" className="rounded-lg border border-dashed border-carbon-600 p-4 text-sm text-zinc-300">No changes in this period</p>
      ) : (
        <>
          <ol start={offset + 1} className="ml-1.5 space-y-4 border-l border-carbon-600">
            {filtered.slice(offset, offset + pageSize).map(({ item, previous }) => (
              <li key={item.revision} className="relative min-w-0 pl-4">
                <span aria-hidden="true" className={'absolute -left-[5px] top-1.5 size-2.5 rounded-full border-2 border-carbon-850 ' +
                  (item === sorted[0] ? 'bg-zinc-100' : 'bg-carbon-600')} />
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant={item === sorted[0] ? 'info' : 'neutral'} className="font-mono">Revision {item.revision}</Badge>
                  <time dateTime={item.changed_at} className="font-mono text-xs tabular-nums text-zinc-400">{formatDate(item.changed_at)}</time>
                </div>
                <dl className="mt-2.5 grid gap-3 rounded-lg border border-carbon-700 bg-carbon-900 p-3 sm:grid-cols-2">
                  <HistoryField label="Name" changed={previous && item.name !== previous.name}>{item.name}</HistoryField>
                  <HistoryField label="Description" changed={previous && (item.description ?? '') !== (previous.description ?? '')}>
                    {item.description || <span className="text-zinc-500">No description</span>}
                  </HistoryField>
                </dl>
              </li>
            ))}
          </ol>
          {pageCount > 1 && (
            <nav aria-label="Revision history pagination" className="flex flex-wrap items-center justify-between gap-3 border-t border-carbon-700 pt-4">
              <p role="status" className="text-sm tabular-nums text-zinc-300">Page {currentPage} of {pageCount}</p>
              <div className="flex gap-2">
                <button type="button" disabled={currentPage === 1} onClick={() => setPage(currentPage - 1)}
                  className={controlClass + ' enabled:hover:bg-carbon-800'}>Previous</button>
                <button type="button" disabled={currentPage === pageCount} onClick={() => setPage(currentPage + 1)}
                  className={controlClass + ' enabled:hover:bg-carbon-800'}>Next</button>
              </div>
            </nav>
          )}
        </>
      )}
    </div>
  )
}

export default ProjectHistoryList
