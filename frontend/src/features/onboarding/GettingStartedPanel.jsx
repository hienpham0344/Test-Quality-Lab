import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight, Check, ChevronDown, ChevronUp, Compass } from 'lucide-react'
import { GLOSSARY, GlossaryHint } from './HelpHint'
import { useTours } from './tour-context'
import { WORKFLOW, workflowHref } from './workflow'

const COLLAPSED_KEY = 'tql.onboarding.checklist'
const focus = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]'

function readCollapsed() {
  try {
    return globalThis.localStorage?.getItem(COLLAPSED_KEY) === 'collapsed'
  } catch {
    return false
  }
}

/**
 * The recommended workflow as a checklist. Links point into `projectId` (the most recent project)
 * when there is one; otherwise every step points at the projects list.
 */
export function GettingStartedPanel({ projectId, projectName, hasProjects, completedSteps }) {
  const [collapsed, setCollapsed] = useState(readCollapsed)
  const { startTour } = useTours()

  function toggle() {
    const next = !collapsed
    setCollapsed(next)
    try {
      globalThis.localStorage?.setItem(COLLAPSED_KEY, next ? 'collapsed' : 'open')
    } catch {
      // ignore
    }
  }

  return (
    <section aria-labelledby="getting-started-heading" data-tour="workspace-getting-started"
      className="min-w-0 rounded-lg border border-carbon-700 bg-carbon-850">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-carbon-700 px-5 py-4">
        <div className="min-w-0">
          <h2 id="getting-started-heading" className="flex items-center gap-2 font-semibold text-zinc-100">
            <Compass size={17} aria-hidden="true" className="text-zinc-300" /> Getting started
          </h2>
          <p className="mt-0.5 text-sm text-zinc-400">
            {projectId
              ? <>Recommended order for your first experiment. Links open <span className="font-medium text-zinc-200 [overflow-wrap:anywhere]">{projectName}</span>.</>
              : 'Recommended order for your first experiment. Start by creating a project.'}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => startTour('workspace')}
            className={`inline-flex min-h-10 items-center rounded-lg border border-carbon-600 px-3 text-sm text-zinc-200 hover:bg-carbon-800 ${focus}`}>
            Take the tour
          </button>
          <button type="button" onClick={toggle} aria-expanded={!collapsed} aria-controls="getting-started-steps"
            className={`inline-flex min-h-10 items-center gap-1.5 rounded-lg px-3 text-sm text-zinc-300 hover:bg-carbon-800 ${focus}`}>
            {collapsed ? <>Show steps <ChevronDown size={15} aria-hidden="true" /></> : <>Hide steps <ChevronUp size={15} aria-hidden="true" /></>}
          </button>
        </div>
      </header>
      <ol id="getting-started-steps" hidden={collapsed} className="grid gap-px bg-carbon-700 sm:grid-cols-2 xl:grid-cols-3">
        {WORKFLOW.map((step, index) => {
          const done = step.id === 'project' ? Boolean(hasProjects) : Boolean(completedSteps?.[step.id])
          const href = step.id === 'project' ? (hasProjects ? '/projects' : '/projects/new') : workflowHref(step, projectId)
          return (
            <li key={step.id} className="bg-carbon-850">
              <Link to={href} className={`group flex h-full gap-3 px-5 py-4 hover:bg-carbon-800 ${focus}`}>
                <span aria-hidden="true" className={'grid size-7 shrink-0 place-items-center rounded-md font-mono text-xs font-semibold tabular-nums ' +
                  (done ? 'bg-emerald-950 text-emerald-300' : 'bg-carbon-800 text-zinc-100')}>
                  {done ? <Check size={14} /> : index + 1}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-1.5 text-sm font-medium text-zinc-100">
                    {step.title}
                    {done && <span className="sr-only">(done)</span>}
                    <ArrowRight size={14} aria-hidden="true" className="shrink-0 text-zinc-400 group-hover:text-zinc-100" />
                  </span>
                  <span className="mt-1 block text-xs leading-5 text-zinc-400">{step.description}</span>
                </span>
              </Link>
            </li>
          )
        })}
      </ol>
      <div hidden={collapsed} className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-carbon-700 px-5 py-3 text-xs text-zinc-400">
        <span className="font-medium text-zinc-300">Key terms</span>
        {Object.entries(GLOSSARY).map(([term, [label]]) => (
          <span key={term} className="inline-flex items-center gap-0.5">{label} <GlossaryHint term={term} /></span>
        ))}
      </div>
    </section>
  )
}
