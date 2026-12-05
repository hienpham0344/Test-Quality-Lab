import { afterEach, describe, expect, it, vi } from 'vitest'
import { APP_CONFIG } from '../../src/config'
import { ApiError, listAuditEvents, verifyProjectIntegrity } from '../../src/services/api'
import { actionLabel, actionResult, resourceKind } from '../../src/features/audit/audit-actions'
import { auditErrorMessage } from '../../src/features/audit/audit-errors'

const token = 'test-access-token'
const base = `${APP_CONFIG.apiUrl}/api/v1`

function mockFetch(body, status = 200) {
  const fetchMock = vi.fn().mockResolvedValue(Response.json(body, { status }))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => vi.unstubAllGlobals())

describe('audit api client', () => {
  it('lists audit events with only the set filters in the query string', async () => {
    const fetchMock = mockFetch([])
    await listAuditEvents(token, { action: 'project.created', from: '2026-01-01', to: '', limit: 26, offset: 0 })
    const [url, options] = fetchMock.mock.calls[0]
    expect(url).toBe(`${base}/audit-events?action=project.created&from=2026-01-01&limit=26&offset=0`)
    expect(options.headers.Authorization).toBe(`Bearer ${token}`)
  })

  it('throws ApiError with fields on an invalid range', async () => {
    mockFetch({ detail: { code: 'INPUT_INVALID', message: 'Invalid date range', fields: { from: 'Must be <= to' } } }, 422)
    const error = await listAuditEvents(token, { from: '2026-02-01', to: '2026-01-01' }).catch((e) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(auditErrorMessage(error)).toBe('The start date must be on or before the end date.')
  })

  it('rejects a non-array body', async () => {
    mockFetch({ items: [] })
    await expect(listAuditEvents(token)).rejects.toThrow('Invalid audit events response')
  })

  it('verifies project integrity with an encoded project id', async () => {
    const report = { project_id: 'p', ok: true, checked_records: 3, checked_artifacts: 1, violations: [] }
    const fetchMock = mockFetch(report)
    await expect(verifyProjectIntegrity(token, 'project/ #')).resolves.toEqual(report)
    expect(fetchMock.mock.calls[0][0]).toBe(`${base}/projects/project%2F%20%23/audit/integrity`)
  })

  it('maps integrity 404 to an access message', async () => {
    mockFetch({ detail: { code: 'NOT_FOUND', message: 'x', fields: {} } }, 404)
    const error = await verifyProjectIntegrity(token, 'p').catch((e) => e)
    expect(error.status).toBe(404)
    expect(auditErrorMessage(error, 'integrity')).toContain('not found')
  })
})

describe('audit action helpers', () => {
  it('labels known actions and falls back to the raw action', () => {
    expect(actionLabel('auth.login_failed')).toBe('Sign-in failed')
    expect(actionLabel('custom.action')).toBe('custom.action')
  })

  it('derives the result from the action name only', () => {
    expect(actionResult('auth.login_failed')).toBe('Failure')
    expect(actionResult('auth.login_succeeded')).toBe('Success')
    expect(resourceKind('project.updated')).toBe('Project')
    expect(resourceKind('generation.started')).toBeNull()
  })
})
