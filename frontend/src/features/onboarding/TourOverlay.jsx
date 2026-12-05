import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ArrowLeft, ArrowRight, X } from 'lucide-react'
import { nextWorkflowStep, workflowHref } from './workflow'

const GAP = 12
const EDGE = 12
const SPOT_PADDING = 6
const MOBILE_WIDTH = 640
const focusable = 'button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'

export function findTarget(step) {
  if (!step?.target) return null
  const element = document.querySelector(`[data-tour="${step.target}"]`)
  if (!element || element.closest('[hidden]')) return null
  return element
}

/** A step can be shown when it has no target, its target exists, or it falls back to the center. */
export function isStepAvailable(step) {
  return !step.target || step.fallback === 'center' || Boolean(findTarget(step))
}

function prefersReducedMotion() {
  return typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

function viewport() {
  return { width: window.innerWidth || document.documentElement.clientWidth || 1024, height: window.innerHeight || document.documentElement.clientHeight || 768 }
}

function computeLayout(target, popover) {
  const { width, height } = viewport()
  const mobile = width < MOBILE_WIDTH
  const rect = target?.getBoundingClientRect()
  const hasRect = rect && (rect.width > 0 || rect.height > 0)
  const spot = hasRect ? {
    top: Math.round(rect.top - SPOT_PADDING),
    left: Math.round(rect.left - SPOT_PADDING),
    width: Math.round(rect.width + SPOT_PADDING * 2),
    height: Math.round(rect.height + SPOT_PADDING * 2),
  } : null
  if (mobile || !spot) return { spot, mobile, position: null }

  const boxWidth = popover?.offsetWidth || 352
  const boxHeight = popover?.offsetHeight || 220
  const left = Math.min(Math.max(EDGE, spot.left), Math.max(EDGE, width - boxWidth - EDGE))
  const below = spot.top + spot.height + GAP
  const above = spot.top - GAP - boxHeight
  let top
  if (below + boxHeight <= height - EDGE) top = below
  else if (above >= EDGE) top = above
  else top = Math.max(EDGE, height - boxHeight - EDGE)
  return { spot, mobile, position: { top: Math.round(top), left: Math.round(left) } }
}

function sameLayout(a, b) {
  return JSON.stringify(a) === JSON.stringify(b)
}

/**
 * Renders one running tour: a spotlight around the current target and an accessible popover.
 * `onClose(reason)` is called with 'finished', 'skipped' or 'dismissed'.
 */
export function TourOverlay({ tour, projectId, onClose, onNavigate }) {
  const steps = tour.steps
  const [index, setIndex] = useState(() => Math.max(0, steps.findIndex(isStepAvailable)))
  const [tick, setTick] = useState(0)
  const [layout, setLayout] = useState({ spot: null, mobile: false, position: null })
  const dialogRef = useRef(null)
  const openerRef = useRef(null)
  const titleId = useId()
  const bodyId = useId()

  const step = steps[index] ?? steps[0]
  const target = findTarget(step)
  // `tick` makes the list follow page changes (data loading, tabs switching).
  const available = steps.map((item, position) => (position === index || isStepAvailable(item)) ? position : -1).filter((position) => position >= 0)
  const position = available.indexOf(index)
  const previousIndex = available[position - 1]
  const nextIndex = available[position + 1]
  const isLast = nextIndex === undefined
  const next = step.next ? nextWorkflowStep(step.next) : null
  const nextLink = next && next.path && projectId ? workflowHref(next, projectId) : null

  // Availability is checked again at click time: the page may have changed since the last render.
  const goNext = useCallback(() => {
    const following = steps.findIndex((item, position) => position > index && isStepAvailable(item))
    if (following === -1) onClose('finished')
    else setIndex(following)
  }, [steps, index, onClose])
  const goBack = useCallback(() => {
    const earlier = steps.findLastIndex((item, position) => position < index && isStepAvailable(item))
    if (earlier !== -1) setIndex(earlier)
  }, [steps, index])

  // Remember where focus was so it can return there when the tour ends.
  useLayoutEffect(() => {
    openerRef.current = document.activeElement
    return () => {
      const opener = openerRef.current
      if (opener?.isConnected && typeof opener.focus === 'function') opener.focus()
    }
  }, [])

  // Move focus into the popover and bring the target into view on every step.
  useEffect(() => {
    const element = findTarget(steps[index])
    if (element && typeof element.scrollIntoView === 'function') {
      element.scrollIntoView({ block: viewport().width < MOBILE_WIDTH ? 'start' : 'center', inline: 'nearest', behavior: prefersReducedMotion() ? 'auto' : 'smooth' })
    }
    dialogRef.current?.focus({ preventScroll: true })
  }, [index, steps])

  // Measure after render; repeat on resize, scroll and page changes.
  useLayoutEffect(() => {
    const nextLayout = computeLayout(target, dialogRef.current)
    setLayout((current) => sameLayout(current, nextLayout) ? current : nextLayout)
  }, [target, tick, index])

  useEffect(() => {
    let frame = 0
    const schedule = () => {
      if (frame) return
      frame = window.requestAnimationFrame(() => {
        frame = 0
        setTick((value) => value + 1)
      })
    }
    window.addEventListener('resize', schedule)
    window.addEventListener('scroll', schedule, true)
    const observer = typeof MutationObserver === 'function' ? new MutationObserver(schedule) : null
    observer?.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['data-tour', 'hidden'] })
    // The page is now committed: count the steps again.
    setTick((value) => value + 1)
    return () => {
      window.removeEventListener('resize', schedule)
      window.removeEventListener('scroll', schedule, true)
      observer?.disconnect()
      if (frame) window.cancelAnimationFrame(frame)
    }
  }, [])

  useEffect(() => {
    function onKeyDown(event) {
      const dialog = dialogRef.current
      if (!dialog || event.defaultPrevented) return
      if (event.key === 'Escape') {
        event.preventDefault()
        onClose('dismissed')
      } else if (event.key === 'ArrowRight') {
        event.preventDefault()
        goNext()
      } else if (event.key === 'ArrowLeft') {
        event.preventDefault()
        goBack()
      } else if (event.key === 'Enter' && !event.target.closest?.('button, a[href]')) {
        event.preventDefault()
        goNext()
      } else if (event.key === 'Tab') {
        const controls = [...dialog.querySelectorAll(focusable)]
        if (!controls.length) return
        const first = controls[0]
        const last = controls.at(-1)
        const active = document.activeElement
        if (!dialog.contains(active)) {
          event.preventDefault()
          first.focus()
        } else if (event.shiftKey ? (active === first || active === dialog) : active === last) {
          event.preventDefault()
          ;(event.shiftKey ? last : first).focus()
        }
      }
    }
    document.addEventListener('keydown', onKeyDown, true)
    return () => document.removeEventListener('keydown', onKeyDown, true)
  }, [goNext, goBack, onClose])

  const { spot, mobile, position: popoverPosition } = layout
  const showSpot = Boolean(target && spot)
  const popoverStyle = mobile || !popoverPosition || !showSpot ? undefined : { top: popoverPosition.top, left: popoverPosition.left }
  const placement = mobile ? 'docked' : popoverStyle ? 'anchored' : 'centered'
  const motion = 'motion-safe:transition-all motion-safe:duration-200'
  const button = 'inline-flex min-h-10 items-center justify-center gap-1.5 rounded-lg px-3 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-300'

  return createPortal(
    <div data-tour-overlay={tour.id} className="fixed inset-0 z-[70]">
      <div aria-hidden="true" data-testid="tour-backdrop" className={'fixed inset-0 ' + (showSpot ? '' : 'bg-slate-950/70')} />
      {showSpot && (
        <div aria-hidden="true" data-tour-spotlight={step.target}
          className={'pointer-events-none fixed rounded-xl ring-2 ring-indigo-400 ' + motion}
          style={{ top: spot.top, left: spot.left, width: spot.width, height: spot.height, boxShadow: '0 0 0 9999px rgba(2, 6, 23, 0.72)' }} />
      )}
      <div ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby={titleId} aria-describedby={bodyId}
        aria-roledescription="guided tour" tabIndex={-1} data-placement={placement}
        className={'fixed z-[71] rounded-xl border border-indigo-800/70 bg-slate-900 p-4 text-slate-100 shadow-2xl outline-none sm:w-[22rem] ' +
          (placement === 'docked' ? 'right-3 bottom-3 left-3 max-h-[60dvh] overflow-y-auto' : placement === 'centered'
            ? 'top-1/2 left-1/2 w-[calc(100%-1.5rem)] max-w-[26rem] -translate-x-1/2 -translate-y-1/2 sm:w-[26rem]'
            : 'w-[22rem] max-w-[calc(100vw-1.5rem)] ' + motion)}
        style={popoverStyle}>
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-xs font-medium text-indigo-300" aria-live="polite">
              {tour.title} · Step {position + 1} of {available.length}
            </p>
            <h2 id={titleId} className="mt-1 text-base font-semibold text-white">{step.title}</h2>
          </div>
          <button type="button" aria-label="Close tour" onClick={() => onClose('dismissed')}
            className="grid size-9 shrink-0 place-items-center rounded-lg text-slate-400 hover:bg-slate-800 hover:text-white focus-visible:outline-2 focus-visible:outline-indigo-300">
            <X size={17} aria-hidden="true" />
          </button>
        </div>
        <p id={bodyId} className="mt-2 text-sm leading-6 text-slate-300">{step.body}</p>
        {step.target && !target && step.fallback === 'center' && (
          <p className="mt-2 text-xs text-slate-400">This part of the page is not visible right now.</p>
        )}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
          {!isLast ? (
            <button type="button" onClick={() => onClose('skipped')} className={button + ' text-slate-300 hover:bg-slate-800'}>Skip tour</button>
          ) : <span />}
          <div className="flex flex-wrap gap-2">
            {previousIndex !== undefined && (
              <button type="button" onClick={goBack} className={button + ' border border-slate-700 text-slate-200 hover:bg-slate-800'}>
                <ArrowLeft size={15} aria-hidden="true" /> Back
              </button>
            )}
            {isLast && nextLink && (
              <button type="button" onClick={() => { onClose('finished'); onNavigate?.(nextLink) }}
                className={button + ' border border-indigo-700 text-indigo-200 hover:bg-indigo-950'}>
                Go to {next.title.toLowerCase()}
              </button>
            )}
            <button type="button" onClick={goNext} data-tour-primary="" className={button + ' bg-indigo-600 text-white hover:bg-indigo-500'}>
              {isLast ? 'Finish' : <>Next <ArrowRight size={15} aria-hidden="true" /></>}
            </button>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  )
}
