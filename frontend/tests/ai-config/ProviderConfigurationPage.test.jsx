// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Outlet, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ProviderConfigurationPage } from '../../src/features/ai-config/ProviderConfigurationPage'

const session = { accessToken: 'test-token' }
const onExpire = vi.fn()
const path = '/projects/project-1/ai-configs'
const catalog = [
  { id: 'groq', label: 'Groq', auth_scheme: 'Bearer header' },
  { id: 'gemini', label: 'Google Gemini', auth_scheme: 'x-goog-api-key header' },
  { id: 'openrouter', label: 'OpenRouter', auth_scheme: 'Bearer header' },
]
const defaultParams = { temperature: 0, max_tokens: 2048, top_p: 1, seed: null, timeout_seconds: 30 }
const savedConfig = {
  id: 'credential-1',
  project_id: 'project-1',
  provider: 'groq',
  default_model: 'llama-test',
  key_hint: '••••••••1234',
  key_id: 'old-key-id',
  needs_rotation: true,
  default_params: { ...defaultParams, temperature: 0.5, max_tokens: 4096 },
  created_at: '2026-11-30T00:00:00Z',
  updated_at: '2026-11-30T04:00:00Z',
}
const rawKey = 'test-credential-not-a-real-key'
const vaultUnavailable = {
  detail: { code: 'SERVICE_UNAVAILABLE', message: 'Credential encryption key is not configured' },
}
const unauthorized = { detail: { code: 'AUTH_SESSION_INVALID', message: 'Session expired' } }

let container
let root
let queryClient
let fetchMock
let configs
let handleRequest

function response(body, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => body }
}

function get(selector) {
  return container.querySelector(selector)
}

function button(text) {
  return [...container.querySelectorAll('button')].find((item) => item.textContent.trim() === text)
}

async function waitFor(assertion) {
  await vi.waitFor(async () => {
    await act(async () => new Promise((resolve) => setTimeout(resolve, 0)))
    assertion()
  })
}

function typeInto(input, value) {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

function requests(method) {
  return fetchMock.mock.calls.filter(([, request]) => request.method === method)
}

async function renderPage(props = { session, onExpire }, context) {
  await act(async () => {
    root.render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/projects/project-1/ai-config']}>
          <Routes>
            <Route element={<Outlet context={context} />}>
              <Route path="/projects/:projectId/ai-config" element={<ProviderConfigurationPage {...props} />} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )
  })
}

async function select(provider) {
  const option = get(`input[value="${provider}"]`)
  await act(async () => option.click())
}

async function enterKeyAndModel(model = 'my-test-model', apiKey = rawKey) {
  await act(async () => {
    typeInto(get('#ai-model'), model)
    typeInto(get('#ai-secret'), apiKey)
  })
}

async function submit() {
  await act(async () => get('form').requestSubmit())
}

beforeEach(() => {
  localStorage.clear()
  sessionStorage.clear()
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  queryClient = new QueryClient()
  configs = [savedConfig]
  handleRequest = () => undefined
  fetchMock = vi.fn(async (url, request) => {
    const pathname = new URL(url, 'http://localhost').pathname.replace('/api/v1', '')
    const overridden = handleRequest(pathname, request)
    if (overridden) return overridden
    if (pathname === '/projects/project-1') return response({ name: 'Test project' })
    if (request.method === 'GET' && pathname === path + '/providers') return response(catalog)
    if (request.method === 'GET' && pathname === path) return response(configs)
    throw new Error('Unexpected request ' + request.method + ' ' + pathname)
  })
  vi.stubGlobal('fetch', fetchMock)
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
  onExpire.mockReset()
})

afterEach(async () => {
  await act(async () => root.unmount())
  queryClient.clear()
  container.remove()
  vi.unstubAllGlobals()
})

describe('AI provider configuration', () => {
  it('loads the catalog and saved metadata and prefills the selected configuration', async () => {
    await renderPage()
    await waitFor(() => expect(get('article h3')?.textContent).toBe('groq'))
    expect(requests('GET').map(([url, request]) => [new URL(url).pathname, request.headers.Authorization]).sort())
      .toEqual([['/api/v1' + path, 'Bearer test-token'], ['/api/v1' + path + '/providers', 'Bearer test-token']])
    expect([...container.querySelectorAll('input[type=radio]')].map(({ value }) => value))
      .toEqual(['groq', 'gemini', 'openrouter'])
    expect(get('label:has(input[value=gemini])').textContent).toContain('x-goog-api-key header')
    expect(get('article').textContent).toContain(savedConfig.key_hint)
    expect(get('article').textContent).toContain(savedConfig.key_id)
    expect(get('article').textContent).toContain('Needs rotation')
    expect(get('article time').dateTime).toBe(savedConfig.updated_at)
    expect([...get('nav[aria-label="Breadcrumb"]').querySelectorAll('a')].map((link) => link.getAttribute('href')))
      .toEqual(['/projects', '/projects/project-1'])
    expect(get('[aria-current=page]').textContent).toBe('AI provider configuration')
    expect(get('[role=note]').textContent).toContain('Saving does not call the provider')
    await select('groq')
    expect(get('#ai-model').value).toBe(savedConfig.default_model)
    expect(get('#ai-temperature').value).toBe('0.5')
    expect(get('#ai-max_tokens').value).toBe('4096')
    expect(get('#ai-secret').type).toBe('password')
    expect(get('#ai-secret').value).toBe('')
  })

  it('sends trimmed credentials and numeric parameters, then clears the displayed key', async () => {
    handleRequest = (pathname, request) => {
      if (request.method !== 'PUT' || pathname !== path + '/openrouter') return
      configs = [...configs, { ...savedConfig, id: 'credential-2', provider: 'openrouter', default_model: 'vendor/test:free' }]
      return response(configs.at(-1))
    }
    await renderPage()
    await waitFor(() => expect(get('article')).not.toBeNull())
    await select('openrouter')
    await enterKeyAndModel('  vendor/test:free  ', '  ' + rawKey + '  ')
    await act(async () => {
      get('[aria-label="Show API key"]').click()
      typeInto(get('#ai-top_p'), '0.25')
      typeInto(get('#ai-seed'), '2147483647')
      typeInto(get('#ai-timeout_seconds'), '0.5')
    })
    expect(get('#ai-secret').type).toBe('text')
    await submit()
    await waitFor(() => expect(container.textContent).toContain('Configuration saved.'))

    expect(requests('PUT')).toHaveLength(1)
    const [url, request] = requests('PUT')[0]
    expect(url).toContain(path + '/openrouter')
    expect(request.cache).toBe('no-store')
    expect(request.headers.Authorization).toBe('Bearer test-token')
    expect(JSON.parse(request.body)).toEqual({
      api_key: rawKey,
      default_model: 'vendor/test:free',
      default_params: { ...defaultParams, top_p: 0.25, seed: 2147483647, timeout_seconds: 0.5 },
    })
    expect(get('#ai-secret').value).toBe('')
    expect(get('#ai-secret').type).toBe('password')
    expect(container.innerHTML).not.toContain(rawKey)
    expect(window.location.href).not.toContain(rawKey)
    expect(localStorage.length).toBe(0)
    expect(sessionStorage.length).toBe(0)
    expect(JSON.stringify(queryClient.getQueriesData({ queryKey: ['private'] }))).not.toContain(rawKey)
    expect(queryClient.getMutationCache().getAll()).toHaveLength(0)
    expect([...container.querySelectorAll('article h3')].map((heading) => heading.textContent)).toContain('openrouter')
  })

  it('rejects a numeric Groq default model before sending a request', async () => {
    await renderPage()
    await waitFor(() => expect(get('article')).not.toBeNull())
    await select('groq')
    await enterKeyAndModel('2')
    await submit()
    expect(get('#ai-error-default_model').textContent).toContain('at least one letter')
    expect(get('#ai-model').getAttribute('aria-invalid')).toBe('true')
    expect(requests('PUT')).toHaveLength(0)
  })

  it.each(['models/gemini-test', 'gemini-test:latest'])('rejects the Gemini model %s before sending a request', async (model) => {
    await renderPage()
    await waitFor(() => expect(get('article')).not.toBeNull())
    await select('gemini')
    await enterKeyAndModel(model)
    await submit()
    expect(get('#ai-error-default_model').textContent).toContain('without slashes or colons')
    expect(get('#ai-model').getAttribute('aria-invalid')).toBe('true')
    expect(requests('PUT')).toHaveLength(0)
  })

  it('rejects out-of-range API key and generation parameters', async () => {
    await renderPage()
    await waitFor(() => expect(get('article')).not.toBeNull())
    await select('openrouter')
    await enterKeyAndModel('valid-model', 'x'.repeat(513))
    await act(async () => {
      typeInto(get('#ai-temperature'), '2.01')
      typeInto(get('#ai-max_tokens'), '2.5')
      typeInto(get('#ai-top_p'), '-0.1')
      typeInto(get('#ai-seed'), '2147483648')
      typeInto(get('#ai-timeout_seconds'), '0')
    })
    await submit()
    for (const id of ['secret', 'temperature', 'max_tokens', 'top_p', 'seed', 'timeout_seconds']) {
      expect(get('#ai-' + id).getAttribute('aria-invalid')).toBe('true')
    }
    expect(requests('PUT')).toHaveLength(0)
  })

  it('associates server validation messages with inputs and ignores echoed raw key text', async () => {
    handleRequest = (_pathname, request) => request.method === 'PUT' ? response({
      detail: {
        code: 'INPUT_INVALID',
        message: 'Rejected ' + rawKey,
        fields: { model: 'Invalid model from server', api_key: 'Rejected ' + rawKey, 'default_params.top_p': 'Invalid top P from server' },
      },
    }, 422) : undefined
    await renderPage()
    await waitFor(() => expect(get('article')).not.toBeNull())
    await select('groq')
    await enterKeyAndModel()
    await submit()
    for (const [id, text] of [['model', 'Invalid model from server'], ['secret', 'Rejected [REDACTED]'], ['top_p', 'Invalid top P from server']]) {
      const error = document.getElementById(get('#ai-' + id).getAttribute('aria-describedby'))
      expect(error.textContent).toBe(text)
    }
    expect(container.textContent).not.toContain(rawKey)
  })

  it('keeps the catalog and deletion available when listing credentials returns 503, then retries', async () => {
    let configured = false
    handleRequest = (pathname, request) => {
      if (pathname === path && request.method === 'GET' && !configured) return response(vaultUnavailable, 503)
      if (pathname === path + '/groq' && request.method === 'DELETE') {
        configs = []
        return { ok: true, status: 204, json: async () => { throw new SyntaxError('No response body') } }
      }
    }
    await renderPage()
    await waitFor(() => expect(button('Delete groq')).toBeDefined())
    expect(container.textContent).toContain('CREDENTIAL_ENCRYPTION_KEYS')
    expect(get('input[value=gemini]').matches(':disabled')).toBe(false)
    expect(button('Save configuration').disabled).toBe(true)
    await act(async () => button('Delete groq').click())
    expect(requests('DELETE')).toHaveLength(0)
    await act(async () => button('Confirm delete').click())
    await waitFor(() => expect(container.textContent).toContain('Credential deleted.'))
    expect(requests('DELETE')[0][0]).toContain(path + '/groq')
    expect(container.textContent).toContain('CREDENTIAL_ENCRYPTION_KEYS')
    expect(button('Delete groq')).toBeUndefined()

    configured = true
    await waitFor(() => expect(button('Retry').disabled).toBe(false))
    await act(async () => button('Retry').click())
    await waitFor(() => expect(container.textContent).toContain('No saved credentials.'))
    expect(container.textContent).not.toContain('CREDENTIAL_ENCRYPTION_KEYS')
  })

  it.each([
    ['PUT', 'Save configuration'],
    ['POST', 'Rotate Encryption'],
  ])('offers a vault retry after a 503 during %s without disabling Delete', async (method, action) => {
    handleRequest = (_pathname, request) => request.method === method ? response(vaultUnavailable, 503) : undefined
    await renderPage()
    await waitFor(() => expect(get('article')).not.toBeNull())
    if (method === 'PUT') {
      await select('groq')
      await enterKeyAndModel()
    }
    await act(async () => button(action).click())
    expect(container.textContent).toContain('CREDENTIAL_ENCRYPTION_KEYS')
    expect(button('Delete').disabled).toBe(false)
    await act(async () => button('Retry').click())
    await waitFor(() => expect(container.textContent).not.toContain('CREDENTIAL_ENCRYPTION_KEYS'))
    expect(button(action).matches(':disabled')).toBe(false)
  })

  it('rotates encryption and replaces the key ID and warning with updated metadata', async () => {
    handleRequest = (pathname, request) => {
      if (pathname !== path + '/groq/rotate-encryption' || request.method !== 'POST') return
      configs = [{ ...savedConfig, key_id: 'active-key-id', needs_rotation: false, updated_at: '2026-11-30T05:00:00Z' }]
      return response(configs[0])
    }
    await renderPage()
    await waitFor(() => expect(button('Rotate Encryption')).toBeDefined())
    await act(async () => button('Rotate Encryption').click())
    await waitFor(() => expect(get('article').textContent).toContain('active-key-id'))
    expect(requests('POST')).toHaveLength(1)
    expect(requests('POST')[0][1].body).toBeUndefined()
    expect(get('article').textContent).not.toContain('Needs rotation')
    expect(get('article time').dateTime).toBe(configs[0].updated_at)
  })

  it('cancels or confirms inline deletion and removes the card on 204', async () => {
    handleRequest = (pathname, request) => {
      if (pathname !== path + '/groq' || request.method !== 'DELETE') return
      configs = []
      return { ok: true, status: 204, json: async () => { throw new SyntaxError('No response body') } }
    }
    await renderPage()
    await waitFor(() => expect(button('Delete')).toBeDefined())
    await act(async () => button('Delete').click())
    expect(container.textContent).toContain('Delete the saved credential for Groq?')
    await act(async () => button('Cancel').click())
    expect(requests('DELETE')).toHaveLength(0)
    await act(async () => button('Delete').click())
    await act(async () => button('Confirm delete').click())
    await waitFor(() => expect(get('article')).toBeNull())
    expect(container.textContent).toContain('No saved credentials.')
    expect(requests('DELETE')).toHaveLength(1)
    expect(requests('DELETE')[0][0]).toContain(path + '/groq')
  })

  it('calls onExpire with the session on a 401 while loading', async () => {
    handleRequest = (pathname) => pathname === path ? response(unauthorized, 401) : undefined
    await renderPage()
    await waitFor(() => expect(onExpire).toHaveBeenCalledExactlyOnceWith(session))
    expect(container.textContent).toContain('Your session has expired')
  })

  it('calls onExpire after a refreshed save still returns 401 and clears the key', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    handleRequest = (_pathname, request) => request.method === 'PUT' ? response(unauthorized, 401) : undefined
    await renderPage({ session, onRefresh, onExpire })
    await waitFor(() => expect(get('article')).not.toBeNull())
    await select('groq')
    await enterKeyAndModel()
    await submit()
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
    expect(requests('PUT').map(([, request]) => request.headers.Authorization)).toEqual(['Bearer test-token', 'Bearer refreshed-token'])
    expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    expect(get('#ai-secret').value).toBe('')
  })

  it('uses the workspace session and refresh callback when mounted without props', async () => {
    const onRefresh = vi.fn(async () => ({ accessToken: 'refreshed-token' }))
    handleRequest = (pathname, request) => pathname === path && request.headers.Authorization === 'Bearer test-token'
      ? response(unauthorized, 401) : undefined
    await renderPage({}, { session, onRefresh })
    await waitFor(() => expect(get('article h3')?.textContent).toBe('groq'))
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
    const listCalls = requests('GET').filter(([url]) => url.endsWith(path))
    expect(listCalls.map(([, request]) => request.headers.Authorization)).toEqual(['Bearer test-token', 'Bearer refreshed-token'])
  })

  it('clears the key and aborts a pending save on unmount', async () => {
    handleRequest = (_pathname, request) => {
      if (request.method !== 'PUT') return
      return new Promise((_resolve, reject) => {
        request.signal.addEventListener('abort', () => reject(request.signal.reason), { once: true })
      })
    }
    await renderPage()
    await waitFor(() => expect(get('article')).not.toBeNull())
    await select('groq')
    await enterKeyAndModel()
    const input = get('#ai-secret')
    await submit()
    const signal = requests('PUT')[0][1].signal
    expect(signal.aborted).toBe(false)
    expect(input.value).toBe(rawKey)
    await act(async () => root.render(null))
    expect(input.value).toBe('')
    expect(signal.aborted).toBe(true)
  })

  it('coalesces concurrent 401 refreshes standalone, reports S2 once when session clears to null, and recovers on S3', async () => {
    const s1 = { accessToken: 'access-1' }
    const s2 = { accessToken: 'access-2' }
    const s3 = { accessToken: 'access-3' }
    const onRefresh = vi.fn(async () => s2)
    let setSessionExternal

    handleRequest = (_pathname, request) => {
      const auth = request.headers.Authorization
      if (auth === 'Bearer access-1' || auth === 'Bearer access-2') {
        return response(unauthorized, 401)
      }
      return undefined
    }

    function Harness() {
      const [currentSession, setCurrentSession] = useState(s1)
      setSessionExternal = setCurrentSession
      const handleExpire = (expiredSession) => {
        onExpire(expiredSession)
        setCurrentSession(null)
      }
      return <ProviderConfigurationPage session={currentSession} onRefresh={onRefresh} onExpire={handleExpire} />
    }

    await act(async () => {
      root.render(
        <QueryClientProvider client={queryClient}>
          <MemoryRouter initialEntries={['/projects/project-1/ai-config']}>
            <Routes>
              <Route path="/projects/:projectId/ai-config" element={<Harness />} />
            </Routes>
          </MemoryRouter>
        </QueryClientProvider>,
      )
    })

    await waitFor(() => {
      expect(onRefresh).toHaveBeenCalledTimes(1)
      expect(onExpire).toHaveBeenCalledTimes(1)
    })
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(s1)
    expect(onExpire).toHaveBeenCalledExactlyOnceWith(s2)
    expect(container.textContent).toContain('Your session has expired. Sign in again.')

    await act(async () => setSessionExternal(s3))
    await waitFor(() => expect(get('article h3')?.textContent).toBe('groq'))
    expect(container.textContent).not.toContain('Your session has expired. Sign in again.')
  })

  it('auto-loads available models for a saved provider and lets the user pick one', async () => {
    configs = [savedConfig]
    handleRequest = (url, request) => {
      if (request.method === 'GET' && url === `${path}/groq/models`) {
        return response({
          provider: 'groq',
          source: 'saved_key',
          models: [
            { id: 'llama-3.3-70b-versatile', label: 'Llama 3.3 70B', context_length: 131072 },
            { id: 'gemma2-9b-it', label: 'Gemma 2 9B', context_length: 8192 },
          ],
        })
      }
      return undefined
    }

    await renderPage()
    await waitFor(() => expect(get('input[value="groq"]')).toBeTruthy())
    await act(async () => get('input[value="groq"]').click())
    await waitFor(() => expect(container.textContent).toContain('2 models available (saved key)'))

    await act(async () => get('button[aria-label="Show available models"]').click())
    const options = [...container.querySelectorAll('[role="option"]')]
    expect(options.map((el) => el.textContent)).toHaveLength(2)

    await act(async () => options[0].dispatchEvent(new MouseEvent('mousedown', { bubbles: true })))
    expect(get('#ai-model').value).toBe('llama-3.3-70b-versatile')
  })

  it('loads available models using an unsaved key without putting the key in query cache and shows auth errors', async () => {
    handleRequest = (url, request) => {
      if (request.method === 'POST' && url === `${path}/gemini/models`) {
        const body = JSON.parse(request.body)
        if (body.api_key === 'bad-key-123456') {
          return response({
            detail: {
              code: 'PROVIDER_UPSTREAM_ERROR',
              message: 'gemini returned HTTP 401: invalid key',
              fields: { upstream_status: '401' },
            },
          }, 502)
        }
        return response({
          provider: 'gemini',
          source: 'provided_key',
          models: [{ id: 'gemini-2.5-flash', label: 'Gemini 2.5 Flash', context_length: 1048576 }],
        })
      }
      return undefined
    }

    await renderPage()
    await waitFor(() => expect(get('input[value="gemini"]')).toBeTruthy())
    await act(async () => get('input[value="gemini"]').click())
    expect(container.textContent).toContain('Enter an API key above and select Load models')

    await act(async () => typeInto(get('#ai-secret'), rawKey))
    await act(async () => button('Load models').click())
    await waitFor(() => expect(container.textContent).toContain('1 model available (entered key)'))
    expect(JSON.stringify(queryClient.getQueryCache().getAll().map((q) => q.queryKey))).not.toContain(rawKey)
    expect(JSON.stringify(queryClient.getQueryCache().getAll().map((q) => q.state.data))).not.toContain(rawKey)

    await act(async () => typeInto(get('#ai-secret'), 'bad-key-123456'))
    await act(async () => button('Refresh models').click())
    await waitFor(() => expect(container.textContent).toContain('The provider rejected the API key.'))
  })
})
