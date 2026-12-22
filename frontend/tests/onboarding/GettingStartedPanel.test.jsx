// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { GettingStartedPanel } from '../../src/features/onboarding/GettingStartedPanel'
import { WorkspaceOverviewPage } from '../../src/features/workspace/WorkspaceOverviewPage'

let container
let root
let client

function stepItems() {
  return [...container.querySelectorAll('#getting-started-steps li')]
}

function isStepDone(item) {
  return item.textContent.includes('(done)')
}

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

async function flush() {
  for (let i = 0; i < 6; i += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
  }
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  localStorage.clear()
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
  client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  client.clear()
  vi.unstubAllGlobals()
})

describe('GettingStartedPanel completion states', () => {
  it('marks only steps confirmed complete and defaults safely when completedSteps is omitted', async () => {
    await act(async () => root.render(
      <MemoryRouter>
        <GettingStartedPanel
          projectId="p-1"
          projectName="Demo"
          hasProjects
          completedSteps={{ source: true, 'ai-config': true, prompts: false, datasets: true, experiment: true, generation: false, results: false }}
        />
      </MemoryRouter>,
    ))
    expect(stepItems().map(isStepDone)).toEqual([true, true, true, false, true, true, false, false, false])

    await act(async () => root.render(
      <MemoryRouter>
        <GettingStartedPanel projectId="p-1" projectName="Demo" hasProjects />
      </MemoryRouter>,
    ))
    expect(stepItems().map(isStepDone)).toEqual([true, false, false, false, false, false, false, false, false])
  })

  it('derives workflow checkmarks from existing project APIs on WorkspaceOverviewPage and avoids false checkmarks on errors', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input) => {
      const url = typeof input === 'string' ? input : input.url
      if (url.includes('/projects/p-1/sources')) return jsonResponse([{ id: 's-1' }])
      if (url.includes('/projects/p-1/ai-configs')) return jsonResponse([], 500)
      if (url.includes('/projects/p-1/prompts/readiness')) return jsonResponse({ all_approved: true })
      if (url.includes('/projects/p-1/datasets')) return jsonResponse([])
      if (url.includes('/projects/p-1/generation')) {
        return jsonResponse({ approved_snapshots: [{ id: 'snap-1' }], runs: [{ id: 'r-1', status: 'COMPLETED' }], launch_enabled: true })
      }
      if (url.includes('/projects/p-1/reports/summary')) return jsonResponse({ total_runs: 1 })
      if (url.includes('/projects')) {
        return jsonResponse([{ id: 'p-1', name: 'Demo', current_revision: 1, experiment_count: 1, updated_at: '2026-12-21T00:00:00Z' }])
      }
      return jsonResponse({}, 404)
    }))

    await act(async () => root.render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <WorkspaceOverviewPage session={{ accessToken: 'test-token' }} />
        </MemoryRouter>
      </QueryClientProvider>,
    ))
    await flush()

    expect(stepItems().map(isStepDone)).toEqual([
      true,  // project
      true,  // source
      false, // ai-config (500 error -> never fake done)
      true,  // prompts (all_approved: true)
      false, // datasets (empty)
      true,  // experiment (approved_snapshots > 0)
      true,  // generation (runs > 0)
      false, // artifacts (manual review, not inferred)
      true,  // results (total_runs > 0)
    ])
  })
})
