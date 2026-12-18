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
      className="rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5 space-y-6"
    >
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 border-b border-carbon-700 pb-4">
        <div>
          <h2 id="csv-upload-title" className="text-xl font-semibold text-zinc-100">Step 1: Upload CSV Dataset</h2>
          <p className="text-sm text-zinc-400 mt-1">
            The server reads and checks your file, then shows a preview. Nothing is saved until you import.
          </p>
        </div>
        <button
          type="button"
          onClick={() => choose(toCsvBlob(SAMPLE_BENCHMARK_CSV), 'sample_benchmark.csv')}
          className="inline-flex items-center gap-1.5 self-start sm:self-auto rounded-lg border border-zinc-500 bg-carbon-800 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-carbon-800 hover:text-zinc-200 transition"
        >
          <Sparkles size={14} aria-hidden="true" />
          Use sample CSV (example only)
        </button>
      </div>

      <div className="max-w-xs space-y-1">
        <label htmlFor="csv-delimiter-select" className="block text-xs font-medium text-zinc-300">Delimiter</label>
        <select
          id="csv-delimiter-select"
          value={delimiter}
          onChange={(event) => onDelimiterChange(event.target.value)}
          aria-invalid={delimiterError ? 'true' : undefined}
          aria-describedby={delimiterError ? 'csv-delimiter-error' : undefined}
          className={`w-full rounded-lg border bg-carbon-900 px-3 py-1.5 text-xs text-zinc-200 focus:outline-none focus:border-zinc-300 ${
            delimiterError ? 'border-red-500' : 'border-carbon-700'
          }`}
        >
          {DELIMITER_OPTIONS.map((option) => (
            <option key={option.value || 'auto'} value={option.value}>{option.label}</option>
          ))}
        </select>
        {delimiterError && (
          <p id="csv-delimiter-error" className="text-xs text-red-300">{delimiterError}</p>
        )}
      </div>

      {localError && (
        <p role="alert" className="flex items-start gap-2 rounded-lg border border-red-800/80 bg-red-950/50 p-3 text-sm text-red-300">
          <AlertCircle size={16} className="shrink-0 mt-0.5" aria-hidden="true" />
          {localError}
        </p>
      )}

      {previewError && (
        <div role="alert" className="space-y-2 rounded-lg border border-red-800/80 bg-red-950/50 p-4 text-sm text-red-300">
          <div className="flex items-start gap-2">
            <AlertCircle size={18} className="shrink-0 mt-0.5 text-red-400" aria-hidden="true" />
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
              className="inline-flex items-center gap-1 rounded border border-red-700 px-2 py-1 text-xs hover:bg-red-900/50"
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
            className={`flex flex-col items-center justify-center rounded-lg border-2 border-dashed p-6 text-center transition ${
              dragOver ? 'border-zinc-500 bg-carbon-800' : 'border-carbon-700 bg-carbon-900 hover:border-carbon-600'
            }`}
          >
            <div className="p-3 rounded-full bg-carbon-800 text-zinc-200 mb-3">
              <FileUp size={28} aria-hidden="true" />
            </div>
            <p className="text-sm font-medium text-zinc-200 mb-1">
              Drag and drop your CSV file here, or{' '}
              <label htmlFor="csv-file-input" className="cursor-pointer text-zinc-200 hover:text-zinc-200 hover:underline">
                browse files
              </label>
            </p>
            <p className="text-xs text-zinc-400">{CSV_LIMITS_TEXT}</p>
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
              className="text-xs text-zinc-400 hover:text-zinc-200 hover:underline"
            >
              {pasteMode ? 'Hide raw text input' : 'Or paste CSV text directly'}
            </button>
          </div>

          {pasteMode && (
            <div className="space-y-3 rounded-lg border border-carbon-700 bg-carbon-900 p-4">
              <label htmlFor="csv-paste-textarea" className="block text-xs font-medium text-zinc-300">
                Paste CSV content
              </label>
              <textarea
                id="csv-paste-textarea"
                rows={5}
                value={pastedText}
                onChange={(event) => setPastedText(event.target.value)}
                placeholder="task_id,function_name,expected_output&#10;P01,square,25"
                className="w-full font-mono text-xs rounded-lg border border-carbon-700 bg-carbon-850 p-3 text-zinc-200 placeholder-zinc-500 focus:border-zinc-300 focus:outline-none"
              />
              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={handlePasteSubmit}
                  className="rounded-lg bg-zinc-100 px-4 py-2 text-xs font-medium text-zinc-950 hover:bg-white"
                >
                  Preview pasted CSV
                </button>
              </div>
            </div>
          )}
        </div>
      ) : (
        <div className="flex items-center justify-between rounded-lg border border-zinc-500 bg-carbon-800 p-4">
          <div className="flex items-center gap-3">
            <div className="p-2.5 rounded-lg bg-carbon-800 text-zinc-200">
              <FileText size={22} aria-hidden="true" />
            </div>
            <div>
              <p className="text-sm font-medium text-zinc-100">{file.name}</p>
              <p className="text-xs text-zinc-400 mt-0.5" aria-live="polite">
                {(file.sizeBytes / 1024).toFixed(1)} KB
                {previewing && (
                  <span className="ml-2 inline-flex items-center gap-1 text-zinc-200">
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
            className="flex items-center gap-1 rounded-lg border border-carbon-700 px-2.5 py-1.5 text-xs text-zinc-300 hover:bg-carbon-800 hover:text-white"
          >
            <X size={14} aria-hidden="true" />
            Change file
          </button>
        </div>
      )}
    </section>
  )
}
