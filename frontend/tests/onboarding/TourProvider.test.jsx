// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import WorkspaceLayout from '../../src/components/layout/WorkspaceLayout'
import { AUTO_START_DELAY_MS } from '../../src/features/onboarding/TourProvider'
import { GettingStartedPanel } from '../../src/features/onboarding/GettingStartedPanel'
import { isTourSeen, markTourSeen, markWelcomeSeen } from '../../src/features/onboarding/tour-storage'

let container
let root
let client
const session = { accessToken: 'test-token' }

function Stub({ anchors }) {
  return <section>{anchors.map((name) => <div key={name} data-tour={name}>{name}</div>)}</section>
}

const pages = [
  ['/workspace', <GettingStartedPanel key="overview" projectId="p-1" projectName="Demo" hasProjects />],
  ['/projects', <Stub key="projects" anchors={['projects-create', 'projects-list']} />],
  ['/projects/new', <Stub key="new" anchors={['project-settings']} />],
  ['/projects/:projectId', <Stub key="details" anchors={['project-tabs']} />],
  ['/projects/:projectId/prompts', <Stub key="prompts" anchors={['prompts-note', 'prompts-versions']} />],
  ['/projects/:projectId/generation/runs/:runId', <Stub key="artifacts" anchors={['artifacts-validation']} />],
  ['/projects/:projectId/datasets', <Stub key="datasets" anchors={[]} />],
]

async function renderAt(path) {
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<WorkspaceLayout session={session} />}>
            {pages.map(([pattern, element]) => <Route key={pattern} path={pattern} element={element} />)}
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  ))
}

const tourDialog = () => document.querySelector('[aria-roledescription="guided tour"]')
const tourTitle = () => document.getElementById(tourDialog().getAttribute('aria-labelledby')).textContent
const guideButton = () => document.querySelector('[data-tour="tour-help-button"]')
const welcome = () => document.querySelector('dialog[aria-labelledby="welcome-title"]')

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ display_name: 'Ada', email: 'ada@example.test' }), {
    status: 200, headers: { 'Content-Type': 'application/json' },
  })))
  localStorage.clear()
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
  client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  client.clear()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('guided tours in the workspace', () => {
  it.each([
    ['/projects', 'Projects', 'Your projects'],
    ['/projects/new', 'Create project', 'Create a project'],
    ['/projects/p-1', 'Project details', 'Project details'],
    ['/projects/p-1/prompts', 'Prompts', 'No official templates yet'],
    ['/projects/p-1/generation/runs/r-1', 'Run artifacts', 'Run artifacts'],
    ['/projects/p-1/datasets', 'Datasets', 'Datasets'],
  ])('the Guide button on %s starts the %s tour', async (path, tourName, firstTitle) => {
    markWelcomeSeen()
    localStorage.setItem('tql.onboarding.autostart', 'off')
    await renderAt(path)
    expect(guideButton().getAttribute('aria-label')).toBe('Start the guided tour for ' + tourName)
    await act(async () => guideButton().click())
    expect(tourDialog()).not.toBeNull()
    expect(tourDialog().textContent).toContain(tourName + ' · Step 1 of')
    expect(tourTitle()).toBe(firstTitle)
  })

  it('returns focus to the Guide button and records the tour when closed', async () => {
    markWelcomeSeen()
    localStorage.setItem('tql.onboarding.autostart', 'off')
    await renderAt('/projects')
    guideButton().focus()
    await act(async () => guideButton().click())
    await act(async () => document.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })))
    expect(tourDialog()).toBeNull()
    expect(document.activeElement).toBe(guideButton())
    expect(isTourSeen('projects', 1)).toBe(true)
  })

  it('shows the welcome dialog on first sign-in and starts the tour when accepted', async () => {
    await renderAt('/workspace')
    expect(welcome()?.open).toBe(true)
    const take = [...welcome().querySelectorAll('button')].find((button) => button.textContent === 'Take the tour')
    await act(async () => take.click())
    expect(welcome()).toBeNull()
    expect(localStorage.getItem('tql.onboarding.welcome')).toBe('seen')
    expect(tourTitle()).toBe('Welcome to your workspace')
  })

  it('"Skip for now" closes the welcome dialog and turns auto-start off', async () => {
    vi.useFakeTimers()
    await renderAt('/projects')
    const skip = [...welcome().querySelectorAll('button')].find((button) => button.textContent === 'Skip for now')
    await act(async () => skip.click())
    await act(async () => vi.advanceTimersByTime(AUTO_START_DELAY_MS * 2))
    expect(welcome()).toBeNull()
    expect(tourDialog()).toBeNull()
    expect(localStorage.getItem('tql.onboarding.autostart')).toBe('off')
  })

  it('auto-starts a page tour once on the first visit', async () => {
    vi.useFakeTimers()
    markWelcomeSeen()
    await renderAt('/projects/p-1/prompts')
    expect(tourDialog()).toBeNull()
    await act(async () => vi.advanceTimersByTime(AUTO_START_DELAY_MS))
    expect(tourTitle()).toBe('No official templates yet')
    await act(async () => [...tourDialog().querySelectorAll('button')].find((button) => button.textContent === 'Skip tour').click())
    expect(isTourSeen('prompts', 1)).toBe(true)

    await act(async () => root.unmount())
    root = createRoot(container)
    await renderAt('/projects/p-1/prompts')
    await act(async () => vi.advanceTimersByTime(AUTO_START_DELAY_MS * 2))
    expect(tourDialog()).toBeNull()
  })

  it('auto-starts again when the stored tour version is older', async () => {
    vi.useFakeTimers()
    markWelcomeSeen()
    markTourSeen('prompts', 0)
    await renderAt('/projects/p-1/prompts')
    await act(async () => vi.advanceTimersByTime(AUTO_START_DELAY_MS))
    expect(tourDialog()).not.toBeNull()
  })

  it('the Help menu can start the page tour and reset all tours', async () => {
    markWelcomeSeen()
    markTourSeen('projects', 1)
    localStorage.setItem('tql.onboarding.autostart', 'off')
    await renderAt('/projects')
    await act(async () => document.getElementById('workspace-help').click())
    const panel = document.getElementById('workspace-header-panel')
    const reset = [...panel.querySelectorAll('button')].find((button) => button.textContent === 'Reset tours')
    await act(async () => reset.click())
    expect(isTourSeen('projects', 1)).toBe(false)
    expect(localStorage.getItem('tql.onboarding.autostart')).toBe('on')
    expect(panel.querySelector('[role="status"]').textContent).toMatch(/Tours reset/)
    const start = [...panel.querySelectorAll('button')].find((button) => button.textContent === 'Take the tour of this page')
    await act(async () => start.click())
    expect(tourTitle()).toBe('Your projects')
  })

  it('the Getting started panel links every workflow step into the latest project', async () => {
    markWelcomeSeen()
    localStorage.setItem('tql.onboarding.autostart', 'off')
    await renderAt('/workspace')
    const links = [...container.querySelectorAll('#getting-started-steps a')]
    expect(links.map((link) => link.getAttribute('href'))).toEqual([
      '/projects', '/projects/p-1/sources/new', '/projects/p-1/ai-config', '/projects/p-1/prompts', '/projects/p-1/datasets',
      '/projects/p-1/experiments/new', '/projects/p-1/generation', '/projects/p-1/generation', '/projects/p-1/results',
    ])
    expect(container.querySelector('[data-tour="workspace-getting-started"]').textContent).toContain('Create and freeze an experiment')
  })

  it('adds nav anchors to the project sidebar links', async () => {
    markWelcomeSeen()
    localStorage.setItem('tql.onboarding.autostart', 'off')
    await renderAt('/projects/p-1/prompts')
    for (const name of ['nav-overview', 'nav-projects', 'nav-project', 'nav-sources', 'nav-datasets', 'nav-ai-config',
      'nav-prompts', 'nav-experiments', 'nav-experiments-new', 'nav-generation', 'nav-executions', 'nav-results']) {
      expect(container.querySelector(`a[data-tour="${name}"]`), name).not.toBeNull()
    }
  })
})
