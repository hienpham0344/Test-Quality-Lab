import { useMemo, useRef, useState } from 'react'
import {
  CheckCircle2,
  AlertOctagon,
  Eye,
  ShieldAlert,
  Save,
  Check,
  Link as LinkIcon,
  PlusCircle,
  Hash,
  History,
} from 'lucide-react'
import { Badge } from '../../components/common'
import { selectDatasetRows, getDatasetVersion, AuthApiError, withSessionRefresh } from '../../services/api'
import { formatDate } from '../../lib/format-date'
import { ReferenceSourceForm } from './ReferenceSourceForm'
import { describeDatasetError } from './dataset-errors'

export function DatasetResultsView({
  dataset,
  projectId,
  session,
  onExpire,
  onRefresh,
  onNewUpload,
  onDatasetUpdated,
}) {
  const [filter, setFilter] = useState('all') // 'all' | 'valid' | 'invalid' | 'preview_only'
  const [searchTerm, setSearchTerm] = useState('')
  const [selectedRows, setSelectedRows] = useState(dataset.selected_rows || [])
  const [savingSelection, setSavingSelection] = useState(false)
  const [selectionMessage, setSelectionMessage] = useState(null)
  const [selectionError, setSelectionError] = useState(null)

  // Reference link state
  const [showLinkRef, setShowLinkRef] = useState(false)
  const savingSelectionRef = useRef(false)

  // Earlier immutable revisions (GET .../versions/{revision}); null = the latest revision in `dataset`
  const [historical, setHistorical] = useState(null)
  const [revisionLoading, setRevisionLoading] = useState(false)
  const [revisionError, setRevisionError] = useState(null)

  const shown = historical ?? dataset
  const readOnly = Boolean(historical) && historical.revision !== dataset.revision
  const rows = shown.rows || []
  const shownSelection = readOnly ? (shown.selected_rows || []) : selectedRows

  const stats = useMemo(() => {
    let valid = 0
    let invalid = 0
    let previewOnly = 0
    for (const r of rows) {
      if (r.status === 'valid') valid++
      else if (r.status === 'invalid') invalid++
      else if (r.status === 'preview_only') previewOnly++
    }
    return { total: rows.length, valid, invalid, previewOnly }
  }, [rows])

  const filteredRows = useMemo(() => {
    let list = rows
    if (filter !== 'all') {
      list = list.filter((r) => r.status === filter)
    }
    if (searchTerm.trim()) {
      const q = searchTerm.trim().toLowerCase()
      list = list.filter(
        (r) =>
          String(r.row_number).includes(q) ||
          (r.function_name && r.function_name.toLowerCase().includes(q)) ||
          (r.task_id && r.task_id.toLowerCase().includes(q))
      )
    }
    return list
  }, [rows, filter, searchTerm])

  const validRowNumbers = useMemo(() => {
    return rows.filter((r) => r.status === 'valid').map((r) => r.row_number)
  }, [rows])

  const allValidSelected =
    validRowNumbers.length > 0 &&
    validRowNumbers.every((num) => selectedRows.includes(num))

  function handleToggleRow(rowNumber) {
    if (selectedRows.includes(rowNumber)) {
      setSelectedRows(selectedRows.filter((n) => n !== rowNumber))
    } else {
      setSelectedRows([...selectedRows, rowNumber].sort((a, b) => a - b))
    }
    setSelectionMessage(null)
    setSelectionError(null)
  }

  function handleToggleAllValid() {
    if (allValidSelected) {
      setSelectedRows([])
    } else {
      setSelectedRows([...validRowNumbers])
    }
    setSelectionMessage(null)
    setSelectionError(null)
  }

  async function requestAuthed(call) {
    let attemptedSession = session
    const refreshSession = onRefresh && (async (staleSession) => {
      const refreshed = await onRefresh(staleSession)
      if (refreshed?.accessToken) attemptedSession = refreshed
      return refreshed
    })
    try {
      return await withSessionRefresh(session, refreshSession, call)
    } catch (error) {
      if (error instanceof AuthApiError && error.status === 401) {
        onExpire?.(attemptedSession)
      }
      throw error
    }
  }

  async function handleSaveSelection() {
    if (selectedRows.length === 0 || savingSelection || savingSelectionRef.current) return
    savingSelectionRef.current = true
    setSavingSelection(true)
    setSelectionError(null)
    setSelectionMessage(null)

    try {
      const updated = await requestAuthed((token) =>
        selectDatasetRows(
          token,
          projectId,
          dataset.dataset_id,
          selectedRows
        )
      )
      onDatasetUpdated?.(updated)
      setSelectionMessage(`Selection snapshot saved as revision ${updated.revision} (${selectedRows.length} rows selected).`)
    } catch (err) {
      if (err instanceof AuthApiError && err.status === 401) {
        return
      }
      setSelectionError(describeDatasetError(err, 'Failed to save selection snapshot.').message)
    } finally {
      savingSelectionRef.current = false
      setSavingSelection(false)
    }
  }

  async function handleRevisionChange(value) {
    const revision = Number(value)
    setRevisionError(null)
    if (revision === dataset.revision) {
      setHistorical(null)
      return
    }
    setRevisionLoading(true)
    try {
      const version = await requestAuthed((token) =>
        getDatasetVersion(token, projectId, dataset.dataset_id, revision),
      )
      setHistorical(version)
    } catch (err) {
      if (err instanceof AuthApiError && err.status === 401) {
        return
      }
      setRevisionError(describeDatasetError(err).message)
    } finally {
      setRevisionLoading(false)
    }
  }

  const revisionOptions = Array.from({ length: dataset.revision }, (_, index) => dataset.revision - index)

  return (
    <div className="space-y-6">
      {/* Dataset Header / Metadata Banner */}
      <div className="rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-carbon-700 pb-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-lg font-semibold text-zinc-100">Dataset Snapshot</h2>
              <Badge variant="neutral" className="font-mono">Revision {shown.revision}</Badge>
              {shown.schema_version && (
                <Badge variant="info" className="font-mono">{shown.schema_version}</Badge>
              )}
              {shown.selected_rows?.length > 0 && (
                <Badge variant="success">{shown.selected_rows.length} Selected</Badge>
              )}
            </div>
            <p className="text-xs text-zinc-400 mt-1">
              Dataset ID: <span className="font-mono text-zinc-300">{shown.dataset_id}</span> · Created {formatDate(shown.created_at)}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {dataset.revision > 1 && (
              <div className="flex items-center gap-1.5">
                <History size={14} className="text-zinc-400" aria-hidden="true" />
                <label htmlFor="dataset-revision-select" className="text-xs text-zinc-300">View revision</label>
                <select
                  id="dataset-revision-select"
                  value={shown.revision}
                  disabled={revisionLoading}
                  onChange={(event) => { void handleRevisionChange(event.target.value) }}
                  className="rounded-lg border border-carbon-700 bg-carbon-850 px-2 py-1 text-xs text-zinc-200 focus:outline-none focus:border-zinc-300"
                >
                  {revisionOptions.map((value) => (
                    <option key={value} value={value}>Revision {value}{value === dataset.revision ? ' (latest)' : ''}</option>
                  ))}
                </select>
              </div>
            )}
            <button
              type="button"
              disabled={readOnly}
              aria-expanded={showLinkRef}
              onClick={() => setShowLinkRef(!showLinkRef)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-carbon-600 px-3 py-1.5 text-xs font-medium text-zinc-300 hover:bg-carbon-800 hover:text-white transition"
            >
              <LinkIcon size={14} />
              {showLinkRef ? 'Hide Reference Link' : 'Link Reference Source'}
            </button>
            <button
              type="button"
              onClick={onNewUpload}
              className="inline-flex items-center gap-1.5 rounded-lg bg-zinc-100 px-3.5 py-1.5 text-xs font-medium text-zinc-950 hover:bg-white transition"
            >
              <PlusCircle size={14} />
              Import new CSV
            </button>
          </div>
        </div>

        {/* SHA256 Snapshot & Original Upload Checksums */}
        {(shown.sha256 || shown.original_sha256) && (
          <div className="space-y-1.5 rounded-lg border border-carbon-700 bg-carbon-900 p-2.5 font-mono text-xs text-zinc-400 overflow-x-auto">
            {shown.sha256 && (
              <div className="flex items-center gap-2">
                <Hash size={13} className="shrink-0 text-zinc-300" />
                <span className="uppercase text-zinc-400">SHA256:</span>
                <span className="select-all text-zinc-200">{shown.sha256}</span>
              </div>
            )}
            {shown.original_sha256 && (
              <div className="flex items-center gap-2">
                <Hash size={13} className="shrink-0 text-zinc-400" />
                <span className="uppercase text-zinc-400">Original SHA-256:</span>
                <span className="select-all text-zinc-300">{shown.original_sha256}</span>
              </div>
            )}
          </div>
        )}

        {revisionLoading && (
          <p role="status" className="text-xs text-zinc-400">Loading revision…</p>
        )}
        {revisionError && (
          <p role="alert" className="text-xs text-red-300 bg-red-950/50 border border-red-800 p-2 rounded">
            Could not load that revision. {revisionError}
          </p>
        )}
        {readOnly && (
          <p role="status" className="text-xs text-sky-200 bg-sky-950/40 border border-sky-800/70 p-2.5 rounded">
            You are viewing revision {shown.revision}, an immutable earlier snapshot. Row selection and reference links apply to the latest revision ({dataset.revision}).
          </p>
        )}

        {/* Reference Source Linking Drawer */}
        {showLinkRef && !readOnly && (
          <ReferenceSourceForm
            dataset={dataset}
            projectId={projectId}
            session={session}
            onExpire={onExpire}
            onRefresh={onRefresh}
            onLinked={(updated) => onDatasetUpdated?.(updated)}
          />
        )}

        {/* KPI Summary Cards */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 pt-2">
          <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-3.5">
            <span className="text-xs text-zinc-400">Total Rows</span>
            <p className="text-2xl font-bold text-zinc-100 mt-1">{stats.total}</p>
          </div>
          <div className="rounded-lg border border-emerald-900/60 bg-emerald-950/20 p-3.5">
            <div className="flex items-center gap-1.5 text-xs text-emerald-400">
              <CheckCircle2 size={14} />
              <span>Valid Rows</span>
            </div>
            <p className="text-2xl font-bold text-emerald-300 mt-1">{stats.valid}</p>
          </div>
          <div className="rounded-lg border border-amber-900/60 bg-amber-950/20 p-3.5">
            <div className="flex items-center gap-1.5 text-xs text-amber-400">
              <Eye size={14} />
              <span>Preview Only</span>
            </div>
            <p className="text-2xl font-bold text-amber-300 mt-1">{stats.previewOnly}</p>
          </div>
          <div className="rounded-lg border border-red-900/60 bg-red-950/20 p-3.5">
            <div className="flex items-center gap-1.5 text-xs text-red-400">
              <AlertOctagon size={14} />
              <span>Invalid Rows</span>
            </div>
            <p className="text-2xl font-bold text-red-300 mt-1">{stats.invalid}</p>
          </div>
        </div>

        {/* Security Sandbox Alert */}
        <div className="flex items-start gap-3 rounded-lg border border-amber-800/60 bg-amber-950/30 p-4 text-xs text-amber-200/90">
          <ShieldAlert size={18} className="text-amber-400 shrink-0 mt-0.5" />
          <div className="space-y-1">
            <p className="font-semibold text-amber-300">Sandbox Security Review & Execution Policy</p>
            <p>
              Untrusted code execution is currently disabled pending sandbox security approval (FR-CSV-005: embedded code is never run). Rows with embedded or linked code are statically inspected. Rows without reference code remain <code className="text-amber-300 font-mono">preview_only</code> (runtime status: N/A) and cannot be selected for execution until linked.
            </p>
          </div>
        </div>
      </div>

      {/* Row Selection & Inspection Table Card */}
      <div className="rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5 space-y-5">
        {/* Acceptance & Policy Guidance Banner */}
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 rounded-lg border border-zinc-500 bg-carbon-800 px-4 py-2.5 text-xs text-zinc-200">
          <p>
            <strong className="font-semibold text-zinc-200">Selection Policy:</strong> Valid rows are selectable for execution snapshots. Invalid and preview-only rows are explained below and disabled from selection.
          </p>
          <div className="flex items-center gap-2 text-zinc-200 shrink-0 font-mono">
            <span>Selected:</span>
            <Badge variant={shownSelection.length > 0 ? 'success' : 'neutral'}>
              {shownSelection.length} of {stats.valid} valid
            </Badge>
          </div>
        </div>

        <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4 border-b border-carbon-700 pb-4">
          {/* Filters & Search */}
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex flex-wrap items-center gap-1.5 rounded-lg bg-carbon-900 p-1 border border-carbon-700">
              <button
                type="button"
                onClick={() => setFilter('all')}
                className={`rounded px-3 py-1.5 text-xs font-medium transition ${
                  filter === 'all'
                    ? 'bg-zinc-100 text-zinc-950'
                    : 'text-zinc-400 hover:text-white'
                }`}
              >
                All ({stats.total})
              </button>
              <button
                type="button"
                onClick={() => setFilter('valid')}
                className={`rounded px-3 py-1.5 text-xs font-medium transition ${
                  filter === 'valid'
                    ? 'bg-emerald-600 text-zinc-100'
                    : 'text-zinc-400 hover:text-white'
                }`}
              >
                Valid ({stats.valid})
              </button>
              <button
                type="button"
                onClick={() => setFilter('preview_only')}
                className={`rounded px-3 py-1.5 text-xs font-medium transition ${
                  filter === 'preview_only'
                    ? 'bg-amber-600 text-zinc-100'
                    : 'text-zinc-400 hover:text-white'
                }`}
              >
                Preview Only ({stats.previewOnly})
              </button>
              <button
                type="button"
                onClick={() => setFilter('invalid')}
                className={`rounded px-3 py-1.5 text-xs font-medium transition ${
                  filter === 'invalid'
                    ? 'bg-red-600 text-zinc-100'
                    : 'text-zinc-400 hover:text-white'
                }`}
              >
                Invalid ({stats.invalid})
              </button>
            </div>

            {/* Quick search */}
            <input
              type="text"
              aria-label="Filter rows by keyword"
              placeholder="Filter by function or task ID…"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="rounded-lg border border-carbon-700 bg-carbon-900 px-3 py-1.5 text-xs text-zinc-200 placeholder-zinc-500 focus:outline-none focus:border-zinc-300 w-52"
            />
          </div>

          {/* Selection Action Controls */}
          <div className="flex items-center gap-2">
            {stats.valid > 0 && !readOnly && (
              <button
                type="button"
                onClick={handleToggleAllValid}
                className="rounded-lg border border-carbon-600 px-3 py-1.5 text-xs font-medium text-zinc-300 hover:bg-carbon-800 transition"
              >
                {allValidSelected ? 'Deselect all' : 'Select all valid'}
              </button>
            )}
            <button
              type="button"
              onClick={handleSaveSelection}
              disabled={readOnly || selectedRows.length === 0 || savingSelection}
              className="inline-flex items-center gap-1.5 rounded-lg bg-zinc-100 px-4 py-1.5 text-xs font-medium text-zinc-950 hover:bg-white disabled:opacity-50 transition"
            >
              {savingSelection ? (
                'Saving snapshot…'
              ) : (
                <>
                  <Save size={14} />
                  Save Selection Snapshot ({selectedRows.length})
                </>
              )}
            </button>
          </div>
        </div>

        {/* Selection Status Messages */}
        {selectionMessage && (
          <div role="status" className="flex items-center gap-2 rounded-lg border border-emerald-800/80 bg-emerald-950/50 p-3 text-xs text-emerald-300">
            <Check size={16} className="text-emerald-400 shrink-0" />
            <span>{selectionMessage}</span>
          </div>
        )}

        {selectionError && (
          <div role="alert" className="flex items-center gap-2 rounded-lg border border-red-800/80 bg-red-950/50 p-3 text-xs text-red-300">
            <AlertOctagon size={16} className="text-red-400 shrink-0" />
            <span>{selectionError}</span>
          </div>
        )}

        {/* Validated Rows Table */}
        <div className="overflow-x-auto rounded-lg border border-carbon-700 bg-carbon-900">
          <table className="w-full text-left text-xs text-zinc-300">
            <thead className="border-b border-carbon-700 bg-carbon-850 font-mono text-zinc-400">
              <tr>
                <th className="px-3 py-3 w-10 text-center">Select</th>
                <th className="px-3 py-3 w-14 text-zinc-400">Line</th>
                <th className="px-3 py-3">Task ID</th>
                <th className="px-3 py-3">Function Name</th>
                <th className="px-3 py-3">Status</th>
                <th className="px-3 py-3">Reasons / Errors</th>
                <th className="px-3 py-3">Expected Output</th>
                <th className="px-3 py-3">Runtime</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-carbon-700 font-mono">
              {filteredRows.length === 0 ? (
                <tr>
                  <td colSpan={8} className="p-6 text-center text-zinc-400 font-sans">
                    No rows match current filter &quot;{filter}&quot;{searchTerm ? ` and search "${searchTerm}"` : ''}.
                  </td>
                </tr>
              ) : (
                filteredRows.map((row) => {
                  const isSelectable = row.status === 'valid' && !readOnly
                  const isSelected = shownSelection.includes(row.row_number)
                  const disabledTitle = readOnly
                    ? `Revision ${shown.revision} is read-only. Switch to the latest revision to change the selection.`
                    : row.status === 'invalid'
                      ? `Row ${row.row_number} is invalid and cannot be selected: ${row.reasons?.join('; ') || 'Validation error'}`
                      : row.status === 'preview_only'
                      ? `Row ${row.row_number} is preview only: Link reference Python source before selecting.`
                      : null

                  return (
                    <tr
                      key={row.row_number}
                      className={`hover:bg-carbon-850 transition ${
                        isSelected ? 'bg-carbon-800' : ''
                      } ${row.status === 'invalid' ? 'bg-red-950/10' : ''}`}
                    >
                      <td className="px-3 py-2 text-center">
                        <input
                          type="checkbox"
                          aria-label={`Select row ${row.row_number}`}
                          title={isSelectable ? `Select row ${row.row_number}` : disabledTitle}
                          checked={isSelected}
                          disabled={!isSelectable}
                          onChange={() => handleToggleRow(row.row_number)}
                          className="rounded border-carbon-700 bg-carbon-850 text-zinc-200 focus:ring-zinc-300 disabled:opacity-30 cursor-pointer disabled:cursor-not-allowed"
                        />
                      </td>
                      <td className="px-3 py-2 text-zinc-400 font-mono">{row.row_number}</td>
                      <td className="px-3 py-2 whitespace-nowrap text-zinc-200">
                        {row.task_id || <span className="text-zinc-400">—</span>}
                      </td>
                      <td className="px-3 py-2 whitespace-nowrap font-semibold text-zinc-100">
                        {row.function_name || <span className="text-red-400 italic">missing</span>}
                      </td>
                      <td className="px-3 py-2 whitespace-nowrap">
                        {row.status === 'valid' && <Badge variant="success">Valid</Badge>}
                        {row.status === 'invalid' && <Badge variant="warning">Invalid</Badge>}
                        {row.status === 'preview_only' && <Badge variant="neutral">Preview only</Badge>}
                      </td>
                      <td className="px-3 py-2 max-w-xs text-xs">
                        {row.reasons && row.reasons.length > 0 ? (
                          <ul className="list-disc pl-4 text-zinc-400 space-y-0.5">
                            {row.reasons.map((reason, i) => (
                              <li
                                key={i}
                                className={
                                  row.status === 'invalid'
                                    ? 'text-red-300 font-sans'
                                    : 'text-amber-300/90 font-sans'
                                }
                              >
                                {reason}
                              </li>
                            ))}
                          </ul>
                        ) : row.status === 'invalid' ? (
                          <span className="text-red-300 font-sans text-[11px]">
                            Invalid: Row failed validation criteria
                          </span>
                        ) : row.status === 'preview_only' ? (
                          <span className="text-amber-300/90 font-sans text-[11px]">
                            Preview only: Reference source required for execution
                          </span>
                        ) : (
                          <span className="text-emerald-400/80 font-sans text-[11px]">
                            Valid test case ready for selection
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-2 max-w-xs truncate text-emerald-300">
                        {row.expected_output !== undefined && (row.expected_output !== null || row.expected_output_provenance === 'csv') ? (
                          <span title={JSON.stringify(row.expected_output)}>
                            {JSON.stringify(row.expected_output)}{' '}
                            {row.expected_output_provenance && (
                              <span className="text-[10px] text-zinc-400 ml-1">
                                ({row.expected_output_provenance})
                              </span>
                            )}
                          </span>
                        ) : (
                          <span className="text-zinc-400">Not provided</span>
                        )}
                      </td>
                      <td className="px-3 py-2 text-zinc-400 text-[11px]">
                        {row.runtime_status ?? 'N/A'}
                        {row.runtime_reason && <p>{row.runtime_reason}</p>}
                        <details className="mt-1 min-w-32 max-w-sm">
                          <summary className="cursor-pointer text-zinc-200">Row {row.row_number} details</summary>
                          <p>Source origin · {row.source_origin ?? (row.has_embedded_source ? 'embedded' : 'N/A')}</p>
                          <p className="break-all">Source SHA-256 · {row.source_sha256 ?? 'N/A'}</p>
                          {row.embedded_source_preview && (
                            <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words text-zinc-200">{row.embedded_source_preview}</pre>
                          )}
                        </details>
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
