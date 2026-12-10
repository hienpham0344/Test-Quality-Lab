import { describeSummaryCell, exclusionEntries, formatPooled, formatRange, groupMetrics, metricLabel } from './report-metrics'

const VALUE_CLASS = {
  value: 'border-slate-700 bg-slate-800 text-slate-100',
  not_pooled: 'border-rose-900/70 bg-rose-950/40 text-rose-200',
  na: 'border-zinc-700/80 bg-zinc-800/60 text-zinc-400',
}

const EXCLUSION_CLASS = {
  'N/A': 'border-zinc-700 text-zinc-300',
  FAILED: 'border-rose-800 text-rose-300',
  TIMEOUT: 'border-red-800 text-red-300',
  NOT_EVALUATED: 'border-slate-600 text-slate-300',
}

function SummaryCell({ cell, groupStatus }) {
  const shown = describeSummaryCell(cell, groupStatus)
  const range = formatRange(cell)
  const pooled = formatPooled(cell)
  const excluded = exclusionEntries(cell)
  return (
    <div className="space-y-1">
      <span data-testid="summary-cell-value" data-kind={shown.kind}
        className={`inline-flex rounded border px-1.5 py-0.5 font-mono text-[11px] ${VALUE_CLASS[shown.kind]}`}>
        {shown.text}
      </span>
      <div className="text-[10px] text-slate-400">n = {cell?.valid_samples ?? 0}</div>
      {range && <div className="text-[10px] text-slate-500">range {range}</div>}
      {pooled && <div className="text-[10px] text-slate-500">pooled {pooled}</div>}
      {excluded.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {excluded.map(([reason, count]) => (
            <span key={reason} data-testid={`excluded-${reason}`}
              className={`rounded border px-1 font-mono text-[10px] ${EXCLUSION_CLASS[reason] ?? 'border-slate-600 text-slate-300'}`}>
              {reason} ×{count}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

/**
 * FR-RPT-004 table for one strategy-summary group: strategies in server order, every metric with its value
 * (or N/A / Not pooled), valid sample count, range, pooled numerator/denominator and exclusions. No ranking,
 * no highlighting of any strategy (BR-11).
 */
export function StrategyComparisonMatrix({ group }) {
  const metrics = groupMetrics(group)
  return (
    <div className="overflow-x-auto rounded-lg border border-slate-800" data-testid="strategy-comparison-matrix">
      <table className="w-full text-left text-xs text-slate-200">
        <caption className="sr-only">Strategy summary for {group.model} on {group.function_name}</caption>
        <thead className="border-b border-slate-800 bg-slate-950/70 text-[11px] text-slate-400">
          <tr>
            <th scope="col" className="px-3 py-2">Strategy</th>
            <th scope="col" className="px-3 py-2">Runs</th>
            {metrics.map((metric) => <th key={metric} scope="col" className="px-3 py-2">{metricLabel(metric)} (%)</th>)}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-800/80">
          {group.strategies.map((row) => (
            <tr key={row.strategy} data-testid={`strategy-row-${row.strategy}`}>
              <th scope="row" className="px-3 py-2 font-mono text-slate-100">{row.strategy}</th>
              <td className="px-3 py-2 font-mono text-[11px] text-slate-300">{row.completed_runs}/{row.runs} completed</td>
              {metrics.map((metric) => (
                <td key={metric} className="px-3 py-2 align-top">
                  <SummaryCell cell={row.metrics.find((cell) => cell.metric === metric)} groupStatus={group.status} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
