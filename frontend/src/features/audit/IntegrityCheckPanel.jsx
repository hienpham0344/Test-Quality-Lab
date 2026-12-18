import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ShieldCheck, ShieldX } from 'lucide-react'
import { listAllProjects, verifyProjectIntegrity } from '../../services/api'
import { auditErrorMessage } from './audit-errors'

const inputClass = 'min-h-9 w-full rounded-md border border-carbon-600 bg-carbon-950 px-3 text-xs text-zinc-100 focus:border-zinc-400 focus:outline-none'
const buttonClass = 'inline-flex min-h-9 items-center justify-center gap-2 rounded-md bg-zinc-100 px-3.5 text-xs font-medium text-zinc-950 hover:bg-white focus-visible:outline-2 focus-visible:outline-[#e4e4e7] disabled:opacity-50 cursor-pointer'

function IntegrityResult({ result }) {
  const Icon = result.ok ? ShieldCheck : ShieldX
  return (
    <div data-testid="integrity-result" className={`space-y-2 rounded-lg border p-4 text-xs tabular-nums ${
      result.ok
        ? 'border-emerald-800 bg-emerald-950/30 text-emerald-100'
        : 'border-red-800 bg-red-950/30 text-red-100'
    }`}>
      <p className="flex items-center gap-2 text-sm font-medium">
        <Icon size={17} aria-hidden="true" />
        {result.ok ? 'Integrity verified: all SHA-256 digests match.' : `Integrity check found ${result.violations.length} problem${result.violations.length === 1 ? '' : 's'}.`}
      </p>
      <p className="font-mono text-xs opacity-80 tabular-nums">{result.checked_records} records and {result.checked_artifacts} artifacts checked.</p>
      {result.violations.length > 0 && (
        <ul className="space-y-1 text-xs">
          {result.violations.map((violation, index) => (
            <li key={`${violation.entity}-${violation.id}-${index}`} className="[overflow-wrap:anywhere]">
              <span className="font-mono font-medium">{String(violation.entity ?? 'record')}</span>
              {' · '}<span className="font-mono">{String(violation.kind ?? 'problem')}</span>
              {violation.id && <> · <span className="font-mono">{String(violation.id)}</span></>}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** NFR-DAT: recompute the SHA-256 digests of one owned project's records and artifacts. */
export function IntegrityCheckPanel({ requestAuthed, enabled = true, expired = false }) {
  const [projectId, setProjectId] = useState('')
  const [state, setState] = useState({ status: 'idle' })
  const projects = useQuery({
    queryKey: ['private', 'audit', 'projects'],
    queryFn: ({ signal }) => requestAuthed((token) => listAllProjects(token, {}, signal), signal),
    enabled,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  })

  async function verify(event) {
    event.preventDefault()
    if (!projectId || state.status === 'running') return
    setState({ status: 'running' })
    try {
      const result = await requestAuthed((token) => verifyProjectIntegrity(token, projectId))
      setState({ status: 'done', result })
    } catch (error) {
      setState({ status: 'error', message: auditErrorMessage(error, 'integrity') })
    }
  }

  return (
    <section aria-labelledby="integrity-title" className="space-y-3 rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5">
      <div>
        <h2 id="integrity-title" className="text-sm font-semibold text-zinc-100">Verify project integrity</h2>
        <p className="mt-1 text-xs text-zinc-400">Recomputes the SHA-256 digests of sources, datasets, prompts, snapshots and artifacts. Read-only.</p>
      </div>
      <form onSubmit={verify} className="flex flex-wrap items-end gap-3">
        <div className="min-w-60 flex-1 space-y-1">
          <label htmlFor="integrity-project" className="text-xs font-medium text-zinc-400">Project</label>
          <select id="integrity-project" value={projectId} onChange={(event) => { setProjectId(event.target.value); setState({ status: 'idle' }) }}
            disabled={!projects.isSuccess} className={inputClass}>
            <option value="">{projects.isPending ? 'Loading projects…' : 'Select a project'}</option>
            {(projects.data ?? []).map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
          </select>
        </div>
        <button type="submit" disabled={!projectId || state.status === 'running'} className={buttonClass}>
          {state.status === 'running' ? 'Verifying…' : 'Verify integrity'}
        </button>
      </form>
      {projects.isError && <p role="alert" className="text-xs text-red-300">{auditErrorMessage(projects.error, 'projects')}</p>}
      <div aria-live="polite">
        {state.status === 'running' && <p role="status" className="text-xs text-zinc-400">Verifying integrity…</p>}
        {state.status === 'error' && <p role="alert" className="text-xs text-red-300">{state.message}</p>}
        {state.status === 'done' && <IntegrityResult result={state.result} />}
      </div>
    </section>
  )
}
