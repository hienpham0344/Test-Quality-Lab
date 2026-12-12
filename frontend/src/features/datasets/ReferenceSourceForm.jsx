import { useEffect, useRef, useState } from 'react'
import { Loader2, RotateCcw } from 'lucide-react'
import { ApiError, linkDatasetReference, listPythonSources, withSessionRefresh } from '../../services/api'
import { storedFilename } from '../sources/UploadedFiles'
import { describeDatasetError } from './dataset-errors'

/** The API has no source name, so the filename saved in this browser at upload time is used when known. */
export function sourceName(projectId, source) {
  return source.filename || storedFilename(projectId, source.id) || `Source ${String(source.id).slice(0, 8)}`
}

export function sourceOptionLabel(projectId, source) {
  return `${sourceName(projectId, source)} · latest revision ${source.current_revision}`
}

function usePythonSources(session, projectId, onExpire, onRefresh) {
  const [state, setState] = useState({ status: 'loading', sources: [], error: null })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let attemptedSession = session
    const refreshSession = onRefresh && (async (staleSession) => {
      const refreshed = await onRefresh(staleSession)
      if (refreshed?.accessToken) attemptedSession = refreshed
      return refreshed
    })
    setState({ status: 'loading', sources: [], error: null })
    withSessionRefresh(session, refreshSession, (token) => listPythonSources(token, projectId, controller.signal))
      .then((data) => {
        if (controller.signal.aborted) return
        setState({ status: 'success', sources: Array.isArray(data) ? data : [], error: null })
      })
      .catch((error) => {
        if (controller.signal.aborted) return
        if (error instanceof ApiError && error.status === 401) {
          onExpire?.(attemptedSession)
          return
        }
        setState({ status: 'error', sources: [], error: describeDatasetError(error).message })
      })
    return () => controller.abort()
  }, [session, projectId, onExpire, onRefresh, attempt])

  return { ...state, retry: () => setAttempt((value) => value + 1) }
}

/**
 * FR-CSV-004 reference link: choose one of the project's Python sources (shown by name and revision)
 * instead of typing its UUID. The request still sends `source_id` (UUID) and `revision`.
 */
export function ReferenceSourceForm({ dataset, projectId, session, onExpire, onRefresh, onLinked }) {
  const sources = usePythonSources(session, projectId, onExpire, onRefresh)
  const [sourceId, setSourceId] = useState(dataset.reference_source_id || '')
  const [revision, setRevision] = useState(dataset.reference_revision || '')
  const [linking, setLinking] = useState(false)
  const [error, setError] = useState(null)
  const [success, setSuccess] = useState(null)
  const linkingRef = useRef(false)

  const selected = sources.sources.find((source) => source.id === sourceId) ?? null
  const revisions = selected ? Array.from({ length: selected.current_revision }, (_, index) => selected.current_revision - index) : []

  function handleSourceChange(value) {
    setSourceId(value)
    const next = sources.sources.find((source) => source.id === value)
    setRevision(next ? next.current_revision : '')
    setError(null)
    setSuccess(null)
  }

  async function handleSubmit(event) {
    event.preventDefault()
    if (!selected || !revision || linking || linkingRef.current) return
    linkingRef.current = true
    setLinking(true)
    setError(null)
    setSuccess(null)
    let attemptedSession = session
    const refreshSession = onRefresh && (async (staleSession) => {
      const refreshed = await onRefresh(staleSession)
      if (refreshed?.accessToken) attemptedSession = refreshed
      return refreshed
    })
    try {
      const updated = await withSessionRefresh(session, refreshSession, (token) =>
        linkDatasetReference(token, projectId, dataset.dataset_id, selected.id, Number(revision)),
      )
      onLinked?.(updated)
      setSuccess(`Linked ${sourceName(projectId, selected)} revision ${revision}. Rows were checked again; dataset revision ${updated.revision} was created.`)
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onExpire?.(attemptedSession)
        return
      }
      setError(err instanceof ApiError && err.status === 404
        ? 'This Python source revision was not found, or you no longer have access to it.'
        : describeDatasetError(err).message)
    } finally {
      linkingRef.current = false
      setLinking(false)
    }
  }

  return (
    <form onSubmit={handleSubmit} aria-labelledby="reference-form-title" className="rounded-xl border border-indigo-900/50 bg-indigo-950/20 p-4 space-y-3">
      <h3 id="reference-form-title" className="text-sm font-semibold text-white">Link Python Reference Source</h3>
      <p className="text-xs text-slate-300">
        Pick one of this project&apos;s Python sources. Rows marked <code className="text-amber-300 font-mono">preview_only</code> are
        checked statically against its functions. Nothing is run.
      </p>

      {error && <p role="alert" className="text-xs text-rose-300 bg-rose-950/50 border border-rose-800 p-2 rounded">{error}</p>}
      {success && <p role="status" className="text-xs text-emerald-300 bg-emerald-950/50 border border-emerald-800 p-2 rounded">{success}</p>}

      {sources.status === 'loading' && (
        <p role="status" className="flex items-center gap-2 text-xs text-slate-400">
          <Loader2 size={12} className="animate-spin" aria-hidden="true" /> Loading Python sources…
        </p>
      )}

      {sources.status === 'error' && (
        <div role="alert" className="flex items-center justify-between gap-2 text-xs text-rose-300 bg-rose-950/50 border border-rose-800 p-2 rounded">
          <span>Could not load Python sources. {sources.error}</span>
          <button type="button" onClick={sources.retry} className="inline-flex items-center gap-1 rounded border border-rose-700 px-2 py-0.5">
            <RotateCcw size={12} aria-hidden="true" /> Retry
          </button>
        </div>
      )}

      {sources.status === 'success' && sources.sources.length === 0 && (
        <p className="text-xs text-slate-400">
          This project has no Python sources yet. Upload one on the Python source page first.
        </p>
      )}

      {sources.status === 'success' && sources.sources.length > 0 && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="sm:col-span-2 space-y-1">
              <label htmlFor="reference-source-select" className="text-xs font-medium text-slate-300">Python source</label>
              <select
                id="reference-source-select"
                required
                value={sourceId}
                onChange={(event) => handleSourceChange(event.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 focus:outline-none focus:border-indigo-500"
              >
                <option value="">Choose a source…</option>
                {sources.sources.map((source) => (
                  <option key={source.id} value={source.id}>{sourceOptionLabel(projectId, source)}</option>
                ))}
              </select>
            </div>
            <div className="space-y-1">
              <label htmlFor="reference-revision-select" className="text-xs font-medium text-slate-300">Revision</label>
              <select
                id="reference-revision-select"
                required
                disabled={!selected}
                value={revision}
                onChange={(event) => setRevision(event.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 focus:outline-none focus:border-indigo-500 disabled:opacity-50"
              >
                {!selected && <option value="">—</option>}
                {revisions.map((value) => (
                  <option key={value} value={value}>Revision {value}{value === selected.current_revision ? ' (latest)' : ''}</option>
                ))}
              </select>
            </div>
          </div>
          <div className="flex justify-end">
            <button
              type="submit"
              disabled={linking || !selected || !revision}
              className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {linking ? 'Linking and checking rows…' : 'Link reference & check rows'}
            </button>
          </div>
        </>
      )}
    </form>
  )
}
