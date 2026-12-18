import { Wand2, CheckCircle2, AlertCircle } from 'lucide-react'
import { CANONICAL_FIELDS, suggestInitialMapping, validateMapping } from './column-mapping'
import { Badge } from '../../components/common'

/**
 * Step 3 (FR-CSV-002): map CSV headers to canonical fields. Client checks guide the user and block
 * duplicate targets (M07); the server validates the mapping on import and its `mapping.<field>` errors
 * are shown beside each select.
 */
export function ColumnMappingCard({
  headers = [],
  sampleRow = [],
  mapping = {},
  onMappingChange,
  serverErrors = { general: null, byField: {} },
}) {
  const { isValid, errors, duplicates } = validateMapping(mapping, headers)
  const serverByField = serverErrors?.byField ?? {}
  const duplicateColumns = new Set(duplicates.map(({ column }) => column))

  function handleSelectChange(canonicalKey, selectedHeader) {
    const nextMapping = {
      ...mapping,
      [canonicalKey]: selectedHeader === '' ? null : selectedHeader,
    }
    onMappingChange(nextMapping)
  }

  function handleAutoMap() {
    const auto = suggestInitialMapping(headers)
    onMappingChange(auto)
  }

  // Sample value from the first server preview row for a given CSV header name
  function getSampleValue(headerName) {
    if (!headerName) return null
    const colIdx = headers.indexOf(headerName)
    if (colIdx < 0 || colIdx >= sampleRow.length) return null
    const val = sampleRow[colIdx]
    return val !== undefined && val !== null ? String(val) : null
  }

  // Header -> canonical field label currently using it (to annotate options).
  const usedBy = new Map()
  for (const [key, col] of Object.entries(mapping)) {
    if (col && !usedBy.has(col)) usedBy.set(col, CANONICAL_FIELDS.find((f) => f.key === key)?.key ?? key)
  }

  return (
    <section
      data-tour="datasets-mapping"
      aria-labelledby="csv-mapping-title"
      className="space-y-4 rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5"
    >
      <div className="flex flex-col gap-3 border-b border-carbon-700 pb-3.5 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 id="csv-mapping-title" className="text-base font-semibold text-zinc-100">Step 3: Configure Column Mapping</h2>
          <p className="mt-1 text-sm text-zinc-400">
            One CSV column per canonical field. <code className="font-mono text-xs text-zinc-200">function_name</code> is required.
          </p>
        </div>
        <button
          type="button"
          onClick={handleAutoMap}
          className="inline-flex items-center gap-1.5 self-start rounded-lg border border-carbon-600 bg-carbon-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-carbon-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7] sm:self-auto"
        >
          <Wand2 size={14} aria-hidden="true" className="text-zinc-400" />
          Auto-detect mapping
        </button>
      </div>

      {serverErrors?.general && (
        <p role="alert" className="rounded-lg border border-red-800 bg-red-950/60 p-3 text-xs text-red-200">
          {serverErrors.general}
        </p>
      )}

      {errors.function_name && !duplicates.some(({ fields }) => fields.includes('function_name')) && (
        <div role="alert" className="flex items-start gap-2.5 rounded-lg border border-red-800 bg-red-950/60 p-3.5 text-sm text-red-200">
          <AlertCircle size={16} aria-hidden="true" className="mt-0.5 shrink-0 text-red-300" />
          <div>
            <p className="font-medium">Mapping error</p>
            <p className="mt-0.5 text-xs">{errors.function_name}</p>
          </div>
        </div>
      )}

      {duplicates.length > 0 && (
        <div role="alert" data-testid="mapping-duplicates" className="flex items-start gap-2.5 rounded-lg border border-red-800 bg-red-950/60 p-3.5 text-xs text-red-200">
          <AlertCircle size={16} aria-hidden="true" className="mt-0.5 shrink-0 text-red-300" />
          <div className="space-y-0.5">
            <p className="text-sm font-medium">Duplicate column mapping blocks import</p>
            {duplicates.map(({ column, fields }) => (
              <p key={column}>
                <code className="font-mono">{column}</code> → {fields.map((key) => <code key={key} className="mr-1 font-mono">{key}</code>)}
              </p>
            ))}
          </div>
        </div>
      )}

      {isValid && (
        <div role="status" className="flex items-center gap-2 rounded-lg border border-emerald-800 bg-emerald-950/50 p-3 text-xs text-emerald-200">
          <CheckCircle2 size={15} aria-hidden="true" className="shrink-0 text-emerald-300" />
          <span>Column mapping is valid.</span>
        </div>
      )}

      <div className="divide-y divide-carbon-700 overflow-hidden rounded-lg border border-carbon-700">
        {CANONICAL_FIELDS.map((field) => {
          const selectedHeader = mapping[field.key] || ''
          const sampleVal = getSampleValue(selectedHeader)
          const serverError = serverByField[field.key]
          const clientError = errors[field.key]
          const isDuplicate = Boolean(selectedHeader && duplicateColumns.has(selectedHeader))
          const hasError = Boolean(serverError) || Boolean(clientError)
          const message = serverError || (isDuplicate || field.key !== 'function_name' ? clientError : null)
          const errorId = message ? `mapping-${field.key}-error` : undefined

          return (
            <div
              key={field.key}
              className={`p-3.5 ${hasError ? 'bg-red-950/25' : selectedHeader ? 'bg-carbon-900' : 'bg-carbon-850'}`}
            >
              <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                <div className="space-y-1 md:max-w-md">
                  <div className="flex flex-wrap items-center gap-2">
                    <label
                      htmlFor={`mapping-${field.key}`}
                      className="text-sm font-medium text-zinc-100"
                    >
                      {field.label}
                    </label>
                    {field.required ? (
                      <Badge variant="warning">Required</Badge>
                    ) : (
                      <Badge variant="neutral">Optional</Badge>
                    )}
                    <span className="font-mono text-xs text-zinc-400">{field.key}</span>
                  </div>
                  <p className="text-xs text-zinc-400">{field.description}</p>
                  <p className="font-mono text-xs text-zinc-400">e.g. {field.example}</p>
                </div>

                <div className="w-full shrink-0 space-y-1.5 md:w-64">
                  <select
                    id={`mapping-${field.key}`}
                    aria-label={`Map column for ${field.label}`}
                    aria-invalid={hasError ? 'true' : undefined}
                    aria-describedby={errorId}
                    value={selectedHeader}
                    onChange={(e) => handleSelectChange(field.key, e.target.value)}
                    className={`w-full rounded-lg border px-3 py-2 font-mono text-xs text-zinc-200 focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7] ${
                      hasError ? 'border-red-600 bg-red-950/40' : 'border-carbon-600 bg-carbon-900'
                    }`}
                  >
                    <option value="">-- Do not map --</option>
                    {headers.map((h, idx) => {
                      const owner = usedBy.get(h)
                      const takenElsewhere = owner && owner !== field.key && h !== selectedHeader
                      return (
                        <option key={idx} value={h}>
                          #{idx + 1}: {h}{takenElsewhere ? ` (used by ${owner})` : ''}
                        </option>
                      )
                    })}
                  </select>
                  {message && (
                    <p id={errorId} className="text-xs text-red-300">{message}</p>
                  )}

                  {selectedHeader && (
                    <div className="rounded border border-carbon-700 bg-carbon-950 p-2 font-mono text-xs">
                      <span className="block text-[10px] uppercase tracking-wide text-zinc-400">Sample (row 1)</span>
                      <span
                        className="block truncate text-zinc-300"
                        title={sampleVal ?? 'empty'}
                      >
                        {sampleVal ? (sampleVal.length > 40 ? `${sampleVal.slice(0, 40)}…` : sampleVal) : <span className="italic text-zinc-400">empty</span>}
                      </span>
                    </div>
                  )}
                </div>
              </div>
            </div>
          )
        })}
      </div>
    </section>
  )
}
