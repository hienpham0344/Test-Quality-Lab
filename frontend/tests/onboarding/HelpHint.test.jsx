// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { GLOSSARY, GlossaryHint, HelpHint } from '../../src/features/onboarding/HelpHint'

let container
let root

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

describe('HelpHint', () => {
  it('is a labelled button that shows a tooltip on focus and hides it on Escape', async () => {
    await act(async () => root.render(<HelpHint label="Freeze">Locks the settings.</HelpHint>))
    const button = container.querySelector('button')
    expect(button.getAttribute('aria-label')).toBe('What is Freeze?')
    expect(container.querySelector('[role="tooltip"]')).toBeNull()
    await act(async () => button.focus())
    const tooltip = container.querySelector('[role="tooltip"]')
    expect(tooltip.textContent).toBe('FreezeLocks the settings.')
    expect(button.getAttribute('aria-describedby')).toBe(tooltip.id)
    await act(async () => button.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
    expect(container.querySelector('[role="tooltip"]')).toBeNull()
  })

  it('toggles on click for touch screens', async () => {
    await act(async () => root.render(<HelpHint label="Branch coverage">Paths run.</HelpHint>))
    const button = container.querySelector('button')
    await act(async () => button.click())
    expect(button.getAttribute('aria-expanded')).toBe('true')
    await act(async () => button.click())
    expect(button.getAttribute('aria-expanded')).toBe('false')
  })

  it.each(Object.keys(GLOSSARY))('explains the %s term in plain English', async (term) => {
    await act(async () => root.render(<GlossaryHint term={term} />))
    const button = container.querySelector('button')
    await act(async () => button.focus())
    expect(container.querySelector('[role="tooltip"]').textContent.length).toBeGreaterThan(40)
  })

  it('separates N/A, FAILED and TIMEOUT from zero', () => {
    const [, text] = GLOSSARY.metricStates
    expect(text).toMatch(/N\/A/)
    expect(text).toMatch(/FAILED/)
    expect(text).toMatch(/TIMEOUT/)
    expect(text).toMatch(/zero/)
  })
})
