// @vitest-environment jsdom
import { notifyManager, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ExperimentSetupPage } from '../../src/features/experiments/ExperimentSetupPage'
import WorkspaceLayout from '../../src/components/layout/WorkspaceLayout'

const session = { accessToken: 'example-token' }
const source = { id: 'source-1', filename: 'math.py', current_revision: 2 }
const other = { id: 'source-2', filename: 'strings.py', current_revision: 1 }
const functions = [{ name: 'add', line: 1 }, { name: 'multiply', line: 9 }]
const dataset = { id: 'dataset-1', current_revision: 3 }
const providers = [{ id: 'groq', label: 'Groq' }, { id: 'openrouter', label: 'OpenRouter' }]
const groqCatalog = { provider: 'groq', source: 'saved_key', models: [{ id: 'model-b', label: 'Model B' }] }
const parameters = { temperature: 0, max_tokens: 2048, top_p: 1, seed: null, timeout_seconds: 30 }
const config = {
  source_id: source.id, source_revision: 2, function_names: ['multiply'],
  dataset_id: null, dataset_revision: null, selected_rows: null,
  models: [{ provider: 'groq', model: 'model-a' }], strategies: ['L2'], repeats: 3, parameters,
}
const draft = { id: 'draft-1', name: 'Saved benchmark', config, run_count: 3 }
const prompt = (strategy, version = 1) => ({
  strategy, version, status: 'APPROVED', origin: 'USER_CUSTOM', sha256: String(version).repeat(64),
  schema_version: 'v1', output_schema: { type: 'object', properties: { code: { type: 'string' } } },
})
const ready = { normalized_config: config, run_count: 3, can_freeze: true, missing_credentials: [], unapproved_strategies: [] }
const blocked = { ...ready, run_count: 7, can_freeze: false, missing_credentials: ['groq'], unapproved_strategies: ['L2'] }
const storageKey = 'test-quality-lab:experiment-draft:project-1'
const onExpire = vi.fn()
let container
let root
let client
let fetchMock

beforeEach(() => {
  sessionStorage.clear()
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  notifyManager.setScheduler(queueMicrotask)
  fetchMock = vi.fn(async (url) => {
    if (url.endsWith('/projects/project-1')) return Response.json({ name: 'Coverage project' })
    if (url.includes('/prompts/')) return Response.json([prompt(url.split('/').at(-2))])
    if (url.endsWith('/datasets')) return Response.json([dataset])
    if (url.endsWith('/ai-configs/providers')) return Response.json(providers)
    if (url.endsWith('/ai-configs')) return Response.json([{ provider: 'groq', default_model: 'model-a' }])
    if (url.endsWith('/ai-configs/groq/models')) return Response.json(groqCatalog)
    if (url.endsWith('/ai-configs/openrouter/models')) return Response.json({
      provider: 'openrouter', source: 'public', models: [{ id: 'vendor/model', label: 'Vendor model' }],
    })
    if (url.endsWith('/experiments/draft-1')) return Response.json(draft)
    if (url.endsWith('/source-1/versions/1')) return Response.json({ functions })
    if (url.endsWith('/sources')) return Response.json([source, other])
    if (url.endsWith('/source-1/versions/2')) return Response.json({ functions })
    if (url.endsWith('/source-2/versions/1')) return Response.json({ functions: [{ name: 'join', line: 2 }] })
    throw Error('Unexpected request')
  })
  vi.stubGlobal('fetch', fetchMock)
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
  client = new QueryClient()
  onExpire.mockClear()
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  client.clear()
  notifyManager.setScheduler((callback) => setTimeout(callback, 0))
  sessionStorage.clear()
  vi.unstubAllGlobals()
})

function LocationProbe() {
  const { pathname, search, state } = useLocation()
  return <div hidden data-testid="location">{JSON.stringify({ pathname, search, state })}</div>
}

async function renderWizard(path = '/projects/project-1/experiments/new', onRefresh) {
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <LocationProbe />
        <Routes>
          <Route element={<WorkspaceLayout session={session} onRefresh={onRefresh} />}>
            <Route path="/projects/:projectId" element={<h1>Project details</h1>} />
            <Route path="/projects/:projectId/generation" element={<h1>Generation</h1>} />
            <Route path="/projects/:projectId/experiments/new" element={<ExperimentSetupPage session={session} onExpire={onExpire} />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  ))
}

const get = (selector) => container.querySelector(selector)
const button = (label) => [...container.querySelectorAll('button')].find((item) => item.textContent.trim() === label)

async function setInput(selector, value) {
  const element = get(selector)
  await act(async () => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(element), 'value').set.call(element, value)
    element.dispatchEvent(new Event(element instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }))
  })
}

async function pressModelKey(key) {
  await act(async () => get('#experiment-models').dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })))
}

async function pasteModels(text) {
  const paste = new Event('paste', { bubbles: true, cancelable: true })
  Object.defineProperty(paste, 'clipboardData', { value: { getData: () => text } })
  await act(async () => get('#experiment-models').dispatchEvent(paste))
  expect(paste.defaultPrevented).toBe(true)
}

async function addModels(...values) {
  for (const value of values) {
    await setInput('#experiment-models', value)
    await pressModelKey('Enter')
  }
}

async function selectSource(id) {
  await vi.waitFor(() => expect(get('#experiment-source')).not.toBeNull())
  await setInput('#experiment-source', id)
  await vi.waitFor(() => expect(get('input[type=checkbox]')).not.toBeNull())
}

const location = () => JSON.parse(get('[data-testid=location]').textContent)
const requests = (method, suffix) => fetchMock.mock.calls.filter(([url, options]) =>
  options.method === method && url.endsWith(suffix))

function intercept(suffix, handler) {
  const fallback = fetchMock.getMockImplementation()
  fetchMock.mockImplementation((url, options) => url.endsWith(suffix) ? handler(options) : fallback(url, options))
}

const apiError = (status, code, message, fields = {}) => Response.json({ detail: { code, message, fields } }, { status })

async function click(label) {
  await act(async () => button(label).click())
}

async function openConfigure(onRefresh) {
  await renderWizard(undefined, onRefresh)
  await selectSource(source.id)
  await click('Select all functions')
  await click('Continue')
  await vi.waitFor(() => expect(get('#experiment-provider').value).toBe('groq'))
  await setInput('#experiment-name', 'Benchmark')
}

async function reviewSaved() {
  await renderWizard('/projects/project-1/experiments/new?experiment=draft-1')
  await vi.waitFor(() => expect(get('input[type=checkbox]:checked')).not.toBeNull())
  await click('Continue')
  await click('Continue')
}

describe('Experiment setup wizard', () => {
  it('loads the saved draft from the server before offering explicit recovery', async () => {
    sessionStorage.setItem(storageKey + ':draft-1', JSON.stringify({
      version: 1, source: { id: other.id, revision: 1 }, functions: [{ name: 'join', line: 2 }],
      models: ['legacy-model'], strategies: ['L1'], repeats: 8,
    }))
    intercept('/experiments/draft-1', () => Response.json({ ...draft, config: {
      ...config, source_revision: 1, dataset_id: dataset.id, dataset_revision: 2, selected_rows: [5],
      parameters: { ...parameters, seed: 7 },
    } }))
    await renderWizard('/projects/project-1/experiments/new?source=source-2&experiment=draft-1')
    await vi.waitFor(() => expect([...container.querySelectorAll('input[type=checkbox]')].map((item) => item.checked))
      .toEqual([false, true]))
    expect(get('#experiment-source').value).toBe(source.id)
    expect(requests('GET', '/source-1/versions/1')).toHaveLength(1)
    expect(button('Recover unsaved draft')).not.toBeUndefined()
    await click('Continue')
    expect(get('[aria-label="Remove groq/model-a"]')).not.toBeNull()
    expect(get('#experiment-dataset').selectedOptions[0].textContent).toContain('Revision 2')
    expect(get('#experiment-seed').value).toBe('7')
    expect(get('#experiment-repeats').value).toBe('3')
    expect(get('[aria-live="polite"]').textContent).toBe('3')

    await click('Recover unsaved draft')
    await vi.waitFor(() => expect(get('input[type=checkbox]:checked')).not.toBeNull())
    expect(get('#experiment-source').value).toBe(other.id)
    await click('Continue')
    expect(get('#experiment-repeats').value).toBe('8')
    expect(get('[aria-label^="Remove "]')).toBeNull()
    await setInput('#experiment-provider', 'openrouter')
    await click('legacy-model')
    await click('Add model')
    expect(get('[aria-label="Remove openrouter/legacy-model"]')).not.toBeNull()
  })

  it('opens the wizard from the current project sidebar and highlights its link', async () => {
    await renderWizard('/projects/project-1')
    const setup = get('nav[aria-label="Workspace"] a[href="/projects/project-1/experiments/new"]')
    expect(setup.textContent.trim()).toBe('Set up experiment')
    await act(async () => setup.click())
    expect(get('main h1').textContent).toBe('Set up experiment')
    expect(setup.getAttribute('aria-current')).toBe('page')
    await vi.waitFor(() => expect(get('nav[aria-label="Breadcrumb"]').textContent)
      .toContain('Projects/Coverage project/Set up experiment'))
  })

  it('validates server run count and blockers, creates a draft, then patches dirty edits', async () => {
    let persisted
    let releaseCreate
    const create = new Promise((resolve) => { releaseCreate = resolve })
    intercept('/experiments/validate', () => Response.json(blocked))
    intercept('/experiments', async ({ body }) => {
      const submitted = JSON.parse(body)
      expect(submitted).toEqual({ name: 'Benchmark', config: {
        ...config, function_names: ['add', 'multiply'], strategies: ['L1'], repeats: 1,
        dataset_id: dataset.id, dataset_revision: 3, selected_rows: null,
        models: [{ provider: 'groq', model: 'model-a' }, { provider: 'openrouter', model: 'model-a' }],
        parameters: { ...parameters, temperature: 0.4, max_tokens: 4096, top_p: 0.8, seed: 12, timeout_seconds: 45 },
      } })
      persisted = { ...draft, ...submitted, config: { ...submitted.config, selected_rows: [4] } }
      await create
      return Response.json(persisted, { status: 201 })
    })
    intercept('/experiments/draft-1', ({ method, body }) => {
      if (method === 'PATCH') persisted = { ...persisted, ...JSON.parse(body) }
      return Response.json(persisted)
    })
    await openConfigure()
    for (const endpoint of ['/sources', '/datasets', '/ai-configs/providers', '/ai-configs']) {
      expect(requests('GET', endpoint)).toHaveLength(1)
    }
    expect(get('#experiment-temperature').value).toBe('0')
    expect(get('#experiment-max_tokens').value).toBe('2048')
    expect(get('#experiment-top_p').value).toBe('1')
    expect(get('#experiment-seed').value).toBe('')
    expect(get('#experiment-timeout_seconds').value).toBe('30')
    await click('groq/model-a')
    await setInput('#experiment-provider', 'openrouter')
    await addModels('model-a', 'model-a')
    await setInput('#experiment-dataset', dataset.id)
    await setInput('#experiment-temperature', '0.4')
    await setInput('#experiment-max_tokens', '4096')
    await setInput('#experiment-top_p', '0.8')
    await setInput('#experiment-seed', '12')
    await setInput('#experiment-timeout_seconds', '45')
    await act(async () => get('#experiment-strategies input').click())
    await click('Continue')
    expect(get('[data-testid=matrix-total-runs]').textContent).toBe('4')
    expect(button('Freeze Snapshot').disabled).toBe(true)
    await click('Validate')
    const result = get('[aria-label="Server validation"]')
    expect(result.textContent).toContain('Validated runs: 7')
    expect(result.textContent).toContain('Snapshot cannot be frozen.')
    expect(result.textContent).toContain('Missing credentials: groq')
    expect(result.textContent).toContain('Unapproved strategies: L2')
    expect(result.querySelector('a[href="/projects/project-1/ai-config"]').textContent).toBe('Configure AI credentials')
    expect(result.querySelector('a[href="/projects/project-1/prompts"]').textContent).toBe('Approve prompts')

    const save = button('Save Draft')
    await act(async () => { save.click(); save.click() })
    expect(button('Saving…').disabled).toBe(true)
    expect(requests('POST', '/experiments')).toHaveLength(1)
    await act(async () => releaseCreate())
    await vi.waitFor(() => expect(button('Freeze Snapshot')?.disabled).toBe(false))
    expect(location().search).toBe('?experiment=draft-1')
    expect(button('Save Draft').disabled).toBe(true)
    expect(sessionStorage.getItem(storageKey)).toBeNull()
    await click('Freeze Snapshot')
    expect(requests('POST', '/experiments/draft-1/snapshots')).toHaveLength(0)
    expect(get('[aria-label="Server validation"]').textContent).toContain('Snapshot cannot be frozen.')
    expect(button('Freeze Snapshot').disabled).toBe(true)

    await click('Previous')
    await setInput('#experiment-repeats', '2')
    await click('Continue')
    expect(button('Freeze Snapshot').disabled).toBe(true)
    expect(get('[aria-label="Server validation"]')).toBeNull()
    const patch = button('Save Draft')
    await act(async () => { patch.click(); patch.click() })
    const [patchRequest] = requests('PATCH', '/experiments/draft-1')
    expect(requests('PATCH', '/experiments/draft-1')).toHaveLength(1)
    expect(JSON.parse(patchRequest[1].body).config).toMatchObject({ repeats: 2, selected_rows: [4] })
    expect(button('Freeze Snapshot').disabled).toBe(false)
    expect(location().search).toBe('?experiment=draft-1')

    const locationSearch = location().search
    await act(async () => root.unmount())
    client.clear()
    root = createRoot(container)
    await renderWizard('/projects/project-1/experiments/new' + locationSearch)
    await vi.waitFor(() => expect(get('input[type=checkbox]:checked')).not.toBeNull())
    await click('Continue')
    expect(get('#experiment-repeats').value).toBe('2')
  }, 15000)

  it('clears prior function selections when changing source and rejects a matrix over 1,000 runs', async () => {
    await renderWizard()
    await selectSource(source.id)
    await act(async () => button('Select all functions').click())
    await selectSource(other.id)
    await vi.waitFor(() => expect(container.textContent).toContain('join'))
    expect(get('input[type=checkbox]').checked).toBe(false)
    await act(async () => button('Select all functions').click())
    await act(async () => button('Continue').click())
    await vi.waitFor(() => expect(get('#experiment-provider').value).toBe('groq'))
    await setInput('#experiment-name', 'Benchmark')
    await addModels('model-a', 'model-b')
    await setInput('#experiment-repeats', '501')
    await act(async () => get('input[type=checkbox]').click())
    await act(async () => button('Continue').click())
    expect(get('[role=alert]').textContent).toContain('exceeds 1,000 runs')
    expect(button('Save Draft')).toBeUndefined()
  })

  it('links to Python source when there are no saved files', async () => {
    fetchMock.mockImplementation(async (url) =>
      Response.json(url.endsWith('/sources') ? [] : { name: 'Coverage project' }))
    await renderWizard()
    await vi.waitFor(() => expect(container.textContent).toContain('No Python sources yet'))
    expect(get('a[href="/projects/project-1/sources/new"]')).not.toBeNull()
    expect(button('Continue').disabled).toBe(true)
  })

  it('previews experiment matrix with configured functions, L1-L5 options, models, and repetitions in Step 2 (#69)', async () => {
    await openConfigure()

    await addModels('gpt-4o', 'claude-3-5')
    await setInput('#experiment-repeats', '2')
    const choices = container.querySelectorAll('input[type=checkbox]')
    await act(async () => {
      choices[0].click() // L1
      choices[1].click() // L2
    })
    expect(get('[aria-live="polite"]').textContent).toBe('16')

    await act(async () => button('Continue').click())

    // Review / Matrix Preview step
    expect(get('[data-testid="experiment-matrix-preview"]')).not.toBeNull()
    expect(get('[data-testid="matrix-total-runs"]').textContent).toBe('16')
    expect(get('[data-testid="matrix-functions-count"]').textContent).toBe('2')
    expect(get('[data-testid="matrix-models-count"]').textContent).toBe('2')
    expect(get('[data-testid="matrix-status-valid"]').textContent).toContain('Valid Configuration')

    // Check Matrix Grid view
    expect(get('[data-testid="matrix-grid-view"]')).not.toBeNull()

    // Switch to Planned Runs list
    await act(async () => get('[data-testid="tab-matrix-plan"]').click())
    expect(get('[data-testid="matrix-plan-view"]')).not.toBeNull()
    expect(container.querySelectorAll('tbody tr')).toHaveLength(16)
  })

  it.each(['Enter', 'Add model', 'Continue'])('rejects a numeric model on %s without adding it or advancing', async (action) => {
    await openConfigure()
    await act(async () => get('input[type=checkbox]').click())
    await setInput('#experiment-models', '2')
    if (action === 'Enter') await pressModelKey('Enter')
    else await click(action)

    expect(get('#experiment-models-error[role=alert]').textContent).toContain('at least one letter')
    expect(get('#experiment-models').getAttribute('aria-invalid')).toBe('true')
    expect(get('[aria-label="Remove groq/2"]')).toBeNull()
    expect(get('[data-testid="experiment-matrix-preview"]')).toBeNull()
  })

  it('rejects a numeric default from a previously saved provider configuration', async () => {
    intercept('/ai-configs', () => Response.json([{ provider: 'groq', default_model: '2' }]))
    await openConfigure()
    await click('groq/2')
    expect(get('#experiment-models-error[role=alert]').textContent).toContain('at least one letter')
    expect(get('[aria-label="Remove groq/2"]')).toBeNull()
  })

  it('adds a valid pending model on Continue and opens Review', async () => {
    await openConfigure()
    await act(async () => get('input[type=checkbox]').click())
    await setInput('#experiment-models', 'gpt-4o')
    await click('Continue')
    expect(get('[data-testid="matrix-models-count"]').textContent).toBe('1')
    await click('Previous')
    expect(get('[aria-label="Remove groq/gpt-4o"]')).not.toBeNull()
    expect(get('#experiment-models').value).toBe('')
  })

  it('clears a pending model search when changing providers', async () => {
    await openConfigure()
    await setInput('#experiment-models', '2')
    await setInput('#experiment-provider', 'openrouter')
    expect(get('#experiment-models').value).toBe('')
    expect(button('Add model').disabled).toBe(true)
  })

  it.each([
    ['groq', 'bad model', 'at least one letter'],
    ['groq', 'bad..model', 'at least one letter'],
    ['gemini', 'models/gemini-test', 'without slashes or colons'],
    ['gemini', 'gemini-test:latest', 'without slashes or colons'],
  ])('blocks an invalid saved draft target %s/%s on Continue', async (provider, model, message) => {
    intercept('/experiments/draft-1', () => Response.json({
      ...draft, config: { ...config, models: [...config.models, { provider, model }] },
    }))
    await reviewSaved()
    expect(get('#experiment-models-error[role=alert]').textContent).toContain(message)
    expect(get('[data-testid="experiment-matrix-preview"]')).toBeNull()
  })

  it('rejects invalid configuration when model identifier exceeds 120 characters (#69)', async () => {
    await openConfigure()

    const longModel = 'a'.repeat(121)
    await setInput('#experiment-models', longModel)
    await setInput('#experiment-repeats', '2')
    await act(async () => container.querySelector('input[type=checkbox]').click())

    await act(async () => button('Continue').click())
    expect(get('[role=alert]').textContent).toContain('120 characters or fewer')
    expect(button('Save Draft')).toBeUndefined()
  })

  it('rejects invalid configuration when no prompt strategies are selected (#69)', async () => {
    await openConfigure()

    await setInput('#experiment-models', 'gpt-4o')
    await setInput('#experiment-repeats', '2')
    // No checkboxes checked

    await act(async () => button('Continue').click())
    expect(get('[role=alert]').textContent).toContain('Select at least one prompt strategy')
    expect(button('Save Draft')).toBeUndefined()
  })

  it('freezes a clean draft after fresh validation and navigates with only the snapshot ID', async () => {
    intercept('/experiments/validate', () => Response.json(ready))
    intercept('/experiments/draft-1/snapshots', () => Response.json({
      id: 'snapshot/1?new',
      frozen_functions: [{ code: 'def multiply(): pass' }],
      frozen_prompts: [{ user_template: 'test prompt' }],
      frozen_dataset: { rows: [{ input: 'fixture' }] },
    }, { status: 201 }))
    await reviewSaved()
    const freeze = button('Freeze Snapshot')
    await act(async () => { freeze.click(); freeze.click() })
    expect(requests('POST', '/experiments/validate')).toHaveLength(1)
    expect(requests('POST', '/experiments/draft-1/snapshots')).toHaveLength(1)
    expect(requests('POST', '/experiments/draft-1/snapshots')[0][1].body).toBeUndefined()
    expect(get('main h1').textContent).toBe('Generation')
    expect(location()).toEqual({
      pathname: '/projects/project-1/generation', search: '?snapshot=snapshot%2F1%3Fnew', state: null,
    })
  })

  it('stops freeze and requests review when an approved prompt changes', async () => {
    intercept('/experiments/validate', () => Response.json(ready))
    await reviewSaved()
    await vi.waitFor(() => expect(container.textContent).toContain('L2 v1 · prompt_sha256 ' + '1'.repeat(64)))
    expect(container.textContent).toContain('temperature=0')
    expect(container.textContent).toContain('groq/model-a')
    intercept('/prompts/L2/versions', () => Response.json([prompt('L2', 2)]))
    await click('Freeze Snapshot')
    expect(get('[role=alert]').textContent).toContain('Prompt versions changed')
    expect(container.textContent).toContain('L2 v2 · prompt_sha256 ' + '2'.repeat(64))
    expect(requests('POST', '/experiments/draft-1/snapshots')).toHaveLength(0)
  })

  it('refreshes missing approvals on Validate and displays the newly approved version before freeze', async () => {
    intercept('/prompts/L2/versions', () => Response.json([]))
    intercept('/experiments/validate', () => Response.json(ready))
    await reviewSaved()
    await vi.waitFor(() => expect(container.textContent).toContain('No approved USER_CUSTOM version'))
    expect(button('Freeze Snapshot').disabled).toBe(true)
    intercept('/prompts/L2/versions', () => Response.json([prompt('L2', 3)]))
    await click('Validate')
    await vi.waitFor(() => expect(button('Freeze Snapshot').disabled).toBe(false))
    expect(container.textContent).toContain('L2 v3 · prompt_sha256 ' + '3'.repeat(64))
    expect(container.textContent).toContain('Ready to freeze.')
    expect(requests('POST', '/experiments/draft-1/snapshots')).toHaveLength(0)
  })

  it('revalidates after a freeze conflict and shows current prerequisites', async () => {
    const validate = vi.fn()
      .mockResolvedValueOnce(Response.json(ready))
      .mockResolvedValueOnce(Response.json(blocked))
    intercept('/experiments/validate', validate)
    intercept('/experiments/draft-1/snapshots', () => apiError(409, 'PROMPT_NOT_APPROVED', 'Prompt approval changed.'))
    await reviewSaved()
    await click('Freeze Snapshot')
    expect(validate).toHaveBeenCalledTimes(2)
    expect(get('[role=alert]').textContent).toContain('Prompt approval changed.')
    expect(get('[aria-label="Server validation"]').textContent).toContain('Snapshot cannot be frozen.')
    expect(get('a[href="/projects/project-1/prompts"]')).not.toBeNull()
    expect(location().search).toBe('?experiment=draft-1')
  })

  it('loads a newer server draft and requires review before freezing it', async () => {
    let serverDraft = draft
    intercept('/experiments/draft-1', () => Response.json(serverDraft))
    await reviewSaved()
    serverDraft = { ...draft, config: { ...config, repeats: 4 } }
    await click('Freeze Snapshot')
    expect(requests('POST', '/experiments/validate')).toHaveLength(0)
    expect(requests('POST', '/experiments/draft-1/snapshots')).toHaveLength(0)
    expect(get('[role=alert]').textContent).toContain('The draft changed on the server.')
    expect(get('[data-testid=matrix-total-runs]').textContent).toBe('4')
  })

  it('auto-loads the configured provider and adds the selected model only on Add model', async () => {
    await openConfigure()
    expect(requests('GET', '/projects/project-1/ai-configs/groq/models')).toHaveLength(1)
    const input = get('[data-tour="wizard-models"] #experiment-models')
    expect(get('label[for="experiment-models"]').control).toBe(input)
    expect(input.required).toBe(false)
    expect(input.getAttribute('aria-expanded')).toBe('false')
    expect(container.textContent).toContain('1 model available (saved key)')
    await act(async () => get('button[aria-label="Show available models"]').click())
    expect(input.getAttribute('aria-expanded')).toBe('true')
    expect(get('[role=listbox]').id).toBe(input.getAttribute('aria-controls'))
    const option = get('[role=option]')
    expect(option.textContent).toContain('model-b')
    await act(async () => option.dispatchEvent(new MouseEvent('mousedown', { bubbles: true })))
    expect(input.value).toBe('model-b')
    expect(input.getAttribute('aria-expanded')).toBe('false')
    expect(get('[role=listbox]')).toBeNull()
    expect(get('[aria-label="Remove groq/model-b"]')).toBeNull()
    await click('Add model')
    expect(get('[aria-label="Remove groq/model-b"]')).not.toBeNull()
    expect(input.value).toBe('')
  })

  it('loads on demand without a saved config and refreshes the available options', async () => {
    intercept('/ai-configs', () => Response.json([]))
    let finishLoad
    intercept('/ai-configs/groq/models', () => new Promise((resolve) => { finishLoad = resolve }))
    await openConfigure()
    expect(requests('GET', '/ai-configs/groq/models')).toHaveLength(0)
    expect(container.textContent).toContain('Save an API key in AI Providers or select Load models')
    await click('Load models')
    expect(button('Load models').disabled).toBe(true)
    expect(container.textContent).toContain('Loading available models')
    await act(async () => finishLoad(Response.json(groqCatalog)))
    expect(get('[role=option]').textContent).toContain('model-b')
    await click('Refresh models')
    expect(button('Refresh models').disabled).toBe(true)
    await act(async () => finishLoad(Response.json({ ...groqCatalog, models: [{ id: 'new-id', label: 'New' }] })))
    expect(requests('GET', '/ai-configs/groq/models')).toHaveLength(2)
    expect(get('[role=option]').textContent).toContain('new-id')
  })

  it.each([409, 503])('keeps manual entry available when loading models returns %i', async (status) => {
    intercept('/ai-configs/groq/models', () => new Response(null, { status }))
    await openConfigure()
    expect(get('[data-tour="wizard-models"] [role=alert]').textContent).toContain('enter a model ID manually')
    await setInput('#experiment-models', 'custom-model')
    await click('Add model')
    expect(get('[aria-label="Remove groq/custom-model"]')).not.toBeNull()
    await addModels('typed-model')
    expect(get('[aria-label="Remove groq/typed-model"]')).not.toBeNull()
    expect(onExpire).not.toHaveBeenCalled()
  })

  it.each([
    ['2', 'first\nsecond', 'at least one letter'],
    ['pending', 'first\n2', 'at least one letter'],
    ['pending', '2\n' + 'a'.repeat(121), '120 characters or fewer'],
  ])('rejects the entire paste with pending model %s and clipboard %s', async (pending, text, message) => {
    await openConfigure()
    await setInput('#experiment-models', pending)
    await pasteModels(text)
    expect(get('#experiment-models-error[role=alert]').textContent).toContain(message)
    expect(get('#experiment-models').value).toBe(pending)
    expect(get('[aria-label^="Remove groq/"]')).toBeNull()
  })

  it('uses Enter to select a highlighted option before adding and still accepts typed and pasted IDs', async () => {
    await openConfigure()
    const input = get('#experiment-models')
    await setInput('#experiment-models', 'model')
    await pressModelKey('ArrowDown')
    expect(input.getAttribute('aria-activedescendant')).toBe(get('[role=option]').id)
    await pressModelKey('Enter')
    expect(input.getAttribute('aria-activedescendant')).toBeNull()
    expect(input.getAttribute('aria-expanded')).toBe('false')
    expect(input.value).toBe('model-b')
    expect(get('[aria-label="Remove groq/model"]')).toBeNull()
    await pressModelKey('Enter')
    expect(get('[aria-label="Remove groq/model-b"]')).not.toBeNull()
    await addModels('manual')
    expect(get('[aria-label="Remove groq/manual"]')).not.toBeNull()
    await setInput('#experiment-models', 'pending')
    await pasteModels(' first \r\n\nsecond\nfirst')
    expect(input.value).toBe('')
    for (const id of ['pending', 'first', 'second']) {
      expect(container.querySelectorAll(`[aria-label="Remove groq/${id}"]`)).toHaveLength(1)
    }
  })

  it('retries loading models with the refreshed session after a 401', async () => {
    const onRefresh = vi.fn(async () => ({ accessToken: 'refreshed-token' }))
    intercept('/ai-configs/groq/models', ({ headers }) => headers.Authorization === 'Bearer refreshed-token'
      ? Response.json(groqCatalog) : new Response(null, { status: 401 }))
    await openConfigure(onRefresh)
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
    expect(container.textContent).toContain('1 model available (saved key)')
    expect(onExpire).not.toHaveBeenCalled()
  })

  it('expires the refreshed session only after the model request returns 401 again', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    intercept('/ai-configs/groq/models', () => new Response(null, { status: 401 }))
    await openConfigure(onRefresh)
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
    expect(requests('GET', '/ai-configs/groq/models')).toHaveLength(2)
    expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    expect(get('[data-tour="wizard-models"] [role=alert]')).toBeNull()
  })

  it('allows catalog models when the vault returns 503', async () => {
    intercept('/ai-configs', () => apiError(503, 'SERVICE_UNAVAILABLE', 'Vault unavailable'))
    await openConfigure()
    await vi.waitFor(() => expect(container.textContent).toContain('Saved AI configurations are unavailable.'))
    await setInput('#experiment-provider', 'openrouter')
    expect(requests('GET', '/ai-configs/openrouter/models')).toHaveLength(1)
    expect(container.textContent).toContain('1 model available (public catalog)')
    await addModels('vendor/model')
    await act(async () => get('#experiment-strategies input').click())
    await click('Continue')
    expect(get('[data-testid=matrix-models-count]').textContent).toBe('1')
    expect(get('[data-testid=experiment-matrix-preview]').textContent).toContain('openrouter/vendor/model')
  })

  it('shows API field errors and keeps unsaved edits after a rejected save', async () => {
    intercept('/experiments/draft-1', ({ method }) => method === 'PATCH'
      ? apiError(422, 'INPUT_INVALID', 'Invalid request', { 'config.models.0.model': 'Invalid model identifier' })
      : Response.json(draft))
    await reviewSaved()
    await click('Previous')
    await setInput('#experiment-repeats', '2')
    await click('Continue')
    await click('Save Draft')
    expect(get('[role=alert]').textContent).toContain('config.models.0.model: Invalid model identifier')
    expect(button('Save Draft').disabled).toBe(false)
    expect(button('Freeze Snapshot').disabled).toBe(true)

    const draftPath = location().pathname + location().search
    await act(async () => root.unmount())
    client.clear()
    root = createRoot(container)
    await renderWizard(draftPath)
    await vi.waitFor(() => expect(get('input[type=checkbox]:checked')).not.toBeNull())
    await click('Continue')
    expect(get('#experiment-repeats').value).toBe('3')
    await click('Recover unsaved draft')
    await click('Continue')
    expect(get('#experiment-repeats').value).toBe('2')
  }, 15000)

  it('shows a missing draft error when the experiment GET returns 404', async () => {
    intercept('/experiments/draft-1', () => apiError(404, 'NOT_FOUND', 'Experiment not found'))
    await renderWizard('/projects/project-1/experiments/new?experiment=draft-1')
    await vi.waitFor(() => expect(get('[role=alert]').textContent).toContain('Experiment draft not found.'))
    expect(get('#experiment-source')).toBeNull()
  })

  it('refreshes a 401 once and calls onExpire if the action is still unauthorized', async () => {
    const validate = vi.fn(() => apiError(401, 'AUTH_REQUIRED', 'Session expired'))
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    intercept('/experiments/validate', validate)
    await renderWizard('/projects/project-1/experiments/new?experiment=draft-1', onRefresh)
    await vi.waitFor(() => expect(get('input[type=checkbox]:checked')).not.toBeNull())
    await click('Continue')
    await click('Continue')
    await click('Validate')
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
    expect(validate.mock.calls.map(([options]) => options.headers.Authorization)).toEqual([
      'Bearer example-token', 'Bearer refreshed-token',
    ])
    expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
  })

  it('retries a source list error and handles an expired session', async () => {
    const fallback = fetchMock.getMockImplementation()
    let attempts = 0
    fetchMock.mockImplementation(async (url) => url.endsWith('/sources')
      ? new Response(null, { status: attempts++ === 0 ? 503 : 401 })
      : fallback(url))
    await renderWizard()
    await vi.waitFor(() => expect(get('[role=alert]').textContent).toContain('Could not load Python sources'))
    await act(async () => button('Retry').click())
    await vi.waitFor(() => expect(onExpire).toHaveBeenCalledWith(session))
  })

  it('calls onExpire with refreshed session when query-level retry returns 401', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    fetchMock.mockImplementation(async (url) => {
      if (url.endsWith('/sources')) return new Response(null, { status: 401 })
      if (url.includes('/prompts/')) return Response.json([prompt(url.split('/').at(-2))])
      if (url.endsWith('/datasets')) return Response.json([{ id: 'dataset-1', name: 'Sample', current_revision: 1, valid_rows: 1 }])
      if (url.endsWith('/ai-providers')) return Response.json([{ id: 'provider-1', name: 'Groq', models: ['m1'] }])
      if (url.endsWith('/ai-configs')) return Response.json([])
      return Response.json({})
    })

    await renderWizard('/projects/project-1/experiments/new', onRefresh)

    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    })
  })

  it('calls onExpire with refreshed session when draft query retry returns 401', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    intercept('/experiments/draft-1', () => new Response(null, { status: 401 }))

    await renderWizard('/projects/project-1/experiments/new?experiment=draft-1', onRefresh)

    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    })
  })

  it.each([
    [{}, true],
    [{ reference_source_id: 'linked-source' }, false],
    [{ source_version_id: 'linked-version' }, false],
    [{ reference_sha256: 'a'.repeat(64) }, false],
  ])('infers legacy CSV_ONLY targets for version %j', async (reference, expected) => {
    const row = { status: 'valid', source_sha256: 'a'.repeat(64) }
    intercept('/datasets/dataset-1/versions/3', () => Response.json({
      dataset_id: dataset.id, revision: 3, ...reference,
      rows: [
        { ...row, row_number: 2, function_name: 'legacy_target' },
        { ...row, row_number: 3, function_name: 'explicit_target', source_origin: 'embedded' },
        { ...row, row_number: 4, function_name: 'reference_target', source_origin: 'reference' },
        { ...row, row_number: 5, function_name: 'excluded_target', has_embedded_source: false },
      ],
    }))
    await renderWizard()
    await vi.waitFor(() => expect(get('input[value="CSV_ONLY"]')).not.toBeNull())
    await act(async () => get('input[value="CSV_ONLY"]').click())
    await vi.waitFor(() => expect(get('#experiment-csv-dataset')).not.toBeNull())
    await setInput('#experiment-csv-dataset', dataset.id)
    await vi.waitFor(() => expect(container.textContent).toContain('explicit_target'))
    expect(container.textContent.includes('legacy_target')).toBe(expected)
    expect(container.textContent).not.toContain('reference_target')
    expect(container.textContent).not.toContain('excluded_target')
  })

  it('supports CSV_ONLY input mode with source_id: null and raises function limit to 500 (M06, H05)', async () => {
    const csvRows = [
      { row_number: 2, function_name: 'square', status: 'valid', has_embedded_source: true, source_sha256: 'a'.repeat(64) },
      { row_number: 3, function_name: 'is_even', status: 'valid', source_origin: 'embedded', source_sha256: 'b'.repeat(64) },
      { row_number: 5, function_name: 'linked_only', status: 'valid', source_sha256: 'c'.repeat(64), source_origin: 'reference', has_embedded_source: false },
      { row_number: 4, function_name: 'bad_fn', status: 'invalid', source_sha256: null },
    ]
    intercept('/datasets/dataset-1/versions/3', () => Response.json({
      dataset_id: 'dataset-1',
      revision: 3,
      rows: csvRows,
      selected_rows: [2, 3, 5],
      reference_source_id: 'linked-source',
      reference_revision: null,
    }))
    let createdBody = null
    intercept('/experiments', async ({ body }) => {
      createdBody = JSON.parse(body)
      return Response.json({ id: 'csv-draft-1', input_mode: 'CSV_ONLY', ...createdBody, run_count: 2 }, { status: 201 })
    })

    await renderWizard()
    await vi.waitFor(() => expect(get('[role="radiogroup"][aria-label="Input mode"]')).not.toBeNull())
    const csvModeRadio = get('input[type="radio"][name="input-mode"][value="CSV_ONLY"]')
    await act(async () => csvModeRadio.click())

    await vi.waitFor(() => expect(get('#experiment-csv-dataset')).not.toBeNull())
    await setInput('#experiment-csv-dataset', dataset.id)
    await vi.waitFor(() => expect(container.textContent).toContain('limit 500'))
    expect(container.textContent).toContain('square')
    expect(container.textContent).toContain('is_even')
    expect(container.textContent).not.toContain('bad_fn')
    expect(container.textContent).not.toContain('linked_only')
    expect(csvModeRadio.checked).toBe(true)

    await click('Select all functions')
    await click('Continue')
    await vi.waitFor(() => expect(get('#experiment-provider').value).toBe('groq'))
    await setInput('#experiment-name', 'CSV Only Experiment')
    await click('groq/model-a')
    await act(async () => get('#experiment-strategies input').click())
    await click('Continue')

    expect(get('[data-testid="experiment-matrix-preview"]').textContent).toContain('CSV_ONLY Dataset:')
    expect(get('[data-testid="matrix-total-runs"]').textContent).toBe('2')

    await click('Save Draft')
    await vi.waitFor(() => expect(createdBody).not.toBeNull())
    expect(createdBody).toEqual({
      name: 'CSV Only Experiment',
      config: {
        source_id: null,
        source_revision: null,
        function_names: ['square', 'is_even'],
        dataset_id: 'dataset-1',
        dataset_revision: 3,
        selected_rows: [2, 3],
        models: [{ provider: 'groq', model: 'model-a' }],
        strategies: ['L1'],
        repeats: 1,
        parameters,
      },
    })
  })
})
