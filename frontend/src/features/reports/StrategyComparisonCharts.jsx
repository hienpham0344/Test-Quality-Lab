import { describeSummaryCell, groupMetrics, metricLabel } from './report-metrics'

/**
 * FR-RPT-004 charts for one strategy-summary group. Bars are drawn only for a COMPARABLE group and only from
 * server means; every strategy uses the same colour and keeps the server order, so the chart does not rank or
 * highlight anything (BR-11). Numeric 0.0 keeps a visible zero marker; N/A shows text, never a bar.
 */
export function StrategyComparisonCharts({ group }) {
  if (group.status !== 'COMPARABLE') {
    return (
      <p data-testid="strategy-chart-withheld" className="rounded-lg border border-dashed border-slate-700 p-3 text-xs text-slate-400">
        No chart for this group: the server reports {group.status}, so drawing values side by side would suggest a comparison the evidence does not support.
      </p>
    )
  }

  return (
    <div data-testid="strategy-comparison-charts" className="grid gap-4 sm:grid-cols-2">
      {groupMetrics(group).map((metric) => (
        <figure key={metric} className="rounded-lg border border-slate-800 bg-slate-950/40 p-3">
          <figcaption className="mb-2 text-xs font-medium text-slate-300">{metricLabel(metric)} — mean of valid samples (%)</figcaption>
          <ul className="space-y-1.5">
            {group.strategies.map((row) => {
              const cell = row.metrics.find((item) => item.metric === metric)
              const shown = describeSummaryCell(cell, group.status)
              const width = shown.kind === 'value' ? Math.max(0, Math.min(100, cell.mean)) : 0
              return (
                <li key={row.strategy} className="grid grid-cols-[2.5rem_1fr_5.5rem] items-center gap-2 text-[11px]">
                  <span className="font-mono text-slate-300">{row.strategy}</span>
                  {shown.kind === 'value' ? (
                    <span className="relative h-2.5 rounded bg-slate-800" aria-hidden="true">
                      <span className="absolute inset-y-0 left-0 rounded bg-slate-400" style={{ width: `${width}%` }} />
                      {cell.mean === 0 && <span className="absolute inset-y-0 left-0 w-0.5 bg-slate-200" />}
                    </span>
                  ) : (
                    <span className="h-2.5 rounded border border-dashed border-zinc-700" aria-hidden="true" />
                  )}
                  <span data-testid={`chart-value-${metric}-${row.strategy}`} data-kind={shown.kind} className="font-mono text-slate-200">
                    {shown.text} <span className="text-slate-500">n={cell?.valid_samples ?? 0}</span>
                  </span>
                </li>
              )
            })}
          </ul>
        </figure>
      ))}
    </div>
  )
}
