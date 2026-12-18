// @vitest-environment jsdom
import { QueryClient, QueryClientProvider, notifyManager } from '@tanstack/react-query'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AuditLogPage } from '../../src/features/audit/AuditLogPage'

const session = { accessToken: 'test-token' }
const onExpire = vi.fn()
const event = (i, action = 'project.created', resource_id = `proj-${i}`) => ({
  id: `ev-${i}`, user_id: 'user-1', action, resource_id, created_at: '2026-11-27T09:00:00',
})

let root
let container
let client
let fetchMock
let auditHandler
let integrityHandler

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  notifyManager.setNotifyFunction((notify) => act(notify))
  auditHandler = () => Response.json([])
  integrityHandler = () => Response.json({ project_id: 'p1', ok: true, checked_records: 4, checked_artifacts: 2, violations: [] })
  fetchMock = vi.fn(async (url) => {
    if (url.includes('/audit-events')) return auditHandler(url)
    if (url.includes('/audit/integrity')) return integrityHandler(url)
    if (url.includes('/projects')) return Response.json([{ id: 'p1', name: 'Demo project' }])
    return Response.json({}, { status: 404 })
  })
  vi.stubGlobal('fetch', fetchMock)
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
  client = new QueryClient()
  onExpire.mockClear()
})

afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
  notifyManager.setNotifyFunction((notify) => notify())
  container.remove()
  vi.unstubAllGlobals()
})

async function renderPage() {
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/audit']}>
        <Routes>
          <Route path="/audit" element={<AuditLogPage session={session} onExpire={onExpire} />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  ))
}

const get = (selector) => container.querySelector(selector)
const button = (label) => [...container.querySelectorAll('button')].find((b) => b.textContent.trim() === label)
const auditUrls = () => fetchMock.mock.calls.map(([url]) => url).filter((url) => url.includes('/audit-events'))

async function change(selector, value) {
  await act(async () => {
    const element = get(selector)
    const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(element), 'value').set
    setter.call(element, value)
    element.dispatchEvent(new Event(element.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }))
  })
}

describe('AuditLogPage', () => {
  it('shows the empty state and tour anchors', async () => {
    await renderPage()
    expect(get('[data-tour="audit-filters"]')).not.toBeNull()
    await vi.waitFor(() => expect(container.textContent).toContain('No audit events recorded yet.'))
  })

  it('renders action, resource, time and result columns without user ids or secrets', async () => {
    auditHandler = () => Response.json([event(1), event(2, 'auth.login_failed', null)])
    await renderPage()
    await vi.waitFor(() => expect(get('[data-tour="audit-table"]')).not.toBeNull())
    const table = get('[data-tour="audit-table"]')
    expect([...table.querySelectorAll('thead th')].map((th) => th.textContent)).toEqual(['Action', 'Resource', 'Time', 'Result'])
    expect(table.textContent).toContain('Project created')
    expect(table.querySelector('a[href="/projects/proj-1"]')).not.toBeNull()
    expect(table.textContent).toContain('Sign-in failed')
    expect(table.textContent).toContain('Failure')
    expect(table.textContent).toContain('No resource recorded')
    expect(table.textContent).not.toContain('user-1')
    expect(table.querySelector('time').getAttribute('datetime')).toBe('2026-11-27T09:00:00Z')
  })

  it('applies filters and pages with limit + 1 to detect a next page', async () => {
    auditHandler = (url) => {
      const offset = Number(new URL(url).searchParams.get('offset'))
      return Response.json(offset === 0 ? Array.from({ length: 26 }, (_, i) => event(i)) : [event(99)])
    }
    await renderPage()
    await vi.waitFor(() => expect(button('Next')).toBeDefined())
    expect(container.querySelectorAll('[data-tour="audit-table"] tbody tr')).toHaveLength(25)
    expect(auditUrls()[0]).toContain('limit=26&offset=0')
    await act(async () => button('Next').click())
    await vi.waitFor(() => expect(container.querySelectorAll('[data-tour="audit-table"] tbody tr')).toHaveLength(1))
    expect(auditUrls().at(-1)).toContain('offset=25')
    expect(button('Next').disabled).toBe(true)

    await change('#audit-action', 'auth.login_failed')
    await change('#audit-from', '2026-11-01')
    await act(async () => button('Apply').click())
    await vi.waitFor(() => expect(auditUrls().at(-1)).toContain('action=auth.login_failed&from=2026-11-01&limit=26&offset=0'))
  })

  it('blocks an inverted date range on the client', async () => {
    await renderPage()
    await change('#audit-from', '2026-12-01')
    await change('#audit-to', '2026-11-01')
    expect(get('#audit-range-error').textContent).toContain('on or before')
    expect(button('Apply').disabled).toBe(true)
  })

  it('maps a server 422 and calls onExpire on 401', async () => {
    auditHandler = () => Response.json({ detail: { code: 'INPUT_INVALID', message: 'x', fields: { to: 'bad' } } }, { status: 422 })
    await renderPage()
    await vi.waitFor(() => expect(get('[role="alert"]')?.textContent).toContain('filters is not valid'))

    auditHandler = () => Response.json({ detail: { code: 'UNAUTHORIZED', message: 'x', fields: {} } }, { status: 401 })
    await change('#audit-page-size', '50')
    await vi.waitFor(() => expect(onExpire).toHaveBeenCalledWith(session))
  })

  it('verifies a project integrity and announces the result', async () => {
    await renderPage()
    await vi.waitFor(() => expect(get('#integrity-project option[value="p1"]')).not.toBeNull())
    expect(get('[data-tour="audit-filters"]').className).toContain('bg-carbon-850')
    expect(get('[data-tour="audit-filters"]').className).not.toContain('indigo')
    await change('#integrity-project', 'p1')
    await act(async () => button('Verify integrity').click())
    await vi.waitFor(() => expect(get('[data-testid="integrity-result"]')?.textContent).toContain('Integrity verified'))
    expect(get('[data-testid="integrity-result"]').textContent).toContain('4 records and 2 artifacts checked')
  })

  it('lists integrity violations without hash values', async () => {
    integrityHandler = () => Response.json({ project_id: 'p1', ok: false, checked_records: 4, checked_artifacts: 0, violations: [
      { entity: 'source_version', id: 'sv-1', kind: 'hash_mismatch', expected_sha256: 'e'.repeat(64), actual_sha256: 'f'.repeat(64) },
    ] })
    await renderPage()
    await vi.waitFor(() => expect(get('#integrity-project option[value="p1"]')).not.toBeNull())
    expect(get('[data-tour="audit-filters"]').className).toContain('bg-carbon-850')
    expect(get('[data-tour="audit-filters"]').className).not.toContain('indigo')
    await change('#integrity-project', 'p1')
    await act(async () => button('Verify integrity').click())
    await vi.waitFor(() => expect(get('[data-testid="integrity-result"]')?.textContent).toContain('found 1 problem'))
    const result = get('[data-testid="integrity-result"]').textContent
    expect(result).toContain('source_version · hash_mismatch · sv-1')
    expect(result).not.toContain('e'.repeat(64))
  })

  it('coalesces concurrent 401s into a single onRefresh call and retries with refreshed token', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    fetchMock.mockImplementation(async (url, opts) => {
      if (opts?.headers?.Authorization !== 'Bearer refreshed-token') {
        return Response.json({ detail: { code: 'UNAUTHORIZED', message: 'expired', fields: {} } }, { status: 401 })
      }
      if (url.includes('/audit-events')) return Response.json([event(1)])
      if (url.includes('/projects')) return Response.json([{ id: 'p1', name: 'Demo project' }])
      return Response.json({}, { status: 404 })
    })

    await act(async () => root.render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/audit']}>
          <Routes>
            <Route path="/audit" element={<AuditLogPage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    ))

    await vi.waitFor(() => {
      expect(get('[data-tour="audit-table"]')).not.toBeNull()
      expect(get('#integrity-project option[value="p1"]')).not.toBeNull()
    })
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
    expect(onExpire).not.toHaveBeenCalled()
  })
})
