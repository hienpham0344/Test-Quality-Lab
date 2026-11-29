import { Link, useOutletContext } from 'react-router-dom'
import { useProject } from '../../features/projects/queries'

const crumbLink = 'rounded hover:text-white hover:underline focus-visible:outline-2 focus-visible:outline-indigo-300'

function ProjectName({ auth, projectId }) {
  const project = useProject(auth, projectId)
  return project.data?.name || 'Project'
}

export function ProjectPageHeader({ projectId, title, description, actions, projectName }) {
  const auth = useOutletContext()

  return (
    <header className="space-y-3">
      <nav aria-label="Breadcrumb" className="text-sm text-slate-400">
        <ol className="flex flex-wrap items-center gap-x-2 gap-y-1 [overflow-wrap:anywhere]">
          <li><Link to="/projects" className={crumbLink}>Projects</Link></li>
          <li aria-hidden="true">/</li>
          <li className="min-w-0">
            <Link to={`/projects/${encodeURIComponent(projectId)}`} className={crumbLink}>
              {projectName || (auth?.session ? <ProjectName auth={auth} projectId={projectId} /> : 'Project')}
            </Link>
          </li>
          <li aria-hidden="true">/</li>
          <li aria-current="page" className="text-slate-200">{title}</li>
        </ol>
      </nav>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight text-white">{title}</h1>
          {description && <p className="mt-1 text-sm text-slate-400 [overflow-wrap:anywhere]">{description}</p>}
        </div>
        {actions}
      </div>
    </header>
  )
}
