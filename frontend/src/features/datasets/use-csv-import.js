import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, importDatasetCsv, previewDatasetCsv } from '../../services/api'
import { suggestInitialMapping } from './column-mapping'
import { describeDatasetError } from './dataset-errors'

/** Mapping sent to the server: only mapped canonical fields (`{ field: header }`). */
export function mappingPayload(mapping = {}) {
  return Object.fromEntries(Object.entries(mapping).filter(([, header]) => typeof header === 'string' && header))
}

/**
 * UC-05 upload flow on the server: upload file -> POST /datasets/preview -> column mapping -> POST /datasets/import.
 * The browser never parses the CSV; the same file bytes are sent to both endpoints.
 */
export function useCsvImport({ session, projectId, onExpire, onImported }) {
  const [file, setFile] = useState(null) // { blob, name, sizeBytes }
  const [delimiter, setDelimiterState] = useState('') // '' = let the server detect it
  const [preview, setPreview] = useState(null)
  const [previewing, setPreviewing] = useState(false)
  const [previewError, setPreviewError] = useState(null)
  const [mapping, setMapping] = useState({})
  const [importing, setImporting] = useState(false)
  const [importError, setImportError] = useState(null)
  const controllerRef = useRef(null)

  useEffect(() => () => controllerRef.current?.abort(), [])

  const handleError = useCallback((error, setError) => {
    if (error instanceof ApiError && error.status === 401) {
      onExpire?.(session)
      return
    }
    setError(describeDatasetError(error))
  }, [onExpire, session])

  const runPreview = useCallback(async (nextFile, nextDelimiter) => {
    controllerRef.current?.abort()
    const controller = new AbortController()
    controllerRef.current = controller
    setPreviewing(true)
    setPreviewError(null)
    setImportError(null)
    setPreview(null)
    try {
      const result = await previewDatasetCsv(
        session?.accessToken, projectId, nextFile.blob, { delimiter: nextDelimiter || undefined }, controller.signal,
      )
      if (controller.signal.aborted) return
      setPreview(result)
      setMapping(suggestInitialMapping(result.headers ?? []))
    } catch (error) {
      if (controller.signal.aborted) return
      handleError(error, setPreviewError)
    } finally {
      if (!controller.signal.aborted) setPreviewing(false)
    }
  }, [session, projectId, handleError])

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
    if (!file || !preview || importing) return
    setImporting(true)
    setImportError(null)
    try {
      const version = await importDatasetCsv(session?.accessToken, projectId, file.blob, {
        mapping: mappingPayload(mapping),
        delimiter: preview.delimiter,
      })
      onImported?.(version)
    } catch (error) {
      handleError(error, setImportError)
    } finally {
      setImporting(false)
    }
  }, [file, preview, importing, session, projectId, mapping, onImported, handleError])

  return {
    file, delimiter, preview, previewing, previewError, mapping, importing, importError,
    selectFile, setDelimiter, changeMapping, runImport, reset,
    retryPreview: () => file && runPreview(file, delimiter),
  }
}
