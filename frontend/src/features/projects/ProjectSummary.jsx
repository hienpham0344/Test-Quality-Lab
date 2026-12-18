import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { AuthApiError, listDatasets, listProjectExperiments, listPythonSources, withSessionRefresh } from '../../services/api'

export function ProjectSummary({ project, session, onRefresh, onExpire }) {
  const id = project.id
  const path = `/projects/${encodeURIComponent(id)}`
  const summary = useQuery({
    queryKey: ['private', 'project-summary', id],
    queryFn: async ({ signal }) => {
      let attemptedSession = session
      const refreshSession = onRefresh && (async (staleSession) => {
        const refreshed = await onRefresh(staleSession)
        if (refreshed?.accessToken) attemptedSession = refreshed
        return refreshed
      })
      const auth = (request) => withSessionRefresh(session, refreshSession, request)
      const results = await Promise.allSettled([
        auth((token) => listPythonSources(token, id, signal)),
        auth((token) => listDatasets(token, id, signal)),
        auth((token) => listProjectExperiments(token, id, { order: 'desc', limit: 1 }, signal)),
      ])
      if (results.some((item) => item.status === 'rejected' && item.reason instanceof AuthApiError && item.reason.status === 401)) {
        onExpire?.(attemptedSession)
      }
      return results
    },
    retry: false,
    gcTime: 0,
  })
  const [sources, datasets, experiments] = summary.data ?? []
  const first = experiments?.value?.items[0]
  const rows = [
    ['Python sources', Array.isArray(sources?.value) ? sources.value.length : '—', '/sources/new'],
    ['Datasets', Array.isArray(datasets?.value) ? datasets.value.length : '—', '/datasets'],
    ['Latest experiment', first?.name ?? (experiments?.status === 'fulfilled' ? 'None yet' : '—'), '/experiments'],
  ]
  return (
    <section data-tour="project-summary" className="min-w-0 rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5">
      <h2 className="font-semibold text-zinc-100">Project summary</h2>
      <dl className="mt-3 divide-y divide-carbon-700">
        {rows.map(([label, value, route]) => (
          <div key={label} className="flex flex-wrap items-baseline justify-between gap-3 py-2.5 text-sm">
            <dt className="text-zinc-300"><Link className="hover:text-zinc-100 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]" to={path + route}>{label}</Link></dt>
            <dd className="min-w-0 break-words font-mono tabular-nums text-zinc-100">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
