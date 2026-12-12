import { useRef, useState } from 'react'
import { FileUp, FileText, Sparkles, X, AlertCircle, Loader2, RotateCcw } from 'lucide-react'
import { SAMPLE_BENCHMARK_CSV } from './column-mapping'
import { CSV_LIMITS_TEXT, fileFieldErrors } from './dataset-errors'

const DELIMITER_OPTIONS = [
  { value: '', label: 'Detect automatically' },
  { value: ',', label: 'Comma (,)' },
  { value: ';', label: 'Semicolon (;)' },
]

function toCsvBlob(text) {
  return new Blob([text], { type: 'text/csv' })
}

/**
 * Step 1 (FR-CSV-001): choose a CSV file. The file bytes are sent unchanged to the server preview;
 * the browser does not parse them. Server `fields` errors about the file are listed under the input.
 */
export function CsvUploadCard({
  file,
  delimiter,
  onDelimiterChange,
  onSelectFile,
  onClear,
  onRetry,
  previewing = false,
  previewError = null,
  rowCount = null,
}) {
  const [dragOver, setDragOver] = useState(false)
  const [pasteMode, setPasteMode] = useState(false)
  const [pastedText, setPastedText] = useState('')
  const [localError, setLocalError] = useState(null)
  const fileInputRef = useRef(null)

  const fileErrors = fileFieldErrors(previewError?.fields)
  const delimiterError = previewError?.fields?.delimiter

  function choose(blob, name) {
    setLocalError(null)
    onSelectFile(blob, name)
  }

  function handleFileChange(event) {
    const chosen = event.target.files?.[0]
    if (chosen) choose(chosen, chosen.name)
  }

  function handleDrop(event) {
    event.preventDefault()
    setDragOver(false)
    const dropped = event.dataTransfer.files?.[0]
    if (dropped) choose(dropped, dropped.name)
  }

  function handlePasteSubmit() {
    if (!pastedText.trim()) {
      setLocalError('Enter or paste CSV text first.')
      return
    }
    choose(toCsvBlob(pastedText), 'pasted_data.csv')
  }

  function handleClear() {
    setLocalError(null)
    setPastedText('')
    if (fileInputRef.current) fileInputRef.current.value = ''
    onClear()
  }

  return (
    <section
      data-tour="datasets-upload"
      aria-labelledby="csv-upload-title"
      className="rounded-2xl border border-slate-700 bg-slate-900 p-6 md:p-8 space-y-6"
    >
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 border-b border-slate-800 pb-4">
        <div>
          <h2 id="csv-upload-title" className="text-xl font-semibold text-white">Step 1: Upload CSV Dataset</h2>
          <p className="text-sm text-slate-400 mt-1">
            The server reads and checks your file, then shows a preview. Nothing is saved until you import.
          </p>
        </div>
        <button
          type="button"
          onClick={() => choose(toCsvBlob(SAMPLE_BENCHMARK_CSV), 'sample_benchmark.csv')}
          className="inline-flex items-center gap-1.5 self-start sm:self-auto rounded-lg border border-indigo-500/40 bg-indigo-950/40 px-3 py-1.5 text-xs font-medium text-indigo-300 hover:bg-indigo-900/50 hover:text-indigo-200 transition"
        >
          <Sparkles size={14} aria-hidden="true" />
          Use sample CSV (example only)
        </button>
      </div>

      <div className="max-w-xs space-y-1">
        <label htmlFor="csv-delimiter-select" className="block text-xs font-medium text-slate-300">Delimiter</label>
        <select
          id="csv-delimiter-select"
          value={delimiter}
          onChange={(event) => onDelimiterChange(event.target.value)}
          aria-invalid={delimiterError ? 'true' : undefined}
          aria-describedby={delimiterError ? 'csv-delimiter-error' : undefined}
          className={`w-full rounded-lg border bg-slate-950 px-3 py-1.5 text-xs text-slate-200 focus:outline-none focus:border-indigo-500 ${
            delimiterError ? 'border-rose-500' : 'border-slate-700'
          }`}
        >
          {DELIMITER_OPTIONS.map((option) => (
            <option key={option.value || 'auto'} value={option.value}>{option.label}</option>
          ))}
        </select>
        {delimiterError && (
          <p id="csv-delimiter-error" className="text-xs text-rose-300">{delimiterError}</p>
        )}
      </div>

      {localError && (
        <p role="alert" className="flex items-start gap-2 rounded-lg border border-rose-800/80 bg-rose-950/50 p-3 text-sm text-rose-300">
          <AlertCircle size={16} className="shrink-0 mt-0.5" aria-hidden="true" />
          {localError}
        </p>
      )}

      {previewError && (
        <div role="alert" className="space-y-2 rounded-lg border border-rose-800/80 bg-rose-950/50 p-4 text-sm text-rose-300">
          <div className="flex items-start gap-2">
            <AlertCircle size={18} className="shrink-0 mt-0.5 text-rose-400" aria-hidden="true" />
            <p className="font-medium">{previewError.message}</p>
          </div>
          {fileErrors.filter(({ key }) => key !== 'delimiter').length > 0 && (
            <ul aria-label="File errors from the server" className="list-disc pl-8 text-xs space-y-0.5">
              {fileErrors.filter(({ key }) => key !== 'delimiter').map(({ key, label, message }) => (
                <li key={key}><span className="font-semibold">{label}:</span> {message}</li>
              ))}
            </ul>
          )}
          {file && (
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex items-center gap-1 rounded border border-rose-700 px-2 py-1 text-xs hover:bg-rose-900/50"
            >
              <RotateCcw size={12} aria-hidden="true" /> Retry preview
            </button>
          )}
        </div>
      )}

      {!file ? (
        <div className="space-y-4">
          <div
            onDragOver={(event) => {
              event.preventDefault()
              setDragOver(true)
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={handleDrop}
            className={`flex flex-col items-center justify-center rounded-xl border-2 border-dashed p-8 text-center transition ${
              dragOver ? 'border-indigo-500 bg-indigo-950/30' : 'border-slate-700 bg-slate-950/50 hover:border-slate-600'
            }`}
          >
            <div className="p-3 rounded-full bg-slate-800 text-indigo-400 mb-3">
              <FileUp size={28} aria-hidden="true" />
            </div>
            <p className="text-sm font-medium text-slate-200 mb-1">
              Drag and drop your CSV file here, or{' '}
              <label htmlFor="csv-file-input" className="cursor-pointer text-indigo-400 hover:text-indigo-300 hover:underline">
                browse files
              </label>
            </p>
            <p className="text-xs text-slate-400">{CSV_LIMITS_TEXT}</p>
            <input
              id="csv-file-input"
              ref={fileInputRef}
              type="file"
              accept=".csv,text/csv"
              onChange={handleFileChange}
              className="sr-only"
            />
          </div>

          <div className="text-center">
            <button
              type="button"
              aria-expanded={pasteMode}
              onClick={() => setPasteMode(!pasteMode)}
              className="text-xs text-slate-400 hover:text-indigo-300 hover:underline"
            >
              {pasteMode ? 'Hide raw text input' : 'Or paste CSV text directly'}
            </button>
          </div>

          {pasteMode && (
            <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-950 p-4">
              <label htmlFor="csv-paste-textarea" className="block text-xs font-medium text-slate-300">
                Paste CSV content
              </label>
              <textarea
                id="csv-paste-textarea"
                rows={5}
                value={pastedText}
                onChange={(event) => setPastedText(event.target.value)}
                placeholder="task_id,function_name,expected_output&#10;P01,square,25"
                className="w-full font-mono text-xs rounded-lg border border-slate-700 bg-slate-900 p-3 text-slate-200 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
              />
              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={handlePasteSubmit}
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500"
                >
                  Preview pasted CSV
                </button>
              </div>
            </div>
          )}
        </div>
      ) : (
        <div className="flex items-center justify-between rounded-xl border border-indigo-900/60 bg-indigo-950/20 p-4">
          <div className="flex items-center gap-3">
            <div className="p-2.5 rounded-lg bg-indigo-900/40 text-indigo-300">
              <FileText size={22} aria-hidden="true" />
            </div>
            <div>
              <p className="text-sm font-medium text-white">{file.name}</p>
              <p className="text-xs text-slate-400 mt-0.5" aria-live="polite">
                {(file.sizeBytes / 1024).toFixed(1)} KB
                {previewing && (
                  <span className="ml-2 inline-flex items-center gap-1 text-indigo-300">
                    <Loader2 size={12} className="animate-spin" aria-hidden="true" /> Checking file on the server…
                  </span>
                )}
                {!previewing && Number.isInteger(rowCount) && ` · ${rowCount.toLocaleString()} data rows`}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={handleClear}
            className="flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 text-xs text-slate-300 hover:bg-slate-800 hover:text-white"
          >
            <X size={14} aria-hidden="true" />
            Change file
          </button>
        </div>
      )}
    </section>
  )
}
