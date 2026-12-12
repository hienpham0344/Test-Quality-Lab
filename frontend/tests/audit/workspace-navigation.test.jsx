// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import WorkspaceLayout from '../../src/components/layout/WorkspaceLayout'

let root
let container
let client

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ display_name: 'Tester' })))
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
  client = new QueryClient()
})

afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
  container.remove()
  vi.unstubAllGlobals()
})

async function renderAt(path) {
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<WorkspaceLayout session={{ accessToken: 'test-token' }} />}>
            <Route path="*" element={<p>page</p>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  ))
}

describe('workspace navigation', () => {
  it('links the workspace audit log with its tour anchor', async () => {
    await renderAt('/audit')
    const link = container.querySelector('[data-tour="nav-audit"]')
    expect(link.getAttribute('href')).toBe('/audit')
    expect(link.getAttribute('aria-current')).toBe('page')
    expect(container.querySelector('[data-tour="nav-evaluations"]')).toBeNull()
  })

  it('links project evaluations inside a project with its tour anchor', async () => {
    await renderAt('/projects/p%201/evaluations')
    const link = container.querySelector('[data-tour="nav-evaluations"]')
    expect(link.getAttribute('href')).toBe('/projects/p%201/evaluations')
    expect(link.getAttribute('aria-current')).toBe('page')
  })
})
