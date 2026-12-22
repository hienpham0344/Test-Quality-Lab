// @vitest-environment jsdom
import { act, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AssertionQualityCard } from '../../src/features/executions/AssertionQualityCard'

let container
let root

function setInputValue(element, value) {
  if (element instanceof HTMLSelectElement) {
    element.value = value
    element.dispatchEvent(new Event('change', { bubbles: true }))
    return
  }
  const isTextArea = element instanceof HTMLTextAreaElement
  const prototype = isTextArea ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
  const setter = Object.getOwnPropertyDescriptor(prototype, 'value').set
  setter.call(element, value)
  element.dispatchEvent(new Event('input', { bubbles: true }))
  element.dispatchEvent(new Event('change', { bubbles: true }))
}

const mockCompleteDetails = {
  score: 83.3,
  summary: {
    total: 6,
    verified: 5,
    failed: 1,
    ineffective: 0,
    pass_rate: 83.3,
    density: 2.0,
    assertion_less_cases: 0,
  },
  assertions: [
    {
      id: 'AST-01',
      test_case: 'test_add',
      statement: 'assert add(2, 3) == 5',
      type: 'EQUALITY',
      line: 12,
      status: 'VERIFIED',
      strength: 'HIGH',
      explanation: 'Validates exact arithmetic return value.',
    },
    {
      id: 'AST-02',
      test_case: 'test_add',
      statement: 'assert isinstance(add(2, 3), int)',
      type: 'TYPE_INSTANCE',
      line: 13,
      status: 'VERIFIED',
      strength: 'MEDIUM',
      explanation: 'Ensures return value is integer.',
    },
    {
      id: 'AST-03',
      test_case: 'test_multiply',
      statement: 'assert multiply(4, 5) == 20',
      type: 'EQUALITY',
      line: 20,
      status: 'VERIFIED',
      strength: 'HIGH',
      explanation: 'Validates multiplication product.',
    },
    {
      id: 'AST-04',
      test_case: 'test_edge',
      statement: 'assert result == 1',
      type: 'EQUALITY',
      line: 28,
      status: 'FAILED',
      strength: 'HIGH',
      explanation: 'Expected 1 but got 0 due to edge case failure.',
    },
    {
      id: 'AST-05',
      test_case: 'test_fibonacci',
      statement: 'assert fibonacci(5) == 5',
      type: 'EQUALITY',
      line: 35,
      status: 'VERIFIED',
      strength: 'HIGH',
      explanation: 'Validates recursive sequence value.',
    },
    {
      id: 'AST-06',
      test_case: 'test_fibonacci',
      statement: 'assert fibonacci(0) == 0',
      type: 'RELATIONAL',
      line: 36,
      status: 'VERIFIED',
      strength: 'HIGH',
      explanation: 'Validates base case invariant.',
    },
  ],
  unavailable_reason: null,
}

const mockTestCases = [
  { id: 'c1', name: 'test_add', status: 'PASSED', assertions_count: 2 },
  { id: 'c2', name: 'test_multiply', status: 'PASSED', assertions_count: 1 },
  { id: 'c3', name: 'test_edge', status: 'FAILED', assertions_count: 1 },
]

describe('AssertionQualityCard component (UC-10 DoD)', () => {
  beforeEach(() => {
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
  })

  afterEach(() => {
    act(() => {
      root.unmount()
    })
    container.remove()
    container = null
  })

  it('renders assertion score, pass rate, density, and supporting evidence table', async () => {
    await act(async () => {
      root.render(
        <AssertionQualityCard
          assertionScore={83.3}
          assertionDetails={mockCompleteDetails}
          testCases={mockTestCases}
        />
      )
    })

    expect(container.textContent).toContain('Assertion quality & invariant checks')
    expect(container.textContent).toContain('83.3%')
    expect(container.textContent).toContain('2.0 / test')
    expect(container.textContent).toContain('6 checks')
    expect(container.textContent).toContain('assert add(2, 3) == 5')
    expect(container.textContent).toContain('AST-01')
    expect(container.textContent).toContain('test_add')
  })

  it('toggles metric equation explanation drawer and displays verified equations', async () => {
    await act(async () => {
      root.render(
        <AssertionQualityCard
          assertionScore={83.3}
          assertionDetails={mockCompleteDetails}
          testCases={mockTestCases}
        />
      )
    })

    // Initially closed
    expect(container.querySelector('[data-testid="assertion-equation-drawer"]')).toBeNull()

    // Click toggle button
    const toggleBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent.includes('Metric Equation')
    )
    expect(toggleBtn).toBeDefined()

    await act(async () => {
      toggleBtn.click()
    })

    const drawer = container.querySelector('[data-testid="assertion-equation-drawer"]')
    expect(drawer).not.toBeNull()
    expect(drawer.textContent).toContain('Assertion Quality Score (%)')
    expect(drawer.textContent).toContain('Meaningful Reviewed Assertions / Reviewed Assertions')
    expect(drawer.textContent).toContain('Assertion Pass Rate (%)')
    expect(drawer.textContent).toContain('Assertion Density')
    expect(drawer.textContent).toContain('INEFFECTIVE')
  })

  it('returns N/A rather than fabricating 0.0% when a suite has 0 assertions or is unreviewed (SRS v1.2 Appendix D)', async () => {
    await act(async () => {
      root.render(
        <AssertionQualityCard
          assertionScore={0}
          assertionDetails={{
            score: 0,
            summary: { total: 0, reviewed: 0, assertion_less_cases: 1 },
            assertions: [],
          }}
          testCases={[{ id: 'c1', name: 'test_empty', assertions_count: 0, assertions: [] }]}
        />,
      )
    })

    const pill = container.querySelector('[data-testid="assertion-status-pill"]')
    expect(pill.textContent).toBe('N/A')
    expect(container.textContent).toContain('Suite contains 0 assertions; per SRS v1.2 Appendix D, Assertion Quality is N/A rather than 0.0%.')
  })

  it('explicitly handles numeric zero (0.0% distinct from N/A) without fabricating values', async () => {
    const zeroDetails = {
      score: 0,
      summary: {
        total: 2,
        verified: 0,
        failed: 1,
        ineffective: 1,
        pass_rate: 0,
        density: 1.0,
        assertion_less_cases: 0,
      },
      assertions: [
        {
          id: 'AST-Z1',
          test_case: 'test_trivial',
          statement: 'assert True',
          type: 'IDENTITY_BOOLEAN',
          line: 10,
          status: 'INEFFECTIVE',
          strength: 'LOW',
          explanation: 'Tautological assertion',
        },
      ],
      unavailable_reason: 'All evaluated assertions were trivial or ineffective.',
    }

    await act(async () => {
      root.render(
        <AssertionQualityCard
          assertionScore={0}
          assertionDetails={zeroDetails}
          testCases={[{ id: 'c1', name: 'test_trivial' }]}
        />
      )
    })

    const statusPill = container.querySelector('[data-testid="assertion-status-pill"]')
    expect(statusPill.textContent).toBe('0.0%')
    expect(container.textContent).toContain('(zero distinct from N/A)')
    expect(container.textContent).toContain('All evaluated assertions were trivial or ineffective.')
  })

  it('handles N/A state with explicit unavailable notice', async () => {
    await act(async () => {
      root.render(
        <AssertionQualityCard
          assertionScore="N/A"
          assertionDetails={{
            score: 'N/A',
            assertions: [],
            unavailable_reason: 'Execution is queued; assertion analysis pending.',
          }}
          testCases={[]}
        />
      )
    })

    const banner = container.querySelector('[data-testid="assertion-unavailable-banner"]')
    expect(banner).not.toBeNull()
    expect(banner.textContent).toContain('Execution is queued; assertion analysis pending.')
  })

  it('handles TIMEOUT state with timeout explanation notice', async () => {
    await act(async () => {
      root.render(
        <AssertionQualityCard
          assertionScore="TIMEOUT"
          assertionDetails={null}
          testCases={[]}
        />
      )
    })

    const banner = container.querySelector('[data-testid="assertion-unavailable-banner"]')
    expect(banner).not.toBeNull()
    expect(banner.textContent).toContain('60s sandbox hard timeout')
    expect(banner.textContent).toContain('No fabricated metrics are computed')
  })

  it('handles FAILED state with parsing failure explanation', async () => {
    await act(async () => {
      root.render(
        <AssertionQualityCard
          assertionScore="FAILED"
          assertionDetails={null}
          testCases={[]}
        />
      )
    })

    const banner = container.querySelector('[data-testid="assertion-unavailable-banner"]')
    expect(banner).not.toBeNull()
    expect(banner.textContent).toContain('syntax error or execution exception')
  })

  it('detects and warns about assertion-less test cases', async () => {
    const testCasesWithAssertionLess = [
      { id: 'c1', name: 'test_add', assertions_count: 2 },
      { id: 'c2', name: 'test_empty_case', assertions_count: 0 },
    ]

    const onInspect = vi.fn()

    await act(async () => {
      root.render(
        <AssertionQualityCard
          assertionScore={85.0}
          assertionDetails={mockCompleteDetails}
          testCases={testCasesWithAssertionLess}
          onInspectCase={onInspect}
        />
      )
    })

    const warning = container.querySelector('[data-testid="assertion-less-warning"]')
    expect(warning).not.toBeNull()
    expect(warning.textContent).toContain('Assertion-less Tests Detected')
    expect(warning.textContent).toContain('test_empty_case')

    // Click inspect pill
    const inspectBtn = warning.querySelector('button')
    await act(async () => {
      inspectBtn.click()
    })
    expect(onInspect).toHaveBeenCalledWith('test_empty_case')
  })

  it('filters assertions by status pills (VERIFIED, FAILED, INEFFECTIVE)', async () => {
    await act(async () => {
      root.render(
        <AssertionQualityCard
          assertionScore={83.3}
          assertionDetails={mockCompleteDetails}
          testCases={mockTestCases}
        />
      )
    })

    expect(container.textContent).toContain('assert add(2, 3) == 5')
    expect(container.textContent).toContain('assert result == 1')

    // Filter by FAILED
    const failedBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent.trim() === 'Failed'
    )
    expect(failedBtn).toBeDefined()

    await act(async () => {
      failedBtn.click()
    })

    expect(container.textContent).toContain('assert result == 1')
    expect(container.textContent).not.toContain('assert add(2, 3) == 5')
  })

  it('shows and filters human rubric badges independently of runtime results and assertion types', async () => {
    const labels = ['EFFECTIVE', 'WEAK', 'TRIVIAL', 'INCORRECT', 'N/A']
    const details = {
      summary: { total: 5, reviewed: 4, meaningful_reviewed: 1, verified: 1, pass_rate: null },
      assertions: labels.map((label, index) => ({
        ...mockCompleteDetails.assertions[index],
        status: index % 2 ? 'UNCHECKED' : label,
        rubric_label: index % 2 ? label : null,
      })),
    }
    await act(async () => {
      root.render(<AssertionQualityCard assertionScore={25} assertionDetails={details} />)
    })

    const rows = () => [...container.querySelectorAll('tbody tr')]
    const filter = (label) => [...container.querySelectorAll('button')].find((item) => item.textContent === label)
    expect(container.textContent).toContain('Human review · 1 / 4 marked EFFECTIVE')
    expect(container.textContent).not.toContain('1 / 5 verified')
    expect(container.textContent).not.toContain('100.0%')
    expect(rows().map((row) => row.cells[4].textContent)).toEqual(labels.map((label) => `Human review · ${label}`))
    for (const [index, label] of labels.entries()) {
      await act(async () => filter(`Human review · ${label}`).click())
      expect(rows()).toHaveLength(1)
      expect(rows()[0].textContent).toContain(details.assertions[index].id)
    }
    await act(async () => filter('All Statuses').click())
    expect(rows()).toHaveLength(5)
  })

  it('filters assertions by type selector', async () => {
    await act(async () => {
      root.render(
        <AssertionQualityCard
          assertionScore={83.3}
          assertionDetails={mockCompleteDetails}
          testCases={mockTestCases}
        />
      )
    })

    const select = container.querySelector('select[aria-label="Filter assertions by type"]')
    expect(select).not.toBeNull()

    await act(async () => {
      setInputValue(select, 'TYPE_INSTANCE')
    })

    expect(container.textContent).toContain('assert isinstance(add(2, 3), int)')
    expect(container.textContent).not.toContain('assert multiply(4, 5) == 20')
  })

  it('searches assertions by query and clears search', async () => {
    await act(async () => {
      root.render(
        <AssertionQualityCard
          assertionScore={83.3}
          assertionDetails={mockCompleteDetails}
          testCases={mockTestCases}
        />
      )
    })

    const searchInput = container.querySelector('input[placeholder*="Search assertions"]')
    expect(searchInput).not.toBeNull()

    await act(async () => {
      setInputValue(searchInput, 'fibonacci')
    })

    expect(container.textContent).toContain('assert fibonacci(5) == 5')
    expect(container.textContent).not.toContain('assert add(2, 3) == 5')

    // Clear search
    const clearBtn = container.querySelector('button[type="button"] svg.lucide-x').closest('button')
    await act(async () => {
      clearBtn.click()
    })

    expect(container.textContent).toContain('assert add(2, 3) == 5')
  })

  it('calls onInspectCase when clicking a test case link in the table', async () => {
    const onInspect = vi.fn()

    await act(async () => {
      root.render(
        <AssertionQualityCard
          assertionScore={83.3}
          assertionDetails={mockCompleteDetails}
          testCases={mockTestCases}
          onInspectCase={onInspect}
        />
      )
    })

    const caseBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent.includes('test_add')
    )
    expect(caseBtn).toBeDefined()

    await act(async () => {
      caseBtn.click()
    })

    expect(onInspect).toHaveBeenCalledWith('test_add')
  })

  it('supports backend AssertionType aliases (TYPE, IDENTITY, TRIVIAL) in table and filter', async () => {
    const backendTypedDetails = {
      score: 66.7,
      summary: { total: 3, verified: 2, failed: 0, ineffective: 1 },
      assertions: [
        { id: 'A-1', test_case: 'test_t', statement: 'assert isinstance(x, int)', type: 'TYPE', line: 4, status: 'VERIFIED', strength: 'MEDIUM' },
        { id: 'A-2', test_case: 'test_i', statement: 'assert x is not None', type: 'IDENTITY', line: 5, status: 'VERIFIED', strength: 'MEDIUM' },
        { id: 'A-3', test_case: 'test_triv', statement: 'assert True', type: 'TRIVIAL', line: 6, status: 'INEFFECTIVE', strength: 'LOW' },
      ],
    }

    await act(async () => {
      root.render(
        <AssertionQualityCard
          assertionScore={66.7}
          assertionDetails={backendTypedDetails}
          testCases={[{ id: 'c1', name: 'test_t' }, { id: 'c2', name: 'test_i' }, { id: 'c3', name: 'test_triv' }]}
        />,
      )
    })

    expect(container.textContent).toContain('Type & Instance')
    expect(container.textContent).toContain('Identity & Truthiness')
    expect(container.textContent).toContain('Trivial / Tautology')

    const select = container.querySelector('select[aria-label="Filter assertions by type"]')
    await act(async () => {
      setInputValue(select, 'TYPE_INSTANCE')
    })

    expect(container.textContent).toContain('assert isinstance(x, int)')
    expect(container.textContent).not.toContain('assert x is not None')

    await act(async () => {
      setInputValue(select, 'TRIVIAL')
    })
    expect(container.textContent).toContain('assert True')
    expect(container.textContent).not.toContain('assert isinstance(x, int)')
  })

  describe('Assertion reviews API wiring (FE-06)', () => {
    let fetchMock

    beforeEach(() => {
      fetchMock = vi.fn()
      vi.stubGlobal('fetch', fetchMock)
    })

    afterEach(() => {
      vi.unstubAllGlobals()
    })

    it('keeps Failed and Verified runtime filters alongside saved human rubric badges', async () => {
      fetchMock.mockResolvedValueOnce(Response.json({
        reviews: [
          { assertion_id: 'AST-01', rubric_label: 'WEAK', notes: null },
          { assertion_id: 'AST-04', rubric_label: 'EFFECTIVE', notes: null },
        ],
      }))
      await act(async () => {
        root.render(
          <AssertionQualityCard assertionScore={83.3} assertionDetails={mockCompleteDetails}
            projectId="proj-1" runId="run-1" session={{ accessToken: 'tok-1' }} />,
        )
      })
      const filter = (label) => [...container.querySelectorAll('button')].find((item) => item.textContent === label)
      const row = (id) => container.querySelector(`[data-testid="review-rubric-${id}"]`)?.closest('tr')
      await vi.waitFor(() => expect(row('AST-04').cells[4].textContent).toContain('Human review · EFFECTIVE'))
      await act(async () => filter('Failed').click())
      expect(row('AST-04').cells[4].textContent).toContain('Failed')
      expect(row('AST-04').cells[4].textContent).toContain('Human review · EFFECTIVE')
      expect(row('AST-01')).toBeUndefined()
      await act(async () => filter('Verified').click())
      expect(row('AST-01').cells[4].textContent).toContain('Verified')
      expect(row('AST-01').cells[4].textContent).toContain('Human review · WEAK')
      expect(row('AST-04')).toBeUndefined()
      await act(async () => filter('Human review · EFFECTIVE').click())
      expect(container.querySelectorAll('tbody tr')).toHaveLength(1)
      expect(row('AST-04').cells[4].textContent).toContain('Failed')
    })

    it('uses shared auth and invokes the evaluation callback only after a successful PUT', async () => {
      const requestAuthed = vi.fn((call) => call('shared-session'))
      const onReviewSaved = vi.fn()
      fetchMock
        .mockResolvedValueOnce(Response.json({ reviews: [] }))
        .mockResolvedValueOnce(Response.json({}, { status: 422 }))
        .mockResolvedValueOnce(Response.json({
          reviews: [{ assertion_id: 'AST-01', rubric_label: 'WEAK', notes: 'Saved note' }],
        }))
      await act(async () => {
        root.render(
          <AssertionQualityCard assertionScore="N/A" assertionDetails={mockCompleteDetails}
            projectId="proj-1" runId="run-1" requestAuthed={requestAuthed} onReviewSaved={onReviewSaved} />,
        )
      })
      const rubric = container.querySelector('[data-testid="review-rubric-AST-01"]')
      const notes = container.querySelector('[data-testid="review-notes-AST-01"]')
      const save = container.querySelector('[data-testid="save-review-btn-AST-01"]')
      await act(async () => {
        setInputValue(rubric, 'WEAK')
        setInputValue(notes, 'Draft note')
      })
      await act(async () => save.click())
      expect(onReviewSaved).not.toHaveBeenCalled()
      expect(rubric.closest('tr').querySelector('[role="alert"]').textContent).toContain('Failed to save review')
      expect(notes.value).toBe('Draft note')
      await act(async () => save.click())
      expect(requestAuthed).toHaveBeenCalledTimes(3)
      expect(fetchMock.mock.calls.map(([, opts]) => opts.method)).toEqual(['GET', 'PUT', 'PUT'])
      expect(fetchMock.mock.calls.every(([, opts]) => opts.headers.Authorization === 'Bearer shared-session')).toBe(true)
      expect(onReviewSaved).toHaveBeenCalledExactlyOnceWith(fetchMock.mock.calls[2][1].signal)
      expect(notes.value).toBe('Saved note')
      expect(rubric.closest('tr').textContent).toContain('Human review · WEAK')
    })

    it('loads existing reviews, validates notes <= 4000 chars, and saves review via PUT', async () => {
      fetchMock.mockImplementation(async (url, opts) => {
        if (url.endsWith('/assertion-reviews') && (!opts?.method || opts.method === 'GET')) {
          return Response.json({
            project_id: 'proj-1',
            run_id: 'run-1',
            reviews: [
              { assertion_id: 'AST-01', rubric_label: 'EFFECTIVE', notes: 'Initial review' },
            ],
          })
        }
        if (url.endsWith('/assertion-reviews') && opts?.method === 'PUT') {
          const payload = JSON.parse(opts.body)
          return Response.json({
            project_id: 'proj-1',
            run_id: 'run-1',
            reviews: payload.reviews,
          })
        }
        return Response.json({})
      })

      await act(async () => {
        root.render(
          <AssertionQualityCard
            assertionScore={83.3}
            assertionDetails={mockCompleteDetails}
            testCases={mockTestCases}
            projectId="proj-1"
            runId="run-1"
            session={{ accessToken: 'tok-1' }}
          />,
        )
      })

      await vi.waitFor(() => {
        expect(container.querySelector('[data-testid="review-rubric-AST-01"]')?.value).toBe('EFFECTIVE')
      })
      expect(container.querySelector('[data-testid="review-notes-AST-01"]').value).toBe('Initial review')

      // Client-side 4000-char validation blocks PUT
      const notesInput = container.querySelector('[data-testid="review-notes-AST-01"]')
      await act(async () => {
        setInputValue(notesInput, 'a'.repeat(4001))
      })
      expect(container.querySelector('[data-testid="review-notes-limit-error-AST-01"]')).not.toBeNull()

      const saveBtn = container.querySelector('[data-testid="save-review-btn-AST-01"]')
      await act(async () => {
        saveBtn.click()
      })
      expect(fetchMock.mock.calls.filter(([, o]) => o?.method === 'PUT')).toHaveLength(0)
      expect(container.querySelector('[data-testid="review-status-AST-01"]').textContent).toContain('4000 characters or fewer')

      // Valid update sends PUT and shows saved status
      await act(async () => {
        setInputValue(container.querySelector('[data-testid="review-rubric-AST-01"]'), 'WEAK')
        setInputValue(notesInput, 'Needs stronger bound')
      })
      await act(async () => {
        saveBtn.click()
      })

      await vi.waitFor(() => {
        expect(container.querySelector('[data-testid="review-status-AST-01"]')?.textContent).toContain('Review saved')
      })
      const putCalls = fetchMock.mock.calls.filter(([, o]) => o?.method === 'PUT')
      expect(putCalls).toHaveLength(1)
      expect(JSON.parse(putCalls[0][1].body)).toEqual({
        reviews: [{ assertion_id: 'AST-01', rubric_label: 'WEAK', notes: 'Needs stronger bound' }],
      })
    })

    it('refreshes 401 and calls onExpire with attemptedSession on assertion review failure', async () => {
      const s1 = { accessToken: 's1' }
      const s2 = { accessToken: 's2' }
      const onRefresh = vi.fn(async () => s2)
      const onExpire = vi.fn()
      fetchMock.mockResolvedValue(Response.json({ detail: { message: 'Expired' } }, { status: 401 }))

      await act(async () => {
        root.render(
          <AssertionQualityCard
            assertionScore={83.3}
            assertionDetails={mockCompleteDetails}
            testCases={mockTestCases}
            projectId="proj-1"
            runId="run-1"
            session={s1}
            onRefresh={onRefresh}
            onExpire={onExpire}
          />,
        )
      })

      await vi.waitFor(() => {
        expect(onRefresh).toHaveBeenCalledExactlyOnceWith(s1)
        expect(onExpire).toHaveBeenCalledExactlyOnceWith(s2)
      })
    })

    it('calls onRefresh once and onExpire(S2) once on S1 -> S2 -> 401 with App-style setSession(S2)', async () => {
      const s1 = { accessToken: 's1' }
      const s2 = { accessToken: 's2' }
      const refreshSpy = vi.fn()
      const expireSpy = vi.fn()
      fetchMock.mockResolvedValue(Response.json({ detail: { message: 'Expired' } }, { status: 401 }))

      function Harness() {
        const [session, setSession] = useState(s1)
        const handleRefresh = async (stale) => {
          refreshSpy(stale)
          setSession(s2)
          return s2
        }
        const handleExpire = (attempted) => {
          expireSpy(attempted)
          setSession(null)
        }
        return (
          <AssertionQualityCard
            assertionScore={83.3}
            assertionDetails={mockCompleteDetails}
            testCases={mockTestCases}
            projectId="proj-1"
            runId="run-1"
            session={session}
            onRefresh={handleRefresh}
            onExpire={handleExpire}
          />
        )
      }

      await act(async () => {
        root.render(<Harness />)
      })

      await vi.waitFor(() => {
        expect(refreshSpy).toHaveBeenCalledExactlyOnceWith(s1)
        expect(expireSpy).toHaveBeenCalledExactlyOnceWith(s2)
      })
      expect(fetchMock).toHaveBeenCalledTimes(2)
    })

    it('resets drafts and rowStatusById with zero cross-run leakage when switching runId on mounted card', async () => {
      let resolveRun2Get
      fetchMock.mockImplementation(async (url, opts) => {
        if (url.includes('/runs/run-1/assertion-reviews') && (!opts?.method || opts.method === 'GET')) {
          return Response.json({
            project_id: 'proj-1',
            run_id: 'run-1',
            reviews: [{ assertion_id: 'AST-01', rubric_label: 'WEAK', notes: 'Run 1 note' }],
          })
        }
        if (url.includes('/runs/run-1/assertion-reviews') && opts?.method === 'PUT') {
          const payload = JSON.parse(opts.body)
          return Response.json({ project_id: 'proj-1', run_id: 'run-1', reviews: payload.reviews })
        }
        if (url.includes('/runs/run-2/assertion-reviews')) {
          return new Promise((resolve) => {
            resolveRun2Get = resolve
          })
        }
        return Response.json({})
      })

      await act(async () => {
        root.render(
          <AssertionQualityCard
            assertionScore={83.3}
            assertionDetails={mockCompleteDetails}
            testCases={mockTestCases}
            projectId="proj-1"
            runId="run-1"
            session={{ accessToken: 'tok-1' }}
          />,
        )
      })

      await vi.waitFor(() => {
        expect(container.querySelector('[data-testid="review-rubric-AST-01"]')?.value).toBe('WEAK')
      })

      await act(async () => {
        container.querySelector('[data-testid="save-review-btn-AST-01"]').click()
      })
      await vi.waitFor(() => {
        expect(container.querySelector('[data-testid="review-status-AST-01"]')?.textContent).toContain(
          'Review saved',
        )
      })

      // Also create an unsaved draft on AST-02 in run-1
      await act(async () => {
        setInputValue(container.querySelector('[data-testid="review-rubric-AST-02"]'), 'TRIVIAL')
        setInputValue(container.querySelector('[data-testid="review-notes-AST-02"]'), 'Run 1 draft')
      })

      // Re-render mounted card with run-2 while run-2 GET is still pending
      await act(async () => {
        root.render(
          <AssertionQualityCard
            assertionScore={83.3}
            assertionDetails={mockCompleteDetails}
            testCases={mockTestCases}
            projectId="proj-1"
            runId="run-2"
            session={{ accessToken: 'tok-1' }}
          />,
        )
      })

      // Immediately cleared before run-2 GET resolves
      expect(container.querySelector('[data-testid="review-rubric-AST-01"]').value).toBe('')
      expect(container.querySelector('[data-testid="review-notes-AST-01"]').value).toBe('')
      expect(container.querySelector('[data-testid="review-status-AST-01"]')).toBeNull()
      expect(container.querySelector('[data-testid="review-rubric-AST-02"]').value).toBe('')
      expect(container.querySelector('[data-testid="review-notes-AST-02"]').value).toBe('')

      await act(async () => {
        resolveRun2Get(
          Response.json({
            project_id: 'proj-1',
            run_id: 'run-2',
            reviews: [{ assertion_id: 'AST-01', rubric_label: 'EFFECTIVE', notes: 'Run 2 note' }],
          }),
        )
      })

      await vi.waitFor(() => {
        expect(container.querySelector('[data-testid="review-rubric-AST-01"]')?.value).toBe(
          'EFFECTIVE',
        )
      })
      expect(container.querySelector('[data-testid="review-notes-AST-01"]').value).toBe('Run 2 note')
      expect(container.querySelector('[data-testid="review-status-AST-01"]')).toBeNull()
      expect(container.querySelector('[data-testid="review-rubric-AST-02"]').value).toBe('')
      expect(container.querySelector('[data-testid="review-notes-AST-02"]').value).toBe('')
    })

    it('preserves both saved reviews when saving AST-01 and AST-02 concurrently', async () => {
      const pendingPuts = {}
      fetchMock.mockImplementation(async (url, opts) => {
        if (url.endsWith('/assertion-reviews') && (!opts?.method || opts.method === 'GET')) {
          return Response.json({ project_id: 'proj-1', run_id: 'run-1', reviews: [] })
        }
        if (url.endsWith('/assertion-reviews') && opts?.method === 'PUT') {
          const payload = JSON.parse(opts.body)
          const id = payload.reviews[0].assertion_id
          return new Promise((resolve) => {
            pendingPuts[id] = () =>
              resolve(
                Response.json({
                  project_id: 'proj-1',
                  run_id: 'run-1',
                  reviews: payload.reviews,
                }),
              )
          })
        }
        return Response.json({})
      })

      await act(async () => {
        root.render(
          <AssertionQualityCard
            assertionScore={83.3}
            assertionDetails={mockCompleteDetails}
            testCases={mockTestCases}
            projectId="proj-1"
            runId="run-1"
            session={{ accessToken: 'tok-1' }}
          />,
        )
      })

      await vi.waitFor(() => {
        expect(container.querySelector('[data-testid="assertion-reviews-loading"]')).toBeNull()
      })

      await act(async () => {
        setInputValue(container.querySelector('[data-testid="review-rubric-AST-01"]'), 'EFFECTIVE')
        setInputValue(container.querySelector('[data-testid="review-notes-AST-01"]'), 'First note')
        setInputValue(container.querySelector('[data-testid="review-rubric-AST-02"]'), 'WEAK')
        setInputValue(container.querySelector('[data-testid="review-notes-AST-02"]'), 'Second note')
      })

      await act(async () => {
        container.querySelector('[data-testid="save-review-btn-AST-01"]').click()
        container.querySelector('[data-testid="save-review-btn-AST-02"]').click()
      })

      expect(pendingPuts['AST-01']).toBeDefined()
      expect(pendingPuts['AST-02']).toBeDefined()
      expect(container.querySelector('[data-testid="save-review-btn-AST-01"]').disabled).toBe(true)
      expect(container.querySelector('[data-testid="save-review-btn-AST-02"]').disabled).toBe(true)

      await act(async () => {
        pendingPuts['AST-01']()
        pendingPuts['AST-02']()
      })

      await vi.waitFor(() => {
        expect(container.querySelector('[data-testid="review-status-AST-01"]')?.textContent).toContain(
          'Review saved',
        )
        expect(container.querySelector('[data-testid="review-status-AST-02"]')?.textContent).toContain(
          'Review saved',
        )
      })
      expect(container.querySelector('[data-testid="review-rubric-AST-01"]').value).toBe('EFFECTIVE')
      expect(container.querySelector('[data-testid="review-notes-AST-01"]').value).toBe('First note')
      expect(container.querySelector('[data-testid="review-rubric-AST-02"]').value).toBe('WEAK')
      expect(container.querySelector('[data-testid="review-notes-AST-02"]').value).toBe('Second note')
    })
  })
})
