import { Info } from 'lucide-react'
import { GROUP_STATUS_META } from './report-metrics'

/**
 * FR-EVL-006 / BR-11: the group's comparability status exactly as the server returns it
 * (COMPARABLE / INCOMPARABLE / INSUFFICIENT_EVIDENCE), with the server's reasons. Never names a winner.
 */
export function StrategyComparabilityNotice({ group }) {
  const meta = GROUP_STATUS_META[group.status] ?? { description: '', className: 'border-carbon-600 bg-carbon-800 text-zinc-200' }
  const withSamples = group.strategies_with_valid_samples ?? []
  return (
    <div data-testid="comparability-notice" data-status={group.status} className={`rounded-lg border p-3 text-xs ${meta.className}`}>
      <div className="flex flex-wrap items-center gap-2">
        <Info size={14} aria-hidden="true" />
        <span data-testid="comparability-status" className="rounded border border-current px-1.5 py-0.5 font-mono text-[11px] font-semibold">
          {group.status}
        </span>
        <span>{meta.description}</span>
      </div>
      {group.reasons?.length > 0 && (
        <ul data-testid="comparability-reasons" className="mt-2 list-disc space-y-0.5 pl-5">
          {group.reasons.map((reason) => <li key={reason}>{reason}</li>)}
        </ul>
      )}
      <p className="mt-2 font-mono text-[11px] opacity-80 tabular-nums">
        Strategies with valid samples: {withSamples.length ? withSamples.join(', ') : 'none'}
        {' · '}Measurement condition sets: {group.condition_keys?.length ?? 0}
      </p>
    </div>
  )
}
