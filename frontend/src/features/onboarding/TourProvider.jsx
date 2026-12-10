import { useCallback, useEffect, useMemo, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { TourContext } from './tour-context'
import { TourOverlay } from './TourOverlay'
import { WelcomeModal } from './WelcomeModal'
import { findTourForPath, getTour } from './tours'
import {
  isAutoStartEnabled, isTourSeen, isWelcomeSeen, markTourSeen, markWelcomeSeen,
  resetTours as clearTours, setAutoStartEnabled,
} from './tour-storage'

// Wait a moment after navigation so the page can render its data before the first-visit tour starts.
export const AUTO_START_DELAY_MS = 700

export function TourProvider({ children, autoStart = true }) {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const match = useMemo(() => findTourForPath(pathname), [pathname])
  const [active, setActive] = useState(null)
  const [welcome, setWelcome] = useState(() => autoStart && !isWelcomeSeen())
  const projectId = match?.params.projectId

  const startTour = useCallback((id) => {
    const tour = id ? getTour(id) : match?.tour
    if (!tour) return false
    setActive({ tour, projectId, path: pathname, key: Date.now() })
    return true
  }, [match, projectId, pathname])

  // Finishing, skipping and dismissing all count as "seen", so the tour does not auto-start again.
  const closeTour = useCallback(() => {
    if (active) markTourSeen(active.tour.id, active.tour.version)
    setActive(null)
  }, [active])

  // A running tour belongs to the page it started on.
  useEffect(() => {
    if (active && active.path !== pathname) setActive(null)
  }, [active, pathname])

  // First visit to a page: start its tour once (per tour version).
  useEffect(() => {
    if (!autoStart || welcome || active || !match || !isAutoStartEnabled()) return undefined
    if (isTourSeen(match.tour.id, match.tour.version)) return undefined
    const timer = window.setTimeout(() => {
      if (document.querySelector('dialog[open]')) return
      setActive({ tour: match.tour, projectId, path: pathname, key: Date.now() })
    }, AUTO_START_DELAY_MS)
    return () => window.clearTimeout(timer)
  }, [autoStart, welcome, active, match, projectId, pathname])

  const value = useMemo(() => ({
    currentTour: match?.tour ?? null,
    activeTourId: active?.tour.id ?? null,
    startTour,
    resetTours: () => {
      clearTours()
      setActive(null)
    },
  }), [match, active, startTour])

  return (
    <TourContext.Provider value={value}>
      {children}
      {welcome && (
        <WelcomeModal
          onTakeTour={() => {
            markWelcomeSeen()
            setAutoStartEnabled(true)
            setWelcome(false)
            startTour()
          }}
          onSkip={() => {
            markWelcomeSeen()
            setAutoStartEnabled(false)
            setWelcome(false)
          }}
        />
      )}
      {active && (
        <TourOverlay key={active.key} tour={active.tour} projectId={active.projectId}
          onClose={closeTour} onNavigate={(to) => navigate(to)} />
      )}
    </TourContext.Provider>
  )
}
