// @vitest-environment jsdom
import { act, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ProjectEditorPage } from '../../src/features/projects/ProjectEditorPage'
import { ProjectExperimentsTab } from '../../src/features/projects/ProjectExperimentsTab'
import AppRoutes from '../../src/routes'

let container
let root
let fetchMock
let client
const session = { accessToken: 'test-token' }
let onExpire

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
  client = new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
    },
  })
  onExpire = vi.fn()
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  client.clear()
  vi.unstubAllGlobals()
})

async function renderEditor(initialPath = '/projects/p-1', mode = 'edit', onRefresh) {
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route path="/projects" element={<h1>Projects registry</h1>} />
          <Route
            path="/projects/:projectId"
            element={<ProjectEditorPage session={session} onExpire={onExpire} onRefresh={onRefresh} mode={mode} />}
          />
          <Route
            path="/projects/new"
            element={<ProjectEditorPage session={session} onExpire={onExpire} onRefresh={onRefresh} mode="create" />}
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  ))
}

async function renderWorkspace(initialPath = '/projects/p-1', onRefresh) {
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[initialPath]}>
        <AppRoutes session={session} onExpire={onExpire} onRefresh={onRefresh} />
      </MemoryRouter>
    </QueryClientProvider>,
  ))
}

function setInputValue(element, value) {
  const isTextArea = element instanceof HTMLTextAreaElement
  const prototype = isTextArea ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
  const setter = Object.getOwnPropertyDescriptor(prototype, 'value').set
  setter.call(element, value)
  element.dispatchEvent(new Event('input', { bubbles: true }))
  element.dispatchEvent(new Event('change', { bubbles: true }))
}

describe('ProjectEditorPage', () => {
  const mockProject = {
    id: 'p-1',
    name: 'LLM Evaluator',
    description: 'Testing models',
    current_revision: 2,
    created_at: '2026-11-01T12:00:00Z',
    updated_at: '2026-11-05T15:30:00Z',
  }

  const mockHistory = [
    { revision: 1, name: 'LLM Evaluator (Draft)', description: 'Initial', changed_at: '2026-11-01T12:00:00Z' },
    { revision: 2, name: 'LLM Evaluator', description: 'Testing models', changed_at: '2026-11-05T15:30:00Z' },
  ]

  it('renders loading state while project is being fetched', async () => {
    fetchMock.mockReturnValue(new Promise(() => {}))
    await renderEditor('/projects/p-1')
    expect(container.querySelector('[role=status]').textContent).toContain('Loading project details…')
  })

  it('shows not found error when project does not exist (404)', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.endsWith('/history')) return { ok: true, json: async () => [] }
      return { ok: false, status: 404 }
    })

    await renderEditor('/projects/p-404')
    await vi.waitFor(() => {
      expect(container.textContent).toContain('Project not found')
      expect(container.querySelector('[role=alert]').textContent).toContain('Project not found or you don’t have access to it')
      expect(container.querySelector('a[href="/projects"]')).not.toBeNull()
    })
  })

  it('triggers onExpire when session is rejected (401)', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 401 })
    await renderEditor('/projects/p-1')
    await vi.waitFor(() => {
      expect(onExpire).toHaveBeenCalledWith(session)
    })
  })

  it('renders project fields, revision badge, and revision history', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.endsWith('/history')) return { ok: true, json: async () => mockHistory }
      return { ok: true, json: async () => mockProject }
    })

    await renderEditor('/projects/p-1')
    await vi.waitFor(() => {
      expect(container.querySelector('h1').textContent).toBe(mockProject.name)
    })
    const backLink = container.querySelector('a[href="/projects"]')
    expect(backLink.textContent.trim()).toBe('Back to projects')
    expect(backLink.getAttribute('href')).toBe('/projects')

    const nameInput = container.querySelector('#edit-project-name')
    const descInput = container.querySelector('#edit-project-description')
    expect(nameInput.value).toBe('LLM Evaluator')
    expect(descInput.value).toBe('Testing models')

    expect(container.textContent).toContain('Revision 2')
    expect(container.textContent).toContain('Editing project metadata does not change existing experiment snapshots.')
    const historyTab = [...container.querySelectorAll('button')].find((button) => button.textContent === 'History')
    await act(async () => historyTab.click())
    await vi.waitFor(() => expect(container.textContent).toContain('LLM Evaluator (Draft)'))
    expect(historyTab.getAttribute('aria-selected')).toBe('true')
    expect(container.textContent).toContain('Revision history')
  })

  it('sorts revisions, paginates, and filters by inclusive local dates without losing change markers', async () => {
    const revisions = Array.from({ length: 7 }, (_, index) => ({
      revision: index + 1,
      name: index === 0 ? 'Original name' : 'Renamed project',
      description: index >= 2 ? 'Updated description' : null,
      changed_at: new Date(2026, 10, index + 1, 12).toISOString(),
    }))
    fetchMock.mockImplementation(async (url) => Response.json(url.endsWith('/history') ? revisions : mockProject))
    await renderEditor('/projects/p-1?tab=history')
    const rows = () => [...container.querySelectorAll('ol li')]
    const button = (name) => [...container.querySelectorAll('button')].find((item) => item.textContent === name)
    await vi.waitFor(() => expect(rows()).toHaveLength(5))
    expect(rows()[0].textContent).toContain('Revision 7')
    expect(rows()[4].textContent).toContain('Revision 3')
    expect(rows()[4].querySelectorAll('dt')[1].textContent).toBe('DescriptionChanged')
    expect(rows()[4].querySelectorAll('dt')[0].textContent).toBe('Name')
    expect(button('Previous').disabled).toBe(true)

    await act(async () => button('Next').click())
    expect(rows()).toHaveLength(2)
    expect(rows()[0].textContent).toContain('Revision 2')
    expect(rows()[0].querySelectorAll('dt')[0].textContent).toBe('NameChanged')
    expect(rows()[1].textContent).not.toContain('Changed')
    expect(button('Next').disabled).toBe(true)

    const dates = container.querySelectorAll('input[type=date]')
    await act(async () => {
      setInputValue(dates[0], '2026-11-03')
      setInputValue(dates[1], '2026-11-03')
    })
    expect(rows()).toHaveLength(1)
    expect(rows()[0].textContent).toContain('Revision 3')
    expect(rows()[0].querySelectorAll('dt')[1].textContent).toBe('DescriptionChanged')

    await act(async () => setInputValue(dates[1], '2026-11-02'))
    expect(container.querySelector('#history-date-error')).not.toBeNull()
    await act(async () => {
      setInputValue(dates[1], '2026-11-09')
      setInputValue(dates[0], '2026-11-08')
    })
    expect(rows()).toHaveLength(0)
    expect(container.textContent).toContain('No changes in this period')
    expect(container.querySelector('[role=alert]')).toBeNull()

    await act(async () => button('Clear dates').click())
    expect(rows()).toHaveLength(5)
    expect(rows()[0].textContent).toContain('Revision 7')
  })

  it('retries a history load failure without reloading project metadata', async () => {
    let attempts = 0
    fetchMock.mockImplementation(async (url) => {
      if (!url.endsWith('/history')) return Response.json(mockProject)
      attempts += 1
      return attempts === 1 ? new Response(null, { status: 503 }) : Response.json(mockHistory)
    })
    await renderEditor('/projects/p-1?tab=history')
    await vi.waitFor(() => expect(container.querySelector('[role=alert]')?.textContent).toContain('Could not load revision history'))
    const retry = [...container.querySelectorAll('button')].find((button) => button.textContent.trim() === 'Try again')
    await act(async () => retry.click())
    await vi.waitFor(() => expect(container.querySelectorAll('ol li')).toHaveLength(2))
    expect(attempts).toBe(2)
    expect(fetchMock.mock.calls.filter(([url]) => url.endsWith('/projects/p-1'))).toHaveLength(1)
  })

  it('opens Experiments from the sidebar and shows server counts, status, and result links', async () => {
    const createdAt = '2026-11-24T10:00:00Z'
    const completed = { id: 'e-1', name: 'Baseline', status: 'COMPLETED', created_at: createdAt,
      runs_total: 5, runs_done: 4, runs_failed: 1 }
    const draft = { id: 'e-2', name: 'New draft', status: 'DRAFT', created_at: createdAt,
      runs_total: 0, runs_done: 0, runs_failed: 0 }
    const projectPath = '/api/v1/projects/p-1'
    fetchMock.mockImplementation(async (url, { method }) => {
      const { pathname, searchParams } = new URL(url)
      if (method !== 'GET') return new Response(null, { status: 405 })
      if (pathname === projectPath) return Response.json(mockProject)
      if (pathname === projectPath + '/sources' || pathname === projectPath + '/datasets') {
        return Response.json([])
      }
      if (pathname === projectPath + '/experiments') {
        const limit = searchParams.get('limit')
        if (limit === '1') return Response.json([completed], { headers: { 'X-Total-Count': '2' } })
        if (limit === '20') {
          const items = searchParams.get('status') === 'DRAFT' ? [draft] : [completed, draft]
          return Response.json(items, { headers: { 'X-Total-Count': String(items.length) } })
        }
      }
      return new Response(null, { status: 404 })
    })

    const addEventListener = vi.spyOn(window, 'addEventListener')
    try {
      await renderWorkspace()
      await vi.waitFor(() => expect(container.querySelector('h1')?.textContent).toBe(mockProject.name))
      expect([...container.querySelectorAll('main button[role=tab]')].map((button) => button.textContent))
        .toEqual(['Project settings', 'History'])
      await vi.waitFor(() => expect(container.querySelector('#edit-project-name')?.value).toBe(mockProject.name))
      expect(addEventListener.mock.calls.some(([type]) => type === 'beforeunload')).toBe(false)
    } finally {
      addEventListener.mockRestore()
    }
    const nav = container.querySelector('nav[aria-label="Workspace"]')
    const experimentsLink = nav.querySelector('a[href="/projects/p-1/experiments"]')
    expect(nav.querySelector('a[href="/projects/p-1/datasets"]')?.textContent).toBe('Datasets')
    expect(nav.querySelector('a[href="/projects/p-1/executions"]')?.textContent).toBe('Executions')
    expect(nav.querySelector('a[href="/projects/p-1/results"]')?.textContent).toBe('Results & Reports')
    await act(async () => experimentsLink.click())
    await vi.waitFor(() => expect(container.querySelector('tbody')?.rows).toHaveLength(2))
    expect(container.querySelector('nav a[href="/projects/p-1/experiments"]')?.getAttribute('aria-current')).toBe('page')
    const [resultRow, draftRow] = container.querySelector('tbody').rows
    expect(resultRow.textContent).toContain('4 / 5 done')
    expect(resultRow.textContent).toContain('1 failed')
    expect(resultRow.querySelector('time').dateTime).toBe(createdAt)
    expect(resultRow.querySelector('a').getAttribute('href')).toBe('/projects/p-1/results?experiment=e-1')
    expect(draftRow.querySelector('a').getAttribute('href')).toBe('/projects/p-1/experiments/new?experiment=e-2')

    const [status, order] = container.querySelectorAll('select')
    await act(async () => {
      status.value = 'DRAFT'
      status.dispatchEvent(new Event('change', { bubbles: true }))
    })
    await act(async () => {
      order.value = 'asc'
      order.dispatchEvent(new Event('change', { bubbles: true }))
    })
    await vi.waitFor(() => expect(container.querySelector('tbody')?.rows).toHaveLength(1))
    expect(container.querySelector('tbody').textContent).toContain('New draft')
    expect(fetchMock.mock.calls.some(([url]) => url.includes('status=DRAFT&order=asc&limit=20'))).toBe(true)
  })

  it('offers setup on an empty experiment list and retries a failed request', async () => {
    let attempts = 0
    fetchMock.mockImplementation(async (url) => {
      if (!url.includes('/p-1/experiments?')) return Response.json(mockProject)
      attempts += 1
      return attempts === 1 ? new Response(null, { status: 503 }) : Response.json([])
    })
    await renderWorkspace('/projects/p-1/experiments')
    await vi.waitFor(() => expect(container.querySelector('[role=alert]')?.textContent).toBe('Could not load experiments.'))
    const retry = [...container.querySelectorAll('button')].find((button) => button.textContent === 'Try again')
    await act(async () => retry.click())
    await vi.waitFor(() => expect(container.textContent).toContain('No experiments yet'))
    expect(container.querySelector('header a[href="/projects/p-1/experiments/new"]')).not.toBeNull()
    expect(attempts).toBe(2)
  })

  it('keeps edits on dismissal and discards only after confirming a tab switch', async () => {
    fetchMock.mockImplementation(async (url) => Response.json(url.endsWith('/history') ? mockHistory : url.endsWith('/datasets') ? [] : mockProject))
    await renderEditor()
    await vi.waitFor(() => expect(container.querySelector('#edit-project-name')?.value).toBe(mockProject.name))
    const name = container.querySelector('#edit-project-name')
    const button = (label) => [...container.querySelectorAll('button')].find((item) => item.textContent.trim() === label)
    await act(async () => setInputValue(name, 'Unsaved name'))
    const unload = new Event('beforeunload', { cancelable: true })
    expect(window.dispatchEvent(unload)).toBe(false)
    await act(async () => button('History').click())
    expect(container.querySelector('dialog').open).toBe(true)
    expect(document.activeElement).toBe(button('Keep editing'))
    await act(async () => button('Keep editing').click())
    expect(name.value).toBe('Unsaved name')
    await act(async () => button('History').click())
    await act(async () => button('Discard changes').click())
    expect(container.querySelector('dialog')).toBeNull()
    expect(button('History').getAttribute('aria-selected')).toBe('true')
    await act(async () => button('Project settings').click())
    expect(container.querySelector('#edit-project-name').value).toBe(mockProject.name)
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(true)
  })

  it('guards Back to projects and follows it after discard', async () => {
    fetchMock.mockImplementation(async (url) => Response.json(url.endsWith('/history') ? mockHistory : mockProject))
    await renderEditor()
    await vi.waitFor(() => expect(container.querySelector('#edit-project-name')?.value).toBe(mockProject.name))
    await act(async () => setInputValue(container.querySelector('#edit-project-name'), 'Unsaved name'))
    await act(async () => container.querySelector('a[href="/projects"]').click())
    const dialog = container.querySelector('dialog')
    expect(dialog).not.toBeNull()
    await act(async () => dialog.querySelector('button:last-child').click())
    expect(container.querySelector('h1').textContent).toBe('Projects registry')
  })

  it('allows editing fields, validates them, and saves changes', async () => {
    fetchMock.mockImplementation(async (url, options) => {
      if (options?.method === 'PATCH') {
        return {
          ok: true,
          json: async () => ({
            ...mockProject,
            name: 'Updated Evaluator',
            description: 'New description',
            current_revision: 3,
          }),
        }
      }
      if (url.endsWith('/history')) return { ok: true, json: async () => mockHistory }
      return { ok: true, json: async () => mockProject }
    })

    await renderEditor('/projects/p-1')
    await vi.waitFor(() => {
      expect(container.querySelector('#edit-project-name').value).toBe('LLM Evaluator')
    })

    const nameInput = container.querySelector('#edit-project-name')
    const descInput = container.querySelector('#edit-project-description')
    const saveButton = [...container.querySelectorAll('button')].find((b) => b.textContent.includes('Save changes'))

    // Initially save is disabled because form is unchanged
    expect(saveButton.disabled).toBe(true)

    // Modify fields
    await act(async () => {
      setInputValue(nameInput, 'Updated Evaluator')
      setInputValue(descInput, 'New description')
    })

    expect(saveButton.disabled).toBe(false)

    // Submit form
    const form = container.querySelector('form')
    await act(async () => {
      form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })

    await vi.waitFor(() => {
      expect(container.querySelector('[role=status]').textContent).toContain('Project updated successfully')
    })

    const patchCall = fetchMock.mock.calls.find((call) => call[1]?.method === 'PATCH')
    expect(patchCall).toBeDefined()
    expect(JSON.parse(patchCall[1].body)).toEqual({
      name: 'Updated Evaluator',
      description: 'New description',
    })
  })

  it('shows server field errors beside the input and keeps the edits after a 422 (#87)', async () => {
    fetchMock.mockImplementation(async (url, options) => {
      if (options?.method === 'PATCH') {
        return new Response(JSON.stringify({ detail: {
          code: 'INPUT_INVALID',
          message: 'Project name is not allowed',
          fields: { name: 'Project name is not allowed' },
        } }), { status: 422 })
      }
      return { ok: true, json: async () => mockProject }
    })
    await renderEditor('/projects/p-1')
    await vi.waitFor(() => expect(container.querySelector('#edit-project-name').value).toBe('LLM Evaluator'))
    const nameInput = container.querySelector('#edit-project-name')
    await act(async () => setInputValue(nameInput, 'Server rejects this'))
    await act(async () => {
      container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })
    await vi.waitFor(() => expect(container.querySelector('#edit-project-name-error')?.textContent).toBe('Project name is not allowed'))
    expect(nameInput.getAttribute('aria-invalid')).toBe('true')
    expect(nameInput.getAttribute('aria-describedby')).toBe('edit-project-name-error')
    expect(nameInput.value).toBe('Server rejects this')
  })

  it('resets dirty form inputs on Reset click', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.endsWith('/history')) return { ok: true, json: async () => mockHistory }
      return { ok: true, json: async () => mockProject }
    })

    await renderEditor('/projects/p-1')
    await vi.waitFor(() => {
      expect(container.querySelector('#edit-project-name').value).toBe('LLM Evaluator')
    })

    const nameInput = container.querySelector('#edit-project-name')
    await act(async () => {
      setInputValue(nameInput, 'Something Else')
    })

    expect(nameInput.value).toBe('Something Else')
    const resetButton = [...container.querySelectorAll('button')].find((b) => b.textContent === 'Reset')
    await act(async () => resetButton.click())

    expect(nameInput.value).toBe('LLM Evaluator')
  })

  it('handles create mode at /projects/new', async () => {
    fetchMock.mockImplementation(async (url, options) => {
      if (options?.method === 'POST') {
        return {
          ok: true,
          json: async () => ({
            id: 'p-new-123',
            name: 'Created from Page',
            description: 'Brand new',
            current_revision: 1,
          }),
        }
      }
      return { ok: true, json: async () => [] }
    })

    await renderEditor('/projects/new', 'create')
    expect(container.querySelector('h1').textContent).toBe('Create new project')

    const nameInput = container.querySelector('#edit-project-name')
    const descInput = container.querySelector('#edit-project-description')

    await act(async () => {
      setInputValue(nameInput, 'Created from Page')
      setInputValue(descInput, 'Brand new')
    })

    const form = container.querySelector('form')
    await act(async () => {
      form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })

    const postCall = fetchMock.mock.calls.find((call) => call[1]?.method === 'POST')
    expect(postCall).toBeDefined()
    expect(JSON.parse(postCall[1].body)).toEqual({
      name: 'Created from Page',
      description: 'Brand new',
    })
  })

  it.each([
    [true, { ctrlKey: true }, 'Python source'],
    [false, { metaKey: true }, 'Unit Test Benchmark'],
  ])('creates a project from a template and follows the quick setup option (%s)', async (openSource, modifier, heading) => {
    const created = { id: 'preset-project', name: 'Unit Test Benchmark', current_revision: 1 }
    fetchMock.mockImplementation(async (url, options) => {
      if (options?.method === 'POST') return Response.json(created, { status: 201 })
      if (url.endsWith('/projects/preset-project')) return Response.json(created)
      return Response.json([])
    })
    await renderWorkspace('/projects/new')
    const template = [...container.querySelectorAll('button')].find((button) => button.textContent.includes('Unit Test Benchmark'))
    await act(async () => template.click())

    const name = container.querySelector('[name=name]')
    const description = container.querySelector('[name=description]')
    const checkbox = container.querySelector('[name=open-source]')
    expect(name.value).toBe(created.name)
    expect(description.value).toContain('assertion quality')
    expect(checkbox.checked).toBe(true)
    if (!openSource) await act(async () => checkbox.click())

    await act(async () => description.dispatchEvent(new KeyboardEvent('keydown', {
      key: 'Enter', ...modifier, bubbles: true, cancelable: true,
    })))
    await vi.waitFor(() => expect(container.querySelector('h1')?.textContent).toBe(heading))
    expect(fetchMock.mock.calls.filter(([, options]) => options?.method === 'POST')).toHaveLength(1)
  })

  it('redirects the legacy Executions tab URL to its sidebar page', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/api/v1/projects/p-1/executions')) {
        return { ok: true, json: async () => [] }
      }
      if (url.includes('/api/v1/projects/p-1/history')) {
        return { ok: true, json: async () => [] }
      }
      if (url.includes('/api/v1/projects/p-1')) {
        return { ok: true, json: async () => mockProject }
      }
      return { ok: true, json: async () => [] }
    })

    await renderWorkspace('/projects/p-1?tab=executions')

    await vi.waitFor(() => {
      expect(container.textContent).toContain('Running generated tests is disabled')
      expect(container.textContent).toContain('Execution Runs')
      expect(container.querySelector('[data-testid="trigger-new-run-btn"]')).not.toBeNull()
    })
  })

  it('calls onExpire with refreshed session when project load retry returns 401', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    fetchMock.mockResolvedValue({ ok: false, status: 401 })

    await renderEditor('/projects/p-1', 'edit', onRefresh)

    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    })
  })

  it('calls onExpire with refreshed session when ProjectSummary request retry returns 401', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    fetchMock.mockImplementation(async (url) => {
      if (url.endsWith('/projects/p-1')) return Response.json(mockProject)
      if (url.endsWith('/sources')) return new Response(null, { status: 401 })
      return Response.json([])
    })

    await renderEditor('/projects/p-1', 'edit', onRefresh)

    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalled()
      expect(onExpire).toHaveBeenCalledWith(refreshed)
    })
  })

  it('calls onExpire with refreshed session when update and create mutations retry and still get 401', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    fetchMock.mockImplementation(async (url, options) => {
      if (options?.method === 'PATCH') return new Response(null, { status: 401 })
      if (url.endsWith('/projects/p-1')) return Response.json(mockProject)
      return Response.json([])
    })

    await renderEditor('/projects/p-1', 'edit', onRefresh)
    await vi.waitFor(() => expect(container.querySelector('#edit-project-name').value).toBe('LLM Evaluator'))
    await act(async () => {
      setInputValue(container.querySelector('#edit-project-name'), 'Updated Name')
    })
    await act(async () => {
      container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })
    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    })

    // Create mode
    onRefresh.mockClear()
    onExpire.mockClear()
    await act(async () => root.unmount())
    root = createRoot(container)
    client.clear()
    fetchMock.mockImplementation(async (_url, options) => {
      if (options?.method === 'POST') return new Response(null, { status: 401 })
      return Response.json([])
    })
    await renderEditor('/projects/new', 'create', onRefresh)
    await act(async () => {
      setInputValue(container.querySelector('#edit-project-name'), 'New Project')
    })
    await act(async () => {
      container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })
    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    })
  })

  it('guards against synchronous double-submit on create form', async () => {
    let finishPost
    fetchMock.mockImplementation(async (url, options) => {
      if (options?.method === 'POST') {
        return new Promise((resolve) => {
          finishPost = () => resolve(Response.json({ id: 'p-new', name: 'Double Guard', current_revision: 1 }, { status: 201 }))
        })
      }
      if (url.endsWith('/projects/p-new')) return Response.json({ id: 'p-new', name: 'Double Guard', current_revision: 1 })
      return Response.json([])
    })

    await renderEditor('/projects/new', 'create')
    await act(async () => {
      setInputValue(container.querySelector('#edit-project-name'), 'Double Guard')
    })
    const createForm = container.querySelector('form')
    await act(async () => {
      createForm.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
      createForm.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })
    expect(fetchMock.mock.calls.filter(([, opts]) => opts?.method === 'POST')).toHaveLength(1)
    await act(async () => finishPost())
  })

  it('guards against synchronous double-submit on edit form', async () => {
    let finishPatch
    fetchMock.mockImplementation(async (url, options) => {
      if (options?.method === 'PATCH') {
        return new Promise((resolve) => {
          finishPatch = () => resolve(Response.json({ ...mockProject, name: 'Edited Once', current_revision: 3 }))
        })
      }
      if (url.endsWith('/projects/p-1')) return Response.json(mockProject)
      return Response.json([])
    })
    await renderEditor('/projects/p-1', 'edit')
    await vi.waitFor(() => expect(container.querySelector('#edit-project-name').value).toBe('LLM Evaluator'))
    await act(async () => {
      setInputValue(container.querySelector('#edit-project-name'), 'Edited Once')
    })
    const editForm = container.querySelector('form')
    await act(async () => {
      editForm.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
      editForm.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })
    expect(fetchMock.mock.calls.filter(([, opts]) => opts?.method === 'PATCH')).toHaveLength(1)
    await act(async () => finishPatch())
  })

  it('refreshes 401 on ProjectExperimentsTab and calls onExpire with refreshed session on second 401', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)

    fetchMock.mockImplementation(async (url, opts) => {
      if (url.includes('/p-1/experiments?')) {
        return opts?.headers?.Authorization === 'Bearer refreshed-token'
          ? Response.json([], { headers: { 'X-Total-Count': '0' } })
          : new Response(null, { status: 401 })
      }
      return Response.json(mockProject)
    })

    await renderWorkspace('/projects/p-1/experiments', onRefresh)
    await vi.waitFor(() => expect(container.textContent).toContain('No experiments yet'))
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
    expect(onExpire).not.toHaveBeenCalled()

    onRefresh.mockClear()
    await act(async () => root.unmount())
    root = createRoot(container)
    client.clear()

    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/p-1/experiments?')) return new Response(null, { status: 401 })
      return Response.json(mockProject)
    })

    await renderWorkspace('/projects/p-1/experiments', onRefresh)
    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    })
  })

  it('recovers ProjectExperimentsTab on the same mounted instance after S1 -> null -> S3', async () => {
    const s1 = { accessToken: 'access-1' }
    const s2 = { accessToken: 'access-2' }
    const s3 = { accessToken: 'access-3' }
    const onRefresh = vi.fn(async () => s2)
    let setSessionExternal

    fetchMock.mockImplementation(async (url, opts) => {
      if (url.includes('/p-1/experiments?')) {
        if (opts?.headers?.Authorization === 'Bearer access-3') {
          return Response.json([{
            id: 'e-rec',
            name: 'Recovered Experiment',
            status: 'COMPLETED',
            created_at: '2026-11-24T10:00:00Z',
            runs_total: 1,
            runs_done: 1,
            runs_failed: 0,
          }], { headers: { 'X-Total-Count': '1' } })
        }
        return new Response(null, { status: 401 })
      }
      return Response.json(mockProject)
    })

    function Harness() {
      const [currentSession, setCurrentSession] = useState(s1)
      setSessionExternal = setCurrentSession
      const handleExpire = (expiredSession) => {
        onExpire(expiredSession)
        setCurrentSession(null)
      }
      return <ProjectExperimentsTab projectId="p-1" session={currentSession} onRefresh={onRefresh} onExpire={handleExpire} />
    }

    await act(async () => root.render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/projects/p-1/experiments']}>
          <Routes>
            <Route path="/projects/:projectId/experiments" element={<Harness />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    ))

    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(s1)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(s2)
    })

    await act(async () => setSessionExternal(s3))
    await vi.waitFor(() => expect(container.textContent).toContain('Recovered Experiment'))
  })

  it('counts Unicode code points with Array.from in edit mode consistently with ProjectCreateModal (M04)', async () => {
    fetchMock.mockImplementation(async (url, options) => {
      if (options?.method === 'PATCH') {
        const body = JSON.parse(options.body)
        return Response.json({ ...mockProject, ...body, current_revision: 3 })
      }
      if (url.endsWith('/history')) return Response.json(mockHistory)
      return Response.json(mockProject)
    })

    await renderEditor('/projects/p-1')
    await vi.waitFor(() => expect(container.querySelector('#edit-project-name').value).toBe('LLM Evaluator'))

    const nameInput = container.querySelector('#edit-project-name')
    const saveButton = [...container.querySelectorAll('button')].find((b) => b.textContent.includes('Save changes'))

    // 120 astral emoji (240 UTF-16 code units, 120 Unicode code points) must be valid!
    const validEmojiName = '🧪'.repeat(120)
    await act(async () => setInputValue(nameInput, validEmojiName))
    expect(container.textContent).toContain('120 / 120')
    expect(container.querySelector('#edit-project-name-error')).toBeNull()
    expect(saveButton.disabled).toBe(false)

    // 121 astral emoji (121 code points) must be rejected
    await act(async () => setInputValue(nameInput, '🧪'.repeat(121)))
    expect(container.textContent).toContain('121 / 120')
    expect(container.querySelector('#edit-project-name-error').textContent).toContain('cannot exceed 120 characters')
    expect(saveButton.disabled).toBe(true)
  })
})

