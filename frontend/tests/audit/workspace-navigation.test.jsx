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
    expect(container.querySelector('nav[aria-label="Workspace"] section')).toBeNull()
  })

  it('links project evaluations inside a project with its tour anchor', async () => {
    await renderAt('/projects/p%201/evaluations')
    const link = container.querySelector('[data-tour="nav-evaluations"]')
    expect(link.getAttribute('href')).toBe('/projects/p%201/evaluations')
    expect(link.getAttribute('aria-current')).toBe('page')
  })

  it('groups the eleven project links in one sidebar and keeps generation active for a run', async () => {
    await renderAt('/projects/p%201/generation/runs/run-1')
    const sidebars = container.querySelectorAll('nav[aria-label="Workspace"]')
    expect(sidebars).toHaveLength(1)
    const nav = sidebars[0]
    const groups = [...nav.querySelectorAll('section')]
    expect(groups.map((group) => group.querySelector('h3').textContent)).toEqual([
      'Inputs', 'Configuration', 'Pipeline', 'Evaluation & Reports',
    ])
    expect(groups.map((group) => [...group.querySelectorAll('a')].map((link) => link.textContent))).toEqual([
      ['Project details', 'Python source', 'Datasets'],
      ['AI configuration', 'Prompts', 'Experiments', 'Set up experiment'],
      ['Generation', 'Executions'],
      ['Evaluations', 'Results & Reports'],
    ])
    const links = [...nav.querySelectorAll('a')]
    expect(links.map((link) => link.getAttribute('href'))).toEqual([
      '/workspace', '/projects', '/audit',
      ...['', '/sources/new', '/datasets', '/ai-config', '/prompts', '/experiments', '/experiments/new',
        '/generation', '/executions', '/evaluations', '/results'].map((path) => '/projects/p%201' + path),
    ])
    for (const link of links) {
      expect(link.dataset.tour).toMatch(/^nav-/)
      expect(container.querySelectorAll(`[data-tour="${link.dataset.tour}"]`)).toHaveLength(1)
    }
    expect(nav.querySelector('[data-tour="nav-generation"]').getAttribute('aria-current')).toBe('page')
    expect(nav.querySelector('[data-tour="nav-project"]').hasAttribute('aria-current')).toBe(false)
  })
})
