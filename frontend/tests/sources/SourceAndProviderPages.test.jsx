// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { PythonSourcePage } from '../../src/features/sources/PythonSourcePage'

let container
let root
let fetchMock
const session = { accessToken: 'test-token' }
const onExpire = vi.fn()

async function renderScreen(type, onRefresh) {
  await act(async () => {
    root.render(
      <MemoryRouter initialEntries={[`/projects/project-1/${type}`]}>
        <Routes>
          <Route path="/projects/:projectId/sources/new" element={<PythonSourcePage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
        </Routes>
      </MemoryRouter>,
    )
  })
}

function typeInto(input, value) {
  const proto = input instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
  Object.getOwnPropertyDescriptor(proto, 'value').set.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

beforeEach(() => {
  localStorage.clear()
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  fetchMock = vi.fn(async () => ({ ok: true, json: async () => [] }))
  vi.stubGlobal('fetch', fetchMock)
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
  onExpire.mockReset()
})

it('shows the project breadcrumb for Python source', async () => {
  await renderScreen('sources/new')
  const breadcrumb = container.querySelector('nav[aria-label="Breadcrumb"]')
  expect([...breadcrumb.querySelectorAll('a')].map((link) => link.getAttribute('href')))
    .toEqual(['/projects', '/projects/project-1'])
  expect(breadcrumb.querySelector('[aria-current="page"]').textContent).toBe('Python source')
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  vi.unstubAllGlobals()
})

describe('Python source (#27)', () => {
  it('highlights Python tokens without changing the editable source', async () => {
    await renderScreen('sources/new')
    const editor = container.querySelector('#python-code')
    const code = 'def greet():\n    return "<tag>" # comment'
    await act(async () => typeInto(editor, code))
    const preview = container.querySelector('pre[aria-hidden="true"]')
    expect(preview.querySelector('.text-sky-300').textContent).toBe('def')
    expect(preview.querySelector('.text-emerald-300').textContent).toBe('"<tag>"')
    expect(preview.querySelector('tag')).toBeNull()
    expect(editor.value).toBe(code)
  })

  it('disables validation when code is empty', async () => {
    await renderScreen('sources/new')
    expect(container.querySelector('button[type=submit]').disabled).toBe(true)
    expect(container.textContent).toContain('Python source')
  })

  it('saves pasted code and lists it as an uploaded source', async () => {
    fetchMock.mockImplementation(async (_url, options) => ({
      ok: true,
      json: async () => options.method === 'POST'
        ? { source_id: 'source-1', revision: 1, functions: [{ name: 'add', line: 1 }] } : [],
    }))
    await renderScreen('sources/new')
    await act(async () => typeInto(container.querySelector('#python-code'), 'def add(a, b): return a + b'))
    await act(async () => container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
    const [url, options] = fetchMock.mock.calls.find(([, request]) => request.method === 'POST')
    expect(JSON.parse(options.body).code).toContain('def add')
    expect(url).toContain('/projects/project-1/sources')
    expect(container.textContent).toContain('Untitled source source-1')
    expect(container.querySelector('[aria-label="Detected functions"]').textContent).toContain('addLine 1')
  })

  it('renders the server AST signature for detected functions (M10)', async () => {
    fetchMock.mockImplementation(async (_url, options) => ({
      ok: true,
      json: async () => options.method === 'POST'
        ? { source_id: 'source-sig', revision: 1, functions: [{ name: 'add', line: 3, signature: 'add(a: int, b: int = 0) -> int' }] } : [],
    }))
    await renderScreen('sources/new')
    await act(async () => typeInto(container.querySelector('#python-code'), 'def add(a: int, b: int = 0) -> int: return a + b'))
    await act(async () => container.querySelector('form').requestSubmit())
    const detected = container.querySelector('[aria-label="Detected functions"]')
    expect(detected.querySelector('code').textContent).toBe('add(a: int, b: int = 0) -> int')
    expect(detected.textContent).toContain('Line 3')
    expect(detected.textContent).toContain('1 / 500')
  })

  it('saves a new revision of an existing source and browses immutable revisions (M11)', async () => {
    const posts = []
    fetchMock.mockImplementation(async (url, options) => {
      const method = options?.method ?? 'GET'
      if (url.endsWith('/sources') && method === 'GET') {
        return { ok: true, json: async () => [{ id: 's-1', filename: 'calc.py', current_revision: 2 }] }
      }
      if (url.endsWith('/sources/s-1/versions') && method === 'POST') {
        posts.push(JSON.parse(options.body))
        return { ok: true, json: async () => ({ source_id: 's-1', revision: 3, sha256: 'c'.repeat(64), functions: [{ name: 'mul', line: 1, signature: 'mul(a, b)' }] }) }
      }
      if (url.endsWith('/sources/s-1/versions') && method === 'GET') {
        return { ok: true, json: async () => [{ revision: 1, sha256: 'a'.repeat(64) }, { revision: 2, sha256: 'b'.repeat(64) }] }
      }
      if (url.endsWith('/sources/s-1/versions/2')) {
        return { ok: true, json: async () => ({ revision: 2, sha256: 'b'.repeat(64), code: 'def add(a, b): return a + b', functions: [{ name: 'add', line: 1, signature: 'add(a, b)' }] }) }
      }
      if (url.endsWith('/sources/s-1/versions/1')) {
        return { ok: true, json: async () => ({ revision: 1, sha256: 'a'.repeat(64), code: 'def old(): pass', functions: [{ name: 'old', line: 1, signature: 'old()' }] }) }
      }
      return { ok: true, json: async () => [] }
    })
    await renderScreen('sources/new')
    const fileBtn = await vi.waitFor(() => {
      const btn = [...container.querySelectorAll('button')].find((b) => b.textContent.includes('calc.py'))
      expect(btn).toBeDefined()
      return btn
    })
    await act(async () => fileBtn.click())
    await vi.waitFor(() => expect(container.querySelector('#python-code').value).toBe('def add(a, b): return a + b'))
    const save = container.querySelector('[data-tour="sources-save"]')
    expect(save.textContent).toContain('Save new revision')
    expect(save.disabled).toBe(true)
    expect(container.textContent).toContain('SHA-256: bbbbbbbbbbbb')

    const selector = container.querySelector('select[aria-label="Source revision"]')
    expect([...selector.options].map((option) => option.value)).toEqual(['2', '1'])
    await act(async () => {
      selector.value = '1'
      selector.dispatchEvent(new Event('change', { bubbles: true }))
    })
    await vi.waitFor(() => expect(container.querySelector('#python-code').value).toBe('def old(): pass'))
    expect(container.querySelector('#python-code').readOnly).toBe(true)
    expect(container.querySelector('[data-tour="sources-save"]')).toBeNull()
    expect(container.textContent).toContain('Rev. 1 · Read-only')

    await act(async () => {
      const latest = container.querySelector('select[aria-label="Source revision"]')
      latest.value = '2'
      latest.dispatchEvent(new Event('change', { bubbles: true }))
    })
    await vi.waitFor(() => expect(container.querySelector('#python-code').readOnly).toBe(false))
    await act(async () => typeInto(container.querySelector('#python-code'), 'def mul(a, b): return a * b'))
    await act(async () => container.querySelector('form').requestSubmit())
    expect(posts).toEqual([{ code: 'def mul(a, b): return a * b' }])
    await vi.waitFor(() => expect(container.textContent).toContain('Revision 3 saved.'))
    expect(container.querySelector('[aria-label="Detected functions"] code').textContent).toBe('mul(a, b)')
    expect([...container.querySelector('select[aria-label="Source revision"]').options].map((option) => option.value)).toEqual(['3', '2', '1'])
    expect(container.querySelector('[aria-label="Uploaded files"]').textContent).toContain('Rev. 3')
  })

  it('saves multiple Python files and retries only the failed file', async () => {
    fetchMock.mockImplementation(async (_url, options) => {
      if (options.method !== 'POST') return { ok: true, json: async () => [] }
      const code = options.headers['Content-Type'] === 'text/x-python' ? await options.body.text() : JSON.parse(options.body).code
      if (code === 'def broken(') {
        return { ok: false, status: 422, json: async () => ({ detail: 'Syntax error' }) }
      }
      return { ok: true, json: async () => ({ source_id: code, revision: 1 }) }
    })
    await renderScreen('sources/new')
    const upload = container.querySelector('input[type=file]')
    const code = 'def uploaded(): return 1'
    expect(upload.multiple).toBe(true)
    Object.defineProperty(upload, 'files', { value: [
      { name: 'sample.py', size: code.length, text: async () => code },
      { name: 'broken.py', size: 11, text: async () => 'def broken(' },
    ] })
    await act(async () => upload.dispatchEvent(new Event('change', { bubbles: true })))
    expect(container.querySelector('#python-code').value).toBe(code)
    await act(async () => container.querySelector('form').requestSubmit())
    expect(container.querySelector('[aria-label="Uploaded files"]').textContent).toContain('sample.py')
    expect(container.querySelector('[role=alert]').textContent).toContain('Syntax error')
    await act(async () => typeInto(container.querySelector('#python-code'), 'def fixed(): pass'))
    await act(async () => container.querySelector('form').requestSubmit())
    expect(container.querySelector('[aria-label="Uploaded files"]').textContent).toContain('broken.py')
    const posts = fetchMock.mock.calls.map(([, options]) => options).filter(({ method }) => method === 'POST')
    expect(posts).toHaveLength(3)
    expect(posts[0].body).toBe(upload.files[0])
    expect(posts[1].body).toBe(upload.files[1])
    expect(posts[0].headers).toMatchObject({ 'Content-Type': 'text/x-python', 'X-Filename': 'sample.py' })
    expect(posts.filter(({ body }) => body === upload.files[0])).toHaveLength(1)
    expect(posts[2].headers['Content-Type']).toBe('application/json')
    expect(JSON.parse(posts[2].body)).toEqual({ code: 'def fixed(): pass' })
    expect(container.textContent).toContain('1 MiB')
    expect(container.textContent).toContain('KiB')
  })

  it('shows syntax validation feedback from API', async () => {
    fetchMock.mockImplementation(async (_url, options) => options.method === 'POST'
      ? { ok: false, status: 422, json: async () => ({ detail: 'Syntax error on line 1' }) }
      : { ok: true, json: async () => [] })
    await renderScreen('sources/new')
    await act(async () => typeInto(container.querySelector('#python-code'), 'def broken('))
    await act(async () => container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
    await vi.waitFor(() => expect(container.querySelector('[role=alert]')?.textContent).toContain('Syntax error'))
    expect(container.querySelector('.bg-red-950.text-red-200')?.textContent).toBe('1')
  })

  it('refreshes 401 on listPythonSources and calls onExpire(refreshed) if retry still returns 401', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    fetchMock.mockImplementation(async (_url, options) => {
      if (options?.headers?.Authorization === 'Bearer refreshed-token') {
        return { ok: true, json: async () => [{ id: 's-1', filename: 'ok.py', current_revision: 1 }] }
      }
      return { ok: false, status: 401 }
    })

    await renderScreen('sources/new', onRefresh)
    await vi.waitFor(() => expect(container.querySelector('[aria-label="Uploaded files"]').textContent).toContain('ok.py'))
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
    expect(onExpire).not.toHaveBeenCalled()

    // Second scenario: retry also returns 401 -> onExpire(refreshed)
    onRefresh.mockClear()
    fetchMock.mockResolvedValue({ ok: false, status: 401 })
    await act(async () => root.unmount())
    root = createRoot(container)
    await renderScreen('sources/new', onRefresh)
    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    })
  })

  it('reuses refreshed token across multi-file batch uploads and expires with refreshed session on second 401', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    const postAuthHeaders = []
    fetchMock.mockImplementation(async (_url, options) => {
      if (options?.method !== 'POST') return { ok: true, json: async () => [] }
      postAuthHeaders.push(options.headers.Authorization)
      if (options.headers.Authorization === 'Bearer test-token') {
        return { ok: false, status: 401 }
      }
      const code = options.headers['Content-Type'] === 'text/x-python' ? await options.body.text() : JSON.parse(options.body).code
      return { ok: true, json: async () => ({ source_id: code, revision: 1 }) }
    })

    await renderScreen('sources/new', onRefresh)
    const upload = container.querySelector('input[type=file]')
    Object.defineProperty(upload, 'files', {
      value: [
        { name: 'one.py', size: 18, text: async () => 'def one(): return 1' },
        { name: 'two.py', size: 18, text: async () => 'def two(): return 2' },
      ],
    })
    await act(async () => upload.dispatchEvent(new Event('change', { bubbles: true })))
    await act(async () => container.querySelector('form').requestSubmit())

    await vi.waitFor(() => {
      expect(container.querySelector('[aria-label="Uploaded files"]').textContent).toContain('two.py')
    })
    // File 1 failed with test-token, refreshed once, retried with refreshed-token; File 2 immediately used refreshed-token
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
    expect(postAuthHeaders).toEqual(['Bearer test-token', 'Bearer refreshed-token', 'Bearer refreshed-token'])

    // Now test second 401 on createPythonSource expiring with refreshed
    onRefresh.mockClear()
    fetchMock.mockImplementation(async (_url, options) => (
      options?.method === 'POST' ? { ok: false, status: 401 } : { ok: true, json: async () => [] }
    ))
    await act(async () => typeInto(container.querySelector('#python-code'), 'def fail(): pass'))
    await act(async () => container.querySelector('form').requestSubmit())
    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    })
  })

  it('refreshes and expires with refreshed session on getPythonSource and prevents synchronous double-submit', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    fetchMock.mockImplementation(async (url, options) => {
      if (url.endsWith('/sources') && (!options?.method || options.method === 'GET')) {
        return { ok: true, json: async () => [{ id: 's-1', filename: 'mod.py', current_revision: 1 }] }
      }
      if (url.includes('/sources/s-1')) {
        return options.headers.Authorization === 'Bearer refreshed-token'
          ? { ok: true, json: async () => ({ code: 'def mod(): return 42', functions: [] }) }
          : { ok: false, status: 401 }
      }
      return { ok: true, json: async () => ({ source_id: 's-new', revision: 1 }) }
    })

    await renderScreen('sources/new', onRefresh)
    const fileBtn = await vi.waitFor(() => {
      const btn = [...container.querySelectorAll('button')].find((b) => b.textContent.includes('mod.py'))
      expect(btn).toBeDefined()
      return btn
    })
    await act(async () => fileBtn.click())
    await vi.waitFor(() => expect(container.querySelector('#python-code').value).toBe('def mod(): return 42'))
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)

    // Now test getPythonSource second 401 -> onExpire(refreshed)
    onRefresh.mockClear()
    onExpire.mockClear()
    fetchMock.mockImplementation(async (url, options) => {
      if (url.endsWith('/sources') && (!options?.method || options.method === 'GET')) {
        return { ok: true, json: async () => [{ id: 's-2', filename: 'mod2.py', current_revision: 1 }] }
      }
      if (url.includes('/sources/s-2')) return { ok: false, status: 401 }
      return { ok: true, json: async () => [] }
    })
    await act(async () => root.unmount())
    root = createRoot(container)
    await renderScreen('sources/new', onRefresh)
    const fileBtn2 = await vi.waitFor(() => {
      const btn = [...container.querySelectorAll('button')].find((b) => b.textContent.includes('mod2.py'))
      expect(btn).toBeDefined()
      return btn
    })
    await act(async () => fileBtn2.click())
    await vi.waitFor(() => expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed))

    // Synchronous double-submit guard on createPythonSource
    let finishPost
    fetchMock.mockImplementation(async (_url, options) => {
      if (options?.method === 'POST') {
        return new Promise((resolve) => {
          finishPost = () => resolve({ ok: true, json: async () => ({ source_id: 's-once', revision: 1, functions: [] }) })
        })
      }
      return { ok: true, json: async () => [] }
    })
    await act(async () => root.unmount())
    root = createRoot(container)
    await renderScreen('sources/new', onRefresh)
    await act(async () => typeInto(container.querySelector('#python-code'), 'def once(): pass'))
    const form = container.querySelector('form')
    await act(async () => {
      form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
      form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })
    expect(fetchMock.mock.calls.filter(([, opts]) => opts?.method === 'POST')).toHaveLength(1)
    await act(async () => finishPost())
  })
})
