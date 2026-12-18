import { useCallback, useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { AlertCircle } from 'lucide-react'
import { Link, useOutletContext } from 'react-router-dom'
import { ListSkeleton } from '../../components/common/ListSkeleton'
import { formatDate } from '../../lib/format-date'
import { ApiError, listAuditEvents, withSessionRefresh } from '../../services/api'
import { AUDIT_ACTIONS, actionLabel, actionResult, resourceKind } from './audit-actions'
import { auditErrorMessage } from './audit-errors'
import { IntegrityCheckPanel } from './IntegrityCheckPanel'

export const AUDIT_PAGE_SIZES = [25, 50, 100]
const emptyFilters = { action: '', from: '', to: '' }

const inputClass = 'min-h-9 w-full rounded-md border border-carbon-600 bg-carbon-950 px-3 text-xs text-zinc-100 focus:border-zinc-400 focus:outline-none'
const buttonClass = 'inline-flex min-h-9 items-center justify-center gap-2 rounded-md px-3.5 text-xs font-medium focus-visible:outline-2 focus-visible:outline-[#e4e4e7] disabled:opacity-50 cursor-pointer'

function utc(value) {
  if (!value) return value
  return /(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}Z`
}

function AuditFilters({ initial, pageSize, onApply, onPageSize }) {
  const [draft, setDraft] = useState(initial)
  const set = (key) => (event) => setDraft((current) => ({ ...current, [key]: event.target.value }))
  const invalidRange = Boolean(draft.from && draft.to && draft.from > draft.to)

  function submit(event) {
    event.preventDefault()
    if (!invalidRange) onApply(draft)
  }

  function reset() {
    setDraft(emptyFilters)
    onApply(emptyFilters)
  }

  return (
    <form onSubmit={submit} aria-label="Audit log filters" data-tour="audit-filters"
      className="grid gap-3 rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:grid-cols-2 lg:grid-cols-[2fr_1fr_1fr_1fr_auto] lg:items-end">
      <div className="space-y-1">
        <label htmlFor="audit-action" className="text-xs font-medium text-zinc-400">Action</label>
        <select id="audit-action" value={draft.action} onChange={set('action')} className={inputClass}>
          <option value="">All actions</option>
          {AUDIT_ACTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </div>
      <div className="space-y-1">
        <label htmlFor="audit-from" className="text-xs font-medium text-zinc-400">From (UTC date)</label>
        <input id="audit-from" type="date" value={draft.from} onChange={set('from')} className={inputClass} />
      </div>
      <div className="space-y-1">
        <label htmlFor="audit-to" className="text-xs font-medium text-zinc-400">To (UTC date)</label>
        <input id="audit-to" type="date" value={draft.to} onChange={set('to')} className={inputClass}
          aria-invalid={invalidRange} aria-describedby={invalidRange ? 'audit-range-error' : undefined} />
      </div>
      <div className="space-y-1">
        <label htmlFor="audit-page-size" className="text-xs font-medium text-zinc-400">Rows per page</label>
        <select id="audit-page-size" value={pageSize} onChange={(event) => onPageSize(Number(event.target.value))} className={inputClass + ' tabular-nums'}>
          {AUDIT_PAGE_SIZES.map((size) => <option key={size} value={size}>{size}</option>)}
        </select>
      </div>
      <div className="flex gap-2">
        <button type="submit" disabled={invalidRange} className={buttonClass + ' bg-zinc-100 text-zinc-950 hover:bg-white'}>Apply</button>
        <button type="button" onClick={reset} className={buttonClass + ' border border-carbon-600 bg-carbon-800 text-zinc-200 hover:bg-carbon-700 hover:text-white'}>Reset</button>
      </div>
      {invalidRange && <p id="audit-range-error" role="alert" className="text-xs text-red-300 sm:col-span-2 lg:col-span-5">The start date must be on or before the end date.</p>}
    </form>
  )
}

function AuditTable({ events }) {
  return (
    <div data-tour="audit-table" className="overflow-x-auto rounded-lg border border-carbon-700 bg-carbon-850">
      <table className="w-full min-w-[44rem] text-left text-xs">
        <caption className="sr-only">Audit events, newest first</caption>
        <thead className="border-b border-carbon-700 bg-carbon-900 text-xs text-zinc-400">
          <tr>
            <th scope="col" className="px-4 py-2.5 font-medium">Action</th>
            <th scope="col" className="px-4 py-2.5 font-medium">Resource</th>
            <th scope="col" className="px-4 py-2.5 font-medium">Time</th>
            <th scope="col" className="px-4 py-2.5 font-medium">Result</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-carbon-700/80">
          {events.map((event) => {
            const result = actionResult(event.action)
            const kind = resourceKind(event.action)
            return (
              <tr key={event.id} className="hover:bg-carbon-800/50">
                <th scope="row" className="px-4 py-2.5 font-normal">
                  <span className="block font-medium text-zinc-100">{actionLabel(event.action)}</span>
                  <span className="block font-mono text-[11px] text-zinc-500">{event.action}</span>
                </th>
                <td className="px-4 py-2.5 text-xs">
                  {event.resource_id ? (
                    kind === 'Project' ? (
                      <Link to={`/projects/${encodeURIComponent(event.resource_id)}`} className="font-mono text-zinc-200 underline decoration-carbon-600 hover:text-white [overflow-wrap:anywhere]">
                        Project {event.resource_id}
                      </Link>
                    ) : <span className="font-mono text-zinc-300 [overflow-wrap:anywhere]">{event.resource_id}</span>
                  ) : <span className="italic text-zinc-500">No resource recorded</span>}
                </td>
                <td className="whitespace-nowrap px-4 py-2.5 font-mono text-xs text-zinc-300 tabular-nums">
                  <time dateTime={utc(event.created_at)}>{formatDate(utc(event.created_at))}</time>
                </td>
                <td className="px-4 py-2.5 text-xs">
                  <span className={`inline-flex rounded border px-2 py-0.5 font-mono text-[11px] ${
                    result === 'Failure'
                      ? 'border-red-800 bg-red-950 text-red-200'
                      : 'border-emerald-800 bg-emerald-950/70 text-emerald-200'
                  }`}>
                    {result}
                  </span>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

/** Workspace audit trail (SRS §4.8, NFR-OBS-001): the signed-in user's own events, filtered and paged. */
export function AuditLogPage({ session: sessionProp, onExpire: onExpireProp, onRefresh: onRefreshProp }) {
  const auth = useOutletContext()
  const session = sessionProp ?? auth?.session
  const onExpire = onExpireProp ?? auth?.onExpire
  const onRefresh = onRefreshProp ?? auth?.onRefresh
  const [filters, setFilters] = useState(emptyFilters)
  const [pageSize, setPageSize] = useState(AUDIT_PAGE_SIZES[0])
  const [page, setPage] = useState(0)
  const [expired, setExpired] = useState(false)
  const sessionRef = useRef(session)
  const onRefreshRef = useRef(onRefresh)
  const onExpireRef = useRef(onExpire)
  const refreshInFlightRef = useRef(null)
  const expiredSessionRef = useRef(null)
  const hasExpiredRef = useRef(false)

  useEffect(() => {
    sessionRef.current = session
    onRefreshRef.current = onRefresh
    onExpireRef.current = onExpire
  }, [session, onRefresh, onExpire])

  useEffect(() => {
    if (session?.accessToken && expiredSessionRef.current !== session) {
      setExpired(false)
      expiredSessionRef.current = null
      hasExpiredRef.current = false
    }
  }, [session])

  const enabled = Boolean(session?.accessToken) && !expired

  const requestAuthed = useCallback(async (call, signal) => {
    const currentSession = sessionRef.current
    let attemptedSession = currentSession
    const callWithToken = (token) => {
      signal?.throwIfAborted?.()
      return call(token)
    }
    const refreshHandler = onRefreshRef.current
    const refreshSession = refreshHandler && (async (staleSession) => {
      if (!staleSession?.accessToken || hasExpiredRef.current || expiredSessionRef.current) return null
      if (sessionRef.current && sessionRef.current !== staleSession && sessionRef.current.accessToken) {
        attemptedSession = sessionRef.current
        return sessionRef.current
      }
      if (!refreshInFlightRef.current) {
        const inFlight = Promise.resolve(refreshHandler(staleSession)).finally(() => {
          Promise.resolve().then(() => {
            if (refreshInFlightRef.current === inFlight) {
              refreshInFlightRef.current = null
            }
          })
        })
        refreshInFlightRef.current = inFlight
      }
      const refreshed = await refreshInFlightRef.current
      if (refreshed?.accessToken) {
        sessionRef.current = refreshed
        attemptedSession = refreshed
      }
      return refreshed
    })
    try {
      return await withSessionRefresh(currentSession, refreshSession, callWithToken)
    } catch (error) {
      if (!signal?.aborted && error instanceof ApiError && error.status === 401) {
        setExpired(true)
        if (!hasExpiredRef.current && expiredSessionRef.current !== attemptedSession) {
          hasExpiredRef.current = true
          expiredSessionRef.current = attemptedSession
          onExpireRef.current?.(attemptedSession)
        }
      }
      throw error
    }
  }, [])

  const params = { ...filters, limit: pageSize + 1, offset: page * pageSize }
  const query = useQuery({
    queryKey: ['private', 'audit-events', params],
    // One extra row tells whether a next page exists (the API returns no total count).
    queryFn: ({ signal }) => requestAuthed((token) => listAuditEvents(token, params, signal), signal),
    enabled,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
    placeholderData: (previous) => previous,
  })
  const events = (query.data ?? []).slice(0, pageSize)
  const hasNext = (query.data?.length ?? 0) > pageSize
  const filtered = Boolean(filters.action || filters.from || filters.to)

  return (
    <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-8">
      <header className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight text-zinc-100">Audit log</h1>
        <p className="text-sm text-zinc-400">
          Security and data events for your account, newest first. Entries hold only the action, the affected resource ID and the time; no names, content or secrets are stored.
        </p>
      </header>

      <AuditFilters initial={filters} pageSize={pageSize}
        onApply={(next) => { setFilters(next); setPage(0) }}
        onPageSize={(size) => { setPageSize(size); setPage(0) }} />

      <div aria-live="polite" className="sr-only">
        {query.isSuccess && !query.isFetching ? `${events.length} audit events shown, page ${page + 1}.` : ''}
      </div>
      {query.isPending && <ListSkeleton label="Loading audit events…" columns={4} className="rounded-lg border border-carbon-700 bg-carbon-850" />}
      {query.isError && (
        <p role="alert" className="flex items-start gap-2 rounded-lg border border-red-800 bg-red-950/40 p-3 text-sm text-red-200">
          <AlertCircle size={17} aria-hidden="true" className="mt-0.5 shrink-0" />
          {auditErrorMessage(query.error)}
        </p>
      )}
      {query.isSuccess && events.length === 0 && (
        <p className="rounded-lg border border-dashed border-carbon-600 bg-carbon-850 p-6 text-sm text-zinc-300">
          {filtered ? 'No audit events match these filters.' : page > 0 ? 'No more audit events.' : 'No audit events recorded yet.'}
        </p>
      )}
      {query.isSuccess && events.length > 0 && <AuditTable events={events} />}
      {query.isSuccess && (page > 0 || hasNext) && (
        <nav aria-label="Audit log pages" className="flex items-center justify-between gap-3 text-xs text-zinc-300 tabular-nums">
          <button type="button" onClick={() => setPage((p) => Math.max(0, p - 1))} disabled={page === 0 || query.isFetching}
            className={buttonClass + ' border border-carbon-600 bg-carbon-800 hover:bg-carbon-700'}>Previous</button>
          <span className="font-mono">Page {page + 1}</span>
          <button type="button" onClick={() => setPage((p) => p + 1)} disabled={!hasNext || query.isFetching}
            className={buttonClass + ' border border-carbon-600 bg-carbon-800 hover:bg-carbon-700'}>Next</button>
        </nav>
      )}

      <IntegrityCheckPanel requestAuthed={requestAuthed} enabled={enabled} expired={expired} />
    </section>
  )
}
