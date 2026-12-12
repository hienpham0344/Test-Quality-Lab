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

const inputClass = 'min-h-11 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 text-sm text-slate-100 focus-visible:outline-2 focus-visible:outline-indigo-300'
const buttonClass = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg px-4 text-sm font-medium focus-visible:outline-2 focus-visible:outline-indigo-300 disabled:opacity-50'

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
      className="grid gap-3 rounded-xl border border-slate-800 bg-slate-900 p-4 sm:grid-cols-2 lg:grid-cols-[2fr_1fr_1fr_1fr_auto] lg:items-end">
      <div className="space-y-1">
        <label htmlFor="audit-action" className="text-xs font-medium text-slate-300">Action</label>
        <select id="audit-action" value={draft.action} onChange={set('action')} className={inputClass}>
          <option value="">All actions</option>
          {AUDIT_ACTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </div>
      <div className="space-y-1">
        <label htmlFor="audit-from" className="text-xs font-medium text-slate-300">From (UTC date)</label>
        <input id="audit-from" type="date" value={draft.from} onChange={set('from')} className={inputClass} />
      </div>
      <div className="space-y-1">
        <label htmlFor="audit-to" className="text-xs font-medium text-slate-300">To (UTC date)</label>
        <input id="audit-to" type="date" value={draft.to} onChange={set('to')} className={inputClass}
          aria-invalid={invalidRange} aria-describedby={invalidRange ? 'audit-range-error' : undefined} />
      </div>
      <div className="space-y-1">
        <label htmlFor="audit-page-size" className="text-xs font-medium text-slate-300">Rows per page</label>
        <select id="audit-page-size" value={pageSize} onChange={(event) => onPageSize(Number(event.target.value))} className={inputClass}>
          {AUDIT_PAGE_SIZES.map((size) => <option key={size} value={size}>{size}</option>)}
        </select>
      </div>
      <div className="flex gap-2">
        <button type="submit" disabled={invalidRange} className={buttonClass + ' bg-indigo-600 text-white hover:bg-indigo-500'}>Apply</button>
        <button type="button" onClick={reset} className={buttonClass + ' border border-slate-700 text-slate-200 hover:bg-slate-800'}>Reset</button>
      </div>
      {invalidRange && <p id="audit-range-error" role="alert" className="text-xs text-rose-300 sm:col-span-2 lg:col-span-5">The start date must be on or before the end date.</p>}
    </form>
  )
}

function AuditTable({ events }) {
  return (
    <div data-tour="audit-table" className="overflow-x-auto rounded-xl border border-slate-800">
      <table className="w-full min-w-[44rem] text-left text-sm">
        <caption className="sr-only">Audit events, newest first</caption>
        <thead className="bg-slate-900 text-xs text-slate-400">
          <tr>
            <th scope="col" className="px-4 py-3 font-medium">Action</th>
            <th scope="col" className="px-4 py-3 font-medium">Resource</th>
            <th scope="col" className="px-4 py-3 font-medium">Time</th>
            <th scope="col" className="px-4 py-3 font-medium">Result</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-800">
          {events.map((event) => {
            const result = actionResult(event.action)
            const kind = resourceKind(event.action)
            return (
              <tr key={event.id}>
                <th scope="row" className="px-4 py-3 font-normal">
                  <span className="block text-slate-100">{actionLabel(event.action)}</span>
                  <span className="block font-mono text-xs text-slate-500">{event.action}</span>
                </th>
                <td className="px-4 py-3 text-xs">
                  {event.resource_id ? (
                    kind === 'Project' ? (
                      <Link to={`/projects/${encodeURIComponent(event.resource_id)}`} className="font-mono text-indigo-300 hover:underline [overflow-wrap:anywhere]">
                        Project {event.resource_id}
                      </Link>
                    ) : <span className="font-mono text-slate-300 [overflow-wrap:anywhere]">{event.resource_id}</span>
                  ) : <span className="text-slate-500">No resource recorded</span>}
                </td>
                <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-300">
                  <time dateTime={utc(event.created_at)}>{formatDate(utc(event.created_at))}</time>
                </td>
                <td className="px-4 py-3 text-xs">
                  <span className={`inline-flex rounded border px-2 py-0.5 ${result === 'Failure' ? 'border-rose-800 bg-rose-950/60 text-rose-300' : 'border-emerald-800 bg-emerald-950/50 text-emerald-300'}`}>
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
    <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-9">
      <header className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight text-white">Audit log</h1>
        <p className="text-sm text-slate-400">
          Security and data events for your account, newest first. Entries hold only the action, the affected resource ID and the time; no names, content or secrets are stored.
        </p>
      </header>

      <AuditFilters initial={filters} pageSize={pageSize}
        onApply={(next) => { setFilters(next); setPage(0) }}
        onPageSize={(size) => { setPageSize(size); setPage(0) }} />

      <div aria-live="polite" className="sr-only">
        {query.isSuccess && !query.isFetching ? `${events.length} audit events shown, page ${page + 1}.` : ''}
      </div>
      {query.isPending && <ListSkeleton label="Loading audit events…" columns={4} className="rounded-xl border border-slate-800 bg-slate-900" />}
      {query.isError && (
        <p role="alert" className="flex items-start gap-2 rounded-lg border border-rose-800/70 bg-rose-950/40 p-3 text-sm text-rose-200">
          <AlertCircle size={17} aria-hidden="true" className="mt-0.5 shrink-0" />
          {auditErrorMessage(query.error)}
        </p>
      )}
      {query.isSuccess && events.length === 0 && (
        <p className="rounded-xl border border-dashed border-slate-700 p-6 text-sm text-slate-300">
          {filtered ? 'No audit events match these filters.' : page > 0 ? 'No more audit events.' : 'No audit events recorded yet.'}
        </p>
      )}
      {query.isSuccess && events.length > 0 && <AuditTable events={events} />}
      {query.isSuccess && (page > 0 || hasNext) && (
        <nav aria-label="Audit log pages" className="flex items-center justify-between gap-3 text-sm text-slate-300">
          <button type="button" onClick={() => setPage((p) => Math.max(0, p - 1))} disabled={page === 0 || query.isFetching}
            className={buttonClass + ' border border-slate-700 hover:bg-slate-800'}>Previous</button>
          <span>Page {page + 1}</span>
          <button type="button" onClick={() => setPage((p) => p + 1)} disabled={!hasNext || query.isFetching}
            className={buttonClass + ' border border-slate-700 hover:bg-slate-800'}>Next</button>
        </nav>
      )}

      <IntegrityCheckPanel requestAuthed={requestAuthed} enabled={enabled} expired={expired} />
    </section>
  )
}
