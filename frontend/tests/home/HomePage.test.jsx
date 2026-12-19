import { describe, expect, it } from 'vitest'
import { renderToString } from 'react-dom/server'
import { JSDOM } from 'jsdom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import App from '../../src/App'
import { APP_CONFIG } from '../../src/config'
import { HomePage } from '../../src/features/home/HomePage'

function renderHome(health) {
  const client = new QueryClient()
  if (health) client.setQueryData(['health'], health)
  const html = renderToString(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/']}><App /></MemoryRouter>
    </QueryClientProvider>,
  )
  client.clear()
  return JSDOM.fragment(html)
}

describe('HomePage', () => {
  it('renders the workbench identity and public account links in the shared shell', () => {
    expect(typeof HomePage).toBe('function')
    expect(APP_CONFIG.name).toBe('LLM Test Quality Lab')
    const home = renderHome()
    expect(home.querySelector('header a[href="/"]').textContent).toBe(APP_CONFIG.name)
    expect(home.querySelector('footer').textContent).toContain('v' + APP_CONFIG.version)
    expect(home.querySelector('h1').textContent).toContain('Evaluate LLM-generated Python tests')
    expect(home.textContent).toContain(APP_CONFIG.description)
    expect(home.querySelector('a[href="/login"]').textContent.trim()).toBe('Sign in')
    expect(home.querySelector('a[href="/signup"]').textContent.trim()).toBe('Create account')
  })

  it('explains all four verification stages in order and the provenance and reporting capabilities', () => {
    const home = renderHome()
    const stages = home.querySelectorAll('ol[aria-label="Verification pipeline"] li h3')
    expect([...stages].map((stage) => stage.textContent)).toEqual([
      '1. Inputs & AST Policy', '2. Frozen Snapshot', '3. Controlled Generation', '4. Appendix D Evaluation & Audit',
    ])
    const specs = home.querySelector('[aria-labelledby="workbench-heading"]').textContent
    for (const term of ['Immutable provenance', 'SHA-256', 'Schema-validated prompts', 'USER_CUSTOM',
      'Fail-closed execution', 'Structured audit & reports', 'CSV or JSON']) {
      expect(specs).toContain(term)
    }
  })

  it.each([
    [undefined, 'Checking API…'],
    [{ status: 'ok' }, 'API online'],
    [{ status: 'degraded' }, 'API unavailable'],
  ])('keeps sandbox policy independent of API health %j', (health, label) => {
    const home = renderHome(health)
    expect(home.querySelector('[role="status"]').textContent.trim()).toBe(label)
    expect(home.textContent).toContain('Sandbox policy: Fail-closed')
    expect(home.textContent).toContain('Untrusted Python execution disabled pending security review')
  })
})
