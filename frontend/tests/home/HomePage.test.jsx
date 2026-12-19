import { describe, expect, it } from 'vitest'
import { JSDOM } from 'jsdom'
import { APP_CONFIG } from '../../src/config'
import { HomePage } from '../../src/features/home/HomePage'
import { renderToString } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import Header from '../../src/components/layout/Header'
import App from '../../src/App'

function renderHome(health) {
  const client = new QueryClient()
  if (health !== undefined) client.setQueryData(['health'], health)
  const html = renderToString(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/']}><App /></MemoryRouter>
    </QueryClientProvider>,
  )
  client.clear()
  return html
}

describe('HomePage', () => {
  it('documents the application identity', () => {
    expect(APP_CONFIG.name).toBe('LLM Test Quality Lab')
    expect(APP_CONFIG.description).toBe('Build trustworthy Python test evaluations.')
  })

  it('links to workspace and its account panel when signed in', () => {
    const header = JSDOM.fragment(renderToString(<MemoryRouter><Header signedIn /></MemoryRouter>))
    expect(header.querySelector('a[href="/workspace"]').textContent).toBe('Workspace')
    expect(header.querySelector('a[href="/workspace#workspace-account"]').textContent).toBe('Account')
  })

  it('exports HomePage component', () => {
    expect(typeof HomePage).toBe('function')
  })

  it('renders the home route with its shared layout and API status', () => {
    const client = new QueryClient()
    client.setQueryData(['health'], { status: 'ok' })
    const html = renderToString(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/']}><App /></MemoryRouter>
      </QueryClientProvider>,
    )
    expect(html).toContain('<header')
    expect(html).toContain('<footer')
    expect(html).toContain('API online')
    expect(html).toContain('Application modules')
    expect(html).not.toMatch(/scaffold|planned · not implemented/i)
    expect(APP_CONFIG.modules.map(({ status }) => status)).toEqual([
      'Available', 'Available', 'Available · USER_CUSTOM schema gate (TBD-04 pending)', 'Available · sandbox execution gated',
    ])
    expect(JSDOM.fragment(html).querySelector('[role="status"]').textContent).toContain('API online')
    for (const item of APP_CONFIG.modules) {
      expect(html).toContain(item.title.replaceAll('&', '&amp;'))
    }
    client.clear()
  })

  it('renders public navigation links, version metadata, and sandbox notice', () => {
    const home = JSDOM.fragment(renderHome())
    expect(home.querySelector('header a[href="/"]')?.textContent).toBe(APP_CONFIG.name)
    expect(home.querySelector('header a[href="/login"]')?.textContent?.trim()).toBe('Sign in')
    expect(home.querySelector('header a[href="/projects"]')).toBeNull()
    expect(home.querySelector('main a[href="/signup"]').textContent).toBe('Sign up')
    expect(home.querySelector('main a[href="/workspace"]').textContent).toBe('Workspace')
    expect(home.querySelector('h1')?.textContent).toBe(APP_CONFIG.description)
    expect(home.querySelector('main')?.textContent).toContain(`v${APP_CONFIG.version}`)
    expect(home.querySelector('main')?.textContent).toContain('Sandbox disabled by default')
  })

  it('shows pending and unavailable API health states while keeping sandbox disabled', () => {
    const pending = renderHome(undefined)
    expect(pending).toContain('Checking API…')
    expect(pending).toContain('text-amber-400')
    expect(pending).toContain('Sandbox disabled by default')
    expect(pending).not.toContain('API online')

    const degraded = renderHome({ status: 'degraded' })
    expect(degraded).toContain('API unavailable')
    expect(degraded).toContain('text-rose-400')
    expect(degraded).toContain('Sandbox disabled by default')
    expect(degraded).not.toContain('API online')
  })
})
