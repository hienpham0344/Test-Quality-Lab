// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../../src/App'

let container
let root
let fetchMock
let client

beforeEach(() => {
  sessionStorage.clear()
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
  client = new QueryClient()
  client.setQueryData(['health'], { status: 'ok' })
  client.setQueryDefaults(['health'], { staleTime: Infinity })
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  client.clear()
  vi.unstubAllGlobals()
})

async function open(path) {
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}><App /></MemoryRouter>
    </QueryClientProvider>,
  ))
}

async function submit(fields) {
  for (const [name, value] of Object.entries(fields)) container.querySelector('#' + name).value = value
  await act(async () => container.querySelector('form').dispatchEvent(
    new Event('submit', { bubbles: true, cancelable: true }),
  ))
}

describe('authentication forms', () => {
  it.each([
    ['/forgot-password', 'Forgot your password?'],
    ['/signup', 'Create an account'],
  ])('replaces only the form when navigating to %s', async (path, title) => {
    await open('/login')
    const workflow = container.querySelector('.login-workflow')
    expect(workflow).not.toBeNull()
    expect(container.textContent).toContain('LLM Test Quality Lab')
    expect(container.textContent).toContain('TBD-04')
    expect(container.textContent).toContain('SANDBOX_DISABLED')
    expect(workflow.textContent).toMatch(/Inputs & AST\/CSV Validation.*Frozen Snapshot & L1–L5 Matrix.*Controlled Generation.*Appendix D Evaluation & Reports/)

    await act(async () => container.querySelector(`a[href="${path}"]`).click())
    expect(container.querySelector('h1').textContent).toBe(title)
    expect(container.querySelector('.login-workflow')).toBe(workflow)

    await act(async () => container.querySelector('a[href="/login"]').click())
    expect(container.querySelector('h1').textContent).toBe('Sign in')
    expect(container.querySelector('.login-workflow')).toBe(workflow)
  })

  it('focuses an invalid signup field and does not send the request', async () => {
    await open('/signup')
    await submit({ email: 'invalid', password: 'short', confirmation: 'different' })
    expect(container.textContent).toContain('Use 12 to 1024 characters.')
    expect(container.textContent).toContain('Passwords do not match.')
    expect(document.activeElement.id).toBe('email')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('registers valid input and prompts the user to verify their email', async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 201 }))
    await open('/signup')
    await submit({ email: 'test@example.com', password: 'example-password', confirmation: 'example-password' })
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/auth\/register$/)
    const payload = JSON.parse(fetchMock.mock.calls[0][1].body)
    expect(payload.confirm_password).toBe(payload.password)
    expect(payload.display_name).toBeNull()
    expect(container.querySelector('[role=status]').textContent).toContain('verification link')
  })

  it('signs in and opens the workspace overview', async () => {
    fetchMock.mockResolvedValue(Response.json({ access_token: 'test-access', refresh_token: 'test-refresh' }))
    await open('/login')
    await submit({ email: 'test@example.com', password: 'example-password' })
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/auth\/login$/)
    expect(container.querySelector('h1').textContent).toBe('Overview')
  })

  it('shows generic feedback for rejected credentials', async () => {
    fetchMock.mockResolvedValue(Response.json({ detail: 'Private server detail' }, { status: 401 }))
    await open('/login')
    await submit({ email: 'test@example.com', password: 'example-password' })
    expect(container.querySelector('[role=alert]').textContent).toContain('Sign-in failed')
    expect(container.textContent).not.toContain('Private server detail')
  })

  it('uses an account-neutral confirmation after a recovery request', async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 200 }))
    await open('/forgot-password')
    await submit({ email: 'test@example.com' })
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/auth\/password\/forgot$/)
    expect(container.querySelector('[role=status]').textContent).toContain('If an eligible account exists')
  })

  it('shows retry guidance when verification resend is rate limited', async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 429 }))
    await open('/resend-verification')
    await submit({ email: 'test@example.com' })
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/auth\/verification\/request$/)
    expect(container.querySelector('[role=alert]').textContent).toContain('Too many attempts')
  })
})

describe('protected routing and session UX', () => {
  const credentials = { email: 'test@example.com', password: 'example-password' }
  const accessToken = 'test-access'

  function mockSession({ projects = () => Response.json([{ id: 'project-1', name: 'Private workspace' }]),
    runCount = 0, logoutStatus = 200 } = {}) {
    fetchMock.mockImplementation(async (url) => {
      if (url.endsWith('/auth/login')) return Response.json({ access_token: accessToken })
      if (url.endsWith('/projects')) return projects()
      if (url.endsWith('/reports/summary')) return Response.json({ total_runs: runCount })
      if (url.endsWith('/auth/me')) return Response.json({ display_name: 'Preview User', email: 'user@example.test' })
      if (url.endsWith('/auth/logout')) return new Response(null, { status: logoutStatus })
      throw new Error('Unexpected request')
    })
  }

  async function clickButton(label) {
    const button = [...container.querySelectorAll('button')].find((item) => item.textContent.trim() === label)
    await act(async () => button.click())
  }

  it('shows the workspace sidebar after sign-in and opens Projects from it', async () => {
    mockSession()
    await open('/login')
    await submit(credentials)
    expect(container.querySelector('h1').textContent).toBe('Overview')
    const sidebar = container.querySelector('nav[aria-label="Workspace"]')
    expect(sidebar.querySelector('[aria-current="page"]').textContent).toBe('Overview')
    await act(async () => sidebar.querySelector('a[href="/projects"]').click())
    await vi.waitFor(() => expect(container.textContent).toContain('Private workspace'))
    expect(sidebar.querySelector('[aria-current="page"]').textContent).toBe('Projects')
  })

  it('shows projects by last update and keeps shortcuts scoped to the newest project', async () => {
    mockSession({ projects: () => Response.json([
      { id: 'old', name: 'Old project', current_revision: 1, updated_at: '2026-11-01T12:00:00Z' },
      { id: 'recent', name: 'Recent project', current_revision: 2, updated_at: '2026-11-20T12:00:00Z', experiment_count: 4 },
    ]), runCount: 2 })
    await open('/login')
    await submit(credentials)

    const recent = () => [...container.querySelectorAll('section[aria-labelledby="recent-projects-heading"] li a')]
    await vi.waitFor(() => expect(recent().map((link) => link.getAttribute('href')))
      .toEqual(['/projects/recent', '/projects/old']))
    await vi.waitFor(() => expect(container.querySelector('aside[aria-labelledby="resume-heading"] a[href="/projects/recent/results"]')).not.toBeNull())
    expect(recent()[0].textContent).toContain('v2')
    expect(recent()[0].textContent).toContain('4 experiments')
    expect([...container.querySelectorAll('main header dl dd')].map((item) => item.textContent)).toEqual(['2', '—', '1'])
  })

  it('shows a setup shortcut and disables reports when there are no runs', async () => {
    mockSession({ projects: () => Response.json([{ id: 'first', name: '123', current_revision: 1, experiment_count: 0 }]) })
    await open('/login')
    await submit(credentials)

    const shortcuts = () => container.querySelector('aside[aria-labelledby="resume-heading"]')
    await vi.waitFor(() => expect(shortcuts()?.textContent).toContain('No runs yet'))
    expect(shortcuts().querySelector('header a').textContent).toContain('123· v1')
    expect(shortcuts().querySelector('a[href="/projects/first/results"]')).toBeNull()
    expect(container.querySelector('main header dl a[href="/projects/first/experiments/new"]').textContent.trim())
      .toBe('Set up experiment')
  })

  it('shows the account initial while keeping personal details inside the account panel', async () => {
    mockSession()
    await open('/login')
    await submit(credentials)
    expect(container.querySelector('header [type=search]')).toBeNull()
    await vi.waitFor(() => expect(container.querySelector('[aria-label=Account]').textContent).toBe('P'))
    expect(container.textContent).not.toContain('user@example.test')

    await act(async () => container.querySelector('[aria-label=Account]').click())
    await vi.waitFor(() => expect(container.querySelector('#workspace-header-panel')?.textContent).toContain('user@example.test'))
  })

  it('opens project creation with Alt+N from the overview', async () => {
    mockSession()
    await open('/login')
    await submit(credentials)
    expect(container.querySelector('[aria-keyshortcuts="Alt+N"]')).not.toBeNull()
    await act(async () => window.dispatchEvent(new KeyboardEvent('keydown', { key: 'n', altKey: true, cancelable: true })))
    await vi.waitFor(() => expect(container.querySelector('h1')?.textContent).toBe('Create new project'))
  })

  it('redirects guests without requesting projects', async () => {
    await open('/projects')
    expect(container.querySelector('h1').textContent).toBe('Sign in')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('returns to protected projects after sign-in and authenticates the request', async () => {
    mockSession()
    await open('/projects?view=list')
    await submit(credentials)
    await vi.waitFor(() => expect(container.querySelector('h2')?.textContent).toBe('Private workspace'))
    expect(fetchMock).toHaveBeenCalledWith(expect.stringMatching(/\/projects$/),
      expect.objectContaining({ headers: { Authorization: 'Bearer ' + accessToken }, cache: 'no-store' }))
  })

  it('restores the session and protected route after the app remounts', async () => {
    mockSession()
    await open('/projects')
    await submit(credentials)
    await act(async () => root.unmount())
    client.clear()
    root = createRoot(container)
    fetchMock.mockClear()

    await open('/projects?view=list')
    await vi.waitFor(() => expect(container.textContent).toContain('Private workspace'))
    expect(fetchMock).toHaveBeenCalledWith(expect.stringMatching(/\/projects$/),
      expect.objectContaining({ headers: { Authorization: 'Bearer ' + accessToken } }))
    expect(fetchMock.mock.calls.some(([url]) => url.endsWith('/auth/login'))).toBe(false)
  })

  it('refreshes an expired access token once and keeps the refresh token out of storage (#87)', async () => {
    let projectCalls = 0
    fetchMock.mockImplementation(async (url, request) => {
      if (url.endsWith('/auth/login')) return Response.json({ access_token: accessToken, refresh_token: 'refresh-1' })
      if (url.endsWith('/auth/refresh')) {
        expect(JSON.parse(request.body)).toEqual({ token: 'refresh-1' })
        return Response.json({ access_token: 'access-2', refresh_token: 'refresh-2' })
      }
      if (url.endsWith('/projects')) {
        projectCalls += 1
        return request.headers.Authorization === 'Bearer access-2'
          ? Response.json([{ id: 'project-1', name: 'Private workspace' }])
          : new Response(null, { status: 401 })
      }
      throw new Error('Unexpected request')
    })
    await open('/projects')
    await submit(credentials)
    await vi.waitFor(() => expect(container.textContent).toContain('Private workspace'))
    expect(projectCalls).toBe(2)
    expect(fetchMock.mock.calls.filter(([url]) => url.endsWith('/auth/refresh'))).toHaveLength(1)
    expect(JSON.stringify({ ...sessionStorage })).not.toContain('refresh-')
    expect(JSON.stringify({ ...localStorage })).not.toContain('refresh-')
  })

  it('clears private content and prompts for sign-in after session rejection', async () => {
    let rejected = false
    mockSession({ projects: () => rejected
      ? new Response(null, { status: 401 })
      : Response.json([{ id: 'project-1', name: 'Private workspace' }]) })
    await open('/projects')
    await submit(credentials)
    await vi.waitFor(() => expect(container.textContent).toContain('Private workspace'))
    rejected = true
    await act(async () => client.refetchQueries({ queryKey: ['private', 'projects'] }))
    await vi.waitFor(() => expect(container.textContent).toContain('Your session expired'))
    expect(container.textContent).not.toContain('Private workspace')
    expect(sessionStorage.length).toBe(0)
  })

  it('keeps the session when the projects API is temporarily unavailable', async () => {
    let unavailable = true
    mockSession({ projects: () => unavailable ? new Response(null, { status: 503 }) : Response.json([]) })
    await open('/projects')
    await submit(credentials)
    await vi.waitFor(() => expect(container.textContent).toContain('Please try again'))
    unavailable = false
    await clickButton('Try again')
    await vi.waitFor(() => expect(container.textContent).toContain('No projects yet'))
  })

  it.each([
    [200, 'You have signed out.'],
    [503, 'the server could not confirm sign-out'],
  ])('clears the session after logout responds %s', async (logoutStatus, message) => {
    mockSession({ logoutStatus })
    await open('/projects')
    await submit(credentials)
    await vi.waitFor(() => expect(container.textContent).toContain('Private workspace'))
    await clickButton('Sign out')
    expect(fetchMock).toHaveBeenCalledWith(expect.stringMatching(/\/auth\/logout$/),
      expect.objectContaining({ method: 'POST', headers: { Authorization: 'Bearer ' + accessToken } }))
    expect(container.querySelector('h1').textContent).toBe('Sign in')
    expect(container.textContent).toContain(message)
    expect(container.textContent).not.toContain('Private workspace')
    expect(sessionStorage.length).toBe(0)
  })
})
