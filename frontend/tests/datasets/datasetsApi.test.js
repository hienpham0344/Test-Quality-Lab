import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, getExecution, importDatasetCsv, previewDatasetCsv } from '../../src/services/api'

function stubFetch(response) {
  const fetchMock = vi.fn().mockResolvedValue(response)
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => vi.unstubAllGlobals())

describe('datasets CSV API (server preview/import)', () => {
  const file = new Blob(['a;b\n1;2\n'], { type: 'text/csv' })

  it('previewDatasetCsv posts raw bytes as text/csv with an optional delimiter', async () => {
    const preview = { headers: ['a', 'b'], delimiter: ';', row_count: 1, preview_rows: [{ row_number: 2, values: ['1', '2'] }] }
    const fetchMock = stubFetch({ ok: true, json: async () => preview })

    await expect(previewDatasetCsv('tok', 'p 1', file, { delimiter: ';' })).resolves.toEqual(preview)
    const [url, options] = fetchMock.mock.calls[0]
    expect(url).toMatch(/\/api\/v1\/projects\/p%201\/datasets\/preview\?delimiter=%3B$/)
    expect(options).toMatchObject({ method: 'POST', body: file })
    expect(options.headers).toEqual({ 'Content-Type': 'text/csv', Authorization: 'Bearer tok' })

    await previewDatasetCsv('tok', 'p1', file)
    expect(fetchMock.mock.calls[1][0]).toMatch(/\/datasets\/preview$/)
  })

  it('importDatasetCsv sends mapping JSON and delimiter as query parameters', async () => {
    const fetchMock = stubFetch({ ok: true, status: 201, json: async () => ({ dataset_id: 'd1', revision: 1 }) })
    await importDatasetCsv('tok', 'p1', file, { mapping: { function_name: 'b' }, delimiter: ';' })
    const url = new URL(fetchMock.mock.calls[0][0], 'http://localhost')
    expect(url.pathname).toMatch(/\/api\/v1\/projects\/p1\/datasets\/import$/)
    expect(url.searchParams.get('delimiter')).toBe(';')
    expect(JSON.parse(url.searchParams.get('mapping'))).toEqual({ function_name: 'b' })
    expect(fetchMock.mock.calls[0][1].body).toBe(file)
  })

  it('throws ApiError with status, code and fields on 422 CSV_SCHEMA', async () => {
    stubFetch({
      ok: false,
      status: 422,
      json: async () => ({ detail: { code: 'CSV_SCHEMA', message: 'Invalid column mapping', fields: { 'mapping.function_name': 'Choose a CSV header for function_name' } } }),
    })
    const error = await importDatasetCsv('tok', 'p1', file, { mapping: {} }).catch((caught) => caught)
    expect(error).toBeInstanceOf(ApiError)
    expect(error.status).toBe(422)
    expect(error.code).toBe('CSV_SCHEMA')
    expect(error.fields).toEqual({ 'mapping.function_name': 'Choose a CSV header for function_name' })
  })
})

describe('getExecution', () => {
  it('rejects a response that is not an execution object', async () => {
    stubFetch({ ok: true, json: async () => [] })
    await expect(getExecution('tok', 'p1', 'e1')).rejects.toThrow('Invalid execution response')
  })
})
