import { describeMetric } from './evaluation-metrics'

const SR_STATE = {
  numeric: 'measured',
  zero: 'measured zero',
  na: 'not available',
  failed: 'failed',
  timeout: 'timed out',
}

/** One metric record as a badge. Measured 0.0 and N/A/FAILED/TIMEOUT never look alike. */
export function MetricStateBadge({ record, label, metricName, showReason = false }) {
  const metric = describeMetric(record, metricName)
  const srText = `${label ? label + ': ' : ''}${metric.text}, ${SR_STATE[metric.state] ?? metric.state}`

  return (
    <span className="inline-flex flex-col gap-0.5">
      <span className="inline-flex items-center gap-1.5 tabular-nums">
        <span data-metric-state={metric.state} title={metric.reason || undefined} aria-label={srText}
          className={`inline-flex items-center rounded border px-2 py-0.5 font-mono text-xs tabular-nums ${metric.badgeClass}`}>
          {metric.text}
        </span>
        {metric.state === 'zero' && <span className="text-[11px] text-zinc-400">measured</span>}
        {metric.fraction && <span className="font-mono text-[11px] text-zinc-500 tabular-nums">{metric.fraction}</span>}
      </span>
      {showReason && metric.reason && <span className="max-w-xs text-[11px] text-zinc-400 [overflow-wrap:anywhere]">{metric.reason}</span>}
    </span>
  )
}
