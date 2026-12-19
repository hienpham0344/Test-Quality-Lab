import { ChevronLeft, ChevronRight, FlaskConical, FolderKanban, History, LayoutGrid, Plus, RotateCcw, Search, Table2, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { AuthApiError, createProject, withSessionRefresh } from '../../services/api'
import { projectKeys, useAllProjects } from './queries'
import { ProjectCard, ProjectTable } from '../../components/projects/ProjectCard'
import { ProjectCreateModal } from '../../components/projects/ProjectCreateModal'

export function ProjectsPage({ session, onExpire, onRefresh }) {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const [createModalOpen, setCreateModalOpen] = useState(false)
  const [duplicate, setDuplicate] = useState(null)
  const [isCreating, setIsCreating] = useState(false)
  const createInProgress = useRef(false)
  const [createError, setCreateError] = useState(null)
  const [searchParams, setSearchParams] = useSearchParams()
  const query = searchParams.get('q') || ''
  const [previousQuery, setPreviousQuery] = useState(query)
  const [searchQuery, setSearchQuery] = useState(query)
  if (previousQuery !== query) {
    setPreviousQuery(query)
    setSearchQuery(query)
  }
  const sort = ['updated', 'created', 'name'].includes(searchParams.get('sort')) ? searchParams.get('sort') : 'updated'
  const tableView = searchParams.get('view') === 'table'
  const page = Math.max(1, Number.parseInt(searchParams.get('page') || '1', 10) || 1)
  const PAGE_SIZE = 8

  useEffect(() => {
    if (searchQuery.trim() === query) return
    const timeout = setTimeout(() => {
      const next = new URLSearchParams(searchParams)
      if (searchQuery.trim()) next.set('q', searchQuery.trim())
      else next.delete('q')
      next.delete('page')
      if (next.toString() !== searchParams.toString()) setSearchParams(next)
    }, 300)
    return () => clearTimeout(timeout)
  }, [query, searchQuery, searchParams, setSearchParams])

  function updateSort(value) {
    const next = new URLSearchParams(searchParams)
    if (value === 'updated') next.delete('sort')
    else next.set('sort', value)
    next.delete('page')
    setSearchParams(next)
  }
  function updatePage(value) {
    const next = new URLSearchParams(searchParams)
    if (value <= 1) next.delete('page')
    else next.set('page', String(value))
    setSearchParams(next)
  }

  function updateView(table) {
    const next = new URLSearchParams(searchParams)
    if (table) next.set('view', 'table')
    else next.delete('view')
    setSearchParams(next)
  }

  const [expired, setExpired] = useState(false)

  useEffect(() => {
    if (session?.accessToken) setExpired(false)
  }, [session?.accessToken])

  // All owned projects (fetched in pages of 100): search, sort and the summary tiles cover every project.
  const projects = useAllProjects(
    {
      session,
      onRefresh,
      onExpire: (attempted) => {
        setExpired(true)
        onExpire?.(attempted)
      },
    },
    {
      enabled: !expired,
      refetchInterval: ({ state }) =>
        expired || (state.error instanceof AuthApiError && state.error.status === 401) ? false : 60000,
      refetchOnWindowFocus: !expired,
      refetchOnReconnect: !expired,
    },
  )
  const isAuthExpired = expired || (projects.error instanceof AuthApiError && projects.error.status === 401)

  function openCreateModal(project = null) {
    setDuplicate(project)
    setCreateError(null)
    setCreateModalOpen(true)
  }

  async function handleCreateProject({ name, description }) {
    if (createInProgress.current) return
    createInProgress.current = true
    setIsCreating(true)
    setCreateError(null)
    let attemptedSession = session
    const refreshSession = onRefresh && (async (staleSession) => {
      const refreshed = await onRefresh(staleSession)
      if (refreshed?.accessToken) attemptedSession = refreshed
      return refreshed
    })
    try {
      const created = await withSessionRefresh(session, refreshSession, (token) => createProject(token, { name, description }))
      const listKey = projectKeys.all()
      await queryClient.cancelQueries({ queryKey: listKey })
      queryClient.setQueryData(listKey, (current = []) => [created, ...current.filter(({ id }) => id !== created.id)])
      queryClient.setQueryData(projectKeys.detail(created.id), created)
      setCreateModalOpen(false)
      if (duplicate) {
        void queryClient.invalidateQueries({ queryKey: listKey })
      } else {
        navigate(`/projects/${encodeURIComponent(created.id)}`, { state: { createdProjectId: created.id } })
      }
    } catch (error) {
      if (error instanceof AuthApiError && error.status === 401) {
        setExpired(true)
        onExpire?.(attemptedSession)
        return
      }
      if (!(error instanceof AuthApiError) || error.status === 503) {
        setCreateError({ message: 'Could not reach the project service. Your entries are still here. Please try again.' })
      } else {
        const fields = error.fields ?? {}
        const hasFieldError = Boolean(fields.name || fields.description)
        setCreateError({ fields, message: hasFieldError ? null : error.message })
      }
    } finally {
      createInProgress.current = false
      setIsCreating(false)
    }
  }

  const allProjects = projects.data || []
  const filteredProjects = useMemo(() => {
    const q = query.toLocaleLowerCase()
    return allProjects.filter((item) => !q ||
      item.name.toLocaleLowerCase().includes(q) || (item.description || '').toLocaleLowerCase().includes(q))
      .sort((a, b) => {
        if (sort === 'name') return a.name.localeCompare(b.name)
        const field = sort === 'created' ? 'created_at' : 'updated_at'
        return (Date.parse(b[field]) || 0) - (Date.parse(a[field]) || 0)
      })
  }, [allProjects, query, sort])
  const pageCount = Math.max(1, Math.ceil(filteredProjects.length / PAGE_SIZE))
  const safePage = Math.min(page, pageCount)
  const visibleProjects = filteredProjects.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE)
  const reportedCounts = allProjects.map((project) => project.experiment_count)
    .filter((count) => Number.isInteger(count) && count >= 0)
  const recordedExperiments = reportedCounts.reduce((total, count) => total + count, 0)
  const experimentTotal = reportedCounts.length === allProjects.length
    ? recordedExperiments
    : '—'

  const summaries = [
    { label: 'Total projects', value: allProjects.length, icon: FolderKanban },
    { label: 'Projects with revisions', value: allProjects.filter((project) => project.current_revision > 1).length, icon: History },
    { label: 'Total experiments', value: experimentTotal, icon: FlaskConical },
  ]

  return (
    <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-8">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-zinc-100">Projects</h1>
          <p className="mt-1 text-sm text-zinc-400">
            Workspaces binding Python target sources, CSV datasets, LLM providers, user prompts, and evaluation snapshots.
          </p>
        </div>
        {projects.isSuccess && (
          <button
            type="button"
            data-tour="projects-create"
            onClick={() => openCreateModal()}
            className="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg bg-zinc-100 px-4 py-2 text-sm font-medium text-zinc-950 hover:bg-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]"
          >
            <Plus size={16} aria-hidden="true" className="shrink-0" />
            New project
          </button>
        )}
      </div>

      {(projects.isPending || isAuthExpired) && <div role="status">
        <span className="sr-only">Checking access to your projects…</span>
        <div aria-hidden="true" className="grid gap-4 motion-safe:animate-pulse md:grid-cols-2">
          {[1, 2].map((item) => (
            <div key={item} className="space-y-4 rounded-lg border border-carbon-700 bg-carbon-850 p-5">
              <div className="h-5 w-1/2 rounded bg-carbon-700" />
              <div className="h-4 w-3/4 rounded bg-carbon-800" />
            </div>
          ))}
        </div>
      </div>}

      {projects.isError && !isAuthExpired && (
        <div className="space-y-3 rounded-lg border border-carbon-700 bg-carbon-850 p-4">
          <p role="alert" className="text-sm text-red-300">We couldn’t load your projects. Please try again.</p>
          <button
            type="button"
            className="inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-lg border border-carbon-600 bg-carbon-900 px-4 text-sm text-zinc-200 hover:bg-carbon-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]"
            disabled={projects.isFetching}
            onClick={() => { void projects.refetch() }}
          >
            <RotateCcw size={16} aria-hidden="true" className="shrink-0" />
            Try again
          </button>
        </div>
      )}

      {projects.isSuccess && (
        <dl data-tour="projects-summary" className="grid gap-3 sm:grid-cols-3">
          {summaries.map(({ label, value, icon: Icon }) => (
            <div key={label} className="min-w-0 space-y-2 rounded-lg border border-carbon-700 bg-carbon-850 px-4 py-3.5 sm:px-5">
              <div className="flex items-center justify-between gap-2">
                <dt className="text-xs font-medium tracking-wide text-zinc-400">{label}</dt>
                <Icon size={16} strokeWidth={1.75} aria-hidden="true" className="shrink-0 text-zinc-400" />
              </div>
              <dd className={typeof value === 'number' ? 'font-mono text-2xl font-semibold tabular-nums text-zinc-100' : 'text-sm font-medium text-zinc-300'}>{value}</dd>
            </div>
          ))}
        </dl>
      )}

      {projects.isSuccess && (
        projects.data.length ? (
          <div className="space-y-4">
            <div data-tour="projects-search" className="flex flex-wrap items-center gap-3 rounded-lg border border-carbon-700 bg-carbon-850 p-3">
              <div className="flex min-w-0 basis-full items-center gap-2 sm:flex-1">
                <label htmlFor="search-projects" className="sr-only">Search projects</label>
                <div className="relative min-w-0 flex-1">
                  <Search size={16} aria-hidden="true" className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-zinc-400" />
                  <input
                    id="search-projects"
                    type="search"
                    placeholder="Search by name or description"
                    value={searchQuery}
                    onChange={(event) => setSearchQuery(event.target.value)}
                    className="min-h-10 w-full rounded-lg border border-carbon-600 bg-carbon-900 pr-3 pl-9 text-sm text-zinc-100 placeholder:text-zinc-500 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]"
                  />
                </div>
                {searchQuery && (
                  <button type="button" onClick={() => setSearchQuery('')}
                    className="inline-flex min-h-10 items-center gap-1.5 rounded-lg px-2.5 text-sm text-zinc-300 hover:bg-carbon-800 hover:text-zinc-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]">
                    <X size={16} aria-hidden="true" className="shrink-0" />
                    Clear
                  </button>
                )}
              </div>
              <div className="flex items-center gap-2">
                <label htmlFor="project-sort" className="sr-only">
                  Sort projects
                </label>
                <select id="project-sort" value={sort} onChange={(event) => updateSort(event.target.value)}
                  className="min-h-10 rounded-lg border border-carbon-600 bg-carbon-900 px-3 text-sm text-zinc-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]">
                  <option value="updated">Recently updated</option>
                  <option value="created">Recently created</option>
                  <option value="name">Name A–Z</option>
                </select>
                <div role="group" aria-label="Project view" className="flex items-center gap-1 rounded-lg border border-carbon-600 bg-carbon-900 p-1">
                  {[[false, 'Cards', LayoutGrid], [true, 'Table', Table2]].map(([table, label, Icon]) => (
                    <button key={label} type="button" aria-label={label} aria-pressed={tableView === table} onClick={() => updateView(table)}
                      className="group/view relative grid size-8 place-items-center rounded-md text-zinc-400 hover:bg-carbon-800 hover:text-zinc-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7] aria-pressed:bg-carbon-800 aria-pressed:text-zinc-100">
                      <Icon size={16} aria-hidden="true" />
                      <span aria-hidden="true" className="pointer-events-none invisible absolute top-full right-0 z-20 mt-2 rounded-md border border-carbon-700 bg-carbon-900 px-2 py-1 text-xs text-zinc-100 shadow-md group-hover/view:visible group-focus-visible/view:visible">
                        {label}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            </div>
            <div data-tour="projects-list">
            {filteredProjects.length === 0 ? (
              <div className="space-y-2 rounded-lg border border-carbon-700 bg-carbon-850 p-6 text-center">
                <p className="text-sm text-zinc-300">No projects match &ldquo;{query}&rdquo;.</p>
                <button
                  type="button"
                  onClick={() => { setSearchQuery(''); updateSort('updated') }}
                  className="inline-flex items-center gap-2 text-sm font-medium text-zinc-200 underline hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]"
                >
                  <RotateCcw size={16} aria-hidden="true" className="shrink-0" />
                  Clear filters
                </button>
              </div>
            ) : tableView ? (
              <ProjectTable projects={visibleProjects} onDuplicate={openCreateModal} />
            ) : (
              <ul className="grid grid-cols-1 gap-4 md:grid-cols-2">
                {visibleProjects.map((project) => (
                  <ProjectCard key={project.id} project={project} onDuplicate={openCreateModal} />
                ))}
              </ul>
            )}
            </div>
            {filteredProjects.length > PAGE_SIZE && (
              <nav aria-label="Project pages" className="flex flex-wrap items-center justify-between gap-3 text-sm tabular-nums text-zinc-300">
                <span>Page {safePage} of {pageCount} · {filteredProjects.length} projects</span>
                <div className="flex gap-2">
                  <button type="button" disabled={safePage === 1} onClick={() => updatePage(safePage - 1)} className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-carbon-600 bg-carbon-900 px-3 hover:bg-carbon-800 disabled:opacity-40"><ChevronLeft size={16} aria-hidden="true" className="shrink-0" /> Previous</button>
                  <button type="button" disabled={safePage === pageCount} onClick={() => updatePage(safePage + 1)} className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-carbon-600 bg-carbon-900 px-3 hover:bg-carbon-800 disabled:opacity-40"><ChevronRight size={16} aria-hidden="true" className="shrink-0" /> Next</button>
                </div>
              </nav>
            )}
          </div>
        ) : (
          <div data-tour="projects-list" className="space-y-4 rounded-lg border border-dashed border-carbon-600 bg-carbon-850 p-6 text-center">
            <h2 className="font-semibold text-zinc-100">No projects yet</h2>
            <p className="mx-auto max-w-md text-sm text-zinc-400">
              Create a project to upload Python target modules, datasets, and LLM evaluation runs.
            </p>
            <div>
              <button
                type="button"
                data-tour="projects-create"
                onClick={() => openCreateModal()}
                className="inline-flex min-h-10 items-center gap-2 rounded-lg bg-zinc-100 px-4 text-sm font-medium text-zinc-950 hover:bg-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]"
              >
                <Plus size={16} aria-hidden="true" className="shrink-0" />
                Create your first project
              </button>
            </div>
          </div>
        )
      )}

      {createModalOpen && <ProjectCreateModal
        duplicate={duplicate}
        onClose={() => setCreateModalOpen(false)}
        onCreate={handleCreateProject}
        isCreating={isCreating}
        error={createError}
      />}
    </section>
  )
}

export default ProjectsPage
