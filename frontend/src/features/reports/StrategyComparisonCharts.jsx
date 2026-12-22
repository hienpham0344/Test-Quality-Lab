import {
  describeSummaryCell,
  findStrategyMetricCell,
  groupMetrics,
  isDurationMetric,
  metricLabel,
  metricUnitSymbol,
} from './report-metrics'

/**
 * FR-RPT-004 charts for one strategy-summary group. Bars are drawn only for a COMPARABLE group and only from
 * server means; every strategy uses the same neutral colour and keeps the server order, so the chart does not rank or
 * highlight anything (BR-11). Numeric 0.0 keeps a visible zero marker; N/A shows text, never a bar.
 * Duration metrics (`execution_duration` in `s`) scale proportionally to the group's max mean rather than 100%.
 */
export function StrategyComparisonCharts({ group }) {
  if (group.status !== 'COMPARABLE') {
    return (
      <p data-testid="strategy-chart-withheld" className="rounded-lg border border-dashed border-carbon-600 bg-carbon-900 p-3 text-xs text-zinc-400">
        No chart for this group: the server reports {group.status}, so drawing values side by side would suggest a comparison the evidence does not support.
      </p>
    )
  }
  if (group.comparableMetrics?.length === 0) {
    return (
      <p data-testid="strategy-chart-withheld" className="rounded-lg border border-dashed border-carbon-600 bg-carbon-900 p-3 text-xs text-zinc-400">
        Select at least two strategies with valid samples for the same metric to compare them.
      </p>
    )
  }

  return (
    <div data-testid="strategy-comparison-charts" className="grid gap-4 sm:grid-cols-2">
      {(group.comparableMetrics ?? groupMetrics(group)).map((metric) => {
        const cells = group.strategies.map((row) => findStrategyMetricCell(row, metric))
        const sampleCell = cells.find(Boolean)
        const isDuration = isDurationMetric(metric, sampleCell?.unit)
        const unit = metricUnitSymbol(metric, sampleCell?.unit)
        const maxDuration = isDuration
          ? Math.max(
              0,
              ...cells
                .map((c) => (typeof c?.mean === 'number' && Number.isFinite(c.mean) ? c.mean : 0)),
            )
          : 100

        return (
          <figure key={metric} className="rounded-lg border border-carbon-700 bg-carbon-900 p-3">
            <figcaption className="mb-2 text-xs font-medium text-zinc-300">
              {metricLabel(metric)} — mean of valid samples ({unit})
            </figcaption>
            <ul className="space-y-1.5">
              {group.strategies.map((row) => {
                const cell = findStrategyMetricCell(row, metric)
                const shown = describeSummaryCell(cell, group.status, metric)
                const width = shown.kind === 'value'
                  ? isDuration
                    ? maxDuration > 0
                      ? Math.max(0, Math.min(100, (cell.mean / maxDuration) * 100))
                      : 0
                    : Math.max(0, Math.min(100, cell.mean))
                  : 0
                return (
                  <li key={row.strategy} className="grid grid-cols-[2.5rem_1fr_6.5rem] items-center gap-2 text-[11px] tabular-nums">
                    <span className="font-mono text-zinc-300">{row.strategy}</span>
                    {shown.kind === 'value' ? (
                      <span className="relative h-2.5 rounded bg-carbon-800" aria-hidden="true">
                        <span className="absolute inset-y-0 left-0 rounded bg-zinc-400" style={{ width: `${width}%` }} />
                        {cell.mean === 0 && <span className="absolute inset-y-0 left-0 w-0.5 bg-zinc-100" />}
                      </span>
                    ) : (
                      <span className="h-2.5 rounded border border-dashed border-carbon-600" aria-hidden="true" />
                    )}
                    <span data-testid={`chart-value-${metric}-${row.strategy}`} data-kind={shown.kind} className="font-mono text-zinc-200 tabular-nums">
                      {shown.text} <span className="text-zinc-500">n={cell?.valid_samples ?? 'N/A'}</span>
                    </span>
                  </li>
                )
              })}
            </ul>
          </figure>
        )
      })}
    </div>
  )
}
