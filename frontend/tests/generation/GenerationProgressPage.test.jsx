// @vitest-environment jsdom
import { QueryClient, QueryClientProvider, notifyManager } from '@tanstack/react-query'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { GenerationProgressPage } from '../../src/features/generation/GenerationProgressPage'

const session = { accessToken: 'test-token' }
const queryKey = ['private', 'generation', 'demo-project']
const approved = { id: 'approved-1', experiment_id: 'exp-1', name: 'Coverage baseline', run_count: 2, can_start: true }
const unavailable = { id: 'draft-1', name: 'Draft', run_count: 2, can_start: false }
const run = { id: 'run-1', function_name: 'add', model: 'example-model', strategy: 'L1', repeat: 1 }
const job = {
  id: 'job-1', snapshot_id: approved.id, request_id: 'request-1', status: 'QUEUED',
  celery_task_id: 'task-1', created_at: '2026-11-24T09:00:00', updated_at: '2026-11-24T09:01:00Z',
}
const onExpire = vi.fn()
let root
let container
let client
let fetchMock

function progress(runs = [], snapshots = [approved, unavailable], jobs) {
  return Response.json({ launch_enabled: true, approved_snapshots: snapshots, runs, jobs })
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  notifyManager.setNotifyFunction((notify) => act(notify))
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', (url, options) => {
    if (url.includes('/experiments/exp-1/snapshots/')) return Promise.resolve(Response.json({
      id: url.split('/').at(-1), snapshot_sha256: 'a'.repeat(64), source_sha256: 'b'.repeat(64),
      dataset_sha256: 'c'.repeat(64), frozen_parameters: { temperature: 0, top_p: 1 },
      frozen_models: [{ provider: 'groq', model: 'test-model' }],
      frozen_prompts: { L2: {
        origin: 'USER_CUSTOM', version: 4, sha256: 'd'.repeat(64), schema_version: 'v1',
        output_schema: { type: 'object', properties: { code: { type: 'string' } } },
      } },
    }))
    return fetchMock(url, options)
  })
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
  client = new QueryClient()
  onExpire.mockClear()
})

afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
  notifyManager.setNotifyFunction((notify) => notify())
  container.remove()
  vi.unstubAllGlobals()
})

async function renderPage(search = '', onRefresh) {
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/projects/demo-project/generation${search}`]}>
        <Routes>
          <Route path="/projects/:projectId/generation" element={<GenerationProgressPage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  ))
}

const get = (selector) => container.querySelector(selector)
const postCalls = () => fetchMock.mock.calls.filter(([, options]) => options.method === 'POST')
const jobsSection = () => get('[aria-labelledby="generation-jobs"]')
const jobButton = (label) => [...(jobsSection()?.querySelectorAll('button') ?? [])].find((button) => button.textContent.trim() === label)

async function selectApproved(id = approved.id) {
  await vi.waitFor(() => expect(get('#generation-snapshot')).not.toBeNull())
  await act(async () => {
    const select = get('#generation-snapshot')
    select.value = id
    select.dispatchEvent(new Event('change', { bubbles: true }))
  })
  await vi.waitFor(() => expect(get('[aria-label="Frozen snapshot"]')).not.toBeNull())
}

function submit(form = get('form')) {
  form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
}

async function openCancellation() {
  await vi.waitFor(() => expect(jobButton('Cancel job')).toBeDefined())
  await act(async () => jobButton('Cancel job').click())
}

describe('Generation progress (#42)', () => {
  it('preselects a startable snapshot from the URL and keeps the user selection on refresh', async () => {
    const other = { ...approved, id: 'approved-2', name: 'Other baseline' }
    fetchMock
      .mockResolvedValueOnce(progress([], [approved, other]))
      .mockResolvedValueOnce(progress([], [approved, other]))
    await renderPage('?snapshot=approved-1')
    await vi.waitFor(() => expect(get('#generation-snapshot')?.value).toBe(approved.id))
    await vi.waitFor(() => expect(get('button[type=submit]').disabled).toBe(false))
    const review = get('[aria-label="Frozen snapshot"]').textContent
    for (const hash of ['a', 'b', 'c', 'd']) expect(review).toContain(hash.repeat(64))
    expect(review).toContain('L2 v4')
    expect(review).toContain('groq/test-model')
    expect(review).toContain('temperature=0')
    await selectApproved(other.id)
    await act(async () => client.refetchQueries({ queryKey }))
    expect(get('#generation-snapshot').value).toBe(other.id)
  })

  it('blocks launch while the immutable details are pending or incomplete', async () => {
    const originalFetch = globalThis.fetch
    let resolveDetails
    vi.stubGlobal('fetch', (url, options) => url.includes('/snapshots/')
      ? new Promise((resolve) => { resolveDetails = resolve })
      : originalFetch(url, options))
    fetchMock.mockResolvedValueOnce(progress())
    await renderPage('?snapshot=approved-1')
    await vi.waitFor(() => expect(resolveDetails).toBeTypeOf('function'))
    expect(get('button[type=submit]').disabled).toBe(true)
    await act(async () => submit())
    await act(async () => resolveDetails(Response.json({ id: approved.id, frozen_prompts: {} })))
    await vi.waitFor(() => expect(get('[role=alert]')?.textContent).toContain('Launch disabled'))
    expect(get('button[type=submit]').disabled).toBe(true)
    expect(postCalls()).toHaveLength(0)
  })

  it('leaves an unavailable snapshot in the URL unselected', async () => {
    fetchMock.mockResolvedValueOnce(progress())
    await renderPage('?snapshot=draft-1')
    await vi.waitFor(() => expect(get('#generation-snapshot')?.value).toBe(''))
    expect(get('button[type=submit]').disabled).toBe(true)
  })

  it('joins generation ordinals by run ID when the generation list omits them', async () => {
    fetchMock.mockImplementation((url) => url.endsWith('/reports/progress')
      ? Response.json({ planned_runs: 8, total_runs: 1, by_status: { FAILED: 1 }, unconfirmed_jobs: [],
        runs: [{ run_id: run.id, ordinal: 8 }] })
      : progress([{ ...run, job_id: job.id, status: 'FAILED' }]))
    await renderPage()
    await vi.waitFor(() => expect(get('tbody')?.textContent).toContain('Ordinal 8'))
    expect(container.textContent).toContain('First failed run: #8')
  })

  it('shows server ordinals and queue counts without renumbering filtered rows', async () => {
    fetchMock.mockResolvedValueOnce(progress([
      { ...run, status: 'QUEUED', ordinal: 29 }, { ...run, id: 'r2', status: 'CANCELLED', ordinal: 9 },
    ]))
    await renderPage()
    await vi.waitFor(() => expect(get('tbody')?.textContent).toContain('Ordinal 29'))
    expect(container.textContent).toContain('1 queued')
    expect(container.textContent).toContain('1 cancelled')
  })

  it('renders snapshot, status, timestamps and job errors alongside runs', async () => {
    const snapshot = { ...approved, snapshot_number: 3 }
    fetchMock.mockResolvedValueOnce(progress([{ ...run, status: 'RUNNING' }], [snapshot], [
      { ...job, status: 'RUNNING' },
      {
        ...job, id: 'job-2', request_id: 'request-2', status: 'CANCELLED', cancel_reason: 'Stopped for review',
        error_summary: { code: 'PROVIDER_QUOTA_EXHAUSTED', provider: 'groq', unsent_runs: 2 },
      },
    ]))
    await renderPage()
    await vi.waitFor(() => expect(jobsSection()?.textContent).toContain('Running'))
    expect(jobsSection().textContent).toContain('Coverage baseline #3')
    expect(jobsSection().textContent).toContain(job.request_id)
    expect(jobsSection().textContent).toContain('Cancelled')
    expect(jobsSection().textContent).toContain('Stopped for review')
    expect(jobsSection().textContent).toContain('PROVIDER_QUOTA_EXHAUSTED · groq')
    expect(jobsSection().textContent).toContain('2 unsent runs')
    expect([...jobsSection().querySelectorAll('time')].slice(0, 2).map((time) => time.dateTime))
      .toEqual([`${job.created_at}Z`, job.updated_at])
    expect(jobsSection().querySelectorAll('button')).toHaveLength(1)
    expect(get('tbody').textContent).toContain('Running')
  })

  it.each([['an optional reason', ' Stop for review ', { reason: 'Stop for review' }], ['no reason', '', undefined]])(
    'cancels an active job with %s and refreshes the dashboard', async (_label, reason, expectedBody) => {
      let finish
      const cancelled = { ...job, status: 'CANCELLED', cancel_reason: expectedBody?.reason ?? 'Cancelled by user' }
      fetchMock
        .mockResolvedValueOnce(progress([], [{ ...approved, can_start: false }], [job]))
        .mockReturnValueOnce(new Promise((resolve) => { finish = resolve }))
        .mockResolvedValueOnce(progress([], [approved], [cancelled]))
      await renderPage()
      await openCancellation()
      const input = jobsSection().querySelector('input')
      expect(input.maxLength).toBe(500)
      if (reason) await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, reason)
        input.dispatchEvent(new Event('input', { bubbles: true }))
      })
      const form = jobsSection().querySelector('form')
      await act(async () => { submit(form); submit(form) })
      expect(postCalls()).toHaveLength(1)
      const [[url, options]] = postCalls()
      expect(url).toContain('/api/v1/projects/demo-project/generation/jobs/job-1/cancel')
      expect(options.headers.Authorization).toBe('Bearer test-token')
      expect(options.body).toBe(expectedBody === undefined ? undefined : JSON.stringify(expectedBody))
      expect(jobButton('Cancelling…').disabled).toBe(true)
      await act(async () => finish(Response.json(cancelled)))
      await vi.waitFor(() => expect(jobsSection().textContent).toContain(cancelled.cancel_reason))
      expect(jobsSection().querySelector('[role=status]').textContent).toContain('Generation job cancelled')
      expect(jobButton('Cancel job')).toBeUndefined()
    },
  )

  it('shows the terminal conflict and refreshes the dashboard after a cancel returns 409', async () => {
    fetchMock
      .mockResolvedValueOnce(progress([], [{ ...approved, can_start: false }], [{ ...job, status: 'RUNNING' }]))
      .mockResolvedValueOnce(Response.json({ detail: { message: 'Generation job is already in terminal state COMPLETED' } }, { status: 409 }))
      .mockResolvedValueOnce(progress([], [approved], [{ ...job, status: 'COMPLETED' }]))
    await renderPage()
    await openCancellation()
    await act(async () => jobButton('Confirm cancellation').click())
    await vi.waitFor(() => expect(jobButton('Cancel job')).toBeUndefined())
    expect(jobsSection().querySelector('[role=alert]').textContent).toContain('terminal state COMPLETED')
    expect(jobsSection().querySelector('li').textContent).toContain('Completed')
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })

  it('submits only an approved snapshot, deduplicates clicks, and fetches queued runs', async () => {
    let finish
    fetchMock
      .mockResolvedValueOnce(progress())
      .mockReturnValueOnce(new Promise((resolve) => { finish = resolve }))
      .mockResolvedValueOnce(progress([{ ...run, status: 'QUEUED' }], []))
    await renderPage()
    await vi.waitFor(() => expect(get('#generation-snapshot')).not.toBeNull())
    expect(get('option[value="draft-1"]')).toBeNull()
    expect(get('button[type=submit]').disabled).toBe(true)
    await act(async () => submit())
    await selectApproved()
    await act(async () => { submit(); submit() })
    expect(postCalls()).toHaveLength(1)
    expect(get('button[type=submit]').disabled).toBe(true)
    const body = JSON.parse(postCalls()[0][1].body)
    expect(body).toEqual({ snapshot_id: approved.id, request_id: expect.any(String) })
    await act(async () => finish(Response.json({ job_id: 'job-1' }, { status: 202 })))
    await vi.waitFor(() => expect(get('tbody').textContent).toContain('Queued'))
    expect(get('[role=status]').textContent).toContain('Generation job accepted')
  })

  it('renders failed and successful runs and preserves confirmed statuses after a failed refresh', async () => {
    const updated = [
      { ...run, status: 'COMPLETED' },
      { ...run, id: 'run-2', status: 'FAILED', error: {
        stage: 'Parse', code: 'ARTIFACT_INVALID', message: 'Missing required field.',
        occurred_at: '2026-11-24T09:00:00Z',
      } },
      { ...run, id: 'run-3', status: 'UNKNOWN' },
    ]
    fetchMock
      .mockResolvedValueOnce(progress([{ ...run, status: 'RUNNING' }]))
      .mockResolvedValueOnce(progress(updated))
      .mockResolvedValueOnce(new Response(null, { status: 503 }))
    await renderPage()
    await vi.waitFor(() => expect(get('tbody').textContent).toContain('Running'))
    await act(async () => client.refetchQueries({ queryKey }))
    await vi.waitFor(() => expect(get('tbody').textContent).toContain('ARTIFACT_INVALID'))
    expect(get('[role=progressbar]').getAttribute('aria-valuenow')).toBe('2')
    expect(get('[role=progressbar]').getAttribute('aria-valuemax')).toBe('3')
    expect(get('tbody').textContent).toContain('Unconfirmed')
    expect(get('a[aria-label="View artifacts for run run-2"]').getAttribute('href'))
      .toBe('/projects/demo-project/generation/runs/run-2')
    expect(get('tbody time').dateTime).toBe('2026-11-24T09:00:00Z')
    await act(async () => client.refetchQueries({ queryKey }))
    await vi.waitFor(() => expect(get('[role=alert]').textContent).toContain('last confirmed'))
    expect(get('tbody').textContent).toContain('Missing required field')
    expect(get('button[type=submit]').disabled).toBe(true)
  })

  it('reuses the same request ID after an uncertain start', async () => {
    fetchMock
      .mockResolvedValueOnce(progress())
      .mockRejectedValueOnce(new TypeError('Network error'))
      .mockResolvedValueOnce(Response.json({ job_id: 'job-1' }, { status: 202 }))
      .mockResolvedValueOnce(progress([{ ...run, status: 'QUEUED' }], []))
    await renderPage()
    await selectApproved()
    await act(async () => submit())
    expect(get('[role=alert]').textContent).toContain('same request')
    await act(async () => submit())
    expect(postCalls()).toHaveLength(2)
    expect(postCalls()[1][1].body).toBe(postCalls()[0][1].body)
  })

  it('retries the same queued job after broker failure and refresh', async () => {
    fetchMock
      .mockResolvedValueOnce(progress())
      .mockResolvedValueOnce(new Response(null, { status: 503 }))
      .mockImplementationOnce(() => {
        const requestId = JSON.parse(postCalls()[0][1].body).request_id
        return Promise.resolve(progress([], [{ ...approved, can_start: false }], [{
          ...job, request_id: requestId, celery_task_id: null,
          error_summary: { code: 'BROKER_ENQUEUE_FAILED' },
        }]))
      })
      .mockResolvedValueOnce(Response.json({ job_id: job.id, deduplicated: true }, { status: 202 }))
      .mockResolvedValueOnce(progress([], [{ ...approved, can_start: false }], [job]))
    await renderPage('?snapshot=approved-1')
    await vi.waitFor(() => expect(get('#generation-snapshot')?.value).toBe(approved.id))
    await vi.waitFor(() => expect(get('button[type=submit]').disabled).toBe(false))
    await act(async () => submit())
    await act(async () => client.refetchQueries({ queryKey }))
    await vi.waitFor(() => expect(get('button[type=submit]').textContent).toContain('Retry enqueue'))
    await act(async () => submit())
    expect(postCalls()).toHaveLength(2)
    expect(postCalls()[1][1].body).toBe(postCalls()[0][1].body)
  })

  it.each([['COMPLETED', false], ['FAILED', true], ['CANCELLED', false]])(
    'uses a new request ID once the previous job is %s', async (status, uncertain) => {
      fetchMock
        .mockResolvedValueOnce(progress())
        .mockImplementationOnce(() => uncertain
          ? Promise.reject(new TypeError('Network error'))
          : Promise.resolve(Response.json({ job_id: job.id }, { status: 202 })))
        .mockImplementationOnce(() => {
          const requestId = JSON.parse(postCalls()[0][1].body).request_id
          return Promise.resolve(progress([], [{ ...approved, can_start: false }], [{ ...job, request_id: requestId }]))
        })
        .mockImplementationOnce(() => {
          const requestId = JSON.parse(postCalls()[0][1].body).request_id
          return Promise.resolve(progress([], [approved], [{ ...job, status, request_id: requestId }]))
        })
        .mockResolvedValueOnce(Response.json({ job_id: 'new-job' }, { status: 202 }))
        .mockResolvedValueOnce(progress([], []))
      await renderPage('?snapshot=approved-1')
      await vi.waitFor(() => expect(get('#generation-snapshot')?.value).toBe(approved.id))
      await vi.waitFor(() => expect(get('button[type=submit]').disabled).toBe(false))
      await act(async () => submit())
      if (uncertain) await act(async () => client.refetchQueries({ queryKey }))
      await vi.waitFor(() => expect(get('button[type=submit]').disabled).toBe(true))
      await act(async () => client.refetchQueries({ queryKey }))
      await vi.waitFor(() => expect(get('button[type=submit]').disabled).toBe(false))
      await act(async () => submit())
      const [first, second] = postCalls().map(([, { body }]) => JSON.parse(body))
      expect(second.snapshot_id).toBe(first.snapshot_id)
      expect(second.request_id).not.toBe(first.request_id)
    },
  )

  it('expires the session when cancelling returns 401', async () => {
    fetchMock
      .mockResolvedValueOnce(progress([], [{ ...approved, can_start: false }], [job]))
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
    await renderPage()
    await openCancellation()
    await act(async () => jobButton('Confirm cancellation').click())
    expect(onExpire).toHaveBeenCalledWith(session)
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('keeps launch unavailable for a missing service and clears an expired session', async () => {
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 404 }))
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 401 }))
    await renderPage()
    await vi.waitFor(() => expect(get('[role=alert]').textContent).toContain('not available'))
    expect(get('button[type=submit]')).toBeNull()
    await act(async () => [...container.querySelectorAll('header button')].find((button) => button.textContent.trim() === 'Refresh').click())
    await vi.waitFor(() => expect(onExpire).toHaveBeenCalledWith(session))
    expect(postCalls()).toHaveLength(0)
  })

  it('refreshes once on 401 and expires the refreshed session if the retry still returns 401', async () => {
    const refreshed = { accessToken: 'fresh-token' }
    const onRefresh = vi.fn().mockResolvedValue(refreshed)
    fetchMock
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(progress())
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
    await renderPage('', onRefresh)
    await vi.waitFor(() => expect(get('#generation-snapshot')).not.toBeNull())
    expect(onRefresh).toHaveBeenCalledWith(session)
    expect(onExpire).not.toHaveBeenCalled()
    await act(async () => [...container.querySelectorAll('header button')].find((button) => button.textContent.trim() === 'Refresh').click())
    await vi.waitFor(() => expect(onExpire).toHaveBeenCalledWith(refreshed))
  })

  it('preselects a retryable broker-failed snapshot from the URL', async () => {
    const failedEnqueue = {
      ...job, celery_task_id: null,
      error_summary: { code: 'BROKER_ENQUEUE_FAILED', message: 'Broker unavailable' },
    }
    fetchMock.mockResolvedValueOnce(progress([], [{ ...approved, can_start: false }], [failedEnqueue]))
    await renderPage('?snapshot=approved-1')
    await vi.waitFor(() => expect(get('#generation-snapshot')?.value).toBe(approved.id))
    await vi.waitFor(() => expect(get('button[type=submit]').disabled).toBe(false))
  })

  it('stops 5s polling cleanly after startGeneration mutation fails with 401', async () => {
    vi.useFakeTimers()
    try {
      const refreshed = { accessToken: 'fresh-token' }
      const onRefresh = vi.fn(async () => refreshed)
      fetchMock.mockImplementation(async (_url, options) => {
        if (options?.method === 'POST') return new Response(null, { status: 401 })
        return progress([], [approved])
      })
      await renderPage('', onRefresh)
      await selectApproved(approved.id)
      await act(async () => {
        submit()
      })

      await vi.waitFor(() => {
        expect(onRefresh).toHaveBeenCalledExactlyOnceWith(session)
        expect(onExpire).toHaveBeenCalledExactlyOnceWith(refreshed)
      })
      const callsAfterExpiry = fetchMock.mock.calls.length

      await act(async () => {
        await vi.advanceTimersByTimeAsync(15000)
      })
      expect(fetchMock.mock.calls.length).toBe(callsAfterExpiry)
    } finally {
      vi.useRealTimers()
    }
  })

  it('renders Run execution link only for COMPLETED and artifact_eligible runs (FE-05)', async () => {
    fetchMock.mockResolvedValueOnce(
      progress([
        { ...run, id: 'run-eligible', status: 'COMPLETED', artifact_eligible: true },
        { ...run, id: 'run-ineligible', status: 'COMPLETED', artifact_eligible: false },
        { ...run, id: 'run-failed', status: 'FAILED', artifact_eligible: false },
        { ...run, id: 'run-running', status: 'RUNNING', artifact_eligible: false },
      ]),
    )

    await renderPage()

    await vi.waitFor(() => {
      expect(get('a[aria-label="Run execution for run run-eligible"]')).not.toBeNull()
    })

    expect(get('a[aria-label="Run execution for run run-eligible"]').getAttribute('href')).toBe(
      '/projects/demo-project/executions?runId=run-eligible',
    )
    expect(get('a[aria-label="Run execution for run run-ineligible"]')).toBeNull()
    expect(get('a[aria-label="Run execution for run run-failed"]')).toBeNull()
    expect(get('a[aria-label="Run execution for run run-running"]')).toBeNull()
  })

  it('displays PAUSED (quota cooldown) and CANCELLING states plus first failed run position (M13, M14)', async () => {
    fetchMock.mockResolvedValueOnce(
      progress(
        [
          { ...run, id: 'run-1', status: 'COMPLETED', attempt_count: 1 },
          { ...run, id: 'run-2', status: 'PAUSED', attempt_count: 2 },
          { ...run, id: 'run-3', status: 'CANCELLING', attempt_count: 1 },
        ],
        [approved],
        [
          {
            ...job,
            id: 'job-paused',
            status: 'PAUSED',
            error_summary: {
              code: 'PROVIDER_QUOTA_EXHAUSTED',
              provider: 'groq',
              first_failed_ordinal: 2,
              first_failed_run_id: 'run-2',
              unsent_runs: 4,
              retry_after_seconds: 60,
            },
          },
        ],
      ),
    )

    await renderPage()
    await vi.waitFor(() => expect(jobsSection()?.textContent).toContain('Paused (quota cooldown)'))
    expect(jobsSection().textContent).toContain('First failed run #2 (run-2)')
    expect(jobsSection().textContent).toContain('4 unsent runs')
    expect(jobsSection().textContent).toContain('Retry after 60s')
    // PAUSED jobs remain cancellable
    expect(jobButton('Cancel job')).toBeDefined()

    expect(get('[data-tour="generation-progress"]').textContent).toContain('1 paused')
    expect(get('tbody').textContent).toContain('Paused (quota cooldown)')
    expect(get('tbody').textContent).toContain('Cancelling')
    expect(get('tbody').textContent).toContain('2 attempts')
  })
})
