import { describe, expect, it } from 'vitest'
import { JSDOM } from 'jsdom'
import { APP_CONFIG } from '../../src/config'
import { HomePage } from '../../src/features/home/HomePage'
import { renderToString } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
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

describe('HomePage & scaffold', () => {
  it('documents the application identity', () => {
    expect(APP_CONFIG.name).toContain('Test Quality')
    expect(APP_CONFIG.description).toBe('Build trustworthy Python test evaluations.')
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
    expect(html).toContain('Planned modules')
    for (const item of APP_CONFIG.plannedModules) {
      expect(html).toContain(item.title.replaceAll('&', '&amp;'))
    }
    client.clear()
  })

  it('renders public navigation links, version metadata, and sandbox notice', () => {
    const home = JSDOM.fragment(renderHome())
    expect(home.querySelector('header a[href="/"]')?.textContent).toBe(APP_CONFIG.name)
    expect(home.querySelector('header a[href="/login"]')?.textContent?.trim()).toBe('Sign in')
    expect(home.querySelector('header a[href="/projects"]')).toBeNull()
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
