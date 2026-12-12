import { FileCheck, FileCode, FileUp } from 'lucide-react'
import { useRef, useState } from 'react'
import { useParams } from 'react-router-dom'
import { ProjectPageHeader } from '../../components/projects/ProjectPageHeader'
import { PythonEditor } from '../../components/sources/PythonEditor'
import { AuthApiError, createPythonSource, getPythonSource, listPythonSources, withSessionRefresh } from '../../services/api'
import { UploadedFiles, useUploadedFiles } from './UploadedFiles'

const MAX_BYTES = 1024 * 1024
const formatSize = (size) => size >= 1024 * 1024
  ? `${(size / (1024 * 1024)).toFixed(2)} MB`
  : `${(size / 1024).toFixed(1)} KB`
const editorPanel = 'min-w-0 rounded-xl border border-slate-800 bg-slate-900'
const action = 'inline-flex min-h-10 items-center gap-2 rounded-lg px-3 text-sm focus-visible:outline-2 focus-visible:outline-indigo-300 disabled:opacity-50'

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
  const bytes = new TextEncoder().encode(code).length

  const errorLine = Number((item?.error || error).match(/(?:at )?line (\d+)/i)?.[1]) || undefined
  const displayedFunctions = opened ? [opened] : savedSources

  function selectDraft(id) {
    setActive(id)
    setOpened(null)
    setError('')
    setNotice('')
  }

  function updateCode(value) {
    if (item) setQueue((current) => current.map((entry) => entry.id === item.id ? { ...entry, code: value, error: '' } : entry))
    else setDraft(value)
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
        if (file.size > MAX_BYTES) throw new Error('Exceeds 1 MB')
        entries.push({ id: ++nextFileId.current, name: file.name, code: await file.text(), error: '' })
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

  async function handleSubmit(event) {
    event.preventDefault()
    if (busy || submittingRef.current || opened || (!item && (!bytes || bytes > MAX_BYTES))) return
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
          if (new TextEncoder().encode(entry.code).length > MAX_BYTES) throw new Error('Source exceeds the 1 MB limit.')
          const result = await withSessionRefresh(batchSession, refreshSession, (token) =>
            createPythonSource(token, projectId, entry.code)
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
    let attemptedSession = session
    const refreshSession = onRefresh && (async (staleSession) => {
      const refreshed = await onRefresh(staleSession)
      if (refreshed?.accessToken) attemptedSession = refreshed
      return refreshed
    })
    try {
      const result = await withSessionRefresh(session, refreshSession, (token) =>
        getPythonSource(token, projectId, file)
      )
      setOpened({ ...file, code: result.code, functions: result.functions })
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
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-4 py-3 sm:px-5">
          <label htmlFor="python-code" className="flex min-w-0 items-center gap-2 text-sm font-semibold text-white">
            <FileCode size={17} aria-hidden="true" className="shrink-0 text-indigo-300" />
            <span className="break-all">{opened?.filename || item?.name || 'Paste Python code'}</span>
          </label>
        </div>
        <div data-tour="sources-upload" className="px-4 pt-4 sm:px-5">
          <label className="flex min-h-16 cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed border-slate-600 bg-slate-950/40 px-4 text-sm text-indigo-200 hover:border-indigo-400 focus-within:outline-2 focus-within:outline-indigo-300">
            <FileUp size={16} aria-hidden="true" /> Drop or choose .py files
            <input type="file" multiple accept=".py,text/x-python" onChange={handleFiles} disabled={Boolean(busy)} className="sr-only" aria-label="Choose Python files" />
          </label>
        </div>
        {(queue.length > 0 || opened) && (
          <ul aria-label="Pending Python files" className="flex max-h-40 flex-wrap gap-2 overflow-y-auto border-b border-slate-800 px-4 py-3 sm:px-5">
            <li><button type="button" disabled={Boolean(busy)} onClick={() => selectDraft(null)}
              aria-pressed={!opened && !item} className={`${action} bg-slate-950 text-slate-300 aria-pressed:bg-indigo-950 aria-pressed:text-indigo-200`}>Paste code</button></li>
            {queue.map((entry) => (
              <li key={entry.id} className="min-w-0">
                <button type="button" disabled={Boolean(busy)} onClick={() => selectDraft(entry.id)} aria-pressed={!opened && entry.id === active}
                  className={`${action} break-all bg-slate-950 text-slate-300 aria-pressed:bg-indigo-950 aria-pressed:text-indigo-200`}>
                  {entry.name}{entry.error && <span className="text-rose-300"> · Failed</span>}
                </button>
              </li>
            ))}
          </ul>
        )}
        <div data-tour="sources-editor" className="space-y-4 p-4 sm:p-5">
          <PythonEditor errorLine={errorLine} id="python-code" value={code} onChange={(event) => updateCode(event.target.value)}
            readOnly={Boolean(busy || opened)} spellCheck={false} rows={13} placeholder={'def add(a, b):\n    return a + b'} />
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-xs tabular-nums text-slate-400">{formatSize(bytes)} / {formatSize(MAX_BYTES)}</p>
            {!opened && (
              <div className="flex flex-wrap gap-2">
                <button type="button" disabled={Boolean(busy) || (!item && !draft)} className={`${action} border border-slate-700 text-slate-200 hover:bg-slate-800`}
                  onClick={() => {
                    if (!item) updateCode('')
                    else {
                      const remaining = queue.filter(({ id }) => id !== item.id)
                      setQueue(remaining)
                      selectDraft(remaining[0]?.id ?? null)
                    }
                  }}>{item ? 'Remove file' : 'Clear'}</button>
                <button type="submit" data-tour="sources-save" disabled={Boolean(busy) || (!item && (!bytes || bytes > MAX_BYTES))}
                  className={`${action} bg-indigo-600 font-medium text-white hover:bg-indigo-500`}>
                  <FileCheck size={16} aria-hidden="true" />
                  {item ? `Validate and save ${queue.length} ${queue.length === 1 ? 'file' : 'files'}` : 'Validate and save source'}
                </button>
              </div>
            )}
          </div>
          {busy && <p role="status" className="text-sm text-slate-300">{busy}</p>}
          {notice && <p role="status" className="text-sm text-emerald-300">{notice}</p>}
          {bytes >= MAX_BYTES * 0.8 && <progress className="h-1.5 w-full accent-amber-400" aria-label="Source size" value={Math.min(bytes, MAX_BYTES)} max={MAX_BYTES} />}
          {displayedFunctions.some((file) => file.functions?.length) && (
            <section aria-label="Detected functions" className="space-y-2 rounded-lg border border-slate-800 p-3">
              <h2 className="text-sm font-semibold text-white">Detected functions</h2>
              {displayedFunctions.filter((file) => file.functions?.length).map((file) => (
                <div key={file.id}>
                  {displayedFunctions.length > 1 && <p className="text-xs text-slate-400">{file.filename || file.id}</p>}
                  <ul className="my-1 space-y-1">
                    {file.functions.map(({ name, line, signature }) => <li key={`${name}:${line}`} className="flex flex-wrap justify-between gap-2 text-sm"><code>{signature || name}</code><span className="text-slate-400">Line {line}</span></li>)}
                  </ul>
                </div>
              ))}
            </section>
          )}
          {(error || item?.error || bytes > MAX_BYTES) && <p role="alert" className="break-words text-sm text-rose-300">{error || item?.error || 'Source exceeds the 1 MB limit.'}</p>}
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
    <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-9">
      <ProjectPageHeader projectId={projectId} title={title}
        description="Add the Python code you want tests for. Saving checks the syntax and finds the functions that experiments can target. Code is never run here." />
      <PythonUploadPanel key={projectId} session={session} onExpire={onExpire} onRefresh={onRefresh} projectId={projectId} />
    </section>
  )
}

export default PythonSourcePage
