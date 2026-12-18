import { Link } from 'react-router-dom'
import { formatDate } from '../../lib/format-date'
import { ListSkeleton } from '../../components/common/ListSkeleton'
import { FileCheck } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { AuthApiError, withSessionRefresh } from '../../services/api'

function filenameKey(projectId, id) {
  return `test-quality-lab:input:${projectId}:${id}`
}

export function storedFilename(projectId, id) {
  try {
    return localStorage.getItem(filenameKey(projectId, id))
  } catch {
    return null
  }
}

export function useUploadedFiles(listFiles, session, projectId, onExpire, onRefresh) {
  const [files, setFiles] = useState([])
  const [listError, setListError] = useState('')
  const [loadingFiles, setLoadingFiles] = useState(true)
  const [attempt, setAttempt] = useState(0)
  const hasSession = Boolean(session?.accessToken)
  const sessionRef = useRef(session)
  const onExpireRef = useRef(onExpire)
  const onRefreshRef = useRef(onRefresh)

  useEffect(() => {
    sessionRef.current = session
    onExpireRef.current = onExpire
    onRefreshRef.current = onRefresh
  })

  useEffect(() => {
    if (!hasSession) {
      setLoadingFiles(false)
      return
    }
    const controller = new AbortController()
    const initialSession = sessionRef.current
    let attemptedSession = initialSession
    const refreshHandler = onRefreshRef.current
    const refreshSession = refreshHandler && (async (staleSession) => {
      const refreshed = await refreshHandler(staleSession)
      if (refreshed?.accessToken) attemptedSession = refreshed
      return refreshed
    })
    withSessionRefresh(initialSession, refreshSession, (token) => listFiles(token, projectId, controller.signal))
      .then((result) => {
        if (controller.signal.aborted) return
        const listed = result.map((file) => ({ ...file, filename: file.filename || storedFilename(projectId, file.id) }))
        setFiles((current) => {
          const knownIds = new Set(current.map(({ id }) => id))
          return [...current, ...listed.filter(({ id }) => !knownIds.has(id))]
        })
      })
      .catch((error) => {
        if (controller.signal.aborted) return
        if (error instanceof AuthApiError && error.status === 401) onExpireRef.current?.(attemptedSession)
        else setListError(error.message)
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingFiles(false)
      })
    return () => controller.abort()
  }, [listFiles, projectId, attempt, hasSession])

  return {
    files, listError, loadingFiles,
    addFile: (file) => {
      if (file.filename) {
        try {
          localStorage.setItem(filenameKey(projectId, file.id), file.filename)
        } catch {
          // The live list still shows the filename.
        }
      }
      setFiles((current) => {
        const previous = current.find((item) => item.id === file.id)
        const merged = {
          ...previous,
          ...file,
          filename: file.filename || previous?.filename || storedFilename(projectId, file.id),
        }
        return [merged, ...current.filter(({ id }) => id !== file.id)]
      })
    },
    retry: () => {
      setListError('')
      setLoadingFiles(true)
      setAttempt((current) => current + 1)
    },
  }
}

export function UploadedFiles({ projectId, registry, onOpen, activeId, busy, fallbackName }) {
  const { files, loadingFiles, listError, retry } = registry
  return (
    <section aria-label="Uploaded files" data-tour="sources-files" className="min-w-0 rounded-lg border border-carbon-700 bg-carbon-850">
      <h2 className="flex items-center gap-2.5 border-b border-carbon-700 px-4 py-3.5 text-base font-semibold text-zinc-100 sm:px-5">
        <FileCheck size={16} aria-hidden="true" className="text-zinc-400" /> Uploaded files
      </h2>
      {loadingFiles && <ListSkeleton label="Loading files…" rows={3} />}
      {listError && (
        <div className="space-y-2 px-4 py-3 text-sm">
          <p role="alert" className="text-red-300">{listError}</p>
          <button type="button" onClick={retry} className="text-zinc-200 underline hover:text-white">Retry</button>
        </div>
      )}
      {!files.length && !loadingFiles && !listError && <p className="p-4 text-sm text-zinc-400">No files saved in this project yet.</p>}
      <ul className="max-h-96 divide-y divide-carbon-700 overflow-y-auto">
        {files.map((file) => (
          <li key={file.id} className="space-y-1 pb-2">
            <button type="button" disabled={busy} onClick={() => onOpen(file)} aria-current={activeId === file.id ? 'true' : undefined}
              className="flex min-h-10 w-full items-center justify-between gap-3 px-4 py-2 text-left text-zinc-200 hover:bg-carbon-800 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[#e4e4e7] disabled:opacity-50 aria-[current=true]:bg-carbon-800 aria-[current=true]:text-zinc-100">
              <span className="min-w-0 break-all font-mono text-xs sm:text-sm">{file.filename || `${fallbackName} ${file.id.slice(0, 8)}`}</span>
              <span className="shrink-0 font-mono text-xs tabular-nums text-zinc-400">Rev. {file.current_revision}</span>
            </button>
            <div className="flex flex-wrap justify-between gap-x-3 gap-y-1 px-4 text-xs">
              {file.updated_at && <time className="font-mono tabular-nums text-zinc-400" dateTime={file.updated_at}>{formatDate(file.updated_at)}</time>}
              {projectId && <Link className="ml-auto text-zinc-200 underline decoration-carbon-600 underline-offset-4 hover:text-white" to={`/projects/${encodeURIComponent(projectId)}/experiments/new?${new URLSearchParams({ source: file.id })}`}>Use in experiment</Link>}
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}
