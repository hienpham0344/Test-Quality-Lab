import { createContext, useContext } from 'react'

const noop = () => false

export const TourContext = createContext({
  currentTour: null,
  activeTourId: null,
  startTour: noop,
  resetTours: noop,
})

/** Tour controls for the current page. Safe to call outside a TourProvider (all actions do nothing). */
export function useTours() {
  return useContext(TourContext)
}
