import { FileSpreadsheet, Loader2, RotateCcw, Search } from 'lucide-react'
import { RUN_STATUSES, STRATEGY_KEYS, hasActiveHistoryFilters } from './report-metrics'

const selectClass =
  'w-full rounded-md border bg-carbon-950 px-2.5 py-1.5 text-zinc-100 focus:border-zinc-400 focus:outline-none'
const exportButtonClass =
  'inline-flex min-h-8 items-center gap-1.5 rounded-md border border-carbon-600 bg-carbon-800 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-carbon-700 hover:text-white transition cursor-pointer disabled:cursor-not-allowed disabled:opacity-50'

function Field({ id, label, error, children }) {
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-[11px] font-medium text-zinc-400">
        {label}
      </label>
      {children}
      {error && (
        <p id={`${id}-error`} className="mt-1 text-[11px] text-red-300">
          {error}
        </p>
      )}
    </div>
  )
}

/**
 * FR-RPT-003 filters for `GET /reports/history`, `GET /reports/results` KPIs, and FR-RPT-005 server CSV exports.
 * `fieldErrors` are the server's 422 `fields` (status, strategy, from, to, ...), shown beside the inputs.
 */
export function ResultsFiltersBar({
  filters,
  onFilterChange = () => {},
  onResetFilters = () => {},
  availableModels = [],
  availableProviders = [],
  snapshots = [],
  selectedSnapshotId = 'ALL',
  onSnapshotChange = null,
  fieldErrors = {},
  onExportRunsCsv = () => {},
  onExportStrategyCsv = () => {},
  exporting = null,
  exportDisabled = false,
  total = null,
}) {
  const set = (key) => (event) => onFilterChange({ ...filters, [key]: event.target.value })
  const border = (key) => (fieldErrors[key] ? 'border-red-600' : 'border-carbon-600')
  const describedBy = (key) => (fieldErrors[key] ? `filter-${key}-error` : undefined)
  const hasSnapshotFilter = Boolean(onSnapshotChange && selectedSnapshotId !== 'ALL')

  return (
    <div className="space-y-3.5 rounded-lg border border-carbon-700 bg-carbon-850 p-4" data-testid="results-filters-bar">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h2 className="text-sm font-semibold text-zinc-100">Run history filters</h2>
          <p className="text-xs text-zinc-400">Filters are applied by the server to history rows, KPI summaries, and CSV exports.</p>
        </div>
        <div className="flex flex-col items-start gap-1 sm:items-end" data-tour="reports-export">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={onExportRunsCsv}
              disabled={exportDisabled || exporting !== null}
              data-testid="export-csv-btn"
              className={exportButtonClass}
              title="Download the server-built CSV of filtered history runs"
            >
              {exporting === 'runs' ? (
                <Loader2 size={14} className="animate-spin" aria-hidden="true" />
              ) : (
                <FileSpreadsheet size={14} className="text-emerald-400" aria-hidden="true" />
              )}
              <span>Export filtered runs CSV</span>
            </button>
            <button
              type="button"
              onClick={onExportStrategyCsv}
              disabled={exportDisabled || exporting !== null}
              data-testid="export-strategy-csv-btn"
              className={exportButtonClass}
              title="Download the server-built strategy comparison CSV"
            >
              {exporting === 'strategy' ? (
                <Loader2 size={14} className="animate-spin" aria-hidden="true" />
              ) : (
                <FileSpreadsheet size={14} className="text-zinc-300" aria-hidden="true" />
              )}
              <span>Export strategy CSV</span>
            </button>
          </div>
          <p data-testid="export-filter-note" className="text-[11px] text-zinc-500">
            The filtered runs CSV contains only the runs that match the filters below.
          </p>
        </div>
      </div>

      <div className="flex flex-col gap-2.5 sm:flex-row sm:items-end">
        <div className="relative flex-1">
          <label htmlFor="filter-search" className="mb-1 block text-[11px] font-medium text-zinc-400">
            Search runs
          </label>
          <div className="relative">
            <Search
              size={13}
              aria-hidden="true"
              className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-zinc-500"
            />
            <input
              id="filter-search"
              type="text"
              data-testid="search-results-input"
              value={filters.search ?? ''}
              onChange={set('search')}
              maxLength={128}
              placeholder="Search by run ID, function, model, or experiment…"
              className={`${selectClass} ${border('search')} pl-8 text-xs`}
            />
          </div>
        </div>

        {onSnapshotChange && snapshots.length > 0 && (
          <div className="sm:w-52">
            <Field id="filter-snapshot" label="Snapshot" error={fieldErrors.snapshot_id}>
              <select
                id="filter-snapshot"
                data-testid="filter-snapshot-select"
                value={selectedSnapshotId}
                onChange={(event) => onSnapshotChange(event.target.value)}
                className={`${selectClass} ${border('snapshot_id')} text-xs`}
              >
                <option value="ALL">All snapshots</option>
                {snapshots.map((snap, idx) => (
                  <option key={snap.id} value={snap.id}>
                    {snap.snapshot_number ? `Snapshot #${snap.snapshot_number}` : `Snapshot #${idx + 1}`}
                  </option>
                ))}
              </select>
            </Field>
          </div>
        )}
      </div>

      <div className="grid grid-cols-2 gap-2.5 text-xs sm:grid-cols-4 lg:grid-cols-7 sm:gap-3" data-tour="reports-filters">
        <Field id="filter-status" label="Status" error={fieldErrors.status}>
          <select
            id="filter-status"
            data-testid="filter-status-select"
            value={filters.status}
            onChange={set('status')}
            aria-invalid={Boolean(fieldErrors.status)}
            aria-describedby={describedBy('status')}
            className={`${selectClass} ${border('status')}`}
          >
            <option value="ALL">All statuses</option>
            {RUN_STATUSES.map((status) => (
              <option key={status} value={status}>
                {status}
              </option>
            ))}
          </select>
        </Field>
        <Field id="filter-strategy" label="Strategy" error={fieldErrors.strategy}>
          <select
            id="filter-strategy"
            data-testid="filter-strategy-select"
            value={filters.strategy}
            onChange={set('strategy')}
            aria-invalid={Boolean(fieldErrors.strategy)}
            aria-describedby={describedBy('strategy')}
            className={`${selectClass} ${border('strategy')}`}
          >
            <option value="ALL">All strategies</option>
            {STRATEGY_KEYS.map((key) => (
              <option key={key} value={key}>
                {key}
              </option>
            ))}
          </select>
        </Field>
        <Field id="filter-provider" label="Provider" error={fieldErrors.provider}>
          <select
            id="filter-provider"
            data-testid="filter-provider-select"
            value={filters.provider}
            onChange={set('provider')}
            className={`${selectClass} ${border('provider')}`}
          >
            <option value="ALL">All providers</option>
            {availableProviders.map((provider) => (
              <option key={provider} value={provider}>
                {provider}
              </option>
            ))}
          </select>
        </Field>
        <Field id="filter-model" label="Model" error={fieldErrors.model}>
          <select
            id="filter-model"
            data-testid="filter-model-select"
            value={filters.model}
            onChange={set('model')}
            className={`${selectClass} ${border('model')}`}
          >
            <option value="ALL">All models</option>
            {availableModels.map((model) => (
              <option key={model} value={model}>
                {model}
              </option>
            ))}
          </select>
        </Field>
        <Field id="filter-function" label="Function" error={fieldErrors.function_name}>
          <input
            id="filter-function"
            type="text"
            data-testid="filter-function-input"
            value={filters.functionName}
            onChange={set('functionName')}
            maxLength={128}
            placeholder="Exact function name"
            className={`${selectClass} ${border('function_name')}`}
          />
        </Field>
        <Field id="filter-from" label="From (UTC)" error={fieldErrors.from}>
          <input
            id="filter-from"
            type="date"
            data-testid="filter-from-input"
            value={filters.from}
            onChange={set('from')}
            aria-invalid={Boolean(fieldErrors.from)}
            aria-describedby={describedBy('from')}
            className={`${selectClass} ${border('from')}`}
          />
        </Field>
        <Field id="filter-to" label="To (UTC)" error={fieldErrors.to}>
          <input
            id="filter-to"
            type="date"
            data-testid="filter-to-input"
            value={filters.to}
            onChange={set('to')}
            aria-invalid={Boolean(fieldErrors.to)}
            aria-describedby={describedBy('to')}
            className={`${selectClass} ${border('to')}`}
          />
        </Field>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-carbon-700 pt-2 text-xs text-zinc-400 tabular-nums">
        <span className="font-mono text-zinc-300 tabular-nums" data-testid="history-total" aria-live="polite">
          {total === null ? 'Counting runs…' : `${total} matching run${total === 1 ? '' : 's'}`}
        </span>
        {(hasActiveHistoryFilters(filters) || hasSnapshotFilter) && (
          <button
            type="button"
            onClick={onResetFilters}
            data-testid="reset-filters-btn"
            className="inline-flex cursor-pointer items-center gap-1 text-xs text-zinc-200 underline hover:text-white"
          >
            <RotateCcw size={13} aria-hidden="true" /> Reset filters
          </button>
        )}
      </div>
    </div>
  )
}
