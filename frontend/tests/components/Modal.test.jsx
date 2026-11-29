// @vitest-environment jsdom
import { act, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { Modal } from '../../src/components/common/Modal'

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

function Example({ dismissible }) {
  const [outer, setOuter] = useState(false)
  const [inner, setInner] = useState(false)
  return (
    <>
      <button type="button" onClick={() => setOuter(true)}>Open details</button>
      {outer && (
        <Modal labelledBy="outer-title" onClose={() => setOuter(false)}>
          <h2 id="outer-title">Execution details</h2>
          <button type="button" data-initial-focus onClick={() => setOuter(false)}>Close details</button>
          <button type="button" disabled>Disabled control</button>
          <button type="button" onClick={() => setInner(true)}>Inspect case</button>
        </Modal>
      )}
      {inner && (
        <Modal labelledBy="inner-title" dismissible={dismissible} onClose={() => setInner(false)}>
          <h2 id="inner-title">Case details</h2>
          <button type="button" data-initial-focus onClick={() => setInner(false)}>Close case</button>
        </Modal>
      )}
    </>
  )
}

async function click(button) {
  await act(async () => {
    button.focus()
    button.click()
  })
}

function pressTab(button, shiftKey = false) {
  return button.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', shiftKey, bubbles: true, cancelable: true }))
}

async function escape(dialog) {
  await act(async () => dialog.dispatchEvent(new Event('cancel', { cancelable: true })))
}

it('wraps focus, dismisses the top dialog with Escape, and restores each opener', async () => {
  await act(async () => root.render(<Example dismissible />))
  const opener = container.querySelector('button')
  await click(opener)
  const outer = container.querySelector('dialog[open]')
  const [first, , last] = outer.querySelectorAll('button')
  expect(document.activeElement).toBe(first)
  expect(pressTab(first, true)).toBe(false)
  expect(document.activeElement).toBe(last)
  expect(pressTab(last)).toBe(false)
  expect(document.activeElement).toBe(first)

  await click(last)
  const inner = container.querySelector('dialog[aria-labelledby="inner-title"]')
  expect(document.activeElement).toBe(inner.querySelector('button'))
  await escape(inner)
  expect(outer.open).toBe(true)
  expect(document.activeElement).toBe(last)
  await escape(outer)
  expect(container.querySelector('dialog')).toBeNull()
  expect(document.activeElement).toBe(opener)
})

it('keeps a submitting dialog open on Escape', async () => {
  await act(async () => root.render(<Example dismissible={false} />))
  await click(container.querySelector('button'))
  await click(container.querySelector('dialog button:last-child'))
  const inner = container.querySelector('dialog[aria-labelledby="inner-title"]')
  await escape(inner)
  expect(inner.open).toBe(true)
})
