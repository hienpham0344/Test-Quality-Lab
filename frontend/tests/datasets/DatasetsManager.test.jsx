// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DatasetsManager } from '../../src/features/datasets/DatasetsManager'

let container
let root
let fetchMock
let client
const session = { accessToken: 'test-token' }
let onExpire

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
  onExpire = vi.fn()
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  client.clear()
  vi.unstubAllGlobals()
})

async function renderDatasetsManager(projectId = 'proj-123', onRefresh) {
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <DatasetsManager session={session} projectId={projectId} onExpire={onExpire} onRefresh={onRefresh} />
      </QueryClientProvider>
    )
  })
}

const PREVIEW = {
  headers: ['task_id', 'func_name', 'expected_output', 'python_solution'],
  delimiter: ';',
  row_count: 3,
  preview_rows: [
    { row_number: 2, values: ['P01', 'square', '25', 'def square(x): return x*x'] },
    { row_number: 3, values: ['P02', 'is_even', 'true', ''] },
    { row_number: 5, values: ['P03', 'bad name', 'null', ''] },
  ],
}

const IMPORTED = {
  dataset_id: 'ds-imported',
  revision: 1,
  sha256: 'abc123',
  rows: [
    { row_number: 2, task_id: 'P01', function_name: 'square', status: 'valid', reasons: [], runtime_status: 'N/A', expected_output: 25 },
    { row_number: 3, task_id: 'P02', function_name: 'is_even', status: 'preview_only', reasons: ['Reference source is required'], runtime_status: 'N/A' },
    { row_number: 5, task_id: 'P03', function_name: 'bad name', status: 'invalid', reasons: ['function_name must be a Python identifier'], runtime_status: 'N/A' },
  ],
  selected_rows: [],
  reference_source_id: null,
  reference_revision: null,
  created_at: '2026-11-08T10:00:00Z',
}

function jsonResponse(body, status = 200) {
  return { ok: status < 400, status, json: async () => body }
}

function errorResponse(status, code, message, fields = {}) {
  return jsonResponse({ detail: { code, message, fields } }, status)
}

function buttonWithText(text) {
  return Array.from(container.querySelectorAll('button')).find((b) => b.textContent.includes(text))
}

async function uploadFile(name = 'tasks.csv', text = 'task_id;func_name\nP01;square\n') {
  const input = container.querySelector('#csv-file-input')
  const file = new File([text], name, { type: 'text/csv' })
  Object.defineProperty(input, 'files', { value: [file], configurable: true })
  await act(async () => {
    input.dispatchEvent(new Event('change', { bubbles: true }))
  })
  return file
}

function calls(fragment) {
  return fetchMock.mock.calls.filter(([url]) => url.includes(fragment))
}

describe('DatasetsManager: server CSV preview -> mapping -> server import (FR-CSV-001..004, 006)', () => {
  beforeEach(() => {
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/datasets/preview')) return jsonResponse(PREVIEW)
      if (url.includes('/api/v1/projects/proj-123/datasets')) return jsonResponse([])
      return jsonResponse({})
    })
  })

  it('sends the raw file to the server preview and shows headers, sample rows and the delimiter', async () => {
    await renderDatasetsManager()
    expect(container.querySelector('[data-tour="datasets-upload"]')).not.toBeNull()
    expect(container.textContent).toContain('Step 1: Upload CSV Dataset')

    const file = await uploadFile()

    await vi.waitFor(() => {
      expect(container.textContent).toContain('Step 2: Preview Headers & Sample Data')
    })
    const [url, options] = calls('/datasets/preview')[0]
    expect(url).toMatch(/\/api\/v1\/projects\/proj-123\/datasets\/preview$/)
    expect(options.method).toBe('POST')
    expect(options.headers['Content-Type']).toBe('text/csv')
    expect(options.headers.Authorization).toBe('Bearer test-token')
    expect(options.body).toBe(file)

    const previewCard = container.querySelector('[data-tour="datasets-preview"]')
    expect(previewCard.textContent).toContain('Discovered Columns (4)')
    expect(previewCard.textContent).toContain('Delimiter: semicolon')
    expect(previewCard.textContent).toContain('3 Rows')
    // Physical line numbers come from the server, not from array indexes.
    const lines = Array.from(previewCard.querySelectorAll('tbody tr td:first-child')).map((td) => td.textContent)
    expect(lines).toEqual(['2', '3', '5'])
    expect(container.querySelector('[data-tour="datasets-mapping"]')).not.toBeNull()
    expect(container.querySelector('select[aria-label="Map column for Function Name"]').value).toBe('func_name')
    expect(container.textContent).toContain('3 data rows')
  })

  it('does not parse CSV in the browser: the sample CSV is also previewed by the server', async () => {
    await renderDatasetsManager()
    await act(async () => {
      buttonWithText('Use sample CSV').click()
    })
    await vi.waitFor(() => expect(calls('/datasets/preview')).toHaveLength(1))
    expect(calls('/datasets/preview')[0][1].body).toBeInstanceOf(Blob)
  })

  it('shows server row-level preview errors (422 CSV_SCHEMA fields) under the upload input', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/datasets/preview')) {
        return errorResponse(422, 'CSV_SCHEMA', 'CSV row must contain 4 columns', { 'rows.4': 'CSV row must contain 4 columns' })
      }
      return jsonResponse([])
    })
    await renderDatasetsManager()
    await uploadFile()

    await vi.waitFor(() => {
      const list = container.querySelector('[aria-label="File errors from the server"]')
      expect(list).not.toBeNull()
      expect(list.textContent).toContain('Line 4: CSV row must contain 4 columns')
    })
    expect(container.textContent).not.toContain('Step 2: Preview Headers')
  })

  it('shows a delimiter error beside the delimiter select and re-previews with the chosen delimiter', async () => {
    let attempt = 0
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/datasets/preview')) {
        attempt += 1
        if (attempt === 1) {
          return errorResponse(422, 'CSV_SCHEMA', 'Ambiguous CSV delimiter; choose comma or semicolon', {
            delimiter: 'Ambiguous CSV delimiter; choose comma or semicolon',
          })
        }
        return jsonResponse(PREVIEW)
      }
      return jsonResponse([])
    })
    await renderDatasetsManager()
    await uploadFile()

    const select = container.querySelector('#csv-delimiter-select')
    await vi.waitFor(() => {
      expect(select.getAttribute('aria-invalid')).toBe('true')
      expect(container.querySelector('#csv-delimiter-error').textContent).toContain('Ambiguous CSV delimiter')
    })

    await act(async () => {
      select.value = ';'
      select.dispatchEvent(new Event('change', { bubbles: true }))
    })
    await vi.waitFor(() => expect(container.textContent).toContain('Step 2: Preview Headers'))
    expect(calls('/datasets/preview')[1][0]).toContain('delimiter=%3B')
  })

  it.each([
    [413, 'CSV_SCHEMA', 'The file is larger than the 20 MiB upload limit.'],
    [415, 'CSV_SCHEMA', 'The server only accepts raw CSV file uploads.'],
    [404, 'NOT_FOUND', 'This project or dataset was not found'],
  ])('maps preview status %i / %s to a plain message', async (status, code, text) => {
    fetchMock.mockImplementation(async (url) => (url.includes('/datasets/preview')
      ? errorResponse(status, code, 'server text')
      : jsonResponse([])))
    await renderDatasetsManager()
    await uploadFile()
    await vi.waitFor(() => expect(container.textContent).toContain(text))
  })

  it('calls onExpire when the preview returns 401', async () => {
    fetchMock.mockImplementation(async (url) => (url.includes('/datasets/preview')
      ? errorResponse(401, 'UNAUTHORIZED', 'Token expired')
      : jsonResponse([])))
    await renderDatasetsManager()
    await uploadFile()
    await vi.waitFor(() => expect(onExpire).toHaveBeenCalledWith(session))
  })

  it('imports the same file with mapping and delimiter, then shows server row statuses', async () => {
    fetchMock.mockImplementation(async (url, options) => {
      if (url.includes('/datasets/preview')) return jsonResponse(PREVIEW)
      if (url.includes('/datasets/import') && options?.method === 'POST') return jsonResponse(IMPORTED, 201)
      return jsonResponse([])
    })
    await renderDatasetsManager()
    const file = await uploadFile()
    await vi.waitFor(() => expect(buttonWithText('Import dataset (3 rows)')).toBeDefined())
    expect(container.textContent).toContain('FR-CSV-005')

    await act(async () => {
      buttonWithText('Import dataset').click()
    })

    await vi.waitFor(() => expect(container.textContent).toContain('Dataset Snapshot'))
    const [url, options] = calls('/datasets/import')[0]
    const query = new URL(url, 'http://localhost').searchParams
    expect(query.get('delimiter')).toBe(';')
    expect(JSON.parse(query.get('mapping'))).toEqual({
      function_name: 'func_name',
      task_id: 'task_id',
      expected_output: 'expected_output',
      python_source: 'python_solution',
    })
    expect(options.body).toBe(file)
    expect(options.headers['Content-Type']).toBe('text/csv')
    expect(container.textContent).toContain('Reference source is required')
    expect(container.textContent).toContain('function_name must be a Python identifier')
    // The JSON rows endpoint (browser-parsed rows) is no longer used for uploads.
    expect(fetchMock.mock.calls.some(([u, o]) => /\/datasets$/.test(u) && o?.method === 'POST')).toBe(false)
  })

  it('shows server mapping errors next to the mapping select and keeps the wizard open', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/datasets/preview')) return jsonResponse(PREVIEW)
      if (url.includes('/datasets/import')) {
        return errorResponse(422, 'CSV_SCHEMA', 'Invalid column mapping', {
          'mapping.expected_output': 'Choose an existing CSV header',
          mapping: 'Unknown canonical field',
        })
      }
      return jsonResponse([])
    })
    await renderDatasetsManager()
    await uploadFile()
    await vi.waitFor(() => expect(buttonWithText('Import dataset')).toBeDefined())

    await act(async () => {
      buttonWithText('Import dataset').click()
    })

    await vi.waitFor(() => {
      const select = container.querySelector('#mapping-expected_output')
      expect(select.getAttribute('aria-invalid')).toBe('true')
      const describedBy = select.getAttribute('aria-describedby')
      expect(container.querySelector('[id="' + describedBy + '"]').textContent).toBe('Choose an existing CSV header')
    })
    expect(container.querySelector('[data-tour="datasets-mapping"]').textContent).toContain('Unknown canonical field')
    expect(container.textContent).toContain('Invalid column mapping')
    expect(container.textContent).not.toContain('Dataset Snapshot')
  })

  it('disables import while function_name is not mapped', async () => {
    await renderDatasetsManager()
    await uploadFile()
    await vi.waitFor(() => expect(buttonWithText('Import dataset')).toBeDefined())
    const select = container.querySelector('select[aria-label="Map column for Function Name"]')
    await act(async () => {
      select.value = ''
      select.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(container.textContent).toContain('Function Name is required')
    expect(buttonWithText('Import dataset').disabled).toBe(true)
  })

  it('allows navigating to saved datasets and viewing an existing dataset', async () => {
    const existingList = [
      {
        id: 'ds-existing-1',
        project_id: 'proj-123',
        current_revision: 2,
        created_at: '2026-11-01T10:00:00Z',
        updated_at: '2026-11-02T12:00:00Z',
      },
    ]

    const datasetDetails = {
      dataset_id: 'ds-existing-1',
      project_id: 'proj-123',
      revision: 2,
      sha256: 'deadbeef12345678',
      rows: [
        {
          row_number: 2,
          task_id: 'TASK_1',
          function_name: 'existing_func',
          expected_output: 42,
          status: 'valid',
          reasons: [],
          runtime_status: 'N/A',
        },
      ],
      selected_rows: [2],
      created_at: '2026-11-01T10:00:00Z',
    }

    fetchMock.mockImplementation(async (url) => {
      if (url.endsWith('/datasets/ds-existing-1')) {
        return { ok: true, json: async () => datasetDetails }
      }
      if (url.endsWith('/datasets')) {
        return { ok: true, json: async () => existingList }
      }
      return { ok: true, json: async () => ({}) }
    })

    await renderDatasetsManager()

    const listTabBtn = buttonWithText('Project Datasets')
    await act(async () => {
      listTabBtn.click()
    })

    await vi.waitFor(() => {
      expect(container.textContent).toContain('ds-existing-1')
      expect(container.textContent).toContain('Revision 2')
    })
    expect(container.querySelector('[data-tour="datasets-list"]')).not.toBeNull()

    await act(async () => {
      buttonWithText('View & Select Rows').click()
    })

    await vi.waitFor(() => {
      expect(container.textContent).toContain('Dataset Snapshot')
      expect(container.textContent).toContain('existing_func')
      expect(container.textContent).toContain('1 Selected')
    })
  })

  it('refreshes 401 on listDatasets and expires with refreshed session on second 401', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    fetchMock.mockImplementation(async (url, opts) => {
      if (url.endsWith('/datasets')) {
        return opts?.headers?.Authorization === 'Bearer refreshed-token'
          ? { ok: true, json: async () => [{ dataset_id: 'ds-refreshed', revision: 1, total_rows: 1, valid_rows: 1, preview_only_rows: 0, invalid_rows: 0, created_at: '2026-11-01T10:00:00Z' }] }
          : { ok: false, status: 401 }
      }
      return { ok: true, json: async () => ({}) }
    })

    await renderDatasetsManager('proj-123', onRefresh)
    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(container.textContent).toContain('Project Datasets (1)')
    })
    expect(onExpire).not.toHaveBeenCalled()

    // Second scenario: retry also 401 -> onExpire(refreshed)
    onRefresh.mockClear()
    fetchMock.mockResolvedValue({ ok: false, status: 401 })
    client.clear()
    await renderDatasetsManager('proj-123', onRefresh)
    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    })
  })

  it('refreshes and expires with refreshed session on importDatasetCsv and getDataset, and guards double-click', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)

    // 1. previewDatasetCsv + importDatasetCsv refresh + second 401 -> onExpire(refreshed), with double-click guard
    let finishImport
    fetchMock.mockImplementation(async (url, opts) => {
      if (url.includes('/datasets/preview') && opts?.method === 'POST') return jsonResponse(PREVIEW)
      if (url.includes('/datasets/import') && opts?.method === 'POST') {
        if (opts?.headers?.Authorization === 'Bearer refreshed-token') {
          return { ok: false, status: 401 }
        }
        return new Promise((resolve) => {
          finishImport = () => resolve({ ok: false, status: 401 })
        })
      }
      return { ok: true, json: async () => [] }
    })
    await renderDatasetsManager('proj-123', onRefresh)
    const sampleBtn = buttonWithText('Use sample CSV')
    await act(async () => { sampleBtn.click() })
    const submitBtn = await vi.waitFor(() => {
      const btn = buttonWithText('Import dataset (3 rows)')
      expect(btn).toBeDefined()
      return btn
    })
    await act(async () => {
      submitBtn.click()
      submitBtn.click()
    })
    expect(fetchMock.mock.calls.filter(([url]) => url.includes('/datasets/import'))).toHaveLength(1)
    await act(async () => finishImport())
    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    })

    // 2. getDataset double-click guard + 401 refresh/expire
    onRefresh.mockClear()
    onExpire.mockClear()
    let finishGet
    fetchMock.mockImplementation(async (url, opts) => {
      if (url.endsWith('/datasets/ds-1')) {
        if (opts?.headers?.Authorization === 'Bearer refreshed-token') {
          return { ok: false, status: 401 }
        }
        return new Promise((resolve) => {
          finishGet = () => resolve({ ok: false, status: 401 })
        })
      }
      if (url.endsWith('/datasets')) {
        return {
          ok: true,
          json: async () => [{
            id: 'ds-1',
            current_revision: 1,
            created_at: '2026-11-01T10:00:00Z',
            updated_at: '2026-11-01T10:00:00Z',
          }],
        }
      }
      return { ok: true, json: async () => ({}) }
    })
    client.clear()
    await renderDatasetsManager('proj-123', onRefresh)
    const listTabBtn = await vi.waitFor(() => {
      const btn = Array.from(container.querySelectorAll('button')).find((b) => b.textContent.includes('Project Datasets (1)'))
      expect(btn).toBeDefined()
      return btn
    })
    await act(async () => { listTabBtn.click() })
    const viewBtn = await vi.waitFor(() => {
      const btn = Array.from(container.querySelectorAll('button')).find((b) => b.textContent.includes('View & Select Rows'))
      expect(btn).toBeDefined()
      return btn
    })
    await act(async () => {
      viewBtn.click()
      viewBtn.click()
    })
    expect(fetchMock.mock.calls.filter(([url]) => url.endsWith('/datasets/ds-1'))).toHaveLength(1)
    await act(async () => finishGet())
    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    })
  })

  it('enforces 20 MiB client upload limit before calling preview and blocks import on duplicate mapping, while surfacing original_sha256 and schema_version', async () => {
    const importedWithMeta = {
      ...IMPORTED,
      original_sha256: 'f'.repeat(64),
      schema_version: 'csv-dataset/v1',
    }
    fetchMock.mockImplementation(async (url, options) => {
      if (url.includes('/datasets/preview')) return jsonResponse(PREVIEW)
      if (url.includes('/datasets/import') && options?.method === 'POST') return jsonResponse(importedWithMeta, 201)
      return jsonResponse([])
    })

    await renderDatasetsManager()
    expect(container.textContent).toContain('up to 20 MiB')

    // Client-side > 20 MiB rejection without sending bytes to /datasets/preview
    const input = container.querySelector('#csv-file-input')
    const oversized = new File(['x'], 'huge.csv', { type: 'text/csv' })
    Object.defineProperty(oversized, 'size', { value: 20 * 1024 * 1024 + 1 })
    Object.defineProperty(input, 'files', { value: [oversized], configurable: true })
    await act(async () => input.dispatchEvent(new Event('change', { bubbles: true })))
    await vi.waitFor(() => expect(container.textContent).toContain('The file is larger than the 20 MiB upload limit.'))
    expect(calls('/datasets/preview')).toHaveLength(0)

    // Restart upload wizard cleanly to test duplicate mapping block
    await act(async () => buttonWithText('Import CSV Dataset').click())
    await vi.waitFor(() => expect(container.querySelector('#csv-file-input')).not.toBeNull())
    await uploadFile()
    await vi.waitFor(() => expect(buttonWithText('Import dataset')).toBeDefined())
    const taskSelect = container.querySelector('#mapping-task_id')
    await act(async () => {
      taskSelect.value = 'func_name'
      taskSelect.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(container.querySelector('[data-testid="mapping-duplicates"]')).not.toBeNull()
    expect(buttonWithText('Import dataset').disabled).toBe(true)

    // Resolve duplicate -> import succeeds and renders original_sha256 + schema_version
    await act(async () => {
      taskSelect.value = 'task_id'
      taskSelect.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(buttonWithText('Import dataset').disabled).toBe(false)
    await act(async () => buttonWithText('Import dataset').click())
    await vi.waitFor(() => expect(container.textContent).toContain('Dataset Snapshot'))
    expect(container.textContent).toContain('csv-dataset/v1')
    expect(container.textContent).toContain('f'.repeat(64))
  })
})
