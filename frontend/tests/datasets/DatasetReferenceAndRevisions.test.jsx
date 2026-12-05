// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DatasetResultsView } from '../../src/features/datasets/DatasetResultsView'

let container
let root
let fetchMock
let onExpire
const session = { accessToken: 'test-token' }
const SOURCE_A = '11111111-1111-4111-8111-111111111111'
const SOURCE_B = '22222222-2222-4222-8222-222222222222'

const dataset = {
  dataset_id: 'ds-1',
  revision: 3,
  sha256: 'latest-sha',
  rows: [
    { row_number: 2, task_id: 'P01', function_name: 'square', status: 'valid', reasons: [], runtime_status: 'N/A' },
    { row_number: 3, task_id: 'P02', function_name: 'cube', status: 'preview_only', reasons: ['Reference source is required'], runtime_status: 'N/A' },
  ],
  selected_rows: [],
  reference_source_id: null,
  reference_revision: null,
  created_at: '2026-11-08T10:00:00Z',
}

function jsonResponse(body, status = 200) {
  return { ok: status < 400, status, json: async () => body }
}

function button(text) {
  return Array.from(container.querySelectorAll('button')).find((b) => b.textContent.includes(text))
}

async function change(element, value) {
  await act(async () => {
    element.value = value
    element.dispatchEvent(new Event('change', { bubbles: true }))
  })
}

async function render(props = {}) {
  await act(async () => {
    root.render(
      <DatasetResultsView dataset={dataset} projectId="proj-1" session={session} onExpire={onExpire} {...props} />,
    )
  })
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
  onExpire = vi.fn()
  localStorage.clear()
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  vi.unstubAllGlobals()
})

describe('Reference link: Python source select (FR-CSV-004)', () => {
  it('lists project sources by name and revision and sends the UUID on link', async () => {
    localStorage.setItem(`test-quality-lab:input:proj-1:${SOURCE_A}`, 'solutions.py')
    const onDatasetUpdated = vi.fn()
    fetchMock.mockImplementation(async (url, options) => {
      if (url.endsWith('/projects/proj-1/sources')) {
        return jsonResponse([
          { id: SOURCE_A, project_id: 'proj-1', current_revision: 2 },
          { id: SOURCE_B, project_id: 'proj-1', current_revision: 1 },
        ])
      }
      if (url.endsWith('/datasets/ds-1/reference') && options.method === 'POST') {
        return jsonResponse({ ...dataset, revision: 4, reference_source_id: SOURCE_A, reference_revision: 1 })
      }
      return jsonResponse({})
    })
    await render({ onDatasetUpdated })

    await act(async () => {
      button('Link Reference Source').click()
    })
    expect(container.querySelector('#source-id-input')).toBeNull()

    const sourceSelect = await vi.waitFor(() => {
      const select = container.querySelector('#reference-source-select')
      expect(select).not.toBeNull()
      return select
    })
    const labels = Array.from(sourceSelect.options).map((option) => option.textContent)
    expect(labels).toEqual(['Choose a source…', 'solutions.py · latest revision 2', 'Source 22222222 · latest revision 1'])
    expect(Array.from(sourceSelect.options).map((option) => option.value)).toEqual(['', SOURCE_A, SOURCE_B])

    await change(sourceSelect, SOURCE_A)
    const revisionSelect = container.querySelector('#reference-revision-select')
    expect(revisionSelect.value).toBe('2')
    expect(Array.from(revisionSelect.options).map((option) => option.textContent)).toEqual(['Revision 2 (latest)', 'Revision 1'])
    await change(revisionSelect, '1')

    await act(async () => {
      button('Link reference & check rows').click()
    })

    await vi.waitFor(() => expect(onDatasetUpdated).toHaveBeenCalledWith(expect.objectContaining({ revision: 4 })))
    const linkCall = fetchMock.mock.calls.find(([url]) => url.endsWith('/reference'))
    expect(JSON.parse(linkCall[1].body)).toEqual({ source_id: SOURCE_A, revision: 1 })
    expect(container.textContent).toContain('Linked solutions.py revision 1')
  })

  it('shows an empty state when the project has no Python sources', async () => {
    fetchMock.mockImplementation(async () => jsonResponse([]))
    await render()
    await act(async () => {
      button('Link Reference Source').click()
    })
    await vi.waitFor(() => expect(container.textContent).toContain('This project has no Python sources yet.'))
    expect(button('Link reference & check rows')).toBeUndefined()
  })

  it('shows an error with retry when sources cannot be loaded, and a 404 message when linking fails', async () => {
    let sourceCalls = 0
    fetchMock.mockImplementation(async (url) => {
      if (url.endsWith('/sources')) {
        sourceCalls += 1
        if (sourceCalls === 1) return jsonResponse({ detail: { code: 'INTERNAL', message: 'boom' } }, 500)
        return jsonResponse([{ id: SOURCE_B, project_id: 'proj-1', current_revision: 1 }])
      }
      if (url.endsWith('/reference')) {
        return jsonResponse({ detail: { code: 'NOT_FOUND', message: 'Dataset or source version not found' } }, 404)
      }
      return jsonResponse({})
    })
    await render()
    await act(async () => {
      button('Link Reference Source').click()
    })
    await vi.waitFor(() => expect(container.textContent).toContain('Could not load Python sources.'))

    await act(async () => {
      button('Retry').click()
    })
    const select = await vi.waitFor(() => {
      const found = container.querySelector('#reference-source-select')
      expect(found).not.toBeNull()
      return found
    })
    await change(select, SOURCE_B)
    await act(async () => {
      button('Link reference & check rows').click()
    })
    await vi.waitFor(() => {
      expect(container.textContent).toContain('This Python source revision was not found, or you no longer have access to it.')
    })
  })
})

describe('Dataset revision history (getDatasetVersion)', () => {
  it('loads an earlier immutable revision read-only and returns to the latest', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.endsWith('/datasets/ds-1/versions/1')) {
        return jsonResponse({ ...dataset, revision: 1, sha256: 'old-sha', selected_rows: [2] })
      }
      return jsonResponse({})
    })
    await render()

    const select = container.querySelector('#dataset-revision-select')
    expect(Array.from(select.options).map((option) => option.textContent)).toEqual([
      'Revision 3 (latest)', 'Revision 2', 'Revision 1',
    ])

    await change(select, '1')
    await vi.waitFor(() => expect(container.textContent).toContain('You are viewing revision 1, an immutable earlier snapshot.'))
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/projects\/proj-1\/datasets\/ds-1\/versions\/1$/)
    expect(container.textContent).toContain('old-sha')
    const checkbox = container.querySelector('input[aria-label="Select row 2"]')
    expect(checkbox.checked).toBe(true)
    expect(checkbox.disabled).toBe(true)
    expect(button('Save Selection Snapshot').disabled).toBe(true)
    expect(button('Link Reference Source').disabled).toBe(true)

    await change(container.querySelector('#dataset-revision-select'), '3')
    expect(container.textContent).not.toContain('immutable earlier snapshot')
    expect(container.textContent).toContain('latest-sha')
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('shows a plain error when a revision cannot be loaded', async () => {
    fetchMock.mockImplementation(async () => jsonResponse({ detail: { code: 'NOT_FOUND', message: 'Dataset version not found' } }, 404))
    await render()
    await change(container.querySelector('#dataset-revision-select'), '2')
    await vi.waitFor(() => expect(container.textContent).toContain('Could not load that revision.'))
    expect(container.textContent).toContain('latest-sha')
  })
})
