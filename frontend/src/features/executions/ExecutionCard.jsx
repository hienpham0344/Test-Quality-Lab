import { AlertOctagon, Ban, ShieldOff, Terminal } from 'lucide-react'
import { ExecutionStatusBadge } from './ExecutionStatusBadge'
import { ExecutionMetricBadge } from './ExecutionMetricBadge'
import { explainExecutionError, isCancellable } from './execution-status'
import { formatDate } from '../../lib/format-date'

export function ExecutionCard({ execution, generationOrdinal, onCancelClick, onInspectClick }) {
  const cancellable = execution.can_cancel !== false && isCancellable(execution.status)
  const isRunning = execution.status === 'RUNNING'
  const isCancelled = execution.status === 'CANCELLED'
  const isBlocked = execution.status === 'BLOCKED'

  const total = execution.total_cases
  const completed = execution.completed_cases
  const progressPercent = total > 0 && Number.isInteger(completed) ? Math.min(100, Math.round((completed / total) * 100)) : null

  return (
    <div
      data-testid={`execution-card-${execution.id}`}
      className="rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5 transition hover:border-carbon-600 space-y-4"
    >
      {/* Top Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-2.5">
            <h3 className="text-sm font-semibold text-zinc-100 tracking-tight">
              {execution.suite_name}
            </h3>
            <span className="font-mono text-xs text-zinc-400">({execution.id})</span>
            <ExecutionStatusBadge status={execution.status} />
          </div>
          <div className="flex items-center gap-3 text-xs text-zinc-400">
            {execution.ordinal != null && <span>Ordinal {execution.ordinal}</span>}
            {execution.ordinal == null && generationOrdinal != null && <span>Generation ordinal {generationOrdinal}</span>}
            {execution.status === 'QUEUED' && <span>Queue position {execution.queue_position ?? 'N/A'}</span>}
            {execution.dataset_name && (
              <span>Dataset: <span className="text-zinc-200">{execution.dataset_name}</span></span>
            )}
            <span>Created: <span className="text-zinc-300 font-mono">{formatDate(execution.created_at)}</span></span>
          </div>
        </div>

        {/* Action buttons */}
        <div className="flex items-center gap-2">
          {cancellable ? (
            <button
              type="button"
              data-testid={`cancel-run-btn-${execution.id}`}
              onClick={() => onCancelClick(execution)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium text-red-200 border border-red-800 bg-red-950 hover:bg-red-900 hover:text-white transition cursor-pointer"
            >
              <Ban size={13} />
              <span>Cancel Run</span>
            </button>
          ) : (
            <span
              className="text-xs text-zinc-500 italic px-2 py-1"
              title="Only QUEUED or RUNNING executions are eligible for cancellation"
            >
              Non-cancellable
            </span>
          )}

          <button
            type="button"
            data-testid={`inspect-run-btn-${execution.id}`}
            onClick={() => onInspectClick(execution)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium text-zinc-200 border border-carbon-600 bg-carbon-800 hover:bg-carbon-700 hover:text-white transition cursor-pointer"
          >
            <Terminal size={13} />
            <span>Logs &amp; Details</span>
          </button>
        </div>
      </div>

      {/* Running Progress Bar */}
      {isRunning && progressPercent != null && (
        <div className="space-y-1.5 rounded-lg border border-sky-900/60 bg-sky-950/30 p-3 tabular-nums">
          <div className="flex justify-between items-center text-xs">
            <span className="text-sky-200 font-medium">Executing test cases…</span>
            <span className="text-sky-100 font-mono tabular-nums">
              {completed} / {total} cases ({progressPercent}%)
            </span>
          </div>
          <div className="h-1.5 w-full bg-carbon-900 rounded-full overflow-hidden">
            <div
              className="h-full bg-sky-500 rounded-full transition-all duration-300"
              style={{ width: `${progressPercent}%` }}
            />
          </div>
        </div>
      )}

      {/* Cancellation Notice Banner */}
      {isCancelled && (
        <div className="rounded-lg border border-zinc-700 bg-zinc-800/40 px-3 py-2 text-xs text-zinc-300 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Ban size={14} className="text-zinc-400" />
            <span>
              <span className="font-semibold text-zinc-200">Cancelled:</span> {execution.cancel_reason || 'Aborted by user'}
            </span>
          </div>
          {execution.cancelled_at && (
            <span className="text-[11px] text-zinc-400">{formatDate(execution.cancelled_at)}</span>
          )}
        </div>
      )}

      {/* Blocked Notice: sandbox disabled, nothing was executed */}
      {isBlocked && <BlockedRunNotice execution={execution} />}
      {!isBlocked && <RunErrorNotice execution={execution} />}

      {/* Metrics Row */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-4 pt-3 border-t border-carbon-700 tabular-nums">
        <ExecutionMetricBadge
          label="Coverage"
          value={execution.metrics?.coverage}
          isRate={true}
        />
        <ExecutionMetricBadge
          label="Mutation Score"
          value={execution.metrics?.mutation_score}
          isRate={true}
        />
        <ExecutionMetricBadge
          label="Structural Validity"
          value={execution.metrics?.structural_validity}
          isRate={true}
        />
        <ExecutionMetricBadge
          label="Syntax Validity"
          value={execution.metrics?.syntax_validity ?? execution.metrics?.validity}
          isRate={true}
        />
        <ExecutionMetricBadge
          label="Assertion Quality"
          value={execution.metrics?.assertion_quality ?? execution.metrics?.assertion_score}
          isRate={true}
        />
        <div className="flex flex-col gap-1">
          <span className="text-xs text-zinc-400">Passed / Failed</span>
          <div className="flex items-center gap-1.5 text-xs font-mono pt-0.5 tabular-nums">
            <span className="text-emerald-400 font-semibold">{execution.passed_cases ?? 'N/A'} passed</span>
            <span className="text-zinc-500">/</span>
            <span className="text-red-400">{execution.failed_cases ?? 'N/A'} failed</span>
          </div>
        </div>
      </div>
    </div>
  )
}

/** A BLOCKED run can have static evaluation results, but no runtime measurements. */
export function BlockedRunNotice({ execution }) {
  const code = execution.error?.code
  return (
    <div
      data-testid={`blocked-notice-${execution.id}`}
      className="flex items-start gap-2 rounded-lg border border-carbon-600 bg-carbon-900 px-3 py-2 text-xs text-zinc-200"
    >
      <ShieldOff size={14} className="mt-0.5 shrink-0 text-zinc-300" aria-hidden="true" />
      <p>
        <span className="font-semibold">Blocked:</span> this run was recorded but nothing was executed, because running
        generated tests is disabled until the sandbox security review passes. Coverage and mutation metrics are N/A.
        {code && <span className="ml-1 font-mono text-zinc-400">({code})</span>}
      </p>
    </div>
  )
}

/** Readable reason for FAILED / TIMEOUT runs that carry `error.code` (e.g. BROKER_ENQUEUE_FAILED). */
export function RunErrorNotice({ execution }) {
  if (!['FAILED', 'TIMEOUT'].includes(execution.status)) return null
  const explanation = explainExecutionError(execution.error)
  if (!explanation) return null
  return (
    <div
      data-testid={`run-error-notice-${execution.id}`}
      className="flex items-start gap-2 rounded-lg border border-rose-800/70 bg-rose-950/30 px-3 py-2 text-xs text-rose-200"
    >
      <AlertOctagon size={14} className="mt-0.5 shrink-0 text-rose-400" aria-hidden="true" />
      <p>
        <span className="font-semibold">Why it failed:</span> {explanation}
        <span className="ml-1 font-mono text-rose-300/70">({execution.error.code})</span>
      </p>
    </div>
  )
}
