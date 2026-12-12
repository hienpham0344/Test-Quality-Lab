import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ShieldCheck, ShieldX } from 'lucide-react'
import { listAllProjects, verifyProjectIntegrity } from '../../services/api'
import { auditErrorMessage } from './audit-errors'

const inputClass = 'min-h-11 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 text-sm text-slate-100 focus-visible:outline-2 focus-visible:outline-indigo-300'
const buttonClass = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 text-sm font-medium text-white hover:bg-indigo-500 focus-visible:outline-2 focus-visible:outline-indigo-300 disabled:opacity-50'

function IntegrityResult({ result }) {
  const Icon = result.ok ? ShieldCheck : ShieldX
  return (
    <div data-testid="integrity-result" className={`space-y-2 rounded-lg border p-4 text-sm ${result.ok ? 'border-emerald-800/70 bg-emerald-950/30 text-emerald-100' : 'border-rose-800/70 bg-rose-950/30 text-rose-100'}`}>
      <p className="flex items-center gap-2 font-medium">
        <Icon size={17} aria-hidden="true" />
        {result.ok ? 'Integrity verified: all SHA-256 digests match.' : `Integrity check found ${result.violations.length} problem${result.violations.length === 1 ? '' : 's'}.`}
      </p>
      <p className="text-xs opacity-80">{result.checked_records} records and {result.checked_artifacts} artifacts checked.</p>
      {result.violations.length > 0 && (
        <ul className="space-y-1 text-xs">
          {result.violations.map((violation, index) => (
            <li key={`${violation.entity}-${violation.id}-${index}`} className="[overflow-wrap:anywhere]">
              <span className="font-medium">{String(violation.entity ?? 'record')}</span>
              {' · '}{String(violation.kind ?? 'problem')}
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
    <section aria-labelledby="integrity-title" className="space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-4 sm:p-5">
      <div>
        <h2 id="integrity-title" className="text-sm font-semibold text-white">Verify project integrity</h2>
        <p className="mt-1 text-xs text-slate-400">Recomputes the SHA-256 digests of sources, datasets, prompts, snapshots and artifacts. Read-only.</p>
      </div>
      <form onSubmit={verify} className="flex flex-wrap items-end gap-3">
        <div className="min-w-60 flex-1 space-y-1">
          <label htmlFor="integrity-project" className="text-xs font-medium text-slate-300">Project</label>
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
      {projects.isError && <p role="alert" className="text-xs text-rose-300">{auditErrorMessage(projects.error, 'projects')}</p>}
      <div aria-live="polite">
        {state.status === 'running' && <p role="status" className="text-xs text-slate-400">Verifying integrity…</p>}
        {state.status === 'error' && <p role="alert" className="text-sm text-rose-300">{state.message}</p>}
        {state.status === 'done' && <IntegrityResult result={state.result} />}
      </div>
    </section>
  )
}
