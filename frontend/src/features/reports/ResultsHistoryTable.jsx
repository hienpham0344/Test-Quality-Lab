import { AlertCircle, ChevronLeft, ChevronRight, Eye, Layers, RefreshCw, RotateCcw, Trash2 } from 'lucide-react'
import { ExecutionStatusBadge } from '../executions/ExecutionStatusBadge'
import { ExecutionMetricBadge } from '../executions/ExecutionMetricBadge'
import { formatDate } from '../../lib/format-date'
import { ACTIVE_RUN_STATUSES } from './report-metrics'

const pagerButton = 'inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-40'

function StateBox({ testId, icon: Icon, title, children, tone = 'text-indigo-400' }) {
  return (
    <div data-testid={testId}
      className="flex flex-col items-center justify-center rounded-xl border border-dashed border-slate-800 bg-slate-900/50 p-12 text-center">
      <div className={`mb-3 flex h-12 w-12 items-center justify-center rounded-xl border border-slate-700 bg-slate-800/80 ${tone}`}>
        <Icon size={24} aria-hidden="true" />
      </div>
      <h3 className="text-base font-semibold text-white">{title}</h3>
      {children}
    </div>
  )
}

/**
 * FR-RPT-003 run history from `GET /reports/history` (server filters, `X-Total-Count` paging).
 * Metric badges come from `/reports/results` for the same run id (0.0 / N/A / FAILED / TIMEOUT stay distinct).
 * FR-RPT-006: "Delete" opens the in-app confirmation; active runs cannot be deleted (UC-13 exception flow).
 */
export function ResultsHistoryTable({
  items = [],
  total = 0,
  offset = 0,
  limit = 25,
  isLoading = false,
  error = null,
  errorMessage = '',
  onRetry = () => {},
  hasActiveFilters = false,
  onResetFilters = () => {},
  onPageChange = () => {},
  resultsById = new Map(),
  onInspectRun = () => {},
  onDeleteRun = () => {},
}) {
  let body
  if (isLoading) {
    body = (
      <div data-testid="history-loading" aria-busy="true" className="rounded-xl border border-slate-800 bg-slate-900 p-6 text-sm text-slate-400">
        Loading run history…
      </div>
    )
  } else if (error) {
    body = (
      <div data-testid="history-error" role="alert" className="rounded-xl border border-rose-800/80 bg-rose-950/30 p-6 text-center">
        <AlertCircle size={28} className="mx-auto mb-2 text-rose-400" aria-hidden="true" />
        <h3 className="text-sm font-semibold text-white">Failed to load run history</h3>
        <p className="mx-auto mt-1 max-w-md text-xs text-rose-300">{errorMessage}</p>
        <button type="button" onClick={onRetry}
          className="mt-4 inline-flex items-center gap-2 rounded-lg bg-slate-800 px-4 py-2 text-xs font-medium text-white hover:bg-slate-700">
          <RefreshCw size={14} aria-hidden="true" /> Retry
        </button>
      </div>
    )
  } else if (items.length === 0 && !hasActiveFilters && offset === 0) {
    body = (
      <StateBox testId="results-empty-state" icon={Layers} title="No runs yet">
        <p className="mt-1 max-w-sm text-sm text-slate-400">
          Start a generation from an approved experiment snapshot. Its runs and their metrics appear here.
        </p>
      </StateBox>
    )
  } else if (items.length === 0) {
    body = (
      <StateBox testId="results-no-matches-state" icon={Layers} title="No runs match these filters" tone="text-amber-400">
        <p className="mt-1 max-w-sm text-sm text-slate-400">Change or clear the filters to see more runs.</p>
        <button type="button" onClick={onResetFilters} data-testid="no-matches-reset-btn"
          className="mt-4 inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500">
          <RotateCcw size={14} aria-hidden="true" /> Reset filters
        </button>
      </StateBox>
    )
  } else {
    const first = offset + 1
    const last = offset + items.length
    body = (
      <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900/90 shadow-sm" data-testid="results-history-table">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs text-slate-200">
            <caption className="sr-only">Run history</caption>
            <thead className="border-b border-slate-800 bg-slate-950/70 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              <tr>
                <th scope="col" className="px-4 py-3">Run</th>
                <th scope="col" className="px-3 py-3">Experiment</th>
                <th scope="col" className="px-3 py-3">Status</th>
                <th scope="col" className="px-3 py-3">Model</th>
                <th scope="col" className="px-3 py-3">Strategy</th>
                <th scope="col" className="px-3 py-3 text-center">Coverage</th>
                <th scope="col" className="px-3 py-3 text-center">Mutation</th>
                <th scope="col" className="px-3 py-3">Created</th>
                <th scope="col" className="px-3 py-3">Finished</th>
                <th scope="col" className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80">
              {items.map((item) => {
                const result = resultsById.get(item.run_id)
                const active = ACTIVE_RUN_STATUSES.includes(item.status)
                return (
                  <tr key={item.run_id} data-testid={`result-row-${item.run_id}`} className="hover:bg-slate-800/40">
                    <td className="px-4 py-3">
                      <div className="font-medium text-white">{item.function_name}</div>
                      <div className="mt-0.5 font-mono text-[11px] text-slate-400" title={item.run_id}>
                        {item.run_id.slice(0, 8)} · repeat {item.repeat_index}
                      </div>
                    </td>
                    <td className="px-3 py-3">
                      <div className="max-w-[180px] truncate" title={item.experiment_name}>{item.experiment_name}</div>
                      <div className="text-[11px] text-slate-400">Snapshot #{item.snapshot_number}</div>
                    </td>
                    <td className="whitespace-nowrap px-3 py-3">
                      <ExecutionStatusBadge status={item.status} size="sm" showPulse={false} />
                      {item.error_code && <div className="mt-1 font-mono text-[10px] text-rose-300">{item.error_code}</div>}
                    </td>
                    <td className="whitespace-nowrap px-3 py-3">
                      <div className="text-[11px] text-slate-300">{item.model}</div>
                      <div className="text-[10px] text-slate-500">{item.provider}</div>
                    </td>
                    <td className="px-3 py-3">
                      <span className="rounded border border-indigo-900/60 bg-indigo-950/50 px-1.5 py-0.5 font-mono text-[10px] text-indigo-300">{item.strategy}</span>
                    </td>
                    <td className="whitespace-nowrap px-3 py-3 text-center">
                      <ExecutionMetricBadge value={result?.metrics?.line_coverage ?? null} isRate />
                    </td>
                    <td className="whitespace-nowrap px-3 py-3 text-center">
                      <ExecutionMetricBadge value={result?.metrics?.mutation_score ?? null} isRate />
                    </td>
                    <td className="whitespace-nowrap px-3 py-3 text-[11px] text-slate-400">{formatDate(item.created_at)}</td>
                    <td className="whitespace-nowrap px-3 py-3 text-[11px] text-slate-400">{item.finished_at ? formatDate(item.finished_at) : '—'}</td>
                    <td className="whitespace-nowrap px-4 py-3 text-right">
                      <div className="inline-flex gap-1.5">
                        {result && (
                          <button type="button" onClick={() => onInspectRun(result)} data-testid={`inspect-run-btn-${item.run_id}`}
                            className="inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-700">
                            <Eye size={13} className="text-indigo-400" aria-hidden="true" /> Inspect
                          </button>
                        )}
                        <button type="button" onClick={() => onDeleteRun(item)} disabled={active}
                          data-testid={`delete-run-btn-${item.run_id}`}
                          aria-label={`Delete results of run ${item.run_id}`}
                          title={active ? 'Active runs cannot be deleted. Wait until the run finishes or cancel it.' : 'Delete this run\'s response and results'}
                          className="inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-rose-900/70 bg-rose-950/40 px-2.5 py-1 text-xs text-rose-200 hover:bg-rose-900/50 disabled:cursor-not-allowed disabled:opacity-40">
                          <Trash2 size={13} aria-hidden="true" /> Delete
                        </button>
                      </div>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <nav aria-label="History pages" className="flex items-center justify-between border-t border-slate-800 px-4 py-2.5 text-xs text-slate-400">
          <span data-testid="history-page-range">Showing {first}–{last} of {total}</span>
          <div className="flex gap-2">
            <button type="button" className={pagerButton} disabled={offset === 0} data-testid="history-prev-page"
              onClick={() => onPageChange(Math.max(0, offset - limit))}>
              <ChevronLeft size={13} aria-hidden="true" /> Previous
            </button>
            <button type="button" className={pagerButton} disabled={last >= total} data-testid="history-next-page"
              onClick={() => onPageChange(offset + limit)}>
              Next <ChevronRight size={13} aria-hidden="true" />
            </button>
          </div>
        </nav>
      </div>
    )
  }

  return <section data-tour="reports-history" aria-label="Run history">{body}</section>
}
