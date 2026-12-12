// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import WorkspaceHeader from '../../src/components/layout/WorkspaceHeader'

let container
let root
let fetchMock
let client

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
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  client.clear()
  vi.unstubAllGlobals()
})

async function renderHeader(props) {
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <WorkspaceHeader {...props} />
      </MemoryRouter>
    </QueryClientProvider>,
  ))
}

describe('WorkspaceHeader session refresh and error handling', () => {
  it('refreshes on 401 once, renders user initial, and uses updated sessionRef on later refetch', async () => {
    const s1 = { accessToken: 'access-1', refreshToken: 'refresh-1' }
    const s2 = { accessToken: 'access-2', refreshToken: 'refresh-2' }
    const calls = []
    const onRefresh = vi.fn(async () => s2)
    const onExpire = vi.fn()

    fetchMock.mockImplementation(async (url, request = {}) => {
      if (url.endsWith('/auth/me')) {
        calls.push(request.headers?.Authorization)
        if (request.headers?.Authorization === 'Bearer access-2') {
          return Response.json({ display_name: 'Tester', email: 'test@example.com' })
        }
        return new Response(null, { status: 401 })
      }
      throw new Error(`Unexpected request: ${url}`)
    })

    await renderHeader({ session: s1, onRefresh, onExpire })

    await vi.waitFor(() => expect(container.querySelector('#workspace-account').textContent).toBe('T'))
    expect(onRefresh).toHaveBeenCalledTimes(1)
    expect(onRefresh).toHaveBeenCalledWith(s1)
    expect(onExpire).not.toHaveBeenCalled()
    expect(calls).toEqual(['Bearer access-1', 'Bearer access-2'])

    await renderHeader({ session: s2, onRefresh, onExpire })
    await act(async () => {
      await client.invalidateQueries({ queryKey: ['private', 'workspace-account'] })
    })

    await vi.waitFor(() => expect(calls).toEqual(['Bearer access-1', 'Bearer access-2', 'Bearer access-2']))
    expect(onRefresh).toHaveBeenCalledTimes(1)
    expect(onExpire).not.toHaveBeenCalled()
  })

  it('expires attemptedSession once on terminal 401, disables post-expiry refetch, and recovers on S1 -> null -> S3', async () => {
    const s1 = { accessToken: 'access-1', refreshToken: 'refresh-1' }
    const s2 = { accessToken: 'access-2', refreshToken: 'refresh-2' }
    const s3 = { accessToken: 'access-3', refreshToken: 'refresh-3' }
    let meCalls = 0

    const onRefresh = vi.fn(async () => s2)
    const onExpire = vi.fn()

    fetchMock.mockImplementation(async (url, request = {}) => {
      if (url.endsWith('/auth/me')) {
        meCalls += 1
        if (request.headers?.Authorization === 'Bearer access-3') {
          return Response.json({ display_name: 'Recovered', email: 'recovered@example.com' })
        }
        return new Response(null, { status: 401 })
      }
      throw new Error(`Unexpected request: ${url}`)
    })

    await renderHeader({ session: s1, onRefresh, onExpire })

    await vi.waitFor(() => expect(onExpire).toHaveBeenCalledTimes(1))
    expect(onExpire).toHaveBeenCalledWith(s2)
    expect(meCalls).toBe(2)

    // Even if S2 renders after S1->S2 rotation, expiredSessionRef === s2 prevents re-enabling or double-expiring
    await renderHeader({ session: s2, onRefresh, onExpire })
    await act(async () => {
      window.dispatchEvent(new Event('focus'))
      await client.invalidateQueries({ queryKey: ['private', 'workspace-account'] })
    })
    expect(meCalls).toBe(2)
    expect(onExpire).toHaveBeenCalledTimes(1)

    // S1 -> null -> S3 recovery re-enables account query for the new session
    await renderHeader({ session: null, onRefresh, onExpire })
    await renderHeader({ session: s3, onRefresh, onExpire })

    await vi.waitFor(() => expect(container.querySelector('#workspace-account').textContent).toBe('R'))
    expect(meCalls).toBe(3)
    expect(onExpire).toHaveBeenCalledTimes(1)
  })

  it('preserves non-401 errors without calling onRefresh or onExpire', async () => {
    const s1 = { accessToken: 'access-1', refreshToken: 'refresh-1' }
    const onRefresh = vi.fn()
    const onExpire = vi.fn()

    fetchMock.mockImplementation(async () => {
      throw new Error('Unexpected request')
    })

    await renderHeader({ session: s1, onRefresh, onExpire })

    await act(async () => {
      container.querySelector('#workspace-account').click()
    })

    await vi.waitFor(() => expect(container.textContent).toContain('Could not load account details.'))
    expect(onRefresh).not.toHaveBeenCalled()
    expect(onExpire).not.toHaveBeenCalled()
  })

  it('handles 401 safely when onRefresh and onExpire are omitted', async () => {
    const s1 = { accessToken: 'access-1', refreshToken: 'refresh-1' }

    fetchMock.mockImplementation(async (url) => {
      if (url.endsWith('/auth/me')) {
        return new Response(null, { status: 401 })
      }
      throw new Error(`Unexpected request: ${url}`)
    })

    await renderHeader({ session: s1 })

    await act(async () => {
      container.querySelector('#workspace-account').click()
    })

    await vi.waitFor(() => expect(container.textContent).toContain('Could not load account details.'))
  })
})
