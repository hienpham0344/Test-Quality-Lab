// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../../src/App'
import { preloadWorkspaceRoutes } from '../../src/routes'
import { RequireSession } from '../../src/components/auth/RequireSession'

beforeAll(() => preloadWorkspaceRoutes(), 20000)

let container
let root
let fetchMock
let client

const credentials = { email: 'test@example.com', password: 'example-password' }

function makeProgress(projectId = 'p-1') {
  return {
    project_id: projectId,
    snapshot_id: null,
    updated_at: '2026-12-01T10:00:00Z',
    planned_runs: 1,
    total_runs: 1,
    by_status: { QUEUED: 0, RUNNING: 0, COMPLETED: 1, FAILED: 0, TIMEOUT: 0, CANCELLED: 0 },
    unconfirmed_jobs: [],
    mismatch_reason: null,
    runs: [],
  }
}

function makeHistoryResponse(experimentName = 'Suite A', runId = 'run-1') {
  return Response.json(
    [
      {
        run_id: runId,
        experiment_id: 'e-1',
        experiment_name: experimentName,
        snapshot_id: 'snap-1',
        snapshot_number: 1,
        function_name: 'add',
        repeat_index: 1,
        status: 'COMPLETED',
        provider: 'groq',
        model: 'llama-3',
        strategy: 'L1',
        created_at: '2026-12-01T10:00:00Z',
        finished_at: '2026-12-01T10:00:05Z',
      },
    ],
    { headers: { 'X-Total-Count': '1' } },
  )
}

beforeEach(() => {
  window.history.replaceState(null, '', '/')
  sessionStorage.clear()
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
  client.setQueryData(['health'], { status: 'ok' })
  client.setQueryDefaults(['health'], { staleTime: Infinity })
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  client.clear()
  window.history.replaceState(null, '', '/')
  vi.unstubAllGlobals()
})

async function open(path) {
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}><App /></MemoryRouter>
    </QueryClientProvider>,
  ))
}

async function submitLogin(fields = credentials) {
  for (const [name, value] of Object.entries(fields)) {
    container.querySelector('#' + name).value = value
  }
  await act(async () => container.querySelector('form').dispatchEvent(
    new Event('submit', { bubbles: true, cancelable: true }),
  ))
}

describe('FE-01 route-wide session refresh and returnTo preservation', () => {
  it('coalesces concurrent 401s on /projects/:id/results?experiment=e-1 into 1 /auth/refresh and retries each request once', async () => {
    const calls = { project: 0, progress: 0, history: 0, results: 0, snapshots: 0, refresh: 0 }
    fetchMock.mockImplementation(async (url, request = {}) => {
      if (url.endsWith('/auth/login')) {
        return Response.json({ access_token: 'access-1', refresh_token: 'refresh-1' })
      }
      if (url.endsWith('/auth/me')) {
        return Response.json({ display_name: 'Tester', email: 'test@example.com' })
      }
      if (url.endsWith('/auth/refresh')) {
        calls.refresh += 1
        expect(JSON.parse(request.body)).toEqual({ token: 'refresh-1' })
        return Response.json({ access_token: 'access-2', refresh_token: 'refresh-2' })
      }
      if (url.includes('/projects/p-1/reports/progress')) {
        calls.progress += 1
        return request.headers?.Authorization === 'Bearer access-2'
          ? Response.json(makeProgress('p-1'))
          : new Response(null, { status: 401 })
      }
      if (url.includes('/projects/p-1/reports/history')) {
        calls.history += 1
        return request.headers?.Authorization === 'Bearer access-2'
          ? makeHistoryResponse('Suite A')
          : new Response(null, { status: 401 })
      }
      if (url.includes('/projects/p-1/reports/results')) {
        calls.results += 1
        expect(new URL(url).searchParams.get('experiment_id')).toBe('e-1')
        return request.headers?.Authorization === 'Bearer access-2'
          ? Response.json({
            project_id: 'p-1',
            total_runs: 1,
            runs: [{ id: 'run-1', snapshot_id: 'snap-1', suite_name: 'Suite A', status: 'COMPLETED', metrics: {} }],
          })
          : new Response(null, { status: 401 })
      }
      if (url.endsWith('/projects/p-1/experiments/e-1/snapshots')) {
        calls.snapshots += 1
        return request.headers?.Authorization === 'Bearer access-2'
          ? Response.json([{ id: 'snap-1' }])
          : new Response(null, { status: 401 })
      }
      if (url.endsWith('/projects/p-1')) {
        calls.project += 1
        return request.headers?.Authorization === 'Bearer access-2'
          ? Response.json({ id: 'p-1', name: 'Project One' })
          : new Response(null, { status: 401 })
      }
      throw new Error(`Unexpected request: ${url}`)
    })

    await open('/projects/p-1/results?experiment=e-1')
    await submitLogin()

    await vi.waitFor(() => expect(container.textContent).toContain('Suite A'))
    expect(calls.refresh).toBe(1)
    expect(calls.project).toBe(2)
    expect(calls.progress).toBe(2)
    expect(calls.history).toBe(2)
    expect(calls.results).toBe(2)
    expect(calls.snapshots).toBe(2)
    expect(container.textContent).not.toContain('Your session expired')
  })

  it('coalesces concurrent 401s on /projects/:id/executions into 1 /auth/refresh and retries each request once', async () => {
    const calls = { executions: 0, datasets: 0, sources: 0, refresh: 0 }
    fetchMock.mockImplementation(async (url, request = {}) => {
      if (url.endsWith('/auth/login')) {
        return Response.json({ access_token: 'access-1', refresh_token: 'refresh-1' })
      }
      if (url.endsWith('/auth/me')) {
        return Response.json({ display_name: 'Tester', email: 'test@example.com' })
      }
      if (url.endsWith('/auth/refresh')) {
        calls.refresh += 1
        return Response.json({ access_token: 'access-2', refresh_token: 'refresh-2' })
      }
      if (url.endsWith('/projects/p-1/executions')) {
        calls.executions += 1
        return request.headers?.Authorization === 'Bearer access-2'
          ? Response.json([{ id: 'exec-1', suite_name: 'Exec Suite', status: 'COMPLETED', total_cases: 1, passed_cases: 1 }])
          : new Response(null, { status: 401 })
      }
      if (url.endsWith('/projects/p-1/datasets')) {
        calls.datasets += 1
        return request.headers?.Authorization === 'Bearer access-2'
          ? Response.json([])
          : new Response(null, { status: 401 })
      }
      if (url.endsWith('/projects/p-1/sources')) {
        calls.sources += 1
        return request.headers?.Authorization === 'Bearer access-2'
          ? Response.json([])
          : new Response(null, { status: 401 })
      }
      throw new Error(`Unexpected request: ${url}`)
    })

    await open('/projects/p-1/executions')
    await submitLogin()

    await vi.waitFor(() => expect(container.textContent).toContain('Exec Suite'))
    expect(calls.refresh).toBe(1)
    expect(calls.executions).toBe(2)
    expect(calls.datasets).toBe(2)
    expect(calls.sources).toBe(2)
  })

  it.each([
    ['/projects/p-1/sources/new', '/projects/p-1/sources', [], 'Python source'],
    ['/projects/p-1/datasets', '/projects/p-1/datasets', [], 'Step 1: Upload CSV Dataset'],
    ['/projects/p-1/generation/runs/run-1', '/projects/p-1/generation/runs/run-1/artifacts', { raw_response: 'raw', parsed_test: 'def test_ok(): pass' }, 'def test_ok(): pass'],
    ['/projects/p-1/reports', '/projects/p-1/reports/results', { project_id: 'p-1', total_runs: 1, runs: [{ id: 'r1', suite_name: 'Report Suite', status: 'COMPLETED', metrics: {} }] }, 'Report Suite'],
    ['/projects/p-1/evaluations', '/projects/p-1/generation', { launch_enabled: true, approved_snapshots: [], jobs: [], runs: [] }, 'No generation runs yet.'],
    ['/audit', '/audit-events', [{ id: 'ev-1', user_id: 'u1', action: 'project.created', resource_id: 'p-1', created_at: '2026-12-01T10:00:00Z' }], 'Project created'],
  ])('passes onRefresh to %s and recovers on 401', async (routePath, apiSuffix, okPayload, expectedText) => {
    let refreshCount = 0
    fetchMock.mockImplementation(async (url, request = {}) => {
      if (url.endsWith('/auth/login')) {
        return Response.json({ access_token: 'access-1', refresh_token: 'refresh-1' })
      }
      if (url.endsWith('/auth/me')) {
        return Response.json({ display_name: 'Tester', email: 'test@example.com' })
      }
      if (url.endsWith('/auth/refresh')) {
        refreshCount += 1
        return Response.json({ access_token: 'access-2', refresh_token: 'refresh-2' })
      }
      if (url.endsWith('/projects/p-1')) {
        return Response.json({ id: 'p-1', name: 'Project One' })
      }
      if (routePath === '/projects/p-1/reports' && url.includes('/projects/p-1/reports/progress')) {
        return request.headers?.Authorization === 'Bearer access-2'
          ? Response.json(makeProgress('p-1'))
          : new Response(null, { status: 401 })
      }
      if (routePath === '/projects/p-1/reports' && url.includes('/projects/p-1/reports/history')) {
        return request.headers?.Authorization === 'Bearer access-2'
          ? makeHistoryResponse('Report Suite', 'r1')
          : new Response(null, { status: 401 })
      }
      if (routePath === '/audit' && url.includes('/audit-events')) {
        return request.headers?.Authorization === 'Bearer access-2'
          ? Response.json(okPayload)
          : new Response(null, { status: 401 })
      }
      if (routePath === '/audit' && url.includes('/projects')) {
        return request.headers?.Authorization === 'Bearer access-2'
          ? Response.json([{ id: 'p-1', name: 'Project One' }])
          : new Response(null, { status: 401 })
      }
      if (url.endsWith(apiSuffix)) {
        return request.headers?.Authorization === 'Bearer access-2'
          ? Response.json(okPayload)
          : new Response(null, { status: 401 })
      }
      throw new Error(`Unexpected request: ${url}`)
    })

    await open(routePath)
    await submitLogin()

    await vi.waitFor(() => expect(container.textContent).toContain(expectedText))
    expect(refreshCount).toBe(1)
  })

  it('redirects to /login with "Your session expired" on true expiration and preserves pathname + search after re-login', async () => {
    let loginCount = 0
    let refreshAttempts = 0
    let resultsAttemptsAfterSecondLogin = 0
    let historyAttemptsAfterSecondLogin = 0
    let snapshotsRequested = false

    fetchMock.mockImplementation(async (url, request = {}) => {
      if (url.endsWith('/auth/login')) {
        loginCount += 1
        return Response.json({
          access_token: loginCount === 1 ? 'access-1' : 'access-3',
          refresh_token: loginCount === 1 ? 'refresh-1' : 'refresh-3',
        })
      }
      if (url.endsWith('/auth/me')) {
        return Response.json({ display_name: 'Tester', email: 'test@example.com' })
      }
      if (url.endsWith('/auth/refresh')) {
        refreshAttempts += 1
        return Response.json({ access_token: 'access-2', refresh_token: 'refresh-2' })
      }
      if (url.includes('/projects/p-1/reports/progress')) {
        if (request.headers?.Authorization === 'Bearer access-3') {
          return Response.json(makeProgress('p-1'))
        }
        return new Response(null, { status: 401 })
      }
      if (url.includes('/projects/p-1/reports/history')) {
        if (request.headers?.Authorization === 'Bearer access-3') {
          historyAttemptsAfterSecondLogin += 1
          return makeHistoryResponse('Filtered Experiment Run')
        }
        return new Response(null, { status: 401 })
      }
      if (url.includes('/projects/p-1/reports/results')) {
        expect(new URL(url).searchParams.get('experiment_id')).toBe('e-1')
        if (request.headers?.Authorization === 'Bearer access-3') {
          resultsAttemptsAfterSecondLogin += 1
          return Response.json({
            project_id: 'p-1',
            total_runs: 1,
            runs: [{ id: 'run-1', snapshot_id: 'snap-1', suite_name: 'Filtered Experiment Run', status: 'COMPLETED', metrics: {} }],
          })
        }
        return new Response(null, { status: 401 })
      }
      if (url.endsWith('/projects/p-1/experiments/e-1/snapshots')) {
        snapshotsRequested = true
        if (request.headers?.Authorization === 'Bearer access-3') {
          return Response.json([{ id: 'snap-1' }])
        }
        return new Response(null, { status: 401 })
      }
      if (url.endsWith('/projects/p-1')) {
        if (request.headers?.Authorization === 'Bearer access-3') {
          return Response.json({ id: 'p-1', name: 'Project One' })
        }
        return new Response(null, { status: 401 })
      }
      throw new Error(`Unexpected request: ${url}`)
    })

    await open('/projects/p-1/results?experiment=e-1')
    await submitLogin()

    await vi.waitFor(() => expect(container.textContent).toContain('Your session expired'))
    expect(refreshAttempts).toBe(1)
    expect(sessionStorage.length).toBe(0)

    // Re-login: must preserve returnTo { pathname: '/projects/p-1/results', search: '?experiment=e-1' }
    snapshotsRequested = false
    await submitLogin()

    await vi.waitFor(() => expect(container.textContent).toContain('Filtered Experiment Run'))
    expect(resultsAttemptsAfterSecondLogin).toBe(1)
    expect(historyAttemptsAfterSecondLogin).toBe(1)
    expect(snapshotsRequested).toBe(true)
  })

  it('preserves ?tab=comparison under BrowserRouter useTransitions={false} on immediate terminal 401 after tab-comparison-btn (S4)', async () => {
    window.history.replaceState(null, '', '/projects/p-1/results')
    let loginCount = 0
    let forceTerminalExpiry = false
    let strategySummaryCallsAfterReLogin = 0

    fetchMock.mockImplementation(async (url, request = {}) => {
      if (url.endsWith('/auth/login')) {
        loginCount += 1
        return Response.json({
          access_token: loginCount === 1 ? 'access-1' : 'access-3',
          refresh_token: loginCount === 1 ? 'refresh-1' : 'refresh-3',
        })
      }
      if (url.endsWith('/auth/refresh')) {
        return new Response(null, { status: 401 })
      }
      if (forceTerminalExpiry) {
        return new Response(null, { status: 401 })
      }
      if (url.endsWith('/auth/me')) {
        return Response.json({ display_name: 'Tester', email: 'test@example.com' })
      }
      if (url.endsWith('/projects/p-1')) {
        return Response.json({ id: 'p-1', name: 'Project One' })
      }
      if (url.includes('/projects/p-1/reports/progress')) {
        return Response.json(makeProgress('p-1'))
      }
      if (url.includes('/projects/p-1/reports/history')) {
        return makeHistoryResponse('Suite A')
      }
      if (url.endsWith('/projects/p-1/reports/results')) {
        return Response.json({
          project_id: 'p-1',
          total_runs: 1,
          runs: [{ id: 'run-1', snapshot_id: 'snap-1', suite_name: 'Suite A', status: 'COMPLETED', metrics: {} }],
        })
      }
      if (url.includes('/projects/p-1/reports/strategy-summary')) {
        if (request.headers?.Authorization === 'Bearer access-3') {
          strategySummaryCallsAfterReLogin += 1
        }
        return Response.json({
          project_id: 'p-1',
          snapshot_id: null,
          methodology: 'Matched condition benchmark',
          total_runs: 0,
          groups: [],
          provenance_conditions: [],
          missing_provenance_fields: [],
        })
      }
      throw new Error(`Unexpected request: ${url}`)
    })

    await act(async () => root.render(
      <QueryClientProvider client={client}>
        <BrowserRouter useTransitions={false}>
          <App />
        </BrowserRouter>
      </QueryClientProvider>,
    ))

    await submitLogin()
    await vi.waitFor(() => expect(container.textContent).toContain('Suite A'))

    await act(async () => {
      container.querySelector('[data-testid="tab-comparison-btn"]').click()
    })
    await vi.waitFor(() => {
      expect(container.querySelector('[data-testid="strategy-comparison-view"]')).not.toBeNull()
      expect(container.querySelector('[data-testid="refresh-results-btn"]').disabled).toBe(false)
    })
    expect(window.location.search).toBe('?tab=comparison')

    // Trigger immediate terminal 401 right after tab switch
    forceTerminalExpiry = true
    await act(async () => {
      container.querySelector('[data-testid="refresh-results-btn"]').click()
    })

    await vi.waitFor(() => expect(container.textContent).toContain('Your session expired'))
    expect(window.location.pathname).toBe('/login')
    expect(sessionStorage.length).toBe(0)

    forceTerminalExpiry = false
    await submitLogin()

    await vi.waitFor(() => expect(container.querySelector('[data-testid="strategy-comparison-view"]')).not.toBeNull())
    expect(window.location.pathname).toBe('/projects/p-1/results')
    expect(window.location.search).toBe('?tab=comparison')
    expect(strategySummaryCallsAfterReLogin).toBeGreaterThanOrEqual(1)
  })

  it('coalesces concurrent WorkspaceHeader /auth/me 401 with route 401s into 1 refresh and renders user account', async () => {
    const calls = { me: 0, project: 0, progress: 0, history: 0, results: 0, snapshots: 0, refresh: 0 }
    fetchMock.mockImplementation(async (url, request = {}) => {
      if (url.endsWith('/auth/login')) {
        return Response.json({ access_token: 'access-1', refresh_token: 'refresh-1' })
      }
      if (url.endsWith('/auth/refresh')) {
        calls.refresh += 1
        return Response.json({ access_token: 'access-2', refresh_token: 'refresh-2' })
      }
      if (url.endsWith('/auth/me')) {
        calls.me += 1
        return request.headers?.Authorization === 'Bearer access-2'
          ? Response.json({ display_name: 'Tester', email: 'test@example.com' })
          : new Response(null, { status: 401 })
      }
      if (url.includes('/projects/p-1/reports/progress')) {
        calls.progress += 1
        return request.headers?.Authorization === 'Bearer access-2'
          ? Response.json(makeProgress('p-1'))
          : new Response(null, { status: 401 })
      }
      if (url.includes('/projects/p-1/reports/history')) {
        calls.history += 1
        return request.headers?.Authorization === 'Bearer access-2'
          ? makeHistoryResponse('Suite A')
          : new Response(null, { status: 401 })
      }
      if (url.includes('/projects/p-1/reports/results')) {
        calls.results += 1
        expect(new URL(url).searchParams.get('experiment_id')).toBe('e-1')
        return request.headers?.Authorization === 'Bearer access-2'
          ? Response.json({
            project_id: 'p-1',
            total_runs: 1,
            runs: [{ id: 'run-1', snapshot_id: 'snap-1', suite_name: 'Suite A', status: 'COMPLETED', metrics: {} }],
          })
          : new Response(null, { status: 401 })
      }
      if (url.endsWith('/projects/p-1/experiments/e-1/snapshots')) {
        calls.snapshots += 1
        return request.headers?.Authorization === 'Bearer access-2'
          ? Response.json([{ id: 'snap-1' }])
          : new Response(null, { status: 401 })
      }
      if (url.endsWith('/projects/p-1')) {
        calls.project += 1
        return request.headers?.Authorization === 'Bearer access-2'
          ? Response.json({ id: 'p-1', name: 'Project One' })
          : new Response(null, { status: 401 })
      }
      throw new Error(`Unexpected request: ${url}`)
    })

    await open('/projects/p-1/results?experiment=e-1')
    await submitLogin()

    await vi.waitFor(() => expect(container.textContent).toContain('Suite A'))
    await vi.waitFor(() => expect(container.querySelector('#workspace-account').textContent).toBe('T'))
    expect(calls.refresh).toBe(1)
    expect(calls.me).toBe(2)

    await act(async () => {
      container.querySelector('#workspace-account').click()
    })
    expect(container.textContent).toContain('Tester')
    expect(container.textContent).toContain('test@example.com')
    expect(container.textContent).not.toContain('Your session expired')
  })

  it('expires session through routes/index.jsx -> WorkspaceLayout -> WorkspaceHeader on terminal /auth/me 401 and restores returnTo', async () => {
    let loginCount = 0
    let refreshAttempts = 0
    fetchMock.mockImplementation(async (url, request = {}) => {
      if (url.endsWith('/auth/login')) {
        loginCount += 1
        return Response.json({
          access_token: loginCount === 1 ? 'access-1' : 'access-3',
          refresh_token: loginCount === 1 ? 'refresh-1' : 'refresh-3',
        })
      }
      if (url.endsWith('/auth/refresh')) {
        refreshAttempts += 1
        return Response.json({ access_token: 'access-2', refresh_token: 'refresh-2' })
      }
      if (url.endsWith('/auth/me')) {
        return request.headers?.Authorization === 'Bearer access-3'
          ? Response.json({ display_name: 'Tester', email: 'test@example.com' })
          : new Response(null, { status: 401 })
      }
      if (url.endsWith('/projects/p-1')) {
        return Response.json({ id: 'p-1', name: 'Project One' })
      }
      if (url.includes('/projects/p-1/reports/progress')) {
        return Response.json(makeProgress('p-1'))
      }
      if (url.includes('/projects/p-1/reports/history')) {
        return makeHistoryResponse('Header Expiry Restored')
      }
      if (url.endsWith('/projects/p-1/reports/results')) {
        return Response.json({
          project_id: 'p-1',
          total_runs: 1,
          runs: [{ id: 'run-1', snapshot_id: 'snap-1', suite_name: 'Header Expiry Restored', status: 'COMPLETED', metrics: {} }],
        })
      }
      if (url.endsWith('/projects/p-1/experiments/e-1/snapshots')) {
        return Response.json([{ id: 'snap-1' }])
      }
      throw new Error(`Unexpected request: ${url}`)
    })

    await open('/projects/p-1/results?experiment=e-1')
    await submitLogin()

    await vi.waitFor(() => expect(container.textContent).toContain('Your session expired'))
    expect(refreshAttempts).toBe(1)
    expect(sessionStorage.length).toBe(0)

    await submitLogin()
    await vi.waitFor(() => expect(container.textContent).toContain('Header Expiry Restored'))
    await vi.waitFor(() => expect(container.querySelector('#workspace-account').textContent).toBe('T'))
  })
})

describe('RequireSession location search fallback edge cases', () => {
  function LoginStateProbe() {
    const location = useLocation()
    return <pre data-testid="login-state">{JSON.stringify(location.state)}</pre>
  }

  async function renderRequireSession(initialEntry) {
    await act(async () => root.render(
      <MemoryRouter initialEntries={[initialEntry]}>
        <Routes>
          <Route element={<RequireSession session={null} expired={true} />}>
            <Route path="/projects/:projectId/results" element={<div>Protected</div>} />
          </Route>
          <Route path="/login" element={<LoginStateProbe />} />
        </Routes>
      </MemoryRouter>,
    ))
  }

  it('falls back to window.location.search when location.search is empty and pathname matches window.location.pathname', async () => {
    window.history.replaceState(null, '', '/projects/p-1/results?tab=comparison')
    await renderRequireSession('/projects/p-1/results')

    const state = JSON.parse(container.querySelector('[data-testid="login-state"]').textContent)
    expect(state).toEqual({
      expired: true,
      returnTo: { pathname: '/projects/p-1/results', search: '?tab=comparison' },
    })
  })

  it('preserves non-empty MemoryRouter search even when window.location shares the same pathname', async () => {
    window.history.replaceState(null, '', '/projects/p-1/results')
    await renderRequireSession('/projects/p-1/results?experiment=e-1')

    const state = JSON.parse(container.querySelector('[data-testid="login-state"]').textContent)
    expect(state).toEqual({
      expired: true,
      returnTo: { pathname: '/projects/p-1/results', search: '?experiment=e-1' },
    })
  })

  it('does not leak window.location.search from a different pathname when MemoryRouter search is empty', async () => {
    window.history.replaceState(null, '', '/other?stale=1')
    await renderRequireSession('/projects/p-1/results')

    const state = JSON.parse(container.querySelector('[data-testid="login-state"]').textContent)
    expect(state).toEqual({
      expired: true,
      returnTo: { pathname: '/projects/p-1/results', search: '' },
    })
  })
})
