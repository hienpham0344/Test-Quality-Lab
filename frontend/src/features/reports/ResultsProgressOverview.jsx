import { AlertCircle, AlertTriangle, BarChart2, RefreshCw } from 'lucide-react'
import { formatMetricState } from '../executions/execution-status'
import { formatDate } from '../../lib/format-date'
import { RUN_STATUSES, progressFigures } from './report-metrics'

const STATUS_LABELS = {
  QUEUED: 'Queued',
  RUNNING: 'Running',
  COMPLETED: 'Completed',
  FAILED: 'Failed',
  TIMEOUT: 'Timeout',
  CANCELLED: 'Cancelled',
}

const KPI_CARDS = [
  { key: 'pass_rate', label: 'Pass rate' },
  { key: 'avg_coverage', label: 'Avg line coverage' },
  { key: 'avg_mutation_score', label: 'Avg mutation score' },
  { key: 'avg_assertion_quality', label: 'Avg assertion quality' },
]

function MetricValue({ value, testId }) {
  const metric = formatMetricState(value, { isRate: true })
  return (
    <span data-testid={testId} data-state={metric.state}
      className={`inline-flex items-center rounded border px-2 py-0.5 text-lg font-bold ${metric.badgeClass}`}>
      {metric.text}
    </span>
  )
}

/**
 * FR-RPT-001: planned vs actual runs, counts per status and UNCONFIRMED jobs from `GET /reports/progress`,
 * plus the server-computed metric summary (`/reports/results` → `summary`). Nothing is aggregated client-side.
 */
export function ResultsProgressOverview({
  progress,
  summary,
  isLoading = false,
  error = null,
  errorMessage = '',
  onRetry = () => {},
  activeStatusFilter = 'ALL',
  onSelectStatusFilter = () => {},
}) {
  const shell = 'rounded-xl border border-slate-800 bg-slate-900/80 p-4 sm:p-5'

  if (isLoading) {
    return (
      <section data-tour="reports-progress" data-testid="progress-loading" className={shell} aria-busy="true">
        <p className="text-sm text-slate-400">Loading run progress…</p>
      </section>
    )
  }

  if (error) {
    return (
      <section data-tour="reports-progress" data-testid="progress-error" role="alert"
        className="rounded-xl border border-rose-800/80 bg-rose-950/30 p-4 sm:p-5">
        <div className="flex items-start gap-2 text-sm text-rose-200">
          <AlertCircle size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
          <span>{errorMessage || 'Could not load run progress.'}</span>
        </div>
        <button type="button" onClick={onRetry}
          className="mt-3 inline-flex items-center gap-2 rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-700">
          <RefreshCw size={13} aria-hidden="true" /> Retry
        </button>
      </section>
    )
  }

  const figures = progressFigures(progress)
  const unconfirmed = progress?.unconfirmed_jobs ?? []

  if (figures.planned === 0 && figures.total === 0) {
    return (
      <section data-tour="reports-progress" data-testid="progress-empty" className={shell}>
        <h2 className="text-sm font-semibold text-white">Run progress</h2>
        <p className="mt-1 text-xs text-slate-400">No runs are planned or started for this project yet.</p>
      </section>
    )
  }

  return (
    <section data-tour="reports-progress" data-testid="results-progress-overview" className="space-y-4">
      <div className={shell}>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-indigo-800/70 bg-indigo-950/60 text-indigo-400">
              <BarChart2 size={18} aria-hidden="true" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-white">Run progress</h2>
              <p className="text-xs text-slate-400" data-testid="progress-planned-vs-actual">
                Planned runs: <span className="font-mono text-slate-200">{figures.planned}</span>
                {' · '}Created runs: <span className="font-mono text-slate-200">{figures.total}</span>
                {' · '}Finished: <span className="font-mono text-slate-200">{figures.finished}</span>
              </p>
            </div>
          </div>
          {progress?.updated_at && (
            <span className="text-[11px] text-slate-500">Updated {formatDate(progress.updated_at)}</span>
          )}
        </div>

        <div className="relative h-2.5 w-full overflow-hidden rounded-full bg-slate-800" role="progressbar"
          aria-valuenow={figures.percent} aria-valuemin="0" aria-valuemax="100" aria-label="Finished runs out of planned runs">
          <div className="h-full bg-indigo-500 transition-all duration-500" style={{ width: `${figures.percent}%` }} />
        </div>

        {(progress?.mismatch_reason || unconfirmed.length > 0) && (
          <div data-testid="progress-unconfirmed" role="status"
            className="mt-3 rounded-lg border border-amber-800/70 bg-amber-950/40 p-3 text-xs text-amber-100">
            <div className="flex items-start gap-2">
              <AlertTriangle size={14} className="mt-0.5 shrink-0 text-amber-400" aria-hidden="true" />
              <div className="space-y-1">
                {unconfirmed.length > 0 && (
                  <p>
                    <span className="mr-1.5 rounded border border-amber-700 px-1.5 py-0.5 font-mono text-[10px] font-semibold">UNCONFIRMED</span>
                    {unconfirmed.length} job{unconfirmed.length === 1 ? '' : 's'} not confirmed by a worker. Their runs are not counted as completed.
                  </p>
                )}
                {progress?.mismatch_reason && <p data-testid="progress-mismatch-reason">{progress.mismatch_reason}</p>}
                {unconfirmed.length > 0 && (
                  <ul className="font-mono text-[11px] text-amber-200/80">
                    {unconfirmed.map((jobId) => <li key={jobId}>{jobId}</li>)}
                  </ul>
                )}
              </div>
            </div>
          </div>
        )}
      </div>

      {summary && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 sm:gap-4" data-testid="results-kpi-cards">
          {KPI_CARDS.map((card) => (
            <div key={card.key} className="rounded-xl border border-slate-800 bg-slate-900/80 p-4">
              <div className="mb-1.5 text-xs text-slate-400">{card.label}</div>
              <MetricValue value={summary[card.key]} testId={`kpi-${card.key}`} />
            </div>
          ))}
        </div>
      )}

      <div className="flex flex-wrap gap-2" role="group" aria-label="Filter history by status">
        {RUN_STATUSES.map((status) => {
          const isSelected = activeStatusFilter === status
          return (
            <button key={status} type="button" aria-pressed={isSelected}
              onClick={() => onSelectStatusFilter(status)}
              data-testid={`filter-status-card-${status.toLowerCase()}`}
              className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-xs font-medium transition cursor-pointer ${
                isSelected
                  ? 'border-indigo-500 bg-slate-800 text-white ring-1 ring-indigo-500/50'
                  : 'border-slate-800 bg-slate-900/70 text-slate-400 hover:bg-slate-800 hover:text-slate-200'
              }`}>
              <span>{STATUS_LABELS[status]}</span>
              <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[11px] text-slate-200">{figures.count(status)}</span>
            </button>
          )
        })}
      </div>
    </section>
  )
}
