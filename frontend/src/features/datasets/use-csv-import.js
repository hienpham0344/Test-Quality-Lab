import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, importDatasetCsv, previewDatasetCsv, withSessionRefresh } from '../../services/api'
import { suggestInitialMapping } from './column-mapping'
import { describeDatasetError, CSV_MAX_BYTES } from './dataset-errors'

/** Mapping sent to the server: only mapped canonical fields (`{ field: header }`). */
export function mappingPayload(mapping = {}) {
  return Object.fromEntries(Object.entries(mapping).filter(([, header]) => typeof header === 'string' && header))
}

/**
 * UC-05 upload flow on the server: upload file -> POST /datasets/preview -> column mapping -> POST /datasets/import.
 * The browser never parses the CSV; the same file bytes are sent to both endpoints.
 */
export function useCsvImport({ session, projectId, onExpire, onRefresh, onImported }) {
  const [file, setFile] = useState(null) // { blob, name, sizeBytes }
  const [delimiter, setDelimiterState] = useState('') // '' = let the server detect it
  const [preview, setPreview] = useState(null)
  const [previewing, setPreviewing] = useState(false)
  const [previewError, setPreviewError] = useState(null)
  const [mapping, setMapping] = useState({})
  const [importing, setImporting] = useState(false)
  const [importError, setImportError] = useState(null)
  const controllerRef = useRef(null)
  const importingRef = useRef(false)
  const sessionRef = useRef(session)
  const onRefreshRef = useRef(onRefresh)
  const onExpireRef = useRef(onExpire)

  useEffect(() => {
    sessionRef.current = session
    onRefreshRef.current = onRefresh
    onExpireRef.current = onExpire
  }, [session, onRefresh, onExpire])

  useEffect(() => () => controllerRef.current?.abort(), [])

  const requestAuthed = useCallback(async (call, setError) => {
    const currentSession = sessionRef.current
    let attemptedSession = currentSession
    const refreshHandler = onRefreshRef.current
    const refreshSession = refreshHandler && (async (staleSession) => {
      const refreshed = await refreshHandler(staleSession)
      if (refreshed?.accessToken) {
        sessionRef.current = refreshed
        attemptedSession = refreshed
      }
      return refreshed
    })
    try {
      return await withSessionRefresh(currentSession, refreshSession, call)
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        onExpireRef.current?.(attemptedSession)
        throw error
      }
      setError(describeDatasetError(error))
      throw error
    }
  }, [])

  const runPreview = useCallback(async (nextFile, nextDelimiter) => {
    controllerRef.current?.abort()
    const controller = new AbortController()
    controllerRef.current = controller
    setPreviewing(true)
    setPreviewError(null)
    setImportError(null)
    setPreview(null)
    if (Number.isFinite(nextFile.sizeBytes) && nextFile.sizeBytes > CSV_MAX_BYTES) {
      // NFR-SEC-004: reject client-side before sending bytes; the server still enforces 20 MiB.
      setPreviewError(describeDatasetError(new ApiError(413, 'CSV_SCHEMA', { file: 'File exceeds 20 MiB.' })))
      setPreviewing(false)
      return
    }
    try {
      const result = await requestAuthed(
        (token) => previewDatasetCsv(
          token, projectId, nextFile.blob, { delimiter: nextDelimiter || undefined }, controller.signal,
        ),
        (err) => { if (!controller.signal.aborted) setPreviewError(err) },
      )
      if (controller.signal.aborted) return
      setPreview(result)
      setMapping(suggestInitialMapping(result.headers ?? []))
    } catch {
      // Error state or 401 expiration handled in requestAuthed.
    } finally {
      if (!controller.signal.aborted) setPreviewing(false)
    }
  }, [projectId, requestAuthed])

  const selectFile = useCallback((blob, name) => {
    const next = { blob, name, sizeBytes: blob.size }
    setFile(next)
    void runPreview(next, delimiter)
  }, [delimiter, runPreview])

  const setDelimiter = useCallback((value) => {
    setDelimiterState(value)
    if (file) void runPreview(file, value)
  }, [file, runPreview])

  const changeMapping = useCallback((next) => {
    setMapping(next)
    setImportError(null)
  }, [])

  const reset = useCallback(() => {
    controllerRef.current?.abort()
    setFile(null)
    setPreview(null)
    setPreviewing(false)
    setPreviewError(null)
    setMapping({})
    setImportError(null)
  }, [])

  const runImport = useCallback(async () => {
    if (!file || !preview || importing || importingRef.current) return
    importingRef.current = true
    setImporting(true)
    setImportError(null)
    try {
      const version = await requestAuthed(
        (token) => importDatasetCsv(token, projectId, file.blob, {
          mapping: mappingPayload(mapping),
          delimiter: preview.delimiter,
        }),
        setImportError,
      )
      onImported?.(version)
    } catch {
      // Error state or 401 expiration handled in requestAuthed.
    } finally {
      importingRef.current = false
      setImporting(false)
    }
  }, [file, preview, importing, projectId, mapping, onImported, requestAuthed])

  return {
    file, delimiter, preview, previewing, previewError, mapping, importing, importError,
    selectFile, setDelimiter, changeMapping, runImport, reset,
    retryPreview: () => file && runPreview(file, delimiter),
  }
}
