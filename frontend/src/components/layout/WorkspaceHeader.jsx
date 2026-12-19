import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Bell, CircleHelp, Compass, LogOut, UserRound } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'
import { ApiError, getCurrentUser, withSessionRefresh } from '../../services/api'
import { useTours } from '../../features/onboarding/tour-context'

const controls = [
  { id: 'help', label: 'Help', icon: CircleHelp },
  { id: 'notifications', label: 'Notifications', icon: Bell },
  { id: 'account', label: 'Account', icon: UserRound },
]

export default function WorkspaceHeader({ session, signingOut, onSignOut, onRefresh, onExpire }) {
  const { hash } = useLocation()
  const [panel, setPanel] = useState(hash === '#workspace-account' ? 'account' : null)
  const [expired, setExpired] = useState(false)
  const [toursReset, setToursReset] = useState(false)
  const tours = useTours()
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

  const account = useQuery({
    queryKey: ['private', 'workspace-account'],
    queryFn: async () => {
      const currentSession = sessionRef.current
      let attemptedSession = currentSession
      const refreshHandler = onRefreshRef.current
      const refreshSession = refreshHandler && (async (staleSession) => {
        if (!staleSession?.accessToken || hasExpiredRef.current || expiredSessionRef.current) return null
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
        if (refreshed?.accessToken) attemptedSession = refreshed
        return refreshed
      })
      try {
        return await withSessionRefresh(currentSession, refreshSession, getCurrentUser)
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) {
          setExpired(true)
          if (!hasExpiredRef.current && expiredSessionRef.current !== attemptedSession) {
            hasExpiredRef.current = true
            expiredSessionRef.current = attemptedSession
            onExpireRef.current?.(attemptedSession)
          }
        }
        throw error
      }
    },
    enabled: Boolean(session?.accessToken) && !expired,
    staleTime: 60_000,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })

  const initial = Array.from(account.data?.display_name?.trim() || '')[0]?.toUpperCase()

  return (
    <header className="border-b border-carbon-700 bg-carbon-900">
      <div className="relative mx-auto flex max-w-7xl items-center min-h-16 justify-end gap-3 px-4 py-2 sm:px-8">
        <div className="mr-auto hidden min-w-0 items-center gap-2 text-sm sm:flex">
          <Link to="/workspace" className="text-zinc-400 hover:text-zinc-100">Workspace</Link>
          {tours.currentTour && <><span aria-hidden="true" className="text-zinc-400">/</span>
            <span className="truncate text-zinc-100">{tours.currentTour.title}</span></>}
        </div>
        <div className="flex shrink-0 items-center gap-1"
          onKeyDown={(event) => { if (event.key === 'Escape') setPanel(null) }}>
          <button type="button" data-tour="tour-help-button" disabled={!tours.currentTour}
            aria-label={tours.currentTour ? 'Start the guided tour for ' + tours.currentTour.title : 'No guided tour for this page'}
            title="Guided tour of this page"
            onClick={() => { setPanel(null); tours.startTour() }}
            className="mr-1 inline-flex min-h-11 items-center gap-2 rounded-lg px-3 text-sm font-medium text-zinc-300 hover:bg-carbon-800 hover:text-zinc-100 focus-visible:outline-2 focus-visible:outline-[#e4e4e7] disabled:opacity-50">
            <Compass size={18} aria-hidden="true" /> <span className="hidden sm:inline">Guide</span>
          </button>
          {controls.map(({ id, label, icon: Icon }) => (
            <button key={id} id={'workspace-' + id} type="button" aria-label={label} title={label}
              aria-expanded={panel === id} aria-controls={panel === id ? 'workspace-header-panel' : undefined}
              onClick={() => { setToursReset(false); setPanel(panel === id ? null : id) }}
              className={'grid size-11 place-items-center rounded-lg focus-visible:outline-2 focus-visible:outline-[#e4e4e7] ' +
                (panel === id ? 'bg-carbon-800 text-zinc-100' : 'text-zinc-400 hover:bg-carbon-800 hover:text-zinc-100')}>
              {id === 'account' ? (
                <span aria-hidden="true" className="grid size-7 place-items-center rounded-full border border-carbon-600 bg-carbon-800 text-xs font-semibold text-zinc-100">
                  {initial || <Icon size={15} />}
                </span>
              ) : <Icon size={19} aria-hidden="true" />}
            </button>
          ))}
          {panel && (
            <section id="workspace-header-panel" aria-labelledby={'workspace-' + panel}
              className="absolute top-full right-4 z-20 mt-1 w-72 max-w-[calc(100vw-2rem)] space-y-2 rounded-lg border border-carbon-700 bg-carbon-850 p-4 text-sm text-zinc-300 shadow-lg sm:right-8">
              {panel === 'help' && <>
                <h2 className="font-semibold text-zinc-100">Workspace help</h2>
                <p>Open a project to edit its details, upload Python source, or check provider fields.</p>
                {tours.currentTour && (
                  <button type="button" onClick={() => { setPanel(null); tours.startTour() }}
                    className="flex min-h-11 items-center text-left text-zinc-300 hover:underline">Take the tour of this page</button>
                )}
                <Link to="/workspace" onClick={() => setPanel(null)} className="flex min-h-11 items-center text-zinc-300 hover:underline">View project workflow</Link>
                <button type="button" onClick={() => { tours.resetTours(); setToursReset(true) }}
                  className="flex min-h-11 items-center text-left text-zinc-300 hover:underline">Reset tours</button>
                {toursReset && <p role="status" className="text-xs text-emerald-300">Tours reset. Each page will show its tour again on your next visit.</p>}
              </>}
              {panel === 'notifications' && <>
                <h2 className="font-semibold text-zinc-100">Notifications</h2>
                <p>Workspace notifications are not available yet.</p>
              </>}
              {panel === 'account' && <>
                <h2 className="font-semibold text-zinc-100">Account</h2>
                {account.isPending && <p role="status">Loading account…</p>}
                {account.isError && <p role="alert">Could not load account details.</p>}
                {account.data?.display_name && <p className="break-words font-medium text-zinc-100">{account.data.display_name}</p>}
                {account.data?.email && <p className="break-all">{account.data.email}</p>}
                <button type="button" disabled={signingOut} onClick={onSignOut}
                  className="inline-flex min-h-11 items-center gap-2 text-zinc-300 hover:underline disabled:opacity-60">
                  <LogOut size={16} aria-hidden="true" /> {signingOut ? 'Signing out…' : 'Sign out'}
                </button>
              </>}
            </section>
          )}
        </div>
      </div>
    </header>
  )
}