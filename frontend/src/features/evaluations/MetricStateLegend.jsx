import { formatMetricState } from '../executions/execution-status'
import { METRIC_STATE_LEGEND } from './evaluation-metrics'

/** Explains each metric state shown on the evaluations page (FR-EVL-001). */
export function MetricStateLegend() {
  return (
    <section aria-labelledby="metric-legend-title" data-tour="evaluations-legend"
      className="rounded-lg border border-carbon-700 bg-carbon-850 p-4">
      <h2 id="metric-legend-title" className="text-sm font-semibold text-zinc-100">How to read metric values</h2>
      <dl className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {METRIC_STATE_LEGEND.map(({ key, example, title, text }) => {
          const display = formatMetricState(example, { isRate: true })
          return (
            <div key={key} className="space-y-1">
              <dt className="flex items-center gap-2 text-xs font-medium text-zinc-200">
                <span data-metric-state={display.state} className={`inline-flex rounded border px-2 py-0.5 text-xs tabular-nums ${display.badgeClass}`}>{display.text}</span>
                {title}
              </dt>
              <dd className="text-xs text-zinc-400">{text}</dd>
            </div>
          )
        })}
      </dl>
    </section>
  )
}
