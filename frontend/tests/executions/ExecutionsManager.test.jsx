// @vitest-environment jsdom
import { act, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ExecutionsManager } from '../../src/features/executions/ExecutionsManager'

const mockGenerationDashboard = {
  launch_enabled: true,
  approved_snapshots: [
    { id: 'snap-1', experiment_id: 'exp-1', name: 'Baseline #1', snapshot_number: 1, run_count: 3, can_start: true },
  ],
  jobs: [],
  runs: [
    {
      id: 'run-newer',
      job_id: 'job-1',
      snapshot_id: 'snap-1',
      function_name: 'add',
      provider: 'groq',
      model: 'llama-3',
      strategy: 'L1',
      repeat: 2,
      status: 'COMPLETED',
      attempt_count: 1,
      artifact_sha256: 'sha-newer-1234',
      artifact_eligible: true,
    },
    {
      id: 'run-older',
      job_id: 'job-1',
      snapshot_id: 'snap-1',
      function_name: 'add',
      provider: 'groq',
      model: 'llama-3',
      strategy: 'L1',
      repeat: 1,
      status: 'COMPLETED',
      attempt_count: 1,
      artifact_sha256: 'sha-older-5678',
      artifact_eligible: true,
    },
    {
      id: 'run-ineligible',
      job_id: 'job-1',
      snapshot_id: 'snap-1',
      function_name: 'add',
      provider: 'groq',
      model: 'llama-3',
      strategy: 'L1',
      repeat: 3,
      status: 'COMPLETED',
      attempt_count: 1,
      artifact_sha256: 'sha-bad',
      artifact_eligible: false,
    },
    {
      id: 'run-failed',
      job_id: 'job-1',
      snapshot_id: 'snap-1',
      function_name: 'add',
      provider: 'groq',
      model: 'llama-3',
      strategy: 'L1',
      repeat: 4,
      status: 'FAILED',
      attempt_count: 1,
      artifact_sha256: null,
      artifact_eligible: false,
    },
  ],
}

let container
let root
let fetchMock
let client
const session = { accessToken: 'test-token' }
let onExpire

const mockExecutions = [
  {
    id: 'exec-1',
    project_id: 'proj-123',
    suite_name: 'HumanEval Benchmark Suite',
    dataset_name: 'HumanEval Python',
    status: 'RUNNING',
    can_cancel: true,
    created_at: '2026-11-23T10:00:00Z',
    started_at: '2026-11-23T10:00:05Z',
    total_cases: 20,
    completed_cases: 12,
    passed_cases: 10,
    failed_cases: 2,
    timeout_cases: 0,
    metrics: {
      coverage: 75.5,
      mutation_score: 'N/A',
      validity: 'PASSED',
    },
    logs: ['[10:00:05] Started sandbox run', '[10:00:10] Executed 12 cases'],
    cases: [
      { id: 'c1', name: 'test_sum', status: 'PASSED', duration_ms: 15, coverage: 100, mutation_score: 90 },
      { id: 'c2', name: 'test_divide', status: 'FAILED', duration_ms: 22, coverage: 0, mutation_score: 'FAILED', error: 'ZeroDivisionError' },
    ],
  },
  {
    id: 'exec-2',
    ordinal: 27, queue_position: 6,
    project_id: 'proj-123',
    suite_name: 'MBPP Standard Evaluation',
    dataset_name: 'MBPP Subset',
    status: 'QUEUED',
    can_cancel: true,
    created_at: '2026-11-23T10:05:00Z',
    started_at: null,
    total_cases: 10,
    completed_cases: 0,
    passed_cases: 0,
    failed_cases: 0,
    timeout_cases: 0,
    metrics: {
      coverage: 'N/A',
      mutation_score: 'N/A',
      validity: 'N/A',
    },
    logs: ['[10:05:00] Queued in sandbox runner'],
    cases: [],
  },
  {
    id: 'exec-3',
    project_id: 'proj-123',
    suite_name: 'Regression Baseline Suite',
    dataset_name: 'Core Algorithms',
    status: 'COMPLETED',
    can_cancel: false,
    created_at: '2026-11-23T09:00:00Z',
    started_at: '2026-11-23T09:00:05Z',
    completed_at: '2026-11-23T09:00:55Z',
    total_cases: 5,
    completed_cases: 5,
    passed_cases: 5,
    failed_cases: 0,
    timeout_cases: 0,
    metrics: {
      coverage: 95.0,
      mutation_score: 0, // numeric zero distinguishing from N/A
      validity: 'PASSED',
    },
    logs: ['[09:00:05] Started', '[09:00:55] Completed successfully'],
    cases: [],
  },
  {
    id: 'exec-4',
    project_id: 'proj-123',
    suite_name: 'Cancelled Run Test',
    dataset_name: 'Core Algorithms',
    status: 'CANCELLED',
    can_cancel: false,
    created_at: '2026-11-23T08:00:00Z',
    cancelled_at: '2026-11-23T08:00:20Z',
    cancel_reason: 'User aborted: wrong parameter',
    total_cases: 10,
    completed_cases: 3,
    passed_cases: 3,
    failed_cases: 0,
    timeout_cases: 0,
    metrics: {
      coverage: 'N/A',
      mutation_score: 'N/A',
      validity: 'N/A',
    },
    logs: ['[08:00:05] Started', '[08:00:20] Cancellation processed'],
    cases: [],
  },
  {
    id: 'exec-5',
    project_id: 'proj-123',
    suite_name: 'Timeout Stress Test',
    dataset_name: 'Infinite Loops',
    status: 'TIMEOUT',
    can_cancel: false,
    created_at: '2026-11-23T07:00:00Z',
    total_cases: 1,
    completed_cases: 0,
    passed_cases: 0,
    failed_cases: 0,
    timeout_cases: 1,
    metrics: {
      coverage: 'TIMEOUT',
      mutation_score: 'TIMEOUT',
      validity: 'TIMEOUT',
    },
    logs: ['[07:00:05] Started', '[07:01:05] Hard limit 60s exceeded'],
    cases: [],
  },
]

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

function setInputValue(element, value) {
  if (element instanceof HTMLSelectElement) {
    const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set
    setter.call(element, value)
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

async function renderExecutionsManager(projectId = 'proj-123') {
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <ExecutionsManager session={session} projectId={projectId} onExpire={onExpire} />
      </QueryClientProvider>
    )
  })
  await vi.waitFor(() => {
    expect(container.querySelector('[data-testid="execution-card-exec-1"]')).not.toBeNull()
  })
}

describe('ExecutionsManager and Cancellation UI (Sprint 5 / UC-08)', () => {
  beforeEach(() => {
    fetchMock.mockImplementation(async (url) => {
      if (url.endsWith('/api/v1/projects/proj-123/executions')) {
        return {
          ok: true,
          json: async () => mockExecutions,
        }
      }
      if (url.includes('/api/v1/projects/proj-123/executions/')) {
        const execId = url.split('/executions/')[1]
        const found = mockExecutions.find((e) => e.id === execId) || mockExecutions[0]
        return {
          ok: true,
          json: async () => found,
        }
      }
      if (url.endsWith('/api/v1/projects/proj-123/generation')) {
        return {
          ok: true,
          json: async () => mockGenerationDashboard,
        }
      }
      if (url.includes('/api/v1/projects/proj-123/datasets')) {
        return {
          ok: true,
          json: async () => [{ id: 'ds-1', current_revision: 2 }],
        }
      }
      if (url.includes('/api/v1/projects/proj-123/sources')) {
        return {
          ok: true,
          json: async () => [{ id: 'src-1', current_revision: 3 }],
        }
      }
      return { ok: true, json: async () => ({}) }
    })
  })

  it('displays sandbox security notice indicating untrusted code is disabled', async () => {
    await renderExecutionsManager()

    const banner = container.querySelector('[data-tour="executions-banner"]')
    expect(banner).not.toBeNull()
    expect(banner.textContent).toContain('Running generated tests is disabled')
    expect(banner.textContent).toContain('Execution of generated tests is disabled until the sandbox security review passes.')
    expect(banner.textContent).toContain('Runs you start are recorded with the status BLOCKED')
    expect(banner.textContent).toContain('Coverage and mutation metrics for these runs show N/A')
    expect(banner.textContent).not.toMatch(/simulation/i)
    expect(container.querySelector('[data-tour="executions-trigger"]')).not.toBeNull()
    expect(container.querySelector('[data-tour="executions-list"]')).not.toBeNull()
  })

  it('renders execution runs with status badges and metrics distinguishing zero, N/A, and TIMEOUT', async () => {
    await renderExecutionsManager()

    expect(container.textContent).toContain('HumanEval Benchmark Suite')
    expect(container.textContent).toContain('MBPP Standard Evaluation')
    expect(container.textContent).toContain('Regression Baseline Suite')
    expect(container.textContent).toContain('Cancelled Run Test')
    expect(container.textContent).toContain('Timeout Stress Test')
    expect(container.textContent).toContain('1 queued')
    expect(container.textContent).toContain('1 cancelled')
    expect(container.textContent).toContain('Ordinal 27')
    expect(container.textContent).toContain('Queue position 6')

    // Badges
    expect(container.querySelector('[data-testid="status-badge-running"]')).not.toBeNull()
    expect(container.querySelector('[data-testid="status-badge-queued"]')).not.toBeNull()
    expect(container.querySelector('[data-testid="status-badge-completed"]')).not.toBeNull()
    expect(container.querySelector('[data-testid="status-badge-cancelled"]')).not.toBeNull()
    expect(container.querySelector('[data-testid="status-badge-timeout"]')).not.toBeNull()

    // Numeric zero distinguished
    expect(container.textContent).toContain('0.0%')
    expect(container.textContent).toContain('(zero)')
  })

  it('filters runs by status tabs', async () => {
    await renderExecutionsManager()

    // Click "Active" tab
    const activeTab = container.querySelector('[data-testid="filter-tab-active"]')
    expect(activeTab).not.toBeNull()

    await act(async () => {
      activeTab.click()
    })

    expect(container.textContent).toContain('HumanEval Benchmark Suite') // RUNNING
    expect(container.textContent).toContain('MBPP Standard Evaluation') // QUEUED
    expect(container.textContent).not.toContain('Regression Baseline Suite') // COMPLETED
    expect(container.textContent).not.toContain('Cancelled Run Test') // CANCELLED

    // Click "Cancelled" tab
    const cancelledTab = container.querySelector('[data-testid="filter-tab-cancelled"]')
    await act(async () => {
      cancelledTab.click()
    })
    expect(container.textContent).toContain('Cancelled Run Test')
    expect(container.textContent).not.toContain('HumanEval Benchmark Suite')
  })

  it('filters runs by search query and clears search', async () => {
    await renderExecutionsManager()

    const searchInput = container.querySelector('[data-testid="execution-search-input"]')
    expect(searchInput).not.toBeNull()

    await act(async () => {
      setInputValue(searchInput, 'MBPP')
    })

    expect(container.textContent).toContain('MBPP Standard Evaluation')
    expect(container.textContent).not.toContain('HumanEval Benchmark Suite')
  })

  it('allows cancelling eligible runs (RUNNING, QUEUED) with feedback', async () => {
    await renderExecutionsManager()

    // RUNNING run has cancel button
    const cancelRunBtn = container.querySelector('[data-testid="cancel-run-btn-exec-1"]')
    expect(cancelRunBtn).not.toBeNull()

    // COMPLETED run does NOT have cancel button, has Non-cancellable text
    const completedCancelBtn = container.querySelector('[data-testid="cancel-run-btn-exec-3"]')
    expect(completedCancelBtn).toBeNull()

    // Click cancel on exec-1
    await act(async () => {
      cancelRunBtn.click()
    })

    // Modal opens
    expect(container.textContent).toContain('Cancel Execution Run?')
    expect(container.textContent).toContain('exec-1')

    // Mock successful cancellation response
    fetchMock.mockImplementation(async (url, options) => {
      if (url.includes('/api/v1/projects/proj-123/executions/exec-1/cancel') && options.method === 'POST') {
        return {
          ok: true,
          json: async () => ({
            ...mockExecutions[0],
            status: 'CANCELLED',
            can_cancel: false,
            cancelled_at: '2026-11-23T10:02:00Z',
            cancel_reason: 'Aborted by user',
          }),
        }
      }
      if (url.includes('/api/v1/projects/proj-123/executions')) {
        return {
          ok: true,
          json: async () => [
            {
              ...mockExecutions[0],
              status: 'CANCELLED',
              can_cancel: false,
              cancelled_at: '2026-11-23T10:02:00Z',
              cancel_reason: 'Aborted by user',
            },
            ...mockExecutions.slice(1),
          ],
        }
      }
      return { ok: true, json: async () => ({}) }
    })

    // Submit modal
    const confirmBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent.includes('Confirm Cancellation')
    )
    expect(confirmBtn).toBeDefined()

    await act(async () => {
      confirmBtn.click()
    })

    // Modal closed and success feedback displayed
    await vi.waitFor(() => {
      expect(container.textContent).toContain('Execution run exec-1 was cancelled successfully')
    })
  })

  it('displays error feedback when cancellation fails (e.g. 409 conflict)', async () => {
    await renderExecutionsManager()

    const cancelRunBtn = container.querySelector('[data-testid="cancel-run-btn-exec-1"]')
    expect(cancelRunBtn).not.toBeNull()

    await act(async () => {
      cancelRunBtn.click()
    })

    // Mock 409 error
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/cancel')) {
        return {
          ok: false,
          status: 409,
          json: async () => ({
            detail: {
              code: 'EXECUTION_CANNOT_BE_CANCELLED',
              message: 'Execution run cannot be cancelled because it already completed.',
            },
          }),
        }
      }
      return { ok: true, json: async () => mockExecutions }
    })

    const confirmBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent.includes('Confirm Cancellation')
    )
    await act(async () => {
      confirmBtn.click()
    })

    await vi.waitFor(() => {
      expect(container.textContent).toContain('Execution run cannot be cancelled because it already completed.')
    })
  })

  it('opens execution detail modal with logs, test cases, and isolation boundaries', async () => {
    const listItems = mockExecutions.map((item) => ({ ...item, cases: [], logs: [] }))
    fetchMock.mockImplementation(async (url) => {
      if (url.endsWith('/api/v1/projects/proj-123/executions/exec-1')) {
        return { ok: true, json: async () => mockExecutions[0] }
      }
      if (url.includes('/api/v1/projects/proj-123/executions')) return { ok: true, json: async () => listItems }
      return { ok: true, json: async () => [] }
    })
    await renderExecutionsManager()

    const inspectBtn = container.querySelector('[data-testid="inspect-run-btn-exec-1"]')
    expect(inspectBtn).not.toBeNull()

    await act(async () => {
      inspectBtn.click()
    })

    // Cases and logs come from GET /executions/{id}, not from the list item (getExecution)
    await vi.waitFor(() => {
      expect(container.textContent).toContain('Executed Test Cases (2)')
    })
    expect(fetchMock.mock.calls.some(([url]) => url.endsWith('/executions/exec-1'))).toBe(true)
    expect(container.textContent).toContain('test_sum')
    expect(container.textContent).toContain('test_divide')
    expect(container.textContent).toContain('Sandbox Execution Logs')
    expect(container.textContent).toContain('FS: Read-only Root')
    expect(container.textContent).toContain('Network: Disabled')

    // Close button
    const closeBtn = Array.from(container.querySelectorAll('button')).find(
      (b) => b.textContent === 'Close'
    )
    await act(async () => {
      closeBtn.click()
    })

    expect(container.textContent).not.toContain('Executed Test Cases (2)')
  })

  it('triggers a new execution run via modal', async () => {
    await renderExecutionsManager()

    const triggerBtn = container.querySelector('[data-testid="trigger-new-run-btn"]')
    expect(triggerBtn).not.toBeNull()

    await act(async () => {
      triggerBtn.click()
    })

    expect(container.textContent).toContain('Launch Execution Run')
    await vi.waitFor(() => {
      expect(container.querySelector('#generation-run-select')).not.toBeNull()
    })

    fetchMock.mockImplementation(async (url, options) => {
      if (url.endsWith('/api/v1/projects/proj-123/executions') && options?.method === 'POST') {
        return {
          ok: true,
          status: 201,
          json: async () => ({
            id: 'exec-new-999',
            suite_name: 'Custom Suite',
            status: 'QUEUED',
          }),
        }
      }
      if (url.endsWith('/api/v1/projects/proj-123/generation')) {
        return { ok: true, json: async () => mockGenerationDashboard }
      }
      return { ok: true, json: async () => mockExecutions }
    })

    const startBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent.includes('Start Execution')
    )
    expect(startBtn.disabled).toBe(false)

    await act(async () => {
      startBtn.click()
    })

    await vi.waitFor(() => {
      expect(container.textContent).toContain('Execution run exec-new-999 was recorded. While the sandbox is disabled it will end as BLOCKED')
    })

    const postCall = fetchMock.mock.calls.find(
      ([url, opts]) => url.endsWith('/executions') && opts?.method === 'POST',
    )
    expect(JSON.parse(postCall[1].body)).toEqual({
      generation_run_id: 'run-newer',
      dataset_id: null,
      source_id: null,
      suite_name: 'Benchmark Suite Run',
    })
  })

  it('triggers onExpire when API responds with 401 unauthorized', async () => {
    fetchMock.mockImplementation(async () => ({
      ok: false,
      status: 401,
      json: async () => ({ detail: { code: 'SESSION_EXPIRED', message: 'Session expired' } }),
    }))

    await act(async () => {
      root.render(
        <QueryClientProvider client={client}>
          <ExecutionsManager session={session} projectId="proj-123" onExpire={onExpire} />
        </QueryClientProvider>
      )
    })

    await vi.waitFor(() => {
      expect(onExpire).toHaveBeenCalledWith(session)
    })
  })

  it('coalesces concurrent 401s on listExecutions, listDatasets, and listPythonSources into 1 onRefresh call and retries each once', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    let resolveRefresh
    const onRefresh = vi.fn(() => new Promise((resolve) => {
      resolveRefresh = () => resolve(refreshed)
    }))
    const counts = { executions: 0, datasets: 0, sources: 0 }

    fetchMock.mockImplementation(async (url, opts) => {
      const authed = opts?.headers?.Authorization === 'Bearer refreshed-token'
      if (url.endsWith('/executions')) {
        counts.executions += 1
        return authed ? { ok: true, json: async () => mockExecutions } : { ok: false, status: 401 }
      }
      if (url.endsWith('/datasets')) {
        counts.datasets += 1
        return authed ? { ok: true, json: async () => [] } : { ok: false, status: 401 }
      }
      if (url.endsWith('/sources')) {
        counts.sources += 1
        return authed ? { ok: true, json: async () => [] } : { ok: false, status: 401 }
      }
      return { ok: true, json: async () => ({}) }
    })

    await act(async () => {
      root.render(
        <QueryClientProvider client={client}>
          <ExecutionsManager session={session} projectId="proj-123" onExpire={onExpire} onRefresh={onRefresh} />
        </QueryClientProvider>
      )
    })

    await vi.waitFor(() => expect(onRefresh).toHaveBeenCalledTimes(1))
    await act(async () => resolveRefresh())

    await vi.waitFor(() => {
      expect(container.querySelector('[data-testid="execution-card-exec-1"]')).not.toBeNull()
    })
    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
    expect(counts).toEqual({ executions: 2, datasets: 2, sources: 2 })
    expect(onExpire).not.toHaveBeenCalled()
  })

  it('stops 10s polling cleanly after 401 and calls onExpire with refreshed session once', async () => {
    vi.useFakeTimers()
    try {
      const refreshed = { accessToken: 'refreshed-token' }
      const onRefresh = vi.fn(async () => refreshed)
      fetchMock.mockResolvedValue({
        ok: false,
        status: 401,
        json: async () => ({ detail: { code: 'SESSION_EXPIRED', message: 'Session expired' } }),
      })

      await act(async () => {
        root.render(
          <QueryClientProvider client={client}>
            <ExecutionsManager session={session} projectId="proj-123" onExpire={onExpire} onRefresh={onRefresh} />
          </QueryClientProvider>
        )
      })

      await vi.waitFor(() => {
        expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
        expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
      })

      const callsAfterExpiry = fetchMock.mock.calls.length
      await act(async () => {
        await vi.advanceTimersByTimeAsync(35000)
      })
      expect(fetchMock.mock.calls.length).toBe(callsAfterExpiry)
    } finally {
      vi.useRealTimers()
    }
  })

  it('refreshes/expires with refreshed session on cancelExecution and triggerExecution and guards double-submit', async () => {
    const refreshed = { accessToken: 'refreshed-token' }
    const onRefresh = vi.fn(async () => refreshed)
    let finishCancel
    let finishTrigger

    fetchMock.mockImplementation(async (url, _opts) => {
      if (url.endsWith('/executions')) return { ok: true, json: async () => mockExecutions }
      if (url.endsWith('/datasets')) return { ok: true, json: async () => [] }
      if (url.endsWith('/sources')) return { ok: true, json: async () => [] }
      return { ok: true, json: async () => [] }
    })

    await act(async () => {
      root.render(
        <QueryClientProvider client={client}>
          <ExecutionsManager session={session} projectId="proj-123" onExpire={onExpire} onRefresh={onRefresh} />
        </QueryClientProvider>
      )
    })
    await vi.waitFor(() => expect(container.querySelector('[data-testid="execution-card-exec-1"]')).not.toBeNull())

    // 1. cancelExecution synchronous double-submit + 401 refresh/expire(refreshed)
    await act(async () => {
      container.querySelector('[data-testid="cancel-run-btn-exec-1"]').click()
    })
    fetchMock.mockImplementation(async (url, opts) => {
      if (url.includes('/cancel') && opts?.method === 'POST') {
        if (opts?.headers?.Authorization === 'Bearer refreshed-token') {
          return { ok: false, status: 401 }
        }
        return new Promise((resolve) => {
          finishCancel = () => resolve({ ok: false, status: 401 })
        })
      }
      return { ok: true, json: async () => mockExecutions }
    })
    const confirmCancelBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent.includes('Confirm Cancellation')
    )
    await act(async () => {
      confirmCancelBtn.click()
      confirmCancelBtn.click()
    })
    expect(fetchMock.mock.calls.filter(([url]) => url.includes('/cancel'))).toHaveLength(1)
    await act(async () => finishCancel())
    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    })

    // 2. triggerExecution synchronous double-submit + 401 refresh/expire(refreshed)
    onRefresh.mockClear()
    onExpire.mockClear()
    await act(async () => root.unmount())
    root = createRoot(container)
    client.clear()
    fetchMock.mockImplementation(async (url, opts) => {
      if (url.endsWith('/executions') && opts?.method === 'POST') {
        if (opts?.headers?.Authorization === 'Bearer refreshed-token') {
          return { ok: false, status: 401 }
        }
        return new Promise((resolve) => {
          finishTrigger = () => resolve({ ok: false, status: 401 })
        })
      }
      if (url.endsWith('/executions')) return { ok: true, json: async () => mockExecutions }
      if (url.endsWith('/generation')) return { ok: true, json: async () => mockGenerationDashboard }
      return { ok: true, json: async () => [] }
    })
    await act(async () => {
      root.render(
        <QueryClientProvider client={client}>
          <ExecutionsManager session={session} projectId="proj-123" onExpire={onExpire} onRefresh={onRefresh} />
        </QueryClientProvider>
      )
    })
    await vi.waitFor(() => expect(container.querySelector('[data-testid="trigger-new-run-btn"]')).not.toBeNull())
    await act(async () => {
      container.querySelector('[data-testid="trigger-new-run-btn"]').click()
    })
    await vi.waitFor(() => {
      const btn = Array.from(container.querySelectorAll('button')).find((b) =>
        b.textContent.includes('Start Execution')
      )
      expect(btn).toBeDefined()
      expect(btn.disabled).toBe(false)
    })
    const startBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent.includes('Start Execution')
    )
    await act(async () => {
      startBtn.click()
      startBtn.click()
    })
    expect(fetchMock.mock.calls.filter(([url, opts]) => url.endsWith('/executions') && opts?.method === 'POST')).toHaveLength(1)
    await act(async () => finishTrigger())
    await vi.waitFor(() => {
      expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
      expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
    })
  })

  it('does not re-trigger onRefresh or onExpire on late sibling 401s when onExpire sets session to null, and recovers on a new session', async () => {
    const s1 = { accessToken: 'access-1' }
    const s3 = { accessToken: 'access-3' }
    const onRefresh = vi.fn(async () => {
      await new Promise((resolve) => setTimeout(resolve, 10))
      return null
    })
    const expireSpy = vi.fn()
    let updateSession

    fetchMock.mockImplementation(async (url, opts) => {
      if (opts?.headers?.Authorization === 'Bearer access-3') {
        if (url.endsWith('/executions')) return { ok: true, json: async () => mockExecutions }
        return { ok: true, json: async () => [] }
      }
      if (url.endsWith('/executions')) return { ok: false, status: 401 }
      await new Promise((resolve) => setTimeout(resolve, url.endsWith('/datasets') ? 25 : 35))
      return { ok: false, status: 401 }
    })

    function Harness() {
      const [currentSession, setCurrentSession] = useState(s1)
      updateSession = setCurrentSession
      return (
        <QueryClientProvider client={client}>
          <ExecutionsManager
            session={currentSession}
            projectId="proj-123"
            onRefresh={onRefresh}
            onExpire={(attempted) => {
              expireSpy(attempted)
              setCurrentSession(null)
            }}
          />
        </QueryClientProvider>
      )
    }

    await act(async () => {
      root.render(<Harness />)
    })

    await vi.waitFor(() => {
      expect(expireSpy).toHaveBeenCalledTimes(1)
    })
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 60))
    })

    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(s1)
    expect(expireSpy).toHaveBeenCalledExactlyOnceWith(s1)

    await act(async () => {
      updateSession(s3)
    })
    await vi.waitFor(() => {
      expect(container.querySelector('[data-testid="execution-card-exec-1"]')).not.toBeNull()
    })
  })

  it('does not call onExpire a second time with stale S1 when S1->S2->401 expires before slower siblings resolve', async () => {
    const s1 = { accessToken: 'access-1' }
    const s2 = { accessToken: 'access-2' }
    const onRefresh = vi.fn(async () => {
      await new Promise((resolve) => setTimeout(resolve, 10))
      return s2
    })
    const expireSpy = vi.fn()

    fetchMock.mockImplementation(async (url) => {
      if (url.endsWith('/executions')) return { ok: false, status: 401 }
      await new Promise((resolve) => setTimeout(resolve, 30))
      return { ok: false, status: 401 }
    })

    function Harness() {
      const [currentSession, setCurrentSession] = useState(s1)
      return (
        <QueryClientProvider client={client}>
          <ExecutionsManager
            session={currentSession}
            projectId="proj-123"
            onRefresh={onRefresh}
            onExpire={(attempted) => {
              expireSpy(attempted)
              setCurrentSession(null)
            }}
          />
        </QueryClientProvider>
      )
    }

    await act(async () => {
      root.render(<Harness />)
    })

    await vi.waitFor(() => {
      expect(expireSpy).toHaveBeenCalledTimes(1)
    })
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 60))
    })

    expect(onRefresh).toHaveBeenCalledExactlyOnceWith(s1)
    expect(expireSpy).toHaveBeenCalledExactlyOnceWith(s2)
  })

  describe('FE-05 & FE-06 Execution Trigger & Evaluation Inspection', () => {
    it('excludes ineligible/failed runs, allows selecting an older eligible run, and defaults dataset/source to frozen snapshot (null)', async () => {
      await renderExecutionsManager()

      await act(async () => {
        container.querySelector('[data-testid="trigger-new-run-btn"]').click()
      })

      await vi.waitFor(() => {
        expect(container.querySelector('#generation-run-select')).not.toBeNull()
      })

      const runSelect = container.querySelector('#generation-run-select')
      const optionValues = Array.from(runSelect.options).map((o) => o.value)
      expect(optionValues).toEqual(['run-newer', 'run-older'])
      expect(optionValues).not.toContain('run-ineligible')
      expect(optionValues).not.toContain('run-failed')

      expect(container.querySelector('[data-testid="frozen-snapshot-default-notice"]')).not.toBeNull()
      expect(container.querySelector('#dataset-select')).toBeNull()
      expect(container.querySelector('#source-select')).toBeNull()

      await act(async () => {
        setInputValue(runSelect, 'run-older')
      })

      expect(container.querySelector('[data-testid="selected-artifact-summary"]').textContent).toContain('sha-older-5678')

      fetchMock.mockImplementation(async (url, opts) => {
        if (url.endsWith('/executions') && opts?.method === 'POST') {
          return {
            ok: true,
            status: 201,
            json: async () => ({ id: 'exec-older-1', status: 'BLOCKED' }),
          }
        }
        if (url.endsWith('/generation')) return { ok: true, json: async () => mockGenerationDashboard }
        return { ok: true, json: async () => mockExecutions }
      })

      const startBtn = Array.from(container.querySelectorAll('button')).find((b) =>
        b.textContent.includes('Start Execution'),
      )
      await act(async () => {
        startBtn.click()
      })

      await vi.waitFor(() => {
        expect(container.textContent).toContain('exec-older-1')
      })

      const postCall = fetchMock.mock.calls.find(
        ([url, opts]) => url.endsWith('/executions') && opts?.method === 'POST',
      )
      expect(JSON.parse(postCall[1].body)).toEqual({
        generation_run_id: 'run-older',
        dataset_id: null,
        source_id: null,
        suite_name: 'Benchmark Suite Run',
      })
    })

    it('supports explicit snapshot override toggle with revision summary and resets to null when unchecked', async () => {
      await renderExecutionsManager()

      await act(async () => {
        container.querySelector('[data-testid="trigger-new-run-btn"]').click()
      })
      await vi.waitFor(() => {
        expect(container.querySelector('#generation-run-select')).not.toBeNull()
      })

      const toggle = container.querySelector('#override-snapshot-toggle')
      await act(async () => {
        toggle.click()
      })

      expect(container.querySelector('[data-testid="override-warning-banner"]')).not.toBeNull()
      const dsSelect = container.querySelector('#dataset-select')
      const srcSelect = container.querySelector('#source-select')
      expect(dsSelect.textContent).toContain('current rev 2')
      expect(srcSelect.textContent).toContain('current rev 3')

      await act(async () => {
        setInputValue(dsSelect, 'ds-1')
        setInputValue(srcSelect, 'src-1')
      })

      const summary = container.querySelector('[data-testid="override-revision-summary"]')
      expect(summary.textContent).toContain('ds-1 (rev 2)')
      expect(summary.textContent).toContain('src-1 (rev 3)')

      // Uncheck resets to null
      await act(async () => {
        toggle.click()
      })
      expect(container.querySelector('#dataset-select')).toBeNull()

      // Re-check and verify selects were reset to ''
      await act(async () => {
        toggle.click()
      })
      expect(container.querySelector('#dataset-select').value).toBe('')
      expect(container.querySelector('#source-select').value).toBe('')

      await act(async () => {
        setInputValue(container.querySelector('#dataset-select'), 'ds-1')
      })

      fetchMock.mockImplementation(async (url, opts) => {
        if (url.endsWith('/executions') && opts?.method === 'POST') {
          return { ok: true, status: 201, json: async () => ({ id: 'exec-override-1', status: 'BLOCKED' }) }
        }
        return { ok: true, json: async () => mockExecutions }
      })

      const startBtn = Array.from(container.querySelectorAll('button')).find((b) =>
        b.textContent.includes('Start Execution'),
      )
      await act(async () => {
        startBtn.click()
      })

      await vi.waitFor(() => {
        expect(container.textContent).toContain('exec-override-1')
      })
      const postCall = fetchMock.mock.calls.find(
        ([url, opts]) => url.endsWith('/executions') && opts?.method === 'POST',
      )
      expect(JSON.parse(postCall[1].body)).toEqual({
        generation_run_id: 'run-newer',
        dataset_id: 'ds-1',
        source_id: null,
        suite_name: 'Benchmark Suite Run',
      })
    })

    it('disables Start Execution when zero eligible runs exist and retries when generation fetch fails', async () => {
      let failGeneration = true
      fetchMock.mockImplementation(async (url) => {
        if (url.endsWith('/executions')) return { ok: true, json: async () => mockExecutions }
        if (url.endsWith('/datasets')) return { ok: true, json: async () => [] }
        if (url.endsWith('/sources')) return { ok: true, json: async () => [] }
        if (url.endsWith('/generation')) {
          if (failGeneration) {
            return { ok: false, status: 500, json: async () => ({ detail: { message: 'Gen down' } }) }
          }
          return {
            ok: true,
            json: async () => ({
              launch_enabled: true,
              approved_snapshots: [],
              jobs: [],
              runs: [{ id: 'run-bad', status: 'COMPLETED', artifact_eligible: false }],
            }),
          }
        }
        return { ok: true, json: async () => ({}) }
      })

      await renderExecutionsManager()
      await act(async () => {
        container.querySelector('[data-testid="trigger-new-run-btn"]').click()
      })

      await vi.waitFor(() => {
        expect(container.textContent).toContain('Gen down')
      })

      failGeneration = false
      const retryBtn = Array.from(container.querySelectorAll('button')).find((b) =>
        b.textContent.includes('Retry loading runs'),
      )
      await act(async () => {
        retryBtn.click()
      })

      await vi.waitFor(() => {
        expect(container.querySelector('[data-testid="no-eligible-runs-notice"]')).not.toBeNull()
      })
      const startBtn = Array.from(container.querySelectorAll('button')).find((b) =>
        b.textContent.includes('Start Execution'),
      )
      expect(startBtn.disabled).toBe(true)
    })

    it('auto-opens modal from ?runId= deep link for eligible run and stays closed after submit', async () => {
      await act(async () => {
        root.render(
          <QueryClientProvider client={client}>
            <MemoryRouter initialEntries={['/projects/proj-123/executions?runId=run-older']}>
              <ExecutionsManager session={session} projectId="proj-123" onExpire={onExpire} />
            </MemoryRouter>
          </QueryClientProvider>,
        )
      })

      await vi.waitFor(() => {
        expect(container.querySelector('#generation-run-select')?.value).toBe('run-older')
      })

      fetchMock.mockImplementation(async (url, opts) => {
        if (url.endsWith('/executions') && opts?.method === 'POST') {
          return { ok: true, status: 201, json: async () => ({ id: 'exec-deep-1', status: 'BLOCKED' }) }
        }
        if (url.endsWith('/generation')) return { ok: true, json: async () => mockGenerationDashboard }
        return { ok: true, json: async () => mockExecutions }
      })

      const startBtn = Array.from(container.querySelectorAll('button')).find((b) =>
        b.textContent.includes('Start Execution'),
      )
      await act(async () => {
        startBtn.click()
      })

      await vi.waitFor(() => {
        expect(container.textContent).toContain('Execution run exec-deep-1 was recorded.')
      })
      expect(container.querySelector('#generation-run-select')).toBeNull()
    })

    it('shows error feedback without opening modal when ?runId= points to an ineligible or missing run', async () => {
      await act(async () => {
        root.render(
          <QueryClientProvider client={client}>
            <MemoryRouter initialEntries={['/projects/proj-123/executions?runId=run-ineligible']}>
              <ExecutionsManager session={session} projectId="proj-123" onExpire={onExpire} />
            </MemoryRouter>
          </QueryClientProvider>,
        )
      })

      await vi.waitFor(() => {
        expect(container.textContent).toContain('Generation run run-ineligible is not eligible for execution')
      })
      expect(container.querySelector('#generation-run-select')).toBeNull()
    })

    it('fetches getExecution and getRunEvaluation on inspect and displays evaluation results', async () => {
      const execList = [
        {
          id: 'exec-eval-1',
          project_id: 'proj-123',
          suite_name: 'Evaluated Suite',
          status: 'COMPLETED',
          generation_run_id: 'run-newer',
          can_cancel: false,
          created_at: '2026-11-23T10:00:00Z',
          total_cases: 1,
          completed_cases: 1,
          passed_cases: 1,
          failed_cases: 0,
          timeout_cases: 0,
          metrics: null,
          cases: [],
          logs: [],
        },
      ]
      const execDetail = {
        ...execList[0],
        source_name: 'math_utils.py',
        source_sha256: 'abc123sha',
        dataset_name: 'Core Math',
        cases: [
          { id: 'c1', name: 'test_add', status: 'PASSED', duration_ms: 10, coverage: 100, mutation_score: 50 },
        ],
        logs: ['[10:00:01] Detailed sandbox log entry'],
      }
      const evalOutput = {
        project_id: 'proj-123',
        run_id: 'run-newer',
        execution_id: 'exec-eval-1',
        evaluation_scope: 'execution',
        snapshot_id: 'snap-1',
        source_sha256: 'abc123sha',
        evaluated_at: '2026-11-23T10:01:00Z',
        metric_records: [
          { metric_name: 'line_coverage', state: 'MEASURED', numeric_value: 82.5 },
          { metric_name: 'mutation_score', state: 'MEASURED', numeric_value: 0 },
          { metric_name: 'assertion_quality', state: 'MEASURED', numeric_value: 90.0 },
          { metric_name: 'syntax_validity', state: 'MEASURED', numeric_value: 100.0 },
        ],
        coverage_details: { covered_lines: 33, total_lines: 40, covered_ranges: ['L1-L33'], missed_ranges: ['L34-L40'] },
        mutation_details: { mutants: [], summary: { killed: 0, survived: 2, timeout: 0, error: 0 } },
        assertion_details: {
          score: 90.0,
          summary: { total: 1, verified: 1, failed: 0, ineffective: 0 },
          assertions: [
            { id: 'AST-1', test_case: 'test_add', statement: 'assert add(1, 2) == 3', type: 'EQUALITY', line: 5, status: 'VERIFIED', strength: 'HIGH', explanation: 'Exact check' },
          ],
          unavailable_reason: null,
        },
      }

      fetchMock.mockImplementation(async (url) => {
        if (url.endsWith('/executions')) return { ok: true, json: async () => execList }
        if (url.endsWith('/executions/exec-eval-1')) return { ok: true, json: async () => execDetail }
        if (url.includes('/evaluations/runs/run-newer/assertion-reviews')) {
          return { ok: true, json: async () => ({ project_id: 'proj-123', run_id: 'run-newer', reviews: [] }) }
        }
        if (url.includes('/evaluations/runs/run-newer?execution_id=exec-eval-1')) {
          return { ok: true, json: async () => evalOutput }
        }
        if (url.endsWith('/datasets')) return { ok: true, json: async () => [] }
        if (url.endsWith('/sources')) return { ok: true, json: async () => [] }
        return { ok: true, json: async () => ({}) }
      })

      await act(async () => {
        root.render(
          <QueryClientProvider client={client}>
            <ExecutionsManager session={session} projectId="proj-123" onExpire={onExpire} />
          </QueryClientProvider>,
        )
      })

      await vi.waitFor(() => {
        expect(container.querySelector('[data-testid="inspect-run-btn-exec-eval-1"]')).not.toBeNull()
      })

      await act(async () => {
        container.querySelector('[data-testid="inspect-run-btn-exec-eval-1"]').click()
      })

      await vi.waitFor(() => {
        expect(container.querySelector('[data-testid="evaluation-execution-scoped"]')).not.toBeNull()
      })

      expect(container.textContent).toContain('Detailed sandbox log entry')
      expect(container.textContent).toContain('82.5%')
      expect(container.textContent).toContain('0.0%')
      expect(container.textContent).toContain('90.0%')
      expect(container.textContent).toContain('100.0%')
      expect(container.textContent).toContain('abc123sha')
    })
  })

  it('shows a list fallback with an error when the execution detail request fails', async () => {
    fetchMock.mockImplementation(async (url) => {
      if (url.endsWith('/executions/exec-3')) {
        return { ok: false, status: 404, json: async () => ({ detail: { code: 'NOT_FOUND', message: 'Execution not found' } }) }
      }
      if (url.includes('/api/v1/projects/proj-123/executions')) return { ok: true, json: async () => mockExecutions }
      return { ok: true, json: async () => [] }
    })
    await renderExecutionsManager()

    await act(async () => {
      container.querySelector('[data-testid="inspect-run-btn-exec-3"]').click()
    })

    await vi.waitFor(() => {
      expect(container.textContent).toContain('This run was not found, or you no longer have access to it.')
    })
    expect(container.textContent).toContain('Regression Baseline Suite')
  })

  it('shows measured static quality and unavailable runtime metrics on a blocked card', async () => {
    const blocked = {
      ...mockExecutions[2],
      id: 'exec-static',
      status: 'BLOCKED',
      passed_cases: 0,
      failed_cases: 0,
      metrics: {
        structural_validity: 100,
        syntax_validity: 100,
        assertion_quality: 0,
        coverage: 'N/A',
        mutation_score: 'N/A',
      },
    }
    fetchMock.mockImplementation(async (url) =>
      Response.json(url.includes('/api/v1/projects/proj-123/executions') ? [mockExecutions[0], blocked] : []),
    )
    await renderExecutionsManager()

    const card = container.querySelector('[data-testid="execution-card-exec-static"]')
    const metric = (name) => card.querySelector(`[data-testid="metric-${name}"]`).textContent
    expect(metric('structural-validity')).toBe('100.0%')
    expect(metric('syntax-validity')).toBe('100.0%')
    expect(metric('assertion-quality')).toBe('0.0%')
    expect(metric('coverage')).toBe('N/A')
    expect(metric('mutation-score')).toBe('N/A')
  })

  it('renders BLOCKED runs with their own badge, explanation and N/A metrics', async () => {
    const blocked = {
      ...mockExecutions[2],
      id: 'exec-blocked',
      suite_name: 'Blocked Suite',
      status: 'BLOCKED',
      metrics: null,
      error: { stage: 'launch', code: 'SANDBOX_DISABLED', message: 'Sandbox disabled', occurred_at: '2026-11-23T09:00:01Z' },
    }
    fetchMock.mockImplementation(async (url) => {
      if (url.includes('/api/v1/projects/proj-123/executions')) return { ok: true, json: async () => [mockExecutions[0], blocked] }
      return { ok: true, json: async () => [] }
    })
    await renderExecutionsManager()

    const card = container.querySelector('[data-testid="execution-card-exec-blocked"]')
    const badge = card.querySelector('[data-testid="status-badge-blocked"]')
    expect(badge).not.toBeNull()
    expect(badge.textContent).toContain('Blocked')
    expect(badge.getAttribute('title')).toContain('security review')
    expect(badge.querySelector('.sr-only').textContent).toContain('Nothing was run')
    const notice = card.querySelector('[data-testid="blocked-notice-exec-blocked"]')
    expect(notice.textContent).toContain('nothing was executed')
    expect(notice.textContent).toContain('SANDBOX_DISABLED')
    expect(card.textContent).toContain('N/A')
    expect(card.textContent).not.toContain('Cancel Run')

    await act(async () => {
      container.querySelector('[data-testid="filter-tab-blocked"]').click()
    })
    expect(container.querySelector('[data-testid="execution-card-exec-blocked"]')).not.toBeNull()
    expect(container.querySelector('[data-testid="execution-card-exec-1"]')).toBeNull()
  })

  it('handles 503 SERVICE_UNAVAILABLE on trigger: plain message, list refresh and readable FAILED run', async () => {
    const failedRun = {
      ...mockExecutions[2],
      id: 'exec-broker',
      suite_name: 'Queue Down Suite',
      status: 'FAILED',
      metrics: null,
      error: { stage: 'enqueue', code: 'BROKER_ENQUEUE_FAILED', message: 'enqueue failed', occurred_at: '2026-11-23T09:00:01Z' },
    }
    let listCalls = 0
    let queueDown = false
    fetchMock.mockImplementation(async (url, options) => {
      if (url.endsWith('/api/v1/projects/proj-123/executions') && options?.method === 'POST') {
        queueDown = true
        return {
          ok: false,
          status: 503,
          json: async () => ({ detail: { code: 'SERVICE_UNAVAILABLE', message: 'Job queue unavailable', fields: {} } }),
        }
      }
      if (url.endsWith('/api/v1/projects/proj-123/executions')) {
        listCalls += 1
        return { ok: true, json: async () => (queueDown ? [mockExecutions[0], failedRun] : [mockExecutions[0]]) }
      }
      if (url.includes('/generation')) {
        return { ok: true, json: async () => mockGenerationDashboard }
      }
      return { ok: true, json: async () => [] }
    })
    await renderExecutionsManager()
    const callsBefore = listCalls

    await act(async () => {
      container.querySelector('[data-testid="trigger-new-run-btn"]').click()
    })
    await vi.waitFor(() => {
      expect(container.querySelector('#generation-run-select')).not.toBeNull()
    })
    const startBtn = Array.from(container.querySelectorAll('button')).find((b) => b.textContent.includes('Start Execution'))
    await act(async () => {
      startBtn.click()
    })

    await vi.waitFor(() => {
      expect(container.textContent).toContain('The job queue is unavailable, try again shortly.')
      expect(container.querySelector('[data-testid="execution-card-exec-broker"]')).not.toBeNull()
    })
    expect(listCalls).toBeGreaterThan(callsBefore)
    expect(container.textContent).not.toContain('Launch Execution Run')
    const notice = container.querySelector('[data-testid="run-error-notice-exec-broker"]')
    expect(notice.textContent).toContain('The job queue was unavailable when this run was started')
    expect(notice.textContent).toContain('BROKER_ENQUEUE_FAILED')
  })
})
