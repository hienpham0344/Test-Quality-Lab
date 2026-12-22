import {
  describeSummaryCell,
  exclusionEntries,
  findStrategyMetricCell,
  formatPooled,
  formatRange,
  groupMetrics,
  metricLabel,
  metricUnitSymbol,
} from './report-metrics'

const VALUE_CLASS = {
  value: 'border-carbon-600 bg-carbon-800 text-zinc-100',
  not_pooled: 'border-red-900 bg-red-950/50 text-red-200',
  na: 'border-carbon-700 bg-carbon-900 text-zinc-400',
}

const EXCLUSION_CLASS = {
  'N/A': 'border-carbon-600 text-zinc-300',
  FAILED: 'border-red-800 text-red-300',
  TIMEOUT: 'border-amber-800 text-amber-200',
  NOT_EVALUATED: 'border-carbon-600 text-zinc-400',
}

function SummaryCell({ cell, groupStatus, metric }) {
  const shown = describeSummaryCell(cell, groupStatus, metric)
  const range = formatRange(cell, metric)
  const pooled = formatPooled(cell, metric)
  const excluded = exclusionEntries(cell)
  return (
    <div className="space-y-1 tabular-nums">
      <span data-testid="summary-cell-value" data-kind={shown.kind}
        className={`inline-flex rounded border px-1.5 py-0.5 font-mono text-[11px] tabular-nums ${VALUE_CLASS[shown.kind]}`}>
        {shown.text}
      </span>
      <div className="font-mono text-[10px] text-zinc-400 tabular-nums">n = {cell?.valid_samples ?? 'N/A'}</div>
      {range && <div className="font-mono text-[10px] text-zinc-500 tabular-nums">range {range}</div>}
      {pooled && <div className="font-mono text-[10px] text-zinc-500 tabular-nums">pooled {pooled}</div>}
      {excluded.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {excluded.map(([reason, count]) => (
            <span key={reason} data-testid={`excluded-${reason}`}
              className={`rounded border px-1 font-mono text-[10px] tabular-nums ${EXCLUSION_CLASS[reason] ?? 'border-carbon-600 text-zinc-300'}`}>
              {reason} ×{count}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

/**
 * FR-RPT-004 table for one strategy-summary group: strategies in server order, every returned metric (up to all
 * 10 Appendix D metrics, including `execution_duration` in `s` and percentage rates in `%`) with its value
 * (or N/A / Not pooled), valid sample count, range, pooled numerator/denominator and exclusions. No ranking,
 * no highlighting of any strategy (BR-11).
 */
export function StrategyComparisonMatrix({ group }) {
  const metrics = groupMetrics(group)
  return (
    <div className="overflow-x-auto rounded-lg border border-carbon-700 bg-carbon-850" data-testid="strategy-comparison-matrix">
      <table className="w-full text-left text-xs text-zinc-200">
        <caption className="sr-only">Strategy summary for {group.model} on {group.function_name}</caption>
        <thead className="border-b border-carbon-700 bg-carbon-900 text-[11px] text-zinc-400">
          <tr>
            <th scope="col" className="px-3 py-2 font-medium">Strategy</th>
            <th scope="col" className="px-3 py-2 font-medium">Runs</th>
            {metrics.map((metric) => {
              const sampleCell = group.strategies?.map((r) => findStrategyMetricCell(r, metric)).find(Boolean)
              const unit = metricUnitSymbol(metric, sampleCell?.unit)
              return (
                <th key={metric} scope="col" className="whitespace-nowrap px-3 py-2 font-medium">
                  {metricLabel(metric)} ({unit})
                </th>
              )
            })}
          </tr>
        </thead>
        <tbody className="divide-y divide-carbon-700/80">
          {group.strategies.map((row) => (
            <tr key={row.strategy} data-testid={`strategy-row-${row.strategy}`} className="hover:bg-carbon-800/50">
              <th scope="row" className="px-3 py-2 font-mono text-zinc-100">{row.strategy}</th>
              <td className="whitespace-nowrap px-3 py-2 font-mono text-[11px] text-zinc-300 tabular-nums">
                {row.completed_runs}/{row.runs} completed
              </td>
              {metrics.map((metric) => (
                <td key={metric} className="px-3 py-2 align-top tabular-nums">
                  <SummaryCell
                    cell={findStrategyMetricCell(row, metric)}
                    groupStatus={group.status}
                    metric={metric}
                  />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
