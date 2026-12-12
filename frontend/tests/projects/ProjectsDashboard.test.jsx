// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ProjectsPage } from '../../src/features/projects/ProjectsPage'
import { ProjectEditorPage } from '../../src/features/projects/ProjectEditorPage'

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

function TestLocation() {
  const { search } = useLocation()
  const navigate = useNavigate()
  return <><output aria-label="URL query">{search}</output><button onClick={() => navigate(-1)}>Back</button></>
}

async function renderPage(initialEntry = '/projects', onRefresh) {
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <TestLocation />
        <Routes>
          <Route path="/projects" element={<ProjectsPage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
          <Route path="/projects/:projectId" element={<ProjectEditorPage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
        </Routes>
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

async function openCreateDialog() {
  const button = await vi.waitFor(() => {
    const match = [...container.querySelectorAll('button')].find((item) => item.textContent.includes('New project'))
    expect(match).toBeDefined()
    return match
  })
  await act(async () => {
    button.focus()
    button.click()
  })
  return { button, dialog: container.querySelector('dialog') }
}

describe('ProjectsDashboard', () => {
  it('shows checking access while pending', async () => {
    fetchMock.mockReturnValue(new Promise(() => {}))
    await renderPage()
    expect(container.querySelector('[role=status]').textContent).toContain('Checking access to your projects…')
  })

  it('renders empty state when user has no projects', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => [],
    })
    await renderPage()
    await vi.waitFor(() => {
      expect(container.textContent).toContain('No projects yet')
      expect(container.textContent).toContain('Create your first project')
    })
  })

  it('renders project cards with primary, secondary, and description links', async () => {
    const mockProjects = [
      {
        id: 'p-1',
        name: 'Evaluation Suite Alpha',
        description: 'Testing prompt variation L1',
        current_revision: 3,
        created_at: '2026-11-01T10:00:00Z',
        updated_at: '2026-11-05T12:00:00Z',
      },
      {
        id: 'p-2',
        name: 'Benchmark Beta',
        description: null,
        current_revision: 1,
        created_at: '2026-11-02T10:00:00Z',
        updated_at: '2026-11-02T10:00:00Z',
      },
    ]

    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => mockProjects,
    })

    await renderPage()
    await vi.waitFor(() => {
      expect(container.querySelector('h2').textContent).toBe('Evaluation Suite Alpha')
    })

    expect(container.textContent).toContain('Testing prompt variation L1')
    expect(container.textContent).toContain('v3')
    expect(container.textContent).toContain('Benchmark Beta')
    expect(container.querySelector('a[href="/projects/p-2?edit=description"]').textContent.trim()).toBe('+ Add description')
    expect(container.textContent).toContain('No run data')
    expect(container.textContent).not.toContain('No data yet')
    expect(container.textContent).toContain('v1')

    const openLinks = [...container.querySelectorAll('a')].filter((link) => link.textContent.trim() === 'Open project')
    expect(openLinks.map((link) => link.getAttribute('href'))).toEqual(['/projects/p-1', '/projects/p-2'])
    expect(container.querySelector('a[href="/projects/p-1/sources/new"]')).toBeNull()
    await act(async () => container.querySelector('button[aria-label="Actions for Evaluation Suite Alpha"]').click())
    expect(container.querySelector('a[href="/projects/p-1/sources/new"]').textContent.trim()).toBe('Open source')
    expect(container.textContent).toContain('Copy ID')
    expect(container.textContent).not.toContain('Unavailable')
  })

  it('preserves filters when switching to table view and duplicates project metadata', async () => {
    const projects = [
      { id: 'p-1', name: 'Evaluation Suite Alpha', description: 'Evaluation', current_revision: 1, experiment_count: 3 },
      { id: 'p-2', name: 'Beta', current_revision: 1, experiment_count: 0 },
    ]
    fetchMock.mockImplementation(async (_url, request) => {
      if (request.method === 'POST') {
        const copy = { id: 'p-3', ...JSON.parse(request.body), current_revision: 1, experiment_count: 0 }
        projects.push(copy)
        return Response.json(copy, { status: 201 })
      }
      return Response.json(projects)
    })
    await renderPage('/projects?q=Evaluation&sort=name')
    await vi.waitFor(() => expect(container.querySelector('li h2')?.textContent).toBe('Evaluation Suite Alpha'))
    const tableButton = container.querySelector('[aria-label="Project view"] button[aria-label="Table"]')
    await act(async () => tableButton.click())
    expect(container.querySelector('[aria-label="URL query"]').textContent).toBe('?q=Evaluation&sort=name&view=table')
    expect(container.querySelectorAll('tbody tr')).toHaveLength(1)
    expect([...container.querySelectorAll('dl dt')].find((term) => term.textContent === 'Total experiments').parentElement.nextElementSibling.textContent).toBe('3')

    const actions = container.querySelector('[aria-label="Actions for Evaluation Suite Alpha"]')
    await act(async () => actions.click())
    const editLink = [...container.querySelectorAll('tbody a')].find((link) => link.textContent === 'Edit settings')
    expect(editLink.getAttribute('href')).toBe('/projects/p-1')
    const duplicate = [...container.querySelectorAll('tbody button')].find((button) => button.textContent === 'Duplicate')
    await act(async () => duplicate.click())
    const dialog = container.querySelector('[role=dialog]')
    expect(dialog.querySelector('input[name=name]').value).toBe('Evaluation Suite Alpha (copy)')
    expect(dialog.querySelector('textarea').value).toBe('Evaluation')
    await act(async () => dialog.querySelector('form').requestSubmit())
    await vi.waitFor(() => expect(container.querySelectorAll('tbody tr')).toHaveLength(2))
    expect(fetchMock).toHaveBeenCalledWith(expect.stringMatching(/\/projects$/), expect.objectContaining({
      method: 'POST', body: JSON.stringify({ name: 'Evaluation Suite Alpha (copy)', description: 'Evaluation' }),
    }))
  })

  it('filters projects by search term and resets search', async () => {
    const mockProjects = [
      { id: '1', name: 'Alpha Suite', description: 'Evaluation', current_revision: 1 },
      { id: '2', name: 'Beta Runner', description: 'Execution', current_revision: 2 },
    ]
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => mockProjects,
    })

    await renderPage()
    await vi.waitFor(() => {
      expect(container.textContent).toContain('Alpha Suite')
      expect(container.textContent).toContain('Beta Runner')
    })

    const searchInput = container.querySelector('#search-projects')
    await act(async () => {
      setInputValue(searchInput, 'Beta')
    })

    await vi.waitFor(() => {
      expect(container.querySelector('[aria-label="URL query"]').textContent).toBe('?q=Beta')
      expect(container.textContent).not.toContain('Alpha Suite')
      expect(container.textContent).toContain('Beta Runner')
    })

    // Search with no results
    await act(async () => {
      setInputValue(searchInput, 'Nonexistent')
    })
    await vi.waitFor(() => expect(container.textContent).toContain('No projects match'))
    await act(async () => [...container.querySelectorAll('button')].find((button) => button.textContent === 'Back').click())
    expect(searchInput.value).toBe('Beta')
    expect(container.textContent).toContain('Beta Runner')
    await act(async () => setInputValue(searchInput, 'Nonexistent'))
    await vi.waitFor(() => expect(container.textContent).toContain('No projects match'))

    // Click reset
    const resetButton = [...container.querySelectorAll('button')].find((b) => b.textContent.includes('Clear filters'))
    await act(async () => resetButton.click())
    await vi.waitFor(() => expect(container.textContent).toContain('Alpha Suite'))
    expect(container.textContent).toContain('Beta Runner')
  })

  it('preserves the page from the URL after the search debounce interval', async () => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => Array.from({ length: 9 }, (_, index) => ({
      id: String(index), name: `Project ${index}`, current_revision: 1, experiment_count: 0,
    })) })
    await renderPage('/projects?page=2')
    await vi.waitFor(() => expect(container.textContent).toContain('Page 2 of 2'))
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 350)) })
    expect(container.querySelector('[aria-label="URL query"]').textContent).toBe('?page=2')
    expect(container.querySelector('li dl dd').textContent).toBe('0')
    expect(container.textContent).toContain('Project 8')
  })

  it('shows error state and retries fetching', async () => {
    fetchMock.mockResolvedValueOnce({ ok: false, status: 500 })
    await renderPage()

    await vi.waitFor(() => {
      expect(container.querySelector('[role=alert]').textContent).toContain('We couldn’t load your projects. Please try again.')
    })

    fetchMock.mockResolvedValueOnce({
      ok: true,
      json: async () => [{ id: 'p-1', name: 'Recovered Project', current_revision: 1 }],
    })

    const retryButton = [...container.querySelectorAll('button')].find((b) => b.textContent === 'Try again')
    await act(async () => retryButton.click())

    await vi.waitFor(() => {
      expect(container.textContent).toContain('Recovered Project')
    })
  })

  it('calls onExpire when projects request returns 401', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 401 })
    await renderPage()

    await vi.waitFor(() => {
      expect(onExpire).toHaveBeenCalledWith(session)
    })
  })

  it('opens create project modal and creates a project successfully', async () => {
    const previous = { id: 'older', name: 'Earlier project', current_revision: 1, updated_at: '2026-11-22T10:00:00Z' }
    const created = {
      id: 'p-new', name: 'New Test Project', description: 'My description', current_revision: 1,
      updated_at: '2026-11-24T10:00:00Z',
    }
    let saved = false
    fetchMock.mockImplementation(async (url, options) => {
      if (options?.method === 'POST') {
        saved = true
        return Response.json(created, { status: 201 })
      }
      if (url.endsWith('/p-new')) return Response.json(created)
      if (url.endsWith('/history')) return Response.json([])
      return Response.json(saved ? [previous, created] : [previous])
    })

    await renderPage()
    await openCreateDialog()
    const nameInput = container.querySelector('#project-create-name')
    const descInput = container.querySelector('#project-create-description')

    await act(async () => {
      setInputValue(nameInput, '  New Test Project  ')
      setInputValue(descInput, 'My description')
    })

    const form = container.querySelector('[role=dialog] form')
    await act(async () => {
      form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })

    await vi.waitFor(() => {
      expect(container.querySelector('[role=dialog]')).toBeNull()
      expect(container.querySelector('#edit-project-name')?.value).toBe('New Test Project')
      expect(container.querySelector('#edit-project-description')?.value).toBe('My description')
      expect(container.querySelector('form button[type=submit]')?.disabled).toBe(true)
      expect(container.querySelector('[role=status]').textContent).toBe('Project created successfully.')
    })

    const postCall = fetchMock.mock.calls.find((call) => call[1]?.method === 'POST')
    expect(postCall).toBeDefined()
    expect(JSON.parse(postCall[1].body)).toEqual({
      name: 'New Test Project',
      description: 'My description',
    })
    const backToProjects = [...container.querySelectorAll('a[href="/projects"]')]
      .find((link) => link.textContent.trim() === 'Back to projects')
    expect(backToProjects).toBeDefined()
    await act(async () => backToProjects.click())

    await vi.waitFor(async () => {
      await act(async () => {})
      expect(container.querySelector('h1')?.textContent).toBe('Projects')
      const projectLinks = [...container.querySelectorAll('li h2')]
      expect(projectLinks[0]?.textContent).toBe('New Test Project')
    }, { timeout: 4000 })
  })

  it('validates project name and displays 422 error detail in modal', async () => {
    fetchMock.mockImplementation(async (url, options) => {
      if (options?.method === 'POST') {
        return {
          ok: false,
          status: 422,
          json: async () => ({
            detail: { code: 'INPUT_INVALID', fields: { name: 'Name was rejected', description: 'Description was rejected' } },
          }),
        }
      }
      return {
        ok: true,
        json: async () => [{ id: 'p-1', name: 'Existing', current_revision: 1 }],
      }
    })

    await renderPage()
    await vi.waitFor(() => {
      expect(container.textContent).toContain('Existing')
    })

    const openButton = [...container.querySelectorAll('button')].find((b) => b.textContent.includes('New project'))
    await act(async () => openButton.click())

    const nameInput = container.querySelector('#project-create-name')
    await act(async () => {
      setInputValue(nameInput, 'Test')
    })

    const form = container.querySelector('[role=dialog] form')
    await act(async () => {
      form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })

    await vi.waitFor(() => {
      expect(container.querySelector('#project-name-error').textContent).toBe('Name was rejected')
      expect(container.querySelector('#project-description-error').textContent).toBe('Description was rejected')
      expect(nameInput.value).toBe('Test')
    })
  })

  it.each([
    ['   ', '0 / 120', 'Project name is required'],
    ['á'.repeat(121), '121 / 120', 'Project name cannot exceed 120 characters'],
  ])('keeps an invalid name out of the API', async (name, count, message) => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => [] })
    await renderPage()
    const { dialog } = await openCreateDialog()
    await act(async () => setInputValue(dialog.querySelector('input'), name))
    expect(dialog.querySelector('#project-name-count').textContent.trim()).toBe(count)
    expect(dialog.querySelector('[type=submit]').disabled).toBe(true)
    expect(dialog.querySelector('#project-name-error').textContent).toContain(message)
    expect(fetchMock.mock.calls.some(([, options]) => options.method === 'POST')).toBe(false)
  })

  it.each([503, 'network'])('prevents double submit and preserves inputs after %s', async (failure) => {
    let finish
    fetchMock.mockImplementation(async (_url, options) => options.method === 'POST'
      ? new Promise((resolve, reject) => {
        finish = () => failure === 'network' ? reject(new TypeError('Failed to fetch')) : resolve(new Response(null, { status: failure }))
      })
      : Response.json([]))
    await renderPage()
    const { dialog } = await openCreateDialog()
    await act(async () => {
      setInputValue(dialog.querySelector('input'), 'Keep name')
      setInputValue(dialog.querySelector('textarea'), 'Keep description')
    })
    const form = dialog.querySelector('form')
    const submit = () => form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    await act(async () => { submit(); submit() })
    expect(dialog.querySelector('[type=submit]').disabled).toBe(true)
    expect(fetchMock.mock.calls.filter(([, options]) => options.method === 'POST')).toHaveLength(1)
    await act(async () => finish())
    expect(dialog.querySelector('[role=alert]').textContent).toContain('Please try again')
    expect(dialog.querySelector('input').value).toBe('Keep name')
    expect(dialog.querySelector('textarea').value).toBe('Keep description')
    expect(dialog.querySelector('[type=submit]').disabled).toBe(false)
  })

  it('focuses the name, traps Tab at the bounds and restores focus on Escape', async () => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => [] })
    await renderPage()
    const { button, dialog } = await openCreateDialog()
    expect(document.activeElement).toBe(dialog.querySelector('input'))
    const first = dialog.querySelector('[aria-label="Close dialog"]')
    const last = [...dialog.querySelectorAll('button:enabled')].at(-1)
    first.focus()
    await act(async () => first.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true, cancelable: true })))
    expect(document.activeElement).toBe(last)
    await act(async () => last.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true })))
    expect(document.activeElement).toBe(first)
    await act(async () => dialog.dispatchEvent(new Event('cancel', { cancelable: true })))
    expect(container.querySelector('dialog')).toBeNull()
    expect(document.activeElement).toBe(button)
  })

  it('calls onExpire with refreshed session when list retry returns 401', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    fetchMock.mockResolvedValue({ ok: false, status: 401 })

    await renderPage('/projects', onRefresh)

    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    })
    expect(fetchMock.mock.calls.map(([, opts]) => opts.headers.Authorization)).toEqual([
      'Bearer test-token',
      'Bearer refreshed-token',
    ])
  })

  it('calls onExpire with refreshed session when createProject retry returns 401', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    fetchMock.mockImplementation(async (_url, options) => {
      if (options?.method === 'POST') return new Response(null, { status: 401 })
      return Response.json([])
    })

    await renderPage('/projects', onRefresh)
    const { dialog } = await openCreateDialog()
    await act(async () => {
      setInputValue(dialog.querySelector('input'), 'My Project')
    })
    await act(async () => {
      dialog.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })

    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    })
  })

  it('stops 60s background polling cleanly after 401 error', async () => {
    vi.useFakeTimers()
    try {
      fetchMock.mockResolvedValue({ ok: false, status: 401 })
      await renderPage('/projects')
      await vi.waitFor(() => expect(onExpire).toHaveBeenCalledWith(session))
      const callsAfterExpiry = fetchMock.mock.calls.length

      await act(async () => {
        await vi.advanceTimersByTimeAsync(125000)
      })
      expect(fetchMock.mock.calls.length).toBe(callsAfterExpiry)
    } finally {
      vi.useRealTimers()
    }
  })

  it('stops 60s polling cleanly after createProject mutation fails with 401', async () => {
    vi.useFakeTimers()
    try {
      const refreshed = { accessToken: 'refreshed-token' }
      const onRefresh = vi.fn(async () => refreshed)
      fetchMock.mockImplementation(async (_url, options) => {
        if (options?.method === 'POST') return new Response(null, { status: 401 })
        return Response.json([])
      })
      await renderPage('/projects', onRefresh)
      const { dialog } = await openCreateDialog()
      await act(async () => {
        setInputValue(dialog.querySelector('input'), 'My Project')
      })
      await act(async () => {
        dialog.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
      })

      await vi.waitFor(() => expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed))
      const callsAfterExpiry = fetchMock.mock.calls.length

      await act(async () => {
        await vi.advanceTimersByTimeAsync(130000)
      })
      expect(fetchMock.mock.calls.length).toBe(callsAfterExpiry)
    } finally {
      vi.useRealTimers()
    }
  })
})
