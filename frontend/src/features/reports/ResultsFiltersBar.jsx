import { FileSpreadsheet, Loader2, RotateCcw } from 'lucide-react'
import { RUN_STATUSES, STRATEGY_KEYS, filtersIgnoredByExport, hasActiveHistoryFilters } from './report-metrics'

const selectClass = 'w-full rounded-lg border bg-slate-950 px-2.5 py-1.5 text-slate-200 focus:border-indigo-500 focus:outline-none'
const exportButtonClass = 'inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 hover:text-white transition cursor-pointer disabled:cursor-not-allowed disabled:opacity-50'

function Field({ id, label, error, children }) {
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-[11px] font-medium text-slate-400">{label}</label>
      {children}
      {error && <p id={`${id}-error`} className="mt-1 text-[11px] text-rose-300">{error}</p>}
    </div>
  )
}

/**
 * FR-RPT-003 filters for `GET /reports/history` and FR-RPT-005 server CSV exports.
 * `fieldErrors` are the server's 422 `fields` (status, strategy, from, to, ...), shown beside the inputs.
 */
export function ResultsFiltersBar({
  filters,
  onFilterChange = () => {},
  onResetFilters = () => {},
  availableModels = [],
  availableProviders = [],
  fieldErrors = {},
  onExportRunsCsv = () => {},
  onExportStrategyCsv = () => {},
  exporting = null,
  exportDisabled = false,
  total = null,
}) {
  const set = (key) => (event) => onFilterChange({ ...filters, [key]: event.target.value })
  const border = (key) => (fieldErrors[key] ? 'border-rose-600' : 'border-slate-700')
  const describedBy = (key) => (fieldErrors[key] ? `filter-${key}-error` : undefined)
  const ignored = filtersIgnoredByExport(filters)

  return (
    <div className="space-y-3.5 rounded-xl border border-slate-800 bg-slate-900/90 p-4" data-testid="results-filters-bar">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h2 className="text-sm font-semibold text-white">Run history filters</h2>
          <p className="text-xs text-slate-400">Filters are applied by the server to your own runs only.</p>
        </div>
        <div className="flex flex-col items-start gap-1 sm:items-end" data-tour="reports-export">
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={onExportRunsCsv} disabled={exportDisabled || exporting !== null}
              data-testid="export-runs-csv-btn" className={exportButtonClass}
              title="Download the server-built runs CSV">
              {exporting === 'runs'
                ? <Loader2 size={14} className="animate-spin" aria-hidden="true" />
                : <FileSpreadsheet size={14} className="text-emerald-400" aria-hidden="true" />}
              <span>Export runs CSV</span>
            </button>
            <button type="button" onClick={onExportStrategyCsv} disabled={exportDisabled || exporting !== null}
              data-testid="export-strategy-csv-btn" className={exportButtonClass}
              title="Download the server-built strategy comparison CSV">
              {exporting === 'strategy'
                ? <Loader2 size={14} className="animate-spin" aria-hidden="true" />
                : <FileSpreadsheet size={14} className="text-indigo-400" aria-hidden="true" />}
              <span>Export strategy CSV</span>
            </button>
          </div>
          {ignored.length > 0 && (
            <p data-testid="export-filter-note" className="text-[11px] text-slate-500">
              The runs CSV applies status, strategy and model only (not {ignored.join(', ')}).
            </p>
          )}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-2.5 text-xs sm:grid-cols-4 lg:grid-cols-7 sm:gap-3" data-tour="reports-filters">
        <Field id="filter-status" label="Status" error={fieldErrors.status}>
          <select id="filter-status" data-testid="filter-status-select" value={filters.status} onChange={set('status')}
            aria-invalid={Boolean(fieldErrors.status)} aria-describedby={describedBy('status')} className={`${selectClass} ${border('status')}`}>
            <option value="ALL">All statuses</option>
            {RUN_STATUSES.map((status) => <option key={status} value={status}>{status}</option>)}
          </select>
        </Field>
        <Field id="filter-strategy" label="Strategy" error={fieldErrors.strategy}>
          <select id="filter-strategy" data-testid="filter-strategy-select" value={filters.strategy} onChange={set('strategy')}
            aria-invalid={Boolean(fieldErrors.strategy)} aria-describedby={describedBy('strategy')} className={`${selectClass} ${border('strategy')}`}>
            <option value="ALL">All strategies</option>
            {STRATEGY_KEYS.map((key) => <option key={key} value={key}>{key}</option>)}
          </select>
        </Field>
        <Field id="filter-provider" label="Provider" error={fieldErrors.provider}>
          <select id="filter-provider" data-testid="filter-provider-select" value={filters.provider} onChange={set('provider')}
            className={`${selectClass} ${border('provider')}`}>
            <option value="ALL">All providers</option>
            {availableProviders.map((provider) => <option key={provider} value={provider}>{provider}</option>)}
          </select>
        </Field>
        <Field id="filter-model" label="Model" error={fieldErrors.model}>
          <select id="filter-model" data-testid="filter-model-select" value={filters.model} onChange={set('model')}
            className={`${selectClass} ${border('model')}`}>
            <option value="ALL">All models</option>
            {availableModels.map((model) => <option key={model} value={model}>{model}</option>)}
          </select>
        </Field>
        <Field id="filter-function" label="Function" error={fieldErrors.function_name}>
          <input id="filter-function" type="text" data-testid="filter-function-input" value={filters.functionName}
            onChange={set('functionName')} maxLength={128} placeholder="Exact function name"
            className={`${selectClass} ${border('function_name')}`} />
        </Field>
        <Field id="filter-from" label="From (UTC)" error={fieldErrors.from}>
          <input id="filter-from" type="date" data-testid="filter-from-input" value={filters.from} onChange={set('from')}
            aria-invalid={Boolean(fieldErrors.from)} aria-describedby={describedBy('from')} className={`${selectClass} ${border('from')}`} />
        </Field>
        <Field id="filter-to" label="To (UTC)" error={fieldErrors.to}>
          <input id="filter-to" type="date" data-testid="filter-to-input" value={filters.to} onChange={set('to')}
            aria-invalid={Boolean(fieldErrors.to)} aria-describedby={describedBy('to')} className={`${selectClass} ${border('to')}`} />
        </Field>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-2 text-xs text-slate-400">
        <span className="font-mono text-slate-300" data-testid="history-total" aria-live="polite">
          {total === null ? 'Counting runs…' : `${total} matching run${total === 1 ? '' : 's'}`}
        </span>
        {hasActiveHistoryFilters(filters) && (
          <button type="button" onClick={onResetFilters} data-testid="reset-filters-btn"
            className="inline-flex cursor-pointer items-center gap-1 text-xs text-indigo-400 hover:text-indigo-300">
            <RotateCcw size={13} aria-hidden="true" /> Reset filters
          </button>
        )}
      </div>
    </div>
  )
}
