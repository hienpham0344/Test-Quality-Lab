import { AlertCircle, ChevronLeft, ChevronRight, Eye, Layers, RefreshCw, RotateCcw, Trash2 } from 'lucide-react'
import { ExecutionStatusBadge } from '../executions/ExecutionStatusBadge'
import { formatMetricState } from '../executions/execution-status'
import { formatDate } from '../../lib/format-date'
import {
  ACTIVE_RUN_STATUSES,
  REPORT_METRIC_COLUMNS,
  formatReportMetricValue,
  isCsvOnlyRun,
  isValidSha256,
  resolveRunMetricValue,
} from './report-metrics'

const pagerButton = 'inline-flex min-h-8 items-center gap-1 rounded-md border border-carbon-600 bg-carbon-800 px-2.5 py-1 text-xs text-zinc-200 hover:bg-carbon-700 hover:text-white disabled:cursor-not-allowed disabled:opacity-40 cursor-pointer'

function StateBox({ testId, icon: Icon, title, children, tone = 'text-zinc-300' }) {
  return (
    <div data-testid={testId}
      className="flex flex-col items-center justify-center rounded-lg border border-dashed border-carbon-700 bg-carbon-850 p-10 text-center">
      <div className={`mb-3 flex h-11 w-11 items-center justify-center rounded-lg border border-carbon-600 bg-carbon-800 ${tone}`}>
        <Icon size={22} aria-hidden="true" />
      </div>
      <h3 className="text-sm font-semibold text-zinc-100">{title}</h3>
      {children}
    </div>
  )
}

function HistoryMetricCell({ value, metricKey, unit }) {
  const isDuration = unit === 'seconds'
  const stateInfo = formatMetricState(value, { isRate: !isDuration })
  const displayText = typeof value === 'number' && Number.isFinite(value)
    ? formatReportMetricValue(value, metricKey, unit)
    : stateInfo.text

  return (
    <div className="inline-flex items-center gap-1 tabular-nums">
      <span
        data-testid={`history-metric-${metricKey}`}
        data-metric-state={stateInfo.state}
        className={`inline-flex items-center rounded border px-1.5 py-0.5 font-mono text-[11px] tabular-nums ${stateInfo.badgeClass}`}
      >
        {displayText}
      </span>
      {stateInfo.state === 'zero' && (
        <span className="font-mono text-[10px] text-zinc-500" title="Numeric zero distinct from N/A or FAILED">
          (zero)
        </span>
      )}
    </div>
  )
}

/**
 * FR-RPT-003 run history from `GET /reports/history` (server filters, `X-Total-Count` paging).
 * Displays all 10 official SRS v1.2 Appendix D metrics joined from `/reports/results` for the same run id
 * (0.0 / N/A / FAILED / TIMEOUT stay visually unmistakable). Handles `CSV_ONLY` runs (`source_id == null`)
 * cleanly without broken links or placeholder hashes.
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
      <div data-testid="history-loading" aria-busy="true" className="rounded-lg border border-carbon-700 bg-carbon-850 p-5 text-sm text-zinc-400">
        Loading run history…
      </div>
    )
  } else if (error) {
    body = (
      <div data-testid="history-error" role="alert" className="rounded-lg border border-red-800 bg-red-950/30 p-5 text-center">
        <AlertCircle size={26} className="mx-auto mb-2 text-red-400" aria-hidden="true" />
        <h3 className="text-sm font-semibold text-zinc-100">Failed to load run history</h3>
        <p className="mx-auto mt-1 max-w-md text-xs text-red-200">{errorMessage}</p>
        <button type="button" onClick={onRetry}
          className="mt-4 inline-flex cursor-pointer items-center gap-2 rounded-md border border-carbon-600 bg-carbon-800 px-3.5 py-1.5 text-xs font-medium text-zinc-100 hover:bg-carbon-700">
          <RefreshCw size={13} aria-hidden="true" /> Retry
        </button>
      </div>
    )
  } else if (items.length === 0 && !hasActiveFilters && offset === 0) {
    body = (
      <StateBox testId="results-empty-state" icon={Layers} title="No runs yet">
        <p className="mt-1 max-w-sm text-xs text-zinc-400">
          Start a generation from an approved experiment snapshot. Its runs and their 10 Appendix D metrics appear here.
        </p>
      </StateBox>
    )
  } else if (items.length === 0) {
    body = (
      <StateBox testId="results-no-matches-state" icon={Layers} title="No runs match these filters" tone="text-amber-400">
        <p className="mt-1 max-w-sm text-xs text-zinc-400">Change or clear the filters to see more runs.</p>
        <button type="button" onClick={onResetFilters} data-testid="no-matches-reset-btn"
          className="mt-4 inline-flex cursor-pointer items-center gap-1.5 rounded-md bg-zinc-100 px-3.5 py-1.5 text-xs font-medium text-zinc-950 hover:bg-white">
          <RotateCcw size={13} aria-hidden="true" /> Reset filters
        </button>
      </StateBox>
    )
  } else {
    const first = offset + 1
    const last = offset + items.length
    body = (
      <div className="overflow-hidden rounded-lg border border-carbon-700 bg-carbon-850" data-testid="results-history-table">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[96rem] text-left text-xs text-zinc-200">
            <caption className="sr-only">Run history across 10 SRS v1.2 Appendix D metrics</caption>
            <thead className="border-b border-carbon-700 bg-carbon-900 text-[11px] font-medium text-zinc-400">
              <tr>
                <th scope="col" className="px-3.5 py-2.5">Run</th>
                <th scope="col" className="px-3 py-2.5">Experiment</th>
                <th scope="col" className="px-3 py-2.5">Status</th>
                <th scope="col" className="px-3 py-2.5">Model</th>
                <th scope="col" className="px-3 py-2.5">Strategy</th>
                {REPORT_METRIC_COLUMNS.map((col) => (
                  <th key={col.key} scope="col" className="whitespace-nowrap px-2.5 py-2.5 text-center" title={col.label}>
                    {col.shortLabel}
                  </th>
                ))}
                <th scope="col" className="px-3 py-2.5">Created</th>
                <th scope="col" className="px-3 py-2.5">Finished</th>
                <th scope="col" className="px-3.5 py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-carbon-700/80">
              {items.map((item) => {
                const result = resultsById.get(item.run_id)
                const active = ACTIVE_RUN_STATUSES.includes(item.status) || ACTIVE_RUN_STATUSES.includes(result?.status)
                const csvOnly = isCsvOnlyRun(item) || isCsvOnlyRun(result)
                const sourceSha = isValidSha256(item.source_sha256)
                  ? item.source_sha256
                  : isValidSha256(result?.source_sha256)
                    ? result.source_sha256
                    : null

                return (
                  <tr key={item.run_id} data-testid={`result-row-${item.run_id}`} className="hover:bg-carbon-800/60">
                    <td className="px-3.5 py-2.5">
                      <div className="flex items-center gap-1.5">
                        <span className="font-mono font-medium text-zinc-100">{item.function_name}</span>
                        {csvOnly && (
                          <span
                            data-testid={`csv-only-badge-${item.run_id}`}
                            className="rounded border border-carbon-600 bg-carbon-800 px-1.5 py-0.5 font-mono text-[10px] text-zinc-300"
                            title="CSV-only experiment without a separate Python source file"
                          >
                            CSV_ONLY
                          </span>
                        )}
                      </div>
                      <div className="mt-0.5 font-mono text-[11px] text-zinc-400 tabular-nums" title={item.run_id}>
                        {item.run_id.slice(0, 8)} · repeat {item.repeat_index}
                        {sourceSha && <span className="text-zinc-500"> · sha {sourceSha.slice(0, 8)}</span>}
                      </div>
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="max-w-[170px] truncate text-zinc-200" title={item.experiment_name}>{item.experiment_name}</div>
                      <div className="font-mono text-[11px] text-zinc-400 tabular-nums">Snapshot #{item.snapshot_number}</div>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5">
                      <ExecutionStatusBadge status={item.status} size="sm" showPulse={false} />
                      {item.error_code && <div className="mt-1 font-mono text-[10px] text-red-300">{item.error_code}</div>}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5">
                      <div className="font-mono text-[11px] text-zinc-200">{item.model}</div>
                      <div className="text-[10px] text-zinc-500">{item.provider}</div>
                    </td>
                    <td className="px-3 py-2.5">
                      <span className="rounded border border-carbon-600 bg-carbon-800 px-1.5 py-0.5 font-mono text-[10px] text-zinc-200">
                        {item.strategy}
                      </span>
                    </td>
                    {REPORT_METRIC_COLUMNS.map((col) => (
                      <td key={col.key} className="whitespace-nowrap px-2.5 py-2.5 text-center tabular-nums">
                        <HistoryMetricCell
                          value={resolveRunMetricValue(result?.metrics, col.key)}
                          metricKey={col.key}
                          unit={col.unit}
                        />
                      </td>
                    ))}
                    <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[11px] text-zinc-400 tabular-nums">{formatDate(item.created_at)}</td>
                    <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[11px] text-zinc-400 tabular-nums">{item.finished_at ? formatDate(item.finished_at) : '—'}</td>
                    <td className="whitespace-nowrap px-3.5 py-2.5 text-right">
                      <div className="inline-flex gap-1.5">
                        {(result || item.execution_id || (active && item.job_id)) && (
                          <button type="button" onClick={() => onInspectRun({
                            id: item.run_id, suite_name: item.function_name, status: item.status, ...result,
                            job_id: item.job_id ?? result?.job_id, run_id: item.run_id, run_status: item.status,
                            execution_id: result?.execution_id ?? item.execution_id,
                          })} data-testid={`inspect-run-btn-${item.run_id}`}
                            className="inline-flex min-h-8 cursor-pointer items-center gap-1.5 rounded-md border border-carbon-600 bg-carbon-800 px-2.5 py-1 text-xs text-zinc-200 hover:bg-carbon-700 hover:text-white">
                            <Eye size={13} className="text-zinc-300" aria-hidden="true" /> Inspect
                          </button>
                        )}
                        <button type="button" onClick={() => onDeleteRun(item)} disabled={active}
                          data-testid={`delete-run-btn-${item.run_id}`}
                          aria-label={`Delete results of run ${item.run_id}`}
                          title={active ? 'Active runs cannot be deleted. Wait until the run finishes or cancel it.' : 'Delete this run\'s response and results'}
                          className="inline-flex min-h-8 cursor-pointer items-center gap-1.5 rounded-md border border-red-900 bg-red-950/50 px-2.5 py-1 text-xs text-red-200 hover:bg-red-900/60 disabled:cursor-not-allowed disabled:opacity-40">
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
        <nav aria-label="History pages" className="flex items-center justify-between border-t border-carbon-700 bg-carbon-900 px-4 py-2.5 text-xs text-zinc-400 tabular-nums">
          <span data-testid="history-page-range" className="font-mono">Showing {first}–{last} of {total}</span>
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
