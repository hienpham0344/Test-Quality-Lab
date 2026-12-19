import { FileCheck, FileCode, FileUp, GitCommitHorizontal } from 'lucide-react'
import { useRef, useState } from 'react'
import { useParams } from 'react-router-dom'
import { Badge } from '../../components/common'
import { ProjectPageHeader } from '../../components/projects/ProjectPageHeader'
import { PythonEditor } from '../../components/sources/PythonEditor'
import {
  AuthApiError,
  createPythonSource,
  createSourceVersion,
  getPythonSource,
  getSourceVersion,
  listPythonSources,
  listSourceVersions,
  uploadPythonSource,
  withSessionRefresh,
} from '../../services/api'
import { UploadedFiles, useUploadedFiles } from './UploadedFiles'

const MAX_BYTES = 1024 * 1024
const MAX_TARGET_FUNCTIONS = 500
const formatSize = (size) => size >= 1024 * 1024
  ? `${(size / (1024 * 1024)).toFixed(2)} MiB`
  : `${(size / 1024).toFixed(1)} KiB`
const editorPanel = 'min-w-0 rounded-lg border border-carbon-700 bg-carbon-850'
const action = 'inline-flex min-h-10 items-center gap-2 rounded-lg px-3.5 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7] disabled:opacity-50'

function normalizeRevisions(list, fallbackRevision, fallbackMeta = {}) {
  const entries = Array.isArray(list) ? list.filter((entry) => Number.isInteger(entry?.revision)) : []
  const byRev = new Map(entries.map((entry) => [entry.revision, entry]))
  if (Number.isInteger(fallbackRevision) && !byRev.has(fallbackRevision)) {
    byRev.set(fallbackRevision, { revision: fallbackRevision, ...fallbackMeta })
  }
  return [...byRev.values()].sort((a, b) => b.revision - a.revision)
}

function PythonUploadPanel({ session, onExpire, onRefresh, projectId }) {
  const [draft, setDraft] = useState('')
  const [queue, setQueue] = useState([])
  const [active, setActive] = useState(null)
  const [opened, setOpened] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [savedSources, setSavedSources] = useState([])
  const nextFileId = useRef(0)
  const submittingRef = useRef(false)
  const registry = useUploadedFiles(listPythonSources, session, projectId, onExpire, onRefresh)
  const item = queue.find(({ id }) => id === active)
  const code = opened?.code ?? item?.code ?? draft
  const bytes = !opened && item?.file ? item.file.size : new TextEncoder().encode(code).length
  const isHistoricalRevision = Boolean(opened && opened.selectedRevision !== opened.latestRevision)
  const isRevisionChanged = Boolean(opened && !isHistoricalRevision && opened.code !== opened.originalCode)

  const errorLine = Number((item?.error || error).match(/(?:at )?line (\d+)/i)?.[1]) || undefined
  const displayedFunctions = opened ? [opened] : savedSources

  function selectDraft(id) {
    setActive(id)
    setOpened(null)
    setError('')
    setNotice('')
  }

  function updateCode(value) {
    if (opened) {
      if (isHistoricalRevision) return
      setOpened((current) => current ? { ...current, code: value } : current)
    } else if (item) {
      setQueue((current) => current.map((entry) => entry.id === item.id ? { ...entry, file: null, code: value, error: '' } : entry))
    } else {
      setDraft(value)
    }
    setError('')
    setNotice('')
  }

  function handleFiles(event) {
    const files = Array.from(event.target.files)
    event.target.value = ''
    void queueFiles(files)
  }

  async function queueFiles(files) {
    if (!files.length || busy) return
    setBusy('Reading files…')
    setNotice('')
    const entries = []
    const errors = []
    for (const file of files) {
      try {
        if (!file.name.toLowerCase().endsWith('.py')) throw new Error('Choose a .py file')
        if (file.size > MAX_BYTES) throw new Error('Exceeds 1 MiB')
        entries.push({ id: ++nextFileId.current, name: file.name, file, code: await file.text(), error: '' })
      } catch (err) {
        errors.push(`${file.name}: ${err.message}`)
      }
    }
    if (entries.length) {
      setQueue((current) => [...current, ...entries])
      selectDraft(entries[0].id)
    }
    setError(errors.join(' · '))
    setBusy('')
  }

  async function handleSaveRevision() {
    if (!opened || isHistoricalRevision || !isRevisionChanged || !bytes || bytes > MAX_BYTES) return
    submittingRef.current = true
    setBusy('Saving revision…')
    setError('')
    setNotice('')
    let attemptedSession = session
    const refreshSession = onRefresh && (async (staleSession) => {
      const refreshed = await onRefresh(staleSession)
      if (refreshed?.accessToken) attemptedSession = refreshed
      return refreshed
    })
    try {
      if (!opened.code.trim()) throw new Error('Python source is empty.')
      const created = await withSessionRefresh(session, refreshSession, (token) =>
        createSourceVersion(token, projectId, opened.id, opened.code)
      )
      const nextRev = created.revision ?? (opened.latestRevision + 1)
      const updatedFile = {
        id: opened.id,
        filename: opened.filename,
        current_revision: nextRev,
        updated_at: created.created_at,
        functions: created.functions,
      }
      registry.addFile(updatedFile)
      setOpened((current) => {
        if (!current || current.id !== opened.id) return current
        const nextVersions = normalizeRevisions(
          [created, ...(current.versions ?? [])],
          nextRev,
          { sha256: created.sha256, created_at: created.created_at },
        )
        return {
          ...current,
          current_revision: nextRev,
          latestRevision: nextRev,
          selectedRevision: nextRev,
          originalCode: current.code,
          sha256: created.sha256 ?? current.sha256,
          functions: created.functions ?? current.functions,
          versions: nextVersions,
        }
      })
      setNotice(`Revision ${nextRev} saved.`)
    } catch (err) {
      if (err instanceof AuthApiError && err.status === 401) onExpire?.(attemptedSession)
      else setError(err.message)
    } finally {
      submittingRef.current = false
      setBusy('')
    }
  }

  async function handleSubmit(event) {
    event.preventDefault()
    if (busy || submittingRef.current) return
    if (opened) {
      await handleSaveRevision()
      return
    }
    if (!item && (!bytes || bytes > MAX_BYTES)) return
    submittingRef.current = true
    setBusy('Validating…')
    setError('')
    setNotice('')
    const batch = item ? queue : [{ id: null, code: draft }]
    const savedIds = new Set()
    const saved = []
    let firstFailed = null
    let batchSession = session
    try {
      for (const entry of batch) {
        let attemptedSession = batchSession
        const refreshSession = onRefresh && (async (staleSession) => {
          const refreshed = await onRefresh(staleSession)
          if (refreshed?.accessToken) {
            attemptedSession = refreshed
            batchSession = refreshed
          }
          return refreshed
        })
        try {
          if (!entry.code.trim()) throw new Error('Python source is empty.')
          if ((entry.file?.size ?? new TextEncoder().encode(entry.code).length) > MAX_BYTES) throw new Error('Source exceeds the 1 MiB limit.')
          const result = await withSessionRefresh(batchSession, refreshSession, (token) =>
            entry.file
              ? uploadPythonSource(token, projectId, entry.file)
              : createPythonSource(token, projectId, entry.code)
          )
          const file = { id: result.source_id, filename: entry.name, current_revision: result.revision, updated_at: result.created_at, functions: result.functions }
          registry.addFile(file)
          saved.push(file)
          savedIds.add(entry.id)
        } catch (err) {
          if (err instanceof AuthApiError && err.status === 401) {
            onExpire?.(attemptedSession)
            break
          }
          if (entry.id) {
            firstFailed ??= entry.id
            setQueue((current) => current.map((queued) => queued.id === entry.id ? { ...queued, error: err.message } : queued))
          } else setError(err.message)
        }
      }
    } finally {
      submittingRef.current = false
      setQueue((current) => current.filter(({ id }) => !savedIds.has(id)))
      if (item) setActive(firstFailed)
      if (savedIds.has(null)) setDraft('')
      if (saved.length) setSavedSources(saved)
      if (savedIds.size) setNotice(`${savedIds.size} ${savedIds.size === 1 ? 'source saved' : 'sources saved'}.`)
      setBusy('')
    }
  }

  async function openFile(file) {
    if (busy || submittingRef.current) return
    submittingRef.current = true
    setBusy('Loading source…')
    setError('')
    setNotice('')
    let activeSession = session
    let attemptedSession = session
    const refreshSession = onRefresh && (async (staleSession) => {
      const refreshed = await onRefresh(staleSession)
      if (refreshed?.accessToken) {
        attemptedSession = refreshed
        activeSession = refreshed
      }
      return refreshed
    })
    try {
      const result = await withSessionRefresh(activeSession, refreshSession, (token) =>
        getPythonSource(token, projectId, file)
      )
      let rawVersions = []
      try {
        rawVersions = await withSessionRefresh(activeSession, refreshSession, (token) =>
          listSourceVersions(token, projectId, file.id)
        )
      } catch (verErr) {
        if (verErr instanceof AuthApiError && verErr.status === 401) throw verErr
      }
      const latestRev = result.revision ?? file.current_revision
      const versions = normalizeRevisions(rawVersions, latestRev, {
        sha256: result.sha256,
        created_at: result.created_at,
      })
      setOpened({
        ...file,
        latestRevision: latestRev,
        selectedRevision: latestRev,
        originalCode: result.code ?? '',
        code: result.code ?? '',
        sha256: result.sha256,
        functions: result.functions ?? [],
        versions,
      })
    } catch (err) {
      if (err instanceof AuthApiError && err.status === 401) onExpire?.(attemptedSession)
      else setError(err.message)
    } finally {
      submittingRef.current = false
      setBusy('')
    }
  }

  async function selectRevision(revisionNumber) {
    if (!opened || busy || submittingRef.current || revisionNumber === opened.selectedRevision) return
    submittingRef.current = true
    setBusy(`Loading revision ${revisionNumber}…`)
    setError('')
    setNotice('')
    let attemptedSession = session
    const refreshSession = onRefresh && (async (staleSession) => {
      const refreshed = await onRefresh(staleSession)
      if (refreshed?.accessToken) attemptedSession = refreshed
      return refreshed
    })
    try {
      const result = await withSessionRefresh(session, refreshSession, (token) =>
        getSourceVersion(token, projectId, opened.id, revisionNumber)
      )
      setOpened((current) => {
        if (!current || current.id !== opened.id) return current
        const nextCode = result.code ?? ''
        return {
          ...current,
          selectedRevision: revisionNumber,
          code: nextCode,
          originalCode: revisionNumber === current.latestRevision ? nextCode : current.originalCode,
          sha256: result.sha256 ?? current.sha256,
          functions: result.functions ?? [],
        }
      })
    } catch (err) {
      if (err instanceof AuthApiError && err.status === 401) onExpire?.(attemptedSession)
      else setError(err.message)
    } finally {
      submittingRef.current = false
      setBusy('')
    }
  }

  return (
    <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <form onSubmit={handleSubmit} className={editorPanel} onDragOver={(event) => event.preventDefault()} onDrop={(event) => {
        event.preventDefault()
        void queueFiles(Array.from(event.dataTransfer.files))
      }}>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-carbon-700 px-4 py-3 sm:px-5">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <label htmlFor="python-code" className="flex min-w-0 items-center gap-2 text-sm font-semibold text-zinc-100">
              <FileCode size={16} aria-hidden="true" className="shrink-0 text-zinc-400" />
              <span className="break-all font-mono">{opened?.filename || item?.name || 'Paste Python code'}</span>
            </label>
            {opened && (
              <Badge variant={isHistoricalRevision ? 'warning' : 'neutral'} className="font-mono">
                {isHistoricalRevision ? `Rev. ${opened.selectedRevision} · Read-only` : `Rev. ${opened.latestRevision}`}
              </Badge>
            )}
            {opened?.sha256 && (
              <span className="font-mono text-xs text-zinc-400" title={opened.sha256}>
                SHA-256: {opened.sha256.slice(0, 12)}
              </span>
            )}
          </div>
          {opened && (
            <div className="flex flex-wrap items-center gap-2">
              <label className="flex items-center gap-1.5 text-xs text-zinc-400">
                <GitCommitHorizontal size={14} aria-hidden="true" />
                <span>Revision</span>
                <select
                  aria-label="Source revision"
                  disabled={Boolean(busy)}
                  value={opened.selectedRevision}
                  onChange={(event) => void selectRevision(Number(event.target.value))}
                  className="min-h-8 rounded-md border border-carbon-600 bg-carbon-900 px-2 font-mono text-xs tabular-nums text-zinc-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]"
                >
                  {(opened.versions ?? []).map((ver) => (
                    <option key={ver.revision} value={ver.revision}>
                      Rev. {ver.revision}{ver.revision === opened.latestRevision ? ' (latest)' : ' (read-only)'}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          )}
        </div>
        <div data-tour="sources-upload" className="px-4 pt-4 sm:px-5">
          <label className="flex min-h-14 cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed border-carbon-600 bg-carbon-900 px-4 text-sm text-zinc-300 hover:border-zinc-400 hover:text-zinc-100 focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-[#e4e4e7]">
            <FileUp size={16} aria-hidden="true" /> Drop or choose .py files (max 1 MiB, up to {MAX_TARGET_FUNCTIONS} functions)
            <input type="file" multiple accept=".py,text/x-python" onChange={handleFiles} disabled={Boolean(busy)} className="sr-only" aria-label="Choose Python files" />
          </label>
        </div>
        {(queue.length > 0 || opened) && (
          <ul aria-label="Pending Python files" className="flex max-h-40 flex-wrap gap-2 overflow-y-auto border-b border-carbon-700 px-4 py-3 sm:px-5">
            <li><button type="button" disabled={Boolean(busy)} onClick={() => selectDraft(null)}
              aria-pressed={!opened && !item} className={`${action} border border-carbon-600 bg-carbon-900 text-zinc-300 hover:bg-carbon-800 aria-pressed:border-zinc-400 aria-pressed:bg-carbon-800 aria-pressed:text-zinc-100`}>Paste code</button></li>
            {queue.map((entry) => (
              <li key={entry.id} className="min-w-0">
                <button type="button" disabled={Boolean(busy)} onClick={() => selectDraft(entry.id)} aria-pressed={!opened && entry.id === active}
                  className={`${action} break-all border border-carbon-600 bg-carbon-900 font-mono text-xs text-zinc-300 hover:bg-carbon-800 aria-pressed:border-zinc-400 aria-pressed:bg-carbon-800 aria-pressed:text-zinc-100`}>
                  {entry.name}{entry.error && <span className="text-red-300"> · Failed</span>}
                </button>
              </li>
            ))}
          </ul>
        )}
        <div data-tour="sources-editor" className="space-y-4 p-4 sm:p-5">
          {isHistoricalRevision && (
            <div role="status" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-carbon-600 bg-carbon-900 px-3 py-2 text-xs text-zinc-300">
              <span>Viewing immutable historical revision {opened.selectedRevision}. Switch to latest revision {opened.latestRevision} to edit and save a new revision.</span>
              <button type="button" disabled={Boolean(busy)} onClick={() => void selectRevision(opened.latestRevision)}
                className="font-medium text-zinc-100 underline hover:text-white">
                Switch to latest
              </button>
            </div>
          )}
          <PythonEditor errorLine={errorLine} id="python-code" value={code} onChange={(event) => updateCode(event.target.value)}
            readOnly={Boolean(busy || isHistoricalRevision)} spellCheck={false} rows={13} placeholder={'def add(a, b):\n    return a + b'} />
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="font-mono text-xs tabular-nums text-zinc-400">{formatSize(bytes)} / {formatSize(MAX_BYTES)} · Max {MAX_TARGET_FUNCTIONS} functions</p>
            {opened ? (
              !isHistoricalRevision && (
                <div className="flex flex-wrap gap-2">
                  {isRevisionChanged && (
                    <button type="button" disabled={Boolean(busy)}
                      className={`${action} border border-carbon-600 bg-carbon-900 text-zinc-200 hover:bg-carbon-800`}
                      onClick={() => setOpened((current) => current ? { ...current, code: current.originalCode } : current)}>
                      Reset edits
                    </button>
                  )}
                  <button type="submit" data-tour="sources-save"
                    disabled={Boolean(busy) || !isRevisionChanged || !bytes || bytes > MAX_BYTES}
                    className={`${action} bg-zinc-100 font-medium text-zinc-950 hover:bg-white`}>
                    <FileCheck size={16} aria-hidden="true" />
                    Save new revision
                  </button>
                </div>
              )
            ) : (
              <div className="flex flex-wrap gap-2">
                <button type="button" disabled={Boolean(busy) || (!item && !draft)} className={`${action} border border-carbon-600 bg-carbon-900 text-zinc-200 hover:bg-carbon-800`}
                  onClick={() => {
                    if (!item) updateCode('')
                    else {
                      const remaining = queue.filter(({ id }) => id !== item.id)
                      setQueue(remaining)
                      selectDraft(remaining[0]?.id ?? null)
                    }
                  }}>{item ? 'Remove file' : 'Clear'}</button>
                <button type="submit" data-tour="sources-save" disabled={Boolean(busy) || (!item && (!bytes || bytes > MAX_BYTES))}
                  className={`${action} bg-zinc-100 font-medium text-zinc-950 hover:bg-white`}>
                  <FileCheck size={16} aria-hidden="true" />
                  {item ? `Validate and save ${queue.length} ${queue.length === 1 ? 'file' : 'files'}` : 'Validate and save source'}
                </button>
              </div>
            )}
          </div>
          {busy && <p role="status" className="text-sm text-zinc-300">{busy}</p>}
          {notice && <p role="status" className="text-sm text-emerald-300">{notice}</p>}
          {bytes >= MAX_BYTES * 0.8 && <progress className="h-1.5 w-full accent-amber-400" aria-label="Source size" value={Math.min(bytes, MAX_BYTES)} max={MAX_BYTES} />}
          {displayedFunctions.some((file) => file.functions?.length) && (
            <section aria-label="Detected functions" className="space-y-2 rounded-lg border border-carbon-700 bg-carbon-900 p-3.5">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-zinc-100">Detected functions</h2>
                {displayedFunctions.length === 1 && (
                  <span className="font-mono text-xs tabular-nums text-zinc-400">
                    {displayedFunctions[0].functions.length} / {MAX_TARGET_FUNCTIONS}
                  </span>
                )}
              </div>
              {displayedFunctions.filter((file) => file.functions?.length).map((file) => (
                <div key={file.id}>
                  {displayedFunctions.length > 1 && <p className="font-mono text-xs text-zinc-400">{file.filename || file.id}</p>}
                  <ul className="my-1 divide-y divide-carbon-800">
                    {file.functions.map(({ name, line, signature }) => (
                      <li key={`${name}:${line}`} className="flex flex-wrap items-baseline justify-between gap-2 py-1.5 text-sm">
                        <code className="font-mono text-xs text-zinc-100">{signature || name}</code>
                        <span className="font-mono text-xs tabular-nums text-zinc-400">Line {line}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </section>
          )}
          {(error || item?.error || bytes > MAX_BYTES) && <p role="alert" className="break-words text-sm text-red-300">{error || item?.error || 'Source exceeds the 1 MiB limit.'}</p>}
        </div>
      </form>
      <UploadedFiles projectId={projectId} registry={registry} onOpen={openFile} activeId={opened?.id} busy={Boolean(busy)} fallbackName="Untitled source" />
    </div>
  )
}

export function PythonSourcePage({ session, onExpire, onRefresh }) {
  const { projectId } = useParams()
  const title = 'Python source'

  return (
    <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-8">
      <ProjectPageHeader projectId={projectId} title={title}
        description="Static AST validation and target function discovery (up to 500 functions, 1 MiB max). Untrusted Python code is never executed here." />
      <PythonUploadPanel key={projectId} session={session} onExpire={onExpire} onRefresh={onRefresh} projectId={projectId} />
    </section>
  )
}

export default PythonSourcePage
