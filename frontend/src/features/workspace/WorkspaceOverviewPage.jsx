import { ArrowRight, ArrowUpRight, Braces, FlaskConical, Folder, History, Plus, TrendingUp } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Badge } from '../../components/common'
import { ListSkeleton } from '../../components/common/ListSkeleton'
import { formatDate } from '../../lib/format-date'
import {
  AuthApiError,
  getGenerationProgress,
  getProjectRunCount,
  getPromptReadiness,
  listAiConfigs,
  listDatasets,
  listPythonSources,
  withSessionRefresh,
} from '../../services/api'
import { useAllProjects } from '../projects/queries'
import { GettingStartedPanel } from '../onboarding/GettingStartedPanel'

const panel = 'min-w-0 rounded-lg border border-carbon-700 bg-carbon-850'
const focus = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]'
const primary = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-zinc-100 px-4 text-sm font-medium text-zinc-950 hover:bg-white ' + focus
const projectPath = (id) => '/projects/' + encodeURIComponent(id)
const routes = [
  { icon: Braces, title: 'Python source', hint: 'Upload or edit Python files', path: '/sources/new' },
  { icon: FlaskConical, title: 'Set up experiment', hint: 'Configure models and runs', path: '/experiments/new' },
]

const relativeTime = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })

function updatedLabel(value, now) {
  const elapsed = (now - Date.parse(value)) / 1000
  if (!Number.isFinite(elapsed) || elapsed < 0 || elapsed >= 30 * 86400) return formatDate(value)
  if (elapsed < 60) return 'Updated just now'
  const [seconds, unit] = elapsed < 3600 ? [60, 'minute'] : elapsed < 86400 ? [3600, 'hour'] : [86400, 'day']
  return 'Updated ' + relativeTime.format(-Math.floor(elapsed / seconds), unit)
}

function ProjectAvatar({ name }) {
  const words = name.trim().split(/\s+/u)
  const initials = words.length > 1
    ? words.slice(0, 2).map((word) => Array.from(word)[0]).join('')
    : Array.from(words[0]).slice(0, 2).join('')
  return <span aria-hidden="true" className="grid size-9 shrink-0 place-items-center rounded-md border border-carbon-600 bg-carbon-800 font-mono text-xs font-semibold text-zinc-300">
    {initials.toUpperCase()}
  </span>
}

function countLabel(count, noun) {
  if (!Number.isInteger(count) || count < 0) return '—'
  return `${count.toLocaleString()} ${noun}${count === 1 ? '' : 's'}`
}

function Shortcut({ icon: Icon, title, hint, to }) {
  const row = 'flex min-h-14 items-center gap-3 rounded-lg bg-carbon-900 px-3 py-2 text-sm'
  const content = <>
    <Icon size={17} aria-hidden="true" className={'shrink-0 ' + (to ? 'text-zinc-300' : 'text-zinc-400')} />
    <span className="flex-1">
      <span className="block font-medium">{title}</span>
      <span className="mt-0.5 block text-xs text-zinc-400">{hint}</span>
    </span>
  </>
  if (!to) return <div className={row + ' text-zinc-400'}>{content}</div>
  return <Link to={to} className={`group ${row} text-zinc-200 hover:bg-carbon-800 hover:text-zinc-100 ${focus}`}>
    {content}
    <ArrowUpRight size={15} aria-hidden="true" className="text-zinc-400 group-hover:text-zinc-100" />
  </Link>
}

function useProjectRunCount(projectId, session, onRefresh, onExpire) {
  return useQuery({
    queryKey: ['private', 'report-run-count', projectId],
    enabled: Boolean(projectId),
    queryFn: async ({ signal }) => {
      let attemptedSession = session
      const refreshSession = onRefresh && (async (staleSession) => {
        const refreshed = await onRefresh(staleSession)
        if (refreshed?.accessToken) attemptedSession = refreshed
        return refreshed
      })
      try {
        return await withSessionRefresh(session, refreshSession, (token) => getProjectRunCount(token, projectId, signal))
      } catch (error) {
        if (error instanceof AuthApiError && error.status === 401) onExpire?.(attemptedSession)
        throw error
      }
    },
    retry: false,
    gcTime: 0,
  })
}

function useWorkflowProgress(projectId, session, onRefresh, onExpire) {
  return useQuery({
    queryKey: ['private', 'workflow-progress', projectId],
    enabled: Boolean(projectId),
    queryFn: async ({ signal }) => {
      let attemptedSession = session
      const refreshSession = onRefresh && (async (staleSession) => {
        const refreshed = await onRefresh(staleSession)
        if (refreshed?.accessToken) attemptedSession = refreshed
        return refreshed
      })
      const auth = (request) => withSessionRefresh(session, refreshSession, request)
      const results = await Promise.allSettled([
        auth((token) => listPythonSources(token, projectId, signal)),
        auth((token) => listAiConfigs(token, projectId, signal)),
        auth((token) => getPromptReadiness(token, projectId, signal)),
        auth((token) => listDatasets(token, projectId, signal)),
        auth((token) => getGenerationProgress(token, projectId, signal)),
      ])
      if (results.some((item) => item.status === 'rejected' && item.reason instanceof AuthApiError && item.reason.status === 401)) {
        onExpire?.(attemptedSession)
      }
      const [sources, aiConfigs, promptReadiness, datasets, generation] = results
      const fulfilled = (entry) => entry.status === 'fulfilled' ? entry.value : null
      const sourceList = fulfilled(sources)
      const aiConfigList = fulfilled(aiConfigs)
      const readiness = fulfilled(promptReadiness)
      const datasetList = fulfilled(datasets)
      const generationData = fulfilled(generation)
      return {
        source: Array.isArray(sourceList) && sourceList.length > 0,
        'ai-config': Array.isArray(aiConfigList) && aiConfigList.length > 0,
        prompts: readiness?.all_approved === true,
        datasets: Array.isArray(datasetList) && datasetList.length > 0,
        experiment: Array.isArray(generationData?.approved_snapshots) && generationData.approved_snapshots.length > 0,
        generation: Array.isArray(generationData?.runs) && generationData.runs.length > 0,
        // `artifacts` is a manual review step with no persisted completion state.
      }
    },
    retry: false,
    gcTime: 0,
  })
}

function ProjectShortcuts({ project, summary }) {
  const path = projectPath(project.id)
  const hasRuns = summary.isSuccess && summary.data > 0
  const resultsHint = summary.isPending ? 'Checking run history…'
    : summary.isError ? 'Run history unavailable'
    : hasRuns ? countLabel(summary.data, 'run') : 'No runs yet'

  return (
    <aside className={panel + ' overflow-hidden'} aria-labelledby="resume-heading" data-tour="workspace-continue">
      <header className="flex flex-wrap items-center gap-3 border-b border-carbon-700 px-5 py-4">
        <h2 id="resume-heading" className="font-semibold text-zinc-100">Continue working</h2>
        <Link to={path} aria-label={`Open project ${project.name}`}
          className={`inline-flex min-w-0 max-w-full items-center gap-1.5 rounded-lg border border-carbon-600 bg-carbon-900 px-2.5 py-1.5 text-sm font-medium text-zinc-100 hover:bg-carbon-800 ${focus}`}>
          <Folder size={15} aria-hidden="true" className="shrink-0 text-zinc-300" />
          <span className="break-all">{project.name}</span>
          {Number.isInteger(project.current_revision) && <span className="shrink-0 font-mono text-xs text-zinc-300 tabular-nums">· v{project.current_revision}</span>}
        </Link>
      </header>
      <ul className="space-y-1.5 p-3">
        {routes.map(({ icon, title, hint, path: route }) => (
          <li key={route}><Shortcut icon={icon} title={title} hint={hint} to={path + route} /></li>
        ))}
        <li>
          <Shortcut icon={TrendingUp} title="Results & Reports" hint={resultsHint} to={hasRuns ? path + '/results' : undefined} />
          {summary.isError && <button type="button" onClick={() => void summary.refetch()} disabled={summary.isFetching}
            className={`mb-1 ml-10 mt-1 rounded text-xs text-zinc-300 underline disabled:opacity-50 ${focus}`}>Retry run check</button>}
        </li>
      </ul>
    </aside>
  )
}

export function WorkspaceOverviewPage({ session, onRefresh, onExpire }) {
  const navigate = useNavigate()
  const [now, setNow] = useState(Date.now)

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 60_000)
    function openNewProject(event) {
      if (event.defaultPrevented || event.repeat || event.isComposing || !event.altKey ||
        event.ctrlKey || event.metaKey || event.shiftKey || event.key.toLowerCase() !== 'n') return
      if (event.target instanceof HTMLElement &&
        (event.target.isContentEditable || event.target.closest('input, textarea, select, [role="textbox"], dialog[open]'))) return
      if (document.querySelector('dialog[open], #workspace-header-panel')) return
      event.preventDefault()
      navigate('/projects/new')
    }
    window.addEventListener('keydown', openNewProject)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener('keydown', openNewProject)
    }
  }, [navigate])

  const query = useAllProjects({ session, onRefresh, onExpire })
  const expired = query.error instanceof AuthApiError && query.error.status === 401

  const projects = query.data ?? []
  const recent = [...projects].sort((left, right) =>
    (Date.parse(right.updated_at || right.created_at) || 0) - (Date.parse(left.updated_at || left.created_at) || 0)).slice(0, 5)
  const hasCounts = projects.every(({ experiment_count }) => Number.isInteger(experiment_count) && experiment_count >= 0)
  const latest = recent[0]
  const runSummary = useProjectRunCount(latest?.id, session, onRefresh, onExpire)
  const workflowProgress = useWorkflowProgress(latest?.id, session, onRefresh, onExpire)
  const completedSteps = {
    ...(workflowProgress.data ?? {}),
    results: runSummary.isSuccess && runSummary.data > 0,
  }
  const stats = [
    ['Projects', projects.length, Folder],
    ['Experiments', hasCounts ? projects.reduce((count, item) => count + item.experiment_count, 0) : '—', FlaskConical],
    ['Projects with revisions', projects.filter(({ current_revision }) => current_revision > 1).length, History],
  ]

  return (
    <section className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-8 lg:py-9">
      <header className={panel + ' overflow-hidden'}>
        <div className="flex flex-wrap items-end justify-between gap-4 px-5 py-5 sm:px-6">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-zinc-100 sm:text-3xl">Overview</h1>
            <p className="mt-2 max-w-xl text-sm leading-6 text-zinc-400">Manage Python test projects and resume recent experiments.</p>
          </div>
          <Link to="/projects/new" aria-keyshortcuts="Alt+N" data-tour="workspace-new-project" className={primary}>
            <Plus size={17} aria-hidden="true" /> New project
            <kbd aria-hidden="true" className="ml-1 hidden rounded border border-zinc-400 px-1.5 py-0.5 font-mono text-[11px] sm:inline">Alt N</kbd>
          </Link>
        </div>
        {query.isSuccess && (
          <dl data-tour="workspace-stats" className="grid grid-cols-3 gap-px border-t border-carbon-700 bg-carbon-700">
            {stats.map(([label, value, Icon]) => (
              <div key={label} className="relative min-w-0 bg-carbon-850 px-3 py-4 sm:px-6">
                <span aria-hidden="true" className="absolute top-3 right-3 hidden size-8 place-items-center rounded-lg bg-carbon-800 text-zinc-300 sm:grid">
                  <Icon size={20} />
                </span>
                <dt className="min-h-10 text-xs leading-5 text-zinc-400 sm:pr-9 lg:min-h-5">{label}</dt>
                <dd className="mt-1">
                  <span className="block text-2xl font-semibold tabular-nums text-zinc-100">{value}</span>
                  {label === 'Experiments' && value === 0 && latest && (
                    <Link to={projectPath(latest.id) + '/experiments/new'}
                      className={`mt-1 inline-flex items-center gap-1 rounded text-xs font-medium text-zinc-300 hover:text-zinc-100 ${focus}`}>
                      Set up experiment <ArrowRight size={13} aria-hidden="true" className="shrink-0" />
                    </Link>
                  )}
                </dd>
              </div>
            ))}
          </dl>
        )}
      </header>

      {!query.isPending && !expired && (
        <GettingStartedPanel
          projectId={latest?.id}
          projectName={latest?.name}
          hasProjects={projects.length > 0}
          completedSteps={completedSteps}
        />
      )}

      <div className={recent.length ? 'grid items-start gap-5 lg:grid-cols-[minmax(0,2fr)_minmax(15rem,1fr)]' : ''}>
        <section aria-labelledby="recent-projects-heading" data-tour="workspace-recent" className={panel}>
          <header className="flex flex-wrap items-center justify-between gap-2 border-b border-carbon-700 px-5 py-4">
            <h2 id="recent-projects-heading" className="font-semibold text-zinc-100">Recent projects</h2>
            <Link to="/projects" className={`inline-flex items-center gap-1.5 rounded text-sm font-medium text-zinc-100 hover:underline ${focus}`}>
              All projects <ArrowRight size={15} aria-hidden="true" />
            </Link>
          </header>

          {(query.isPending || expired) && <ListSkeleton label="Loading recent projects…" rows={3} columns={2} />}
          {query.isError && !expired && (
            <div className="space-y-3 px-5 py-6">
              <p role="alert" className="text-sm text-rose-200">Could not load your projects.</p>
              <button type="button" disabled={query.isFetching} onClick={() => void query.refetch()}
                className={`rounded text-sm font-medium text-zinc-100 underline disabled:opacity-50 ${focus}`}>Try again</button>
            </div>
          )}
          {query.isSuccess && !recent.length && (
            <div className="space-y-2 px-5 py-8">
              <Folder size={24} aria-hidden="true" className="text-zinc-300" />
              <p className="font-medium text-zinc-100">No projects yet</p>
              <p className="text-sm text-zinc-400">Create a project to add Python source and set up your first experiment.</p>
            </div>
          )}
          {query.isSuccess && recent.length > 0 && (
            <ul className="divide-y divide-carbon-700">
              {recent.map((project) => {
                const updated = project.updated_at || project.created_at
                const experimentLabel = countLabel(project.experiment_count, 'experiment')
                return (
                  <li key={project.id}>
                    <Link to={projectPath(project.id)} className={`group flex min-h-16 items-center gap-3 px-5 py-3 hover:bg-carbon-800 ${focus}`}>
                      <ProjectAvatar name={project.name} />
                      <span className="flex min-w-0 flex-1 flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                        <span className="min-w-0">
                          <span className="block break-words text-sm font-medium text-zinc-100">{project.name}</span>
                          {updated && <time dateTime={updated} title={formatDate(updated)} className="mt-0.5 block text-xs text-zinc-400">{updatedLabel(updated, now)}</time>}
                        </span>
                        <span className="flex shrink-0 flex-wrap items-center gap-2 sm:justify-end">
                          {Number.isInteger(project.current_revision) && <Badge className="font-mono">v{project.current_revision}</Badge>}
                          <span className="text-xs text-zinc-300 tabular-nums sm:min-w-24 sm:text-right">
                            {experimentLabel === '—'
                              ? <><span aria-hidden="true">—</span><span className="sr-only">Experiment count unavailable</span></>
                              : experimentLabel}
                          </span>
                        </span>
                      </span>
                      <ArrowRight size={16} aria-hidden="true" className="shrink-0 text-zinc-400 group-hover:text-zinc-100" />
                    </Link>
                  </li>
                )
              })}
            </ul>
          )}
        </section>
        {query.isSuccess && latest && <ProjectShortcuts key={latest.id} project={latest} summary={runSummary} />}
      </div>
    </section>
  )
}
