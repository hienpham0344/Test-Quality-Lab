// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { TourOverlay } from '../../src/features/onboarding/TourOverlay'

let container
let root

const tour = {
  id: 'demo',
  version: 1,
  title: 'Demo page',
  steps: [
    { title: 'Intro', body: 'Centered introduction.' },
    { target: 'demo-first', title: 'First control', body: 'The first control.' },
    { target: 'demo-missing', title: 'Missing control', body: 'Should be skipped.' },
    { target: 'demo-optional', fallback: 'center', title: 'Optional control', body: 'Shown centered when missing.' },
    { title: 'What to do next', body: 'Next steps.', next: 'source' },
  ],
}

function page() {
  return <main><button type="button" id="opener">Open</button><div data-tour="demo-first">First</div></main>
}

const dialog = () => document.querySelector('[role="dialog"]')
const title = () => document.getElementById(dialog().getAttribute('aria-labelledby'))?.textContent
const counter = () => dialog().querySelector('[aria-live]').textContent
const buttonNamed = (name) => [...dialog().querySelectorAll('button')].find((button) => button.textContent.trim() === name)
const press = (key, init = {}) => act(async () => {
  (document.activeElement ?? document.body).dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...init }))
})

async function renderTour(props = {}) {
  const onClose = props.onClose ?? vi.fn()
  await act(async () => root.render(<>{page()}<TourOverlay tour={tour} projectId="p 1" onClose={onClose} {...props} /></>))
  return onClose
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  vi.unstubAllGlobals()
})

describe('TourOverlay engine', () => {
  it('renders an accessible dialog with title, body and step counter', async () => {
    await renderTour()
    expect(dialog()).not.toBeNull()
    expect(dialog().getAttribute('aria-modal')).toBe('true')
    expect(title()).toBe('Intro')
    expect(document.getElementById(dialog().getAttribute('aria-describedby')).textContent).toBe('Centered introduction.')
    expect(counter()).toBe('Demo page · Step 1 of 4')
    expect(dialog().querySelector('[aria-label="Close tour"]')).not.toBeNull()
    expect(document.activeElement).toBe(dialog())
  })

  it('moves with Next and Back, skips missing targets and centers fallback steps', async () => {
    const rect = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockReturnValue({ top: 100, left: 40, width: 200, height: 40, right: 240, bottom: 140, x: 40, y: 100 })
    const onClose = await renderTour()
    expect(buttonNamed('Back')).toBeUndefined()
    await act(async () => buttonNamed('Next').click())
    expect(title()).toBe('First control')
    const spotlight = document.querySelector('[data-tour-spotlight="demo-first"]')
    expect(spotlight).not.toBeNull()
    expect(spotlight.style.top).toBe('94px')
    expect(dialog().dataset.placement).toBe('anchored')
    rect.mockRestore()
    await act(async () => buttonNamed('Next').click())
    // demo-missing has no fallback: skipped.
    expect(title()).toBe('Optional control')
    expect(counter()).toBe('Demo page · Step 3 of 4')
    expect(dialog().dataset.placement).toBe('centered')
    expect(dialog().textContent).toContain('not visible right now')
    await act(async () => buttonNamed('Back').click())
    expect(title()).toBe('First control')
    expect(onClose).not.toHaveBeenCalled()
  })

  it('finishes on the last step and offers the next workflow page', async () => {
    const onNavigate = vi.fn()
    const onClose = await renderTour({ onNavigate })
    for (let step = 0; step < 3; step += 1) await act(async () => buttonNamed('Next').click())
    expect(title()).toBe('What to do next')
    expect(buttonNamed('Skip tour')).toBeUndefined()
    const go = buttonNamed('Go to configure an ai provider')
    expect(go).toBeDefined()
    await act(async () => go.click())
    expect(onClose).toHaveBeenCalledWith('finished')
    expect(onNavigate).toHaveBeenCalledWith('/projects/p%201/ai-config')
  })

  it('Finish closes the tour with "finished"', async () => {
    const onClose = await renderTour()
    for (let step = 0; step < 3; step += 1) await act(async () => buttonNamed('Next').click())
    await act(async () => buttonNamed('Finish').click())
    expect(onClose).toHaveBeenCalledWith('finished')
  })

  it('Skip closes the tour with "skipped"', async () => {
    const onClose = await renderTour()
    await act(async () => buttonNamed('Skip tour').click())
    expect(onClose).toHaveBeenCalledWith('skipped')
  })

  it('supports Escape, arrow keys and Enter', async () => {
    const onClose = await renderTour()
    await press('ArrowRight')
    expect(title()).toBe('First control')
    await press('ArrowLeft')
    expect(title()).toBe('Intro')
    await press('Enter')
    expect(title()).toBe('First control')
    await press('Escape')
    expect(onClose).toHaveBeenCalledWith('dismissed')
  })

  it('traps Tab focus inside the popover', async () => {
    await renderTour()
    const controls = [...dialog().querySelectorAll('button')]
    controls.at(-1).focus()
    await press('Tab')
    expect(document.activeElement).toBe(controls[0])
    await press('Tab', { shiftKey: true })
    expect(document.activeElement).toBe(controls.at(-1))
  })

  it('returns focus to the element that was focused before the tour', async () => {
    await act(async () => root.render(page()))
    document.getElementById('opener').focus()
    await act(async () => root.render(<>{page()}<TourOverlay tour={tour} onClose={vi.fn()} /></>))
    expect(document.activeElement).toBe(dialog())
    await act(async () => root.render(page()))
    expect(dialog()).toBeNull()
    expect(document.activeElement.id).toBe('opener')
  })

  it('does not crash when every target is missing', async () => {
    const lonely = { id: 'lonely', version: 1, title: 'Lonely', steps: [
      { target: 'nope-1', title: 'A', body: 'a' },
      { target: 'nope-2', title: 'B', body: 'b' },
    ] }
    const onClose = vi.fn()
    await act(async () => root.render(<TourOverlay tour={lonely} onClose={onClose} />))
    expect(title()).toBe('A')
    expect(dialog().dataset.placement).toBe('centered')
    await act(async () => buttonNamed('Finish').click())
    expect(onClose).toHaveBeenCalledWith('finished')
  })

  it('scrolls the target into view without smooth motion when reduced motion is preferred', async () => {
    const scrollIntoView = vi.fn()
    HTMLElement.prototype.scrollIntoView = scrollIntoView
    vi.stubGlobal('matchMedia', (query) => ({ matches: query.includes('reduce'), media: query, addEventListener() {}, removeEventListener() {} }))
    try {
      await renderTour()
      await act(async () => buttonNamed('Next').click())
      expect(scrollIntoView).toHaveBeenCalledWith(expect.objectContaining({ behavior: 'auto' }))
    } finally {
      delete HTMLElement.prototype.scrollIntoView
    }
  })

  it('docks the popover at the bottom on narrow screens', async () => {
    const width = window.innerWidth
    window.innerWidth = 375
    try {
      await renderTour()
      await act(async () => buttonNamed('Next').click())
      await act(async () => window.dispatchEvent(new Event('resize')))
      await act(async () => new Promise((resolve) => window.requestAnimationFrame(resolve)))
      expect(dialog().dataset.placement).toBe('docked')
    } finally {
      window.innerWidth = width
    }
  })
})
