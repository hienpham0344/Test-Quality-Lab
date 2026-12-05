import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { TOURS, findTourForPath, getTour } from '../../src/features/onboarding/tours'
import { WORKFLOW } from '../../src/features/onboarding/workflow'
import { navTourId } from '../../src/features/onboarding/nav-tour-id'

const routesSource = readFileSync(new URL('../../src/routes/index.jsx', import.meta.url), 'utf8')
const workspaceRoutes = [...routesSource.matchAll(/<Route\s+path="([^"]+)"/g)]
  .map(([, path]) => path)
  .filter((path) => /^\/(workspace|projects|audit)(\/|$)/.test(path))

const samplePath = (pattern) => pattern.replace(/:[A-Za-z]+/g, 'sample-1')

describe('tour registry', () => {
  it('finds workspace routes in routes/index.jsx', () => {
    expect(workspaceRoutes).toEqual(expect.arrayContaining(['/workspace', '/projects', '/projects/:projectId', '/projects/:projectId/prompts']))
  })

  it.each(workspaceRoutes)('has a tour for %s', (route) => {
    expect(findTourForPath(samplePath(route))?.tour).toBeTruthy()
  })

  it('covers the evaluations and audit routes being built elsewhere', () => {
    expect(findTourForPath('/projects/p-1/evaluations').tour.id).toBe('evaluations')
    expect(findTourForPath('/projects/p-1/audit').tour.id).toBe('audit')
    expect(findTourForPath('/audit').tour.id).toBe('audit')
  })

  it('prefers static segments over parameters', () => {
    expect(findTourForPath('/projects/new').tour.id).toBe('project-create')
    expect(findTourForPath('/projects/p-1').tour.id).toBe('project-details')
    expect(findTourForPath('/projects/p-1/experiments/new').tour.id).toBe('experiment-wizard')
    expect(findTourForPath('/projects/p-1/generation/runs/r-9').tour.id).toBe('artifacts')
    expect(findTourForPath('/projects/p-1/reports').tour.id).toBe('results')
    expect(findTourForPath('/projects/p-1/generation').params.projectId).toBe('p-1')
    expect(findTourForPath('/login')).toBeNull()
  })

  it('gives every tour a unique id, a version and 4–8 steps ending with what to do next', () => {
    expect(new Set(TOURS.map(({ id }) => id)).size).toBe(TOURS.length)
    for (const tour of TOURS) {
      expect(Number.isInteger(tour.version) && tour.version > 0, tour.id).toBe(true)
      expect(tour.steps.length, tour.id).toBeGreaterThanOrEqual(4)
      expect(tour.steps.length, tour.id).toBeLessThanOrEqual(8)
      expect(tour.steps.at(-1).title, tour.id).toBe('What to do next')
      for (const step of tour.steps) {
        expect(step.title.trim(), tour.id).not.toBe('')
        expect(step.body.trim(), tour.id).not.toBe('')
        if (step.target) expect(step.target, tour.id).toMatch(/^[a-z0-9]+(-[a-z0-9]+)*$/)
        if (step.next) expect(WORKFLOW.some(({ id }) => id === step.next), tour.id).toBe(true)
      }
    }
  })

  it('explains that official prompt templates are not approved (TBD-04)', () => {
    const prompts = getTour('prompts')
    expect(prompts.steps[0].body).toMatch(/TBD-04/)
    expect(prompts.steps[0].body).toMatch(/not approved/)
  })

  it('explains that execution is disabled and runs end BLOCKED', () => {
    expect(getTour('executions').steps[0].body).toMatch(/security review/)
    expect(getTour('executions').steps[0].body).toMatch(/BLOCKED/)
  })

  it('lists the recommended workflow in order', () => {
    expect(WORKFLOW.map(({ id }) => id)).toEqual([
      'project', 'source', 'ai-config', 'prompts', 'datasets', 'experiment', 'generation', 'artifacts', 'results',
    ])
  })

  it('derives sidebar anchors from link paths', () => {
    expect(navTourId('/workspace')).toBe('nav-overview')
    expect(navTourId('/projects')).toBe('nav-projects')
    expect(navTourId('/projects/p%201')).toBe('nav-project')
    expect(navTourId('/projects/p-1/sources/new')).toBe('nav-sources')
    expect(navTourId('/projects/p-1/ai-config')).toBe('nav-ai-config')
    expect(navTourId('/projects/p-1/experiments/new')).toBe('nav-experiments-new')
    expect(navTourId('/projects/p-1/evaluations')).toBe('nav-evaluations')
    expect(navTourId('/projects/p-1/audit')).toBe('nav-audit')
    expect(navTourId('/audit')).toBe('nav-audit')
  })
})
