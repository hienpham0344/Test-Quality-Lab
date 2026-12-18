/**
 * Maps dataset API errors to UI messages by HTTP status + error code (never by message text).
 * Contract: docs/api/contracts/datasets.md. CSV_SCHEMA errors carry a `fields` dictionary with keys
 * `file`, `headers`, `delimiter`, `rows`, `rows.<physical line>`, `mapping` or `mapping.<canonical field>`.
 */
import { ApiError } from '../../services/api'

/** NFR-SEC-004: maximum CSV request body (20 MiB). */
export const CSV_MAX_BYTES = 20 * 1024 * 1024
export const CSV_LIMITS_TEXT = 'UTF-8 CSV, comma or semicolon separated, up to 20 MiB, 10,000 data rows and 256 columns.'

/** @returns {{ status: number|null, code: string|null, message: string, fields: Record<string, string> }} */
export function describeDatasetError(error, fallback = 'The request failed. Please try again.') {
  if (!(error instanceof ApiError)) {
    return { status: null, code: null, message: 'Could not reach the server. Check your connection and try again.', fields: {} }
  }
  const fields = error.fields && typeof error.fields === 'object' ? error.fields : {}
  const base = { status: error.status, code: error.code, fields }
  if (error.status === 404) return { ...base, message: 'This project or dataset was not found, or you no longer have access to it.' }
  if (error.status === 413) return { ...base, message: 'The file is larger than the 20 MiB upload limit.' }
  if (error.status === 415) return { ...base, message: 'The server only accepts raw CSV file uploads.' }
  if (error.status === 422 && error.code === 'CSV_SCHEMA') {
    return { ...base, message: error.message || 'The CSV file or column mapping is not valid.' }
  }
  if (error.status === 422 && error.code === 'CSV_ROW_INVALID') {
    return { ...base, message: error.message || 'Only valid rows can be selected.' }
  }
  if (error.status === 429) return { ...base, message: 'Too many requests. Wait a moment and try again.' }
  if (error.status >= 500) return { ...base, message: 'The server could not process the request. Try again later.' }
  return { ...base, message: error.message || fallback }
}

/** Field errors about the uploaded file itself (file, headers, delimiter, rows, rows.<line>), in a stable order. */
export function fileFieldErrors(fields = {}) {
  return Object.entries(fields)
    .filter(([key]) => ['file', 'headers', 'delimiter', 'rows'].includes(key) || key.startsWith('rows.'))
    .map(([key, message]) => ({ key, label: fieldLabel(key), message: String(message) }))
}

/** Field errors for column mapping: `{ general: string|null, byField: { [canonicalField]: message } }`. */
export function mappingFieldErrors(fields = {}) {
  const byField = {}
  let general = null
  for (const [key, message] of Object.entries(fields)) {
    if (key === 'mapping') general = String(message)
    else if (key.startsWith('mapping.')) byField[key.slice('mapping.'.length)] = String(message)
  }
  return { general, byField }
}

function fieldLabel(key) {
  if (key.startsWith('rows.')) return `Line ${key.slice('rows.'.length)}`
  return { file: 'File', headers: 'Headers', delimiter: 'Delimiter', rows: 'Rows' }[key] ?? key
}
