import { ArrowRight, Clock3, FlaskConical, MoreVertical } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge } from '../common'
import { formatDate } from '../../lib/format-date'

const projectPath = (id) => '/projects/' + encodeURIComponent(id)
const focus = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]'
const menuItem = 'block w-full rounded-md px-3 py-2 text-left text-sm text-zinc-200 hover:bg-carbon-800 ' + focus

function ProjectActions({ project, onDuplicate }) {
  const [expanded, setExpanded] = useState(false)
  const [copyStatus, setCopyStatus] = useState('')
  const container = useRef(null)
  const trigger = useRef(null)

  useEffect(() => {
    if (!expanded) return
    function dismiss(event) {
      if (!container.current?.contains(event.target)) setExpanded(false)
    }
    document.addEventListener('pointerdown', dismiss)
    document.addEventListener('focusin', dismiss)
    return () => {
      document.removeEventListener('pointerdown', dismiss)
      document.removeEventListener('focusin', dismiss)
    }
  }, [expanded])

  return (
    <div ref={container} className="relative shrink-0" onKeyDown={(event) => {
      if (expanded && event.key === 'Escape') {
        setExpanded(false)
        trigger.current?.focus()
      }
    }}>
      <button ref={trigger} type="button" aria-label={`Actions for ${project.name}`} aria-expanded={expanded}
        onClick={() => { setCopyStatus(''); setExpanded(!expanded) }}
        className={`grid size-9 place-items-center rounded-md text-zinc-300 hover:bg-carbon-800 aria-expanded:bg-carbon-800 ${focus}`}>
        <MoreVertical size={16} aria-hidden="true" />
      </button>
      {expanded && (
        <div className="absolute right-0 top-full z-10 mt-1 w-48 space-y-1 rounded-lg border border-carbon-700 bg-carbon-850 p-1.5 shadow-xl">
          <Link className={menuItem} to={projectPath(project.id)}>Edit settings</Link>
          <Link className={menuItem} to={projectPath(project.id) + '/sources/new'}>Open source</Link>
          <button className={menuItem} type="button" onClick={() => {
            setExpanded(false)
            onDuplicate(project)
          }}>Duplicate</button>
          <button className={menuItem} type="button" onClick={async () => {
            try {
              await navigator.clipboard.writeText(project.id)
              setCopyStatus('ID copied')
            } catch {
              setCopyStatus('Could not copy ID')
            }
          }}>Copy ID</button>
          {copyStatus && <p role="status" className="px-3 py-1 font-mono text-xs text-zinc-300">{copyStatus}</p>}
        </div>
      )}
    </div>
  )
}

function ProjectDescription({ project }) {
  return project.description?.trim() ? (
    <p className="line-clamp-2 break-words text-sm leading-5 text-zinc-300">{project.description}</p>
  ) : (
    <Link to={projectPath(project.id) + '?edit=description'}
      className={`inline-flex min-h-9 items-center rounded-md text-sm font-medium text-zinc-200 underline decoration-carbon-600 underline-offset-4 hover:text-white ${focus}`}>
      + Add description
    </Link>
  )
}

function ProjectLinks({ project, compact = false }) {
  const path = projectPath(project.id)
  const padding = compact ? 'px-2.5 whitespace-nowrap' : 'px-3.5'
  return (
    <div className={compact ? 'flex flex-col items-start gap-2 sm:flex-row' : 'flex flex-wrap items-center gap-2'}>
      <Link to={path} className={`inline-flex min-h-9 items-center justify-center gap-2 rounded-lg bg-zinc-100 text-sm font-medium text-zinc-950 hover:bg-white ${padding} ${focus}`}>
        Open project {!compact && <ArrowRight size={15} aria-hidden="true" />}
      </Link>
    </div>
  )
}

function ExperimentCount({ count }) {
  return <span className={Number.isInteger(count) && count >= 0 ? 'font-mono tabular-nums text-zinc-100' : 'text-zinc-400'}>{Number.isInteger(count) && count >= 0 ? count : 'No run data'}</span>
}

export function ProjectCard({ project, onDuplicate }) {
  return (
    <li className="flex min-w-0 flex-col rounded-lg border border-carbon-700 bg-carbon-850 transition-colors hover:border-carbon-600">
      <div className="flex-1 space-y-3.5 p-4 sm:p-5">
        <div className="flex min-w-0 items-start gap-3">
          <div className="grid size-9 shrink-0 place-items-center rounded-md border border-carbon-600 bg-carbon-800 text-zinc-300">
            <FlaskConical size={18} strokeWidth={1.75} aria-hidden="true" />
          </div>
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <h2 className="min-w-0 break-words text-base font-semibold text-zinc-100">{project.name}</h2>
              <Badge variant="neutral" className="font-mono">v{project.current_revision}</Badge>
            </div>
          </div>
          <ProjectActions project={project} onDuplicate={onDuplicate} />
        </div>
        <div className="min-h-10"><ProjectDescription project={project} /></div>
        <dl className="grid grid-cols-2 gap-3 rounded-lg border border-carbon-700 bg-carbon-900 px-3 py-2.5 text-sm">
          <div>
            <dt className="text-xs text-zinc-400">Experiments</dt>
            <dd className="mt-1 font-medium"><ExperimentCount count={project.experiment_count} /></dd>
          </div>
          {project.created_at && (
            <div>
              <dt className="text-xs text-zinc-400">Created</dt>
              <dd className="mt-1 font-mono text-xs tabular-nums text-zinc-200"><time dateTime={project.created_at}>{formatDate(project.created_at)}</time></dd>
            </div>
          )}
        </dl>
      </div>

      <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-carbon-700 px-4 py-3 sm:px-5">
        {project.updated_at && (
          <time dateTime={project.updated_at} className="inline-flex items-center gap-1.5 font-mono text-xs tabular-nums text-zinc-400">
            <Clock3 size={13} aria-hidden="true" /> Updated {formatDate(project.updated_at)}
          </time>
        )}
        <ProjectLinks project={project} />
      </footer>
    </li>
  )
}

export function ProjectTable({ projects, onDuplicate }) {
  return (
    <table className="w-full table-fixed rounded-lg border border-carbon-700 bg-carbon-850 text-left text-sm">
      <caption className="sr-only">Projects</caption>
      <thead className="border-b border-carbon-700 bg-carbon-900 text-xs font-medium text-zinc-300">
        <tr>
          <th scope="col" className="w-auto p-3 sm:px-4">Project</th>
          <th scope="col" className="hidden w-28 p-3 sm:table-cell">Experiments</th>
          <th scope="col" className="hidden w-36 p-3 lg:table-cell">Updated</th>
          <th scope="col" className="w-40 px-2 py-3 sm:w-44 sm:px-3">Actions</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-carbon-700">
        {projects.map((project) => (
          <tr key={project.id} className="hover:bg-carbon-800/60">
            <th scope="row" className="p-3 align-top font-normal sm:px-4">
              <div className="flex flex-wrap items-center gap-2">
                <span className="break-words font-semibold text-zinc-100">{project.name}</span>
                <Badge variant="neutral" className="font-mono">v{project.current_revision}</Badge>
              </div>
              <div className="mt-1"><ProjectDescription project={project} /></div>
              <div className="mt-2 text-xs sm:hidden"><ExperimentCount count={project.experiment_count} />{Number.isInteger(project.experiment_count) && project.experiment_count >= 0 ? ' experiments' : ''}</div>
            </th>
            <td className="hidden p-3 align-top sm:table-cell"><ExperimentCount count={project.experiment_count} /></td>
            <td className="hidden p-3 align-top font-mono text-xs tabular-nums text-zinc-300 lg:table-cell">
              {project.updated_at ? <time dateTime={project.updated_at}>{formatDate(project.updated_at)}</time> : '—'}
            </td>
            <td className="px-2 py-3 align-top sm:px-3">
              <div className="flex items-start justify-between gap-2">
                <ProjectLinks compact project={project} />
                <ProjectActions project={project} onDuplicate={onDuplicate} />
              </div>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export default ProjectCard
