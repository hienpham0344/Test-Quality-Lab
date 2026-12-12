import { AlertCircle, Info, Loader2, ShieldAlert, UploadCloud } from 'lucide-react'
import { fileFieldErrors } from './dataset-errors'

/**
 * Step 4 (FR-CSV-002..004/006): `POST /datasets/import` with the same file, the chosen mapping and the
 * delimiter from the preview. Row-level results (valid / invalid / preview_only with reasons) come back
 * from the server and are shown in the dataset view; mapping errors are shown beside the mapping selects.
 */
export function DatasetImportCard({ rowCount = 0, canImport, importing = false, importError = null, onImport }) {
  const fileErrors = fileFieldErrors(importError?.fields)

  return (
    <section aria-labelledby="csv-import-title" className="rounded-2xl border border-slate-700 bg-slate-900 p-6 md:p-8 space-y-5">
      <div className="border-b border-slate-800 pb-4">
        <h2 id="csv-import-title" className="text-xl font-semibold text-white">Step 4: Import Dataset</h2>
        <p className="text-sm text-slate-400 mt-1">
          The server maps every row, checks it, and saves dataset revision 1. Invalid rows stay visible with their reasons and do not block valid rows.
        </p>
      </div>

      {importError && (
        <div role="alert" className="space-y-2 rounded-lg border border-rose-800/80 bg-rose-950/50 p-4 text-sm text-rose-300">
          <div className="flex items-start gap-2">
            <AlertCircle size={18} className="shrink-0 mt-0.5 text-rose-400" aria-hidden="true" />
            <p className="font-medium">{importError.message}</p>
          </div>
          {fileErrors.length > 0 && (
            <ul aria-label="Row errors from the server" className="list-disc pl-8 text-xs space-y-0.5">
              {fileErrors.map(({ key, label, message }) => (
                <li key={key}><span className="font-semibold">{label}:</span> {message}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div className="flex items-start gap-2 rounded-lg border border-amber-800/60 bg-amber-950/30 p-3 text-xs text-amber-200/90">
        <ShieldAlert size={16} className="shrink-0 mt-0.5 text-amber-400" aria-hidden="true" />
        <p>
          Python code embedded in the CSV is never run. It is only checked statically, because running untrusted code is
          disabled until the sandbox security review passes (FR-CSV-005). Runtime results show N/A.
        </p>
      </div>

      <div className="flex items-start gap-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-400">
        <Info size={16} className="text-indigo-400 shrink-0 mt-0.5" aria-hidden="true" />
        <p>Each import creates a new immutable dataset. Later row selections and reference links create new revisions.</p>
      </div>

      <div className="flex justify-end pt-2">
        <button
          type="button"
          onClick={onImport}
          disabled={!canImport || importing}
          className="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-indigo-600 px-6 text-sm font-medium text-white hover:bg-indigo-500 focus-visible:outline-2 focus-visible:outline-indigo-300 disabled:opacity-50 transition"
        >
          {importing ? (
            <><Loader2 size={16} className="animate-spin" aria-hidden="true" /> Importing dataset…</>
          ) : (
            <><UploadCloud size={16} aria-hidden="true" /> Import dataset ({rowCount} rows)</>
          )}
        </button>
      </div>
    </section>
  )
}
