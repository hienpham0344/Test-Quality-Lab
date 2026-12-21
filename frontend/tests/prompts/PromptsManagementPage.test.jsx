// @vitest-environment jsdom
import { defaultScheduler, notifyManager, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  DEFAULT_OUTPUT_SCHEMA, DEFAULT_OUTPUT_SCHEMA_JSON, DEFAULT_SCHEMA_VERSION, PromptsManagementPage, validateProtocolFields,
} from '../../src/features/prompts/PromptsManagementPage'

const base = '/api/v1/projects/project-1/prompts'
const strategies = ['L1', 'L2', 'L3', 'L4', 'L5']
const session = { accessToken: 'synthetic-access-token' }
const onExpire = vi.fn()
const userTemplate = 'Test prompt for {function_name}'
const templateHash = 'a'.repeat(64)
const renderedHash = 'b'.repeat(64)
const bundleHash = 'c'.repeat(64)

let container
let root
let queryClient
let fetchMock
let history
let renderResponse

function response(data, status = 200) {
  return { ok: status < 400, status, json: async () => data }
}

function apiError(status, code, message, fields = {}) {
  return response({ detail: { code, message, fields } }, status)
}

function version(strategy, number, status = 'UNAPPROVED', values = {}) {
  return {
    id: `${strategy}-${number}`,
    version: number,
    strategy,
    status,
    user_template: userTemplate,
    origin: 'USER_CUSTOM', schema_version: 'pytest-module/v1', output_schema: DEFAULT_OUTPUT_SCHEMA,
    required_variables: ['function_name'],
    sha256: templateHash,
    ...values,
  }
}

async function registryApi(url, options) {
  const path = new URL(url).pathname
  const slots = strategies.map((strategy) => {
    const versions = history[strategy]
    const approved = versions.find((item) => item.status === 'APPROVED')
    return { strategy, current_version: versions[0]?.version ?? 0, approved_version: approved?.version ?? null }
  })
  if (path === base) return response(slots)
  if (path === `${base}/readiness`) {
    const approved = slots.filter((slot) => slot.approved_version != null).map((slot) => slot.strategy)
    return response({
      all_approved: approved.length === strategies.length,
      approved_strategies: approved,
      missing_strategies: strategies.filter((strategy) => !approved.includes(strategy)),
    })
  }
  if (path === `${base}/bundles/finalize`) {
    const { strategies: entries } = JSON.parse(options.body)
    for (const entry of entries) {
      const versions = history[entry.strategy]
      history[entry.strategy] = [version(entry.strategy, (versions[0]?.version ?? 0) + 1, 'APPROVED', entry), ...versions]
    }
    return response({ bundle_sha256: bundleHash })
  }

  const [strategy, action, target] = path.slice(base.length + 1).split('/')
  if (action === 'render') return renderResponse
  if (action !== 'versions') throw new Error(`Unexpected API call ${path}`)
  const rows = history[strategy]
  if (options.method === 'GET') return response(rows)
  if (target) {
    history[strategy] = rows.map((item) => item.version === Number(target) ? { ...item, status: 'APPROVED' } : item)
    return response(history[strategy].find((item) => item.version === Number(target)))
  }
  const created = version(strategy, (rows[0]?.version ?? 0) + 1, 'UNAPPROVED', JSON.parse(options.body))
  history[strategy] = [created, ...rows]
  return response(created, 201)
}

async function mount(onRefresh) {
  await act(async () => root.render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/projects/project-1/prompts']}>
        <Routes>
          <Route path="/projects/:projectId/prompts" element={(
            <PromptsManagementPage session={session} onExpire={onExpire} onRefresh={onRefresh} />
          )} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  ))
}

function region(name) {
  return container.querySelector(`[aria-label="${name}"]`)
}

function button(area, name) {
  return [...area.querySelectorAll('button')].find((item) => item.textContent.trim() === name)
}

function textField(area, label) {
  return [...area.querySelectorAll('label')].find((item) => item.querySelector('span')?.textContent === label).control
}

function typeInto(area, label, value) {
  const field = textField(area, label)
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(field, value)
  field.dispatchEvent(new Event('input', { bubbles: true }))
}

function submit(form) {
  form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
}

function requests(suffix, method) {
  return fetchMock.mock.calls.filter(([url, options]) => new URL(url).pathname === `${base}${suffix}` && options.method === method)
}

async function waitFor(check) {
  await vi.waitFor(async () => {
    await act(async () => new Promise((resolve) => setTimeout(resolve, 0)))
    check()
  })
}

async function waitForHistory(text = 'No versions yet.') {
  await waitFor(() => expect(region('Version history')?.textContent).toContain(text))
}

beforeEach(() => {
  notifyManager.setScheduler(queueMicrotask)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
  queryClient = new QueryClient()
  history = Object.fromEntries(strategies.map((strategy) => [strategy, []]))
  renderResponse = response({
    version: 1,
    rendered_system: 'Synthetic system output',
    rendered_user: 'Test prompt for example_add',
    template_sha256: templateHash,
    rendered_sha256: renderedHash,
  })
  fetchMock = vi.fn(registryApi)
  vi.stubGlobal('fetch', fetchMock)
  onExpire.mockReset()
})

afterEach(async () => {
  await act(async () => root.unmount())
  queryClient.clear()
  notifyManager.setScheduler(defaultScheduler)
  container.remove()
  vi.unstubAllGlobals()
})

describe('Prompts management', () => {
  it('shows TBD-04, readiness, slot versions, statuses, and all six renderer placeholders', async () => {
    history.L1 = [version('L1', 2), version('L1', 1, 'APPROVED')]
    history.L2 = [version('L2', 1)]
    await mount()
    await waitForHistory('Version 2')

    expect(container.querySelector('h1').textContent).toBe('Prompts')
    expect(container.querySelector('[role="note"]').textContent).toMatch(/TBD-04 templates are not bundled/)
    expect(container.querySelector('[role="status"]').textContent).toMatch(/Prompt approvals pending.*Approved · L1.*L2, L3, L4, L5/)
    const slotButtons = [...region('Strategy selector').querySelectorAll('button')]
    expect(slotButtons.map((item) => item.querySelector('span > span').textContent)).toEqual(strategies)
    expect(slotButtons[0].textContent).toMatch(/Approved.*Current · 2.*Approved version · 1/)
    expect(slotButtons[1].textContent).toContain('Unapproved')
    expect(slotButtons[2].textContent).toContain('Empty')
    expect([...container.querySelectorAll('li > code')].map((item) => item.textContent)).toEqual([
      '{function_name}', '{function_signature}', '{function_code}', '{module_code}', '{csv_cases}', '{docstring}',
    ])

    await act(async () => slotButtons[1].click())
    await waitForHistory('Version 1')
    expect(slotButtons[1].getAttribute('aria-pressed')).toBe('true')
    expect(requests('/L2/versions', 'GET')).toHaveLength(1)
    expect(button(region('Render preview'), 'Render preview').matches(':disabled')).toBe(true)
  })

  it('shows history before the creation form and expands only the approved version', async () => {
    history.L1 = [version('L1', 3), version('L1', 2, 'APPROVED'), version('L1', 1, 'DEPRECATED')]
    await mount()
    await waitForHistory('Version 3')

    const versions = region('Version history')
    expect(versions.compareDocumentPosition(region('Create new version'))).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect([...versions.querySelectorAll('details')].map((panel) => panel.open)).toEqual([false, true, false])
    for (const row of versions.querySelectorAll('li')) expect(button(row, 'Load into form').disabled).toBe(false)
  })

  it('loads an editable copy of v1, clears errors and resets the form after creating v2', async () => {
    const source = {
      system_template: 'Synthetic system prompt',
      user_template: userTemplate,
      schema_version: 'pytest-module/v2',
      output_schema: { type: 'object', properties: { test_module: { type: 'string' } }, required: ['test_module'] },
      notes: 'Reviewed fixture',
    }
    history.L1 = [version('L1', 1, 'APPROVED', source)]
    await mount()
    await waitForHistory('Version 1')
    const form = region('Create new version').querySelector('form')
    const system = textField(form, 'System template (optional)')
    const user = textField(form, 'User template')
    const notes = textField(form, 'Notes (optional)')
    const schema = form.querySelector('#prompt-L1-output-schema')
    const schemaVersion = form.querySelector('#prompt-L1-schema-version')
    await act(async () => submit(form))
    expect(form.querySelector('[role="alert"]')).not.toBeNull()

    await act(async () => button(region('Version history'), 'Load into form').click())
    expect(form.querySelector('[role="alert"]')).toBeNull()
    expect(document.activeElement).toBe(user)
    expect(system.value).toBe(source.system_template)
    expect(user.value).toBe(source.user_template)
    expect(schemaVersion.value).toBe(source.schema_version)
    expect(schema.value).toBe(JSON.stringify(source.output_schema, null, 2))
    expect(notes.value).toBe(source.notes)

    const edited = 'Updated prompt for {function_name}'
    await act(async () => typeInto(form, 'User template', edited))
    await act(async () => submit(form))
    await waitForHistory('Version 2')
    expect(JSON.parse(requests('/L1/versions', 'POST')[0][1].body)).toEqual({ ...source, user_template: edited })
    expect(history.L1[1]).toEqual(version('L1', 1, 'APPROVED', source))
    expect([system.value, user.value, notes.value]).toEqual(['', '', ''])
    expect(schemaVersion.value).toBe(DEFAULT_SCHEMA_VERSION)
    expect(schema.value).toBe(DEFAULT_OUTPUT_SCHEMA_JSON)
  })

  it('validates and creates a synthetic version, then refreshes the active strategy', async () => {
    await mount()
    await waitForHistory()
    const form = region('Create new version').querySelector('form')
    await act(async () => submit(form))
    expect(form.querySelector('[role="alert"]').textContent).toContain('Enter a user template')
    expect(requests('/L1/versions', 'POST')).toHaveLength(0)

    await act(async () => {
      typeInto(form, 'User template', userTemplate)
      typeInto(form, 'Notes (optional)', 'Synthetic fixture')
    })
    await act(async () => submit(form))
    await waitForHistory('Version 1')
    expect(JSON.parse(requests('/L1/versions', 'POST')[0][1].body)).toEqual({
      system_template: null, user_template: userTemplate, notes: 'Synthetic fixture',
    })
    expect(region('Strategy selector').querySelector('[aria-pressed="true"]').textContent).toContain('Unapproved')
    expect(form.querySelectorAll('textarea')[1].value).toBe('')
  })

  it('guards double approval and refreshes readiness, slots, and versions', async () => {
    history.L1 = [version('L1', 1)]
    await mount()
    await waitForHistory('Version 1')
    const approve = button(region('Version history'), 'Approve v1')

    await act(async () => {
      approve.click()
      approve.click()
    })
    await waitFor(() => expect(container.querySelector('[role="status"]').textContent).toContain('Approved · L1'))
    expect(requests('/L1/versions/1/approve', 'POST')).toHaveLength(1)
    for (const suffix of ['', '/readiness', '/L1/versions']) expect(requests(suffix, 'GET')).toHaveLength(2)
    expect(button(region('Version history'), 'Approve v1')).toBeUndefined()
    expect(region('Version history').querySelector('details').open).toBe(true)
    expect(region('Strategy selector').querySelector('[aria-pressed="true"]').textContent).toContain('Approved version · 1')
    expect(button(region('Render preview'), 'Render preview').matches(':disabled')).toBe(false)
  })

  it('renders the approved version with synthetic context and shows both outputs and hashes', async () => {
    history.L1 = [version('L1', 2), version('L1', 1, 'APPROVED')]
    await mount()
    await waitForHistory('Version 2')
    const form = region('Render preview').querySelector('form')
    await act(async () => typeInto(form, 'function_name', 'example_add'))
    await act(async () => submit(form))
    await waitFor(() => expect(region('Rendered prompt')?.textContent).toContain('Test prompt for example_add'))

    expect(JSON.parse(requests('/L1/render', 'POST')[0][1].body)).toEqual({ context: { function_name: 'example_add' } })
    expect(region('Rendered prompt').textContent).toContain('Synthetic system output')
    expect([...region('Rendered prompt').querySelectorAll('dd')].map((item) => item.textContent)).toEqual([templateHash, renderedHash])
  })

  it.each([
    [409, 'PROMPT_NOT_APPROVED', 'No current version', {}, 'This strategy has no approved version'],
    [422, 'INPUT_INVALID', 'Missing required prompt context variables', { function_code: 'Required by prompt template' }, 'function_code · Required by prompt template'],
  ])('handles a %i preview response and keeps the context editable', async (status, code, message, fields, feedback) => {
    history.L1 = [version('L1', 1, 'APPROVED')]
    renderResponse = apiError(status, code, message, fields)
    await mount()
    await waitForHistory('Version 1')
    const preview = region('Render preview')
    await act(async () => typeInto(preview, 'function_name', 'example_add'))
    await act(async () => submit(preview.querySelector('form')))

    await waitFor(() => expect(preview.querySelector('[role="alert"]')?.textContent).toContain(feedback))
    expect(preview.querySelector('textarea').value).toBe('example_add')
    expect(button(preview, 'Render preview').matches(':disabled')).toBe(false)
    expect(region('Rendered prompt')).toBeNull()
  })

  it('requires five confirmations and nonblank review notes, then submits one atomic bundle', async () => {
    await mount()
    await waitForHistory()
    const form = region('Finalize prompt bundle')
    const groups = [...form.querySelectorAll('fieldset')]
    const finalize = button(form, 'Finalize bundle')
    expect(groups.map((item) => item.querySelector('legend').textContent)).toEqual(strategies)
    await act(async () => form.closest('details').querySelector('summary').click())
    await act(async () => {
      for (const group of groups) {
        typeInto(group, 'User template', userTemplate)
        typeInto(group, 'Review notes', '  ')
      }
    })
    await act(async () => groups.slice(0, 4).forEach((group) => group.querySelector('input[type="checkbox"]').click()))
    expect(finalize.disabled).toBe(true)
    await act(async () => submit(form))
    expect(requests('/bundles/finalize', 'POST')).toHaveLength(0)

    await act(async () => groups[4].querySelector('input[type="checkbox"]').click())
    await act(async () => submit(form))
    expect(form.querySelector('[role="alert"]').textContent).toContain('Enter review notes')
    expect(requests('/bundles/finalize', 'POST')).toHaveLength(0)

    await act(async () => {
      for (const group of groups) typeInto(group, 'Review notes', 'Reviewed synthetic fixture')
      typeInto(groups[4], 'System template (optional)', 'Synthetic system fixture')
    })
    expect(finalize.disabled).toBe(true)
    await act(async () => groups[4].querySelector('input[type="checkbox"]').click())
    await act(async () => {
      submit(form)
      submit(form)
    })
    await waitFor(() => expect(container.textContent).toContain('All five strategies approved'))
    expect(requests('/bundles/finalize', 'POST')).toHaveLength(1)
    expect(JSON.parse(requests('/bundles/finalize', 'POST')[0][1].body)).toEqual({
      strategies: strategies.map((strategy) => ({
        strategy,
        system_template: strategy === 'L5' ? 'Synthetic system fixture' : null,
        user_template: userTemplate,
        review_notes: 'Reviewed synthetic fixture',
        placeholder_verified: true,
      })),
    })
    expect(form.closest('details').querySelector('[role="status"]').textContent).toContain(bundleHash)
  })

  it('shows a 404 from the registry and offers a retry', async () => {
    fetchMock.mockResolvedValue(apiError(404, 'NOT_FOUND', 'Project not found'))
    await mount()
    await waitFor(() => expect(container.querySelector('[role="alert"]')?.textContent).toContain('Project not found'))
    expect(button(container, 'Refresh registry').disabled).toBe(false)
    expect(onExpire).not.toHaveBeenCalled()
  })

  it('expires the original session on a 401 when refresh cannot renew it', async () => {
    const onRefresh = vi.fn(async () => null)
    fetchMock.mockResolvedValue(apiError(401, 'AUTH_SESSION_INVALID', 'Invalid session'))
    await mount(onRefresh)
    await waitFor(() => expect(container.querySelector('[role="alert"]')?.textContent).toContain('Your session has expired'))
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
    expect(onExpire).toHaveBeenCalledExactlyOnceWith(session)
  })

  it('retries after refresh and expires the retried session if its token also returns 401', async () => {
    const refreshed = { accessToken: 'synthetic-refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    fetchMock.mockResolvedValue(apiError(401, 'AUTH_SESSION_INVALID', 'Invalid session'))
    await mount(onRefresh)
    await waitFor(() => expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed))
    expect(requests('', 'GET').map(([, options]) => options.headers.Authorization)).toEqual([
      `Bearer ${session.accessToken}`, `Bearer ${refreshed.accessToken}`,
    ])
  })

  it('coalesces concurrent registry and history 401s on Refresh registry, calls onExpire once with S2, and recovers on S3', async () => {
    const s1 = { accessToken: 'access-1' }
    const s2 = { accessToken: 'access-2' }
    const s3 = { accessToken: 'access-3' }
    const onRefresh = vi.fn(async () => s2)
    let rejectWith401 = false
    let setSessionExternal

    fetchMock.mockImplementation(async (url, options) => {
      const auth = options?.headers?.Authorization
      if (rejectWith401 && (auth === 'Bearer access-1' || auth === 'Bearer access-2')) {
        return apiError(401, 'AUTH_SESSION_INVALID', 'Invalid session')
      }
      return registryApi(url, options)
    })

    function Harness() {
      const [currentSession, setCurrentSession] = useState(s1)
      setSessionExternal = setCurrentSession
      const handleExpire = (expiredSession) => {
        onExpire(expiredSession)
        setCurrentSession(null)
      }
      return <PromptsManagementPage session={currentSession} onRefresh={onRefresh} onExpire={handleExpire} />
    }

    await act(async () => root.render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/projects/project-1/prompts']}>
          <Routes>
            <Route path="/projects/:projectId/prompts" element={<Harness />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    ))

    await waitForHistory()
    expect(container.textContent).toContain('Prompt approvals pending')

    rejectWith401 = true
    await act(async () => button(container, 'Refresh registry').click())

    await waitFor(() => {
      expect(onRefresh).toHaveBeenCalledTimes(1)
      expect(onExpire).toHaveBeenCalledTimes(1)
    })
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(s1)
    expect(onExpire).toHaveBeenCalledExactlyOnceWith(s2)
    expect(container.querySelector('[role="alert"]')?.textContent).toContain('Your session has expired')

    await act(async () => setSessionExternal(s3))
    await waitFor(() => expect(container.textContent).toContain('Prompt approvals pending'))
    await waitForHistory()
    expect(container.querySelector('[role="alert"]')).toBeNull()
  })

  it('displays USER_CUSTOM + SRS TBD-04 unapproved badges, validates output_schema JSON before create, and blocks approving LEGACY_UNKNOWN versions without schema', async () => {
    history.L1 = [
      version('L1', 3, 'UNAPPROVED', { origin: null }),
      version('L1', 2, 'UNAPPROVED', { output_schema: {} }),
      version('L1', 1, 'UNAPPROVED', { origin: 'LEGACY_UNKNOWN', output_schema: null, schema_version: null }),
    ]
    await mount()
    await waitForHistory('Version 1')

    expect(container.querySelector('[data-tour="prompts-note"]').textContent).toContain('SRS TBD-04: Official templates unapproved')
    expect(container.textContent).toContain('USER_CUSTOM')
    expect(container.textContent).toContain('LEGACY_UNKNOWN')

    // Legacy version missing output_schema cannot be approved
    const legacyApprove = button(region('Version history'), 'Approve v1')
    expect(legacyApprove.disabled).toBe(true)
    expect(button(region('Version history'), 'Approve v2').disabled).toBe(true)
    expect(button(region('Version history'), 'Approve v3').disabled).toBe(true)

    // Invalid JSON output_schema is rejected client-side before POST
    const createSection = region('Create new version')
    const form = createSection.querySelector('form')
    const schemaTextarea = createSection.querySelector('#prompt-L1-output-schema')
    const schemaVersionInput = createSection.querySelector('#prompt-L1-schema-version')

    await act(async () => {
      typeInto(form, 'User template', userTemplate)
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(schemaTextarea, '{not-json')
      schemaTextarea.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => submit(form))
    expect(createSection.querySelector('[role="alert"]').textContent).toContain('Output schema must be valid JSON')
    expect(requests('/L1/versions', 'POST')).toHaveLength(0)

    // Valid custom schema_version + output_schema is sent in POST payload
    const customSchema = {
      type: 'object',
      properties: { test_module: { type: 'string' }, notes: { type: 'string' } },
      required: ['test_module'],
      additionalProperties: false,
    }
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(schemaVersionInput, 'pytest-module/v2')
      schemaVersionInput.dispatchEvent(new Event('input', { bubbles: true }))
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(schemaTextarea, JSON.stringify(customSchema))
      schemaTextarea.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => submit(form))
    await waitForHistory('Version 2')
    expect(JSON.parse(requests('/L1/versions', 'POST')[0][1].body)).toEqual({
      system_template: null,
      user_template: userTemplate,
      notes: null,
      schema_version: 'pytest-module/v2',
      output_schema: customSchema,
    })
  })

  it('re-approves a valid deprecated version and blocks invalid deprecated versions', async () => {
    history.L1 = [
      version('L1', 3, 'APPROVED'),
      version('L1', 2, 'DEPRECATED'),
      version('L1', 1, 'DEPRECATED', { origin: 'LEGACY_UNKNOWN', output_schema: null, schema_version: null }),
    ]
    await mount()
    await waitForHistory('Version 2')

    const versions = region('Version history')
    expect(button(versions, 'Re-approve v3')).toBeUndefined()
    expect(button(versions, 'Approve v3')).toBeUndefined()
    expect(button(versions, 'Re-approve v1').disabled).toBe(true)
    expect(versions.textContent).toContain('Approval requires a valid output_schema.')

    await act(async () => button(versions, 'Re-approve v2').click())
    await waitForHistory('Version 2 approved.')
    expect(requests('/L1/versions/2/approve', 'POST')).toHaveLength(1)
  })
})

it.each([
  {}, { type: 'string' }, { type: 'object', properties: {} },
  { ...DEFAULT_OUTPUT_SCHEMA, required: ['missing'] },
  { ...DEFAULT_OUTPUT_SCHEMA, required: ['test_module', 'test_module'] },
  { ...DEFAULT_OUTPUT_SCHEMA, properties: { test_module: { type: 'bogus' } } },
])('rejects an invalid prompt protocol %j', (schema) => {
  expect(validateProtocolFields('pytest-module/v1', JSON.stringify(schema)).error).toBeTruthy()
})
