import { describe, expect, it } from 'vitest'
import { summarizeCases } from '../../src/features/executions/case-evidence'

const complete = {
  status: 'COMPLETED', total_cases: 1, completed_cases: 1, passed_cases: 1, failed_cases: 0,
  skipped_cases: 0, timeout_cases: 0, error_cases: 0, cases: [{ status: 'PASSED' }],
  measurement_evidence: { verified: true }, oracle: { summary: { DATASET_VERIFIED: 1 } },
}

describe('FR-EVL-001..002 runtime evidence', () => {
  it('includes case errors in the denominator and reports skips separately for a completed suite', () => {
    const result = summarizeCases({
      ...complete, total_cases: 4, completed_cases: 4, failed_cases: 1, error_cases: 1, skipped_cases: 1,
      cases: ['PASSED', 'FAILED', 'ERROR', 'SKIPPED'].map((status) => ({ status })),
    })
    expect(result).toMatchObject({ passRate: '33.3', denominator: 3, error: 1, skipped: 1 })
  })

  it('does not round a case error up to a perfect pass rate', () => {
    const result = summarizeCases({
      ...complete, total_cases: 3001, completed_cases: 3001, passed_cases: 3000, error_cases: 1,
      cases: [...Array(3000).fill({ status: 'PASSED' }), { status: 'ERROR' }],
    })
    expect(result).toMatchObject({ passRate: '<100', denominator: 3001, error: 1 })
  })

  it.each([
    [{ oracle: null }, 'N/A'],
    [{ oracle: { summary: { DATASET_VERIFIED: 1, QUARANTINED: 1 } } }, 'N/A'],
    [{ oracle: { summary: { DATASET_UNVERIFIED: 1 } } }, 'N/A'],
    [{ oracle: { summary: { DATASET_VERIFIED: 1 }, rows: [{ source: 'DATASET_VERIFIED', usable: true, verified: false }] } }, 'N/A'],
    [{ oracle: { summary: { DATASET_VERIFIED: '1' } } }, 'N/A'],
    [{ measurement_evidence: { verified: false } }, 'N/A'],
    [{ measurement_evidence: { verified: true, complete: false } }, 'N/A'],
    [{ measurement_evidence: { verified: true, runner: { status: 'TIMEOUT' } } }, 'TIMEOUT'],
    [{ measurement_evidence: { verified: true, collection: { status: 'FAILED' } } }, 'FAILED'],
    [{ measurement_evidence: { verified: true, collection: {
      status: 'COMPLETED', collection_passed: true, collected_count: 2,
    } } }, 'N/A'],
    [{ measurement_evidence: { verified: true, artifact_sha256: 'different' } }, 'N/A'],
    [{ total_cases: null }, 'N/A'], [{ completed_cases: 0 }, 'N/A'], [{ failed_cases: null }, 'N/A'],
    [{ status: 'RUNNING' }, 'N/A'], [{ status: 'BLOCKED' }, 'N/A'],
    [{ cases: [...complete.cases, { status: 'ERROR' }] }, 'N/A'],
    [{ status: 'FAILED' }, 'FAILED'],
    [{ cases: [...complete.cases, { status: 'TIMEOUT' }] }, 'TIMEOUT'],
    [{ measurement_evidence: { verified: true, runtime: { status: 'TIMEOUT' } } }, 'TIMEOUT'],
  ])('withholds invalid rates for %j', (patch, state) => {
    expect(summarizeCases({ ...complete, ...patch })).toMatchObject({ passRate: null, state, reason: expect.any(String) })
  })
})
