import { AlertCircle, AlertTriangle, BarChart2, RefreshCw } from 'lucide-react'
import { formatMetricState } from '../executions/execution-status'
import { formatDate } from '../../lib/format-date'
import { RUN_STATUSES, formatMetricSeconds, progressFigures } from './report-metrics'

const STATUS_LABELS = {
  QUEUED: 'Queued',
  RUNNING: 'Running',
  COMPLETED: 'Completed',
  FAILED: 'Failed',
  TIMEOUT: 'Timeout',
  CANCELLED: 'Cancelled',
}

const PRIMARY_KPI_CARDS = [
  { keys: ['pass_rate', 'avg_runtime_pass_rate'], testKey: 'pass_rate', label: 'Runtime pass rate' },
  { keys: ['avg_coverage', 'avg_line_coverage'], testKey: 'avg_coverage', label: 'Avg statement coverage' },
  { keys: ['avg_mutation_score'], testKey: 'avg_mutation_score', label: 'Avg mutation score' },
  { keys: ['avg_assertion_quality'], testKey: 'avg_assertion_quality', label: 'Avg assertion quality' },
]

const EXTENDED_KPI_CARDS = [
  { keys: ['avg_structural_validity'], testKey: 'avg_structural_validity', label: 'Avg structural validity' },
  { keys: ['avg_syntax_validity'], testKey: 'avg_syntax_validity', label: 'Avg syntax validity' },
  { keys: ['avg_pytest_collection'], testKey: 'avg_pytest_collection', label: 'Avg pytest collection' },
  { keys: ['avg_branch_coverage'], testKey: 'avg_branch_coverage', label: 'Avg branch coverage' },
  { keys: ['avg_execution_duration'], testKey: 'avg_execution_duration', label: 'Avg execution duration', isDuration: true },
  { keys: ['generation_success_rate', 'avg_generation_success_rate'], testKey: 'generation_success_rate', label: 'Generation success rate' },
]

function resolveSummaryValue(summary, keys) {
  for (const key of keys) {
    if (summary && Object.hasOwn(summary, key) && summary[key] !== undefined) {
      return summary[key]
    }
  }
  return undefined
}

function MetricValue({ value, testId, isDuration = false }) {
  const metric = formatMetricState(value, { isRate: !isDuration })
  const text = isDuration && typeof value === 'number' && Number.isFinite(value)
    ? formatMetricSeconds(value)
    : metric.text
  return (
    <span data-testid={testId} data-state={metric.state}
      className={`inline-flex items-center rounded border px-2 py-0.5 text-base font-bold tabular-nums ${metric.badgeClass}`}>
      {text}
    </span>
  )
}

/**
 * FR-RPT-001: planned vs actual runs, counts per status and UNCONFIRMED jobs from `GET /reports/progress`,
 * plus the server-computed metric summary (`/reports/results` -> `summary`, scoped to active filters).
 * Nothing is aggregated client-side.
 */
export function ResultsProgressOverview({
  progress,
  summary,
  isFilteredScope = false,
  isLoading = false,
  error = null,
  errorMessage = '',
  onRetry = () => {},
  activeStatusFilter = 'ALL',
  onSelectStatusFilter = () => {},
}) {
  const shell = 'rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5'

  if (isLoading) {
    return (
      <section data-tour="reports-progress" data-testid="progress-loading" className={shell} aria-busy="true">
        <p className="text-sm text-zinc-400">Loading run progress…</p>
      </section>
    )
  }

  if (error) {
    return (
      <section data-tour="reports-progress" data-testid="progress-error" role="alert"
        className="rounded-lg border border-red-800 bg-red-950/30 p-4 sm:p-5">
        <div className="flex items-start gap-2 text-sm text-red-200">
          <AlertCircle size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
          <span>{errorMessage || 'Could not load run progress.'}</span>
        </div>
        <button type="button" onClick={onRetry}
          className="mt-3 inline-flex cursor-pointer items-center gap-2 rounded-md border border-carbon-600 bg-carbon-800 px-3 py-1.5 text-xs font-medium text-zinc-100 hover:bg-carbon-700">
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
        <h2 className="text-sm font-semibold text-zinc-100">Run progress</h2>
        <p className="mt-1 text-xs text-zinc-400">No runs are planned or started for this project yet.</p>
      </section>
    )
  }

  const visibleExtendedCards = EXTENDED_KPI_CARDS.filter(
    (card) => resolveSummaryValue(summary, card.keys) !== undefined,
  )

  return (
    <section data-tour="reports-progress" data-testid="results-progress-overview" className="space-y-4">
      <div className={shell}>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-md border border-carbon-600 bg-carbon-800 text-zinc-200">
              <BarChart2 size={17} aria-hidden="true" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-zinc-100">Run progress</h2>
              <p className="text-xs text-zinc-400 tabular-nums" data-testid="progress-planned-vs-actual">
                Planned runs: <span className="font-mono text-zinc-200">{figures.planned}</span>
                {' · '}Created runs: <span className="font-mono text-zinc-200">{figures.total}</span>
                {' · '}Finished: <span className="font-mono text-zinc-200">{figures.finished}</span>
              </p>
            </div>
          </div>
          {progress?.updated_at && (
            <span className="font-mono text-[11px] text-zinc-500 tabular-nums">Updated {formatDate(progress.updated_at)}</span>
          )}
        </div>

        <div className="relative h-2 w-full overflow-hidden rounded-full bg-carbon-900 border border-carbon-700" role="progressbar"
          aria-valuenow={figures.percent} aria-valuemin="0" aria-valuemax="100" aria-label="Finished runs out of planned runs">
          <div className="h-full bg-zinc-200 transition-all duration-500" style={{ width: `${figures.percent}%` }} />
        </div>

        {(progress?.mismatch_reason || unconfirmed.length > 0) && (
          <div data-testid="progress-unconfirmed" role="status"
            className="mt-3 rounded-lg border border-amber-800 bg-amber-950/30 p-3 text-xs text-amber-100">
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
        <div className="space-y-2.5">
          {isFilteredScope && (
            <p data-testid="kpi-filtered-scope-badge" className="font-mono text-[11px] text-zinc-400">
              KPI summary scoped to active history filters
            </p>
          )}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4" data-testid="results-kpi-cards">
            {PRIMARY_KPI_CARDS.map((card) => (
              <div key={card.testKey} className="rounded-lg border border-carbon-700 bg-carbon-850 p-4 tabular-nums">
                <div className="mb-1.5 text-xs text-zinc-400">{card.label}</div>
                <MetricValue value={resolveSummaryValue(summary, card.keys)} testId={`kpi-${card.testKey}`} />
              </div>
            ))}
            {visibleExtendedCards.map((card) => (
              <div key={card.testKey} className="rounded-lg border border-carbon-700 bg-carbon-850 p-4 tabular-nums">
                <div className="mb-1.5 text-xs text-zinc-400">{card.label}</div>
                <MetricValue
                  value={resolveSummaryValue(summary, card.keys)}
                  testId={`kpi-${card.testKey}`}
                  isDuration={Boolean(card.isDuration)}
                />
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="flex flex-wrap gap-2 tabular-nums" role="group" aria-label="Filter history by status">
        {RUN_STATUSES.map((status) => {
          const isSelected = activeStatusFilter === status
          return (
            <button key={status} type="button" aria-pressed={isSelected}
              onClick={() => onSelectStatusFilter(status)}
              data-testid={`filter-status-card-${status.toLowerCase()}`}
              className={`flex items-center gap-2 rounded-md border px-3 py-1.5 text-xs font-medium transition cursor-pointer ${
                isSelected
                  ? 'border-zinc-200 bg-carbon-800 text-zinc-100'
                  : 'border-carbon-700 bg-carbon-850 text-zinc-400 hover:bg-carbon-800 hover:text-zinc-200'
              }`}>
              <span>{STATUS_LABELS[status]}</span>
              <span className="rounded bg-carbon-900 border border-carbon-700 px-1.5 py-0.5 font-mono text-[11px] text-zinc-200 tabular-nums">
                {figures.count(status)}
              </span>
            </button>
          )
        })}
      </div>
    </section>
  )
}
