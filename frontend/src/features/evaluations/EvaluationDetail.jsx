import { AssertionQualityCard } from '../executions/AssertionQualityCard'
import { CoverageVisualizationCard } from '../executions/CoverageVisualizationCard'
import { MutationVisualizationCard } from '../executions/MutationVisualizationCard'
import { formatDate } from '../../lib/format-date'
import { METRIC_COLUMNS, indexMetrics, metricValue, toolLabel } from './evaluation-metrics'
import { MetricStateBadge } from './MetricStateBadge'
import { OracleProvenancePanel } from './OracleProvenancePanel'

function utc(value) {
  if (!value) return value
  return /(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}Z`
}

/** Static analysis never verifies assertions at runtime: a missing pass rate stays N/A, never 0. */
function assertionDetailsForCard(details) {
  if (!details) return null
  const summary = details.summary ?? {}
  return { ...details, summary: { ...summary, pass_rate: summary.pass_rate ?? 'N/A' } }
}

/** All 10 Appendix D metrics; a metric the server did not record is shown as N/A with "Not recorded". */
function ProvenanceTable({ evaluation }) {
  const metrics = indexMetrics(evaluation)

  return (
    <div className="overflow-x-auto rounded-lg border border-carbon-700">
      <table className="w-full min-w-[56rem] text-left text-sm">
        <caption className="sr-only">Metric states and tool-version provenance</caption>
        <thead className="border-b border-carbon-700 bg-carbon-900 text-xs text-zinc-400">
          <tr>
            <th scope="col" className="px-4 py-2.5 font-medium">Metric</th>
            <th scope="col" className="px-4 py-2.5 font-medium">Value and reason</th>
            <th scope="col" className="px-4 py-2.5 font-medium">Tool</th>
            <th scope="col" className="px-4 py-2.5 font-medium">Evaluator</th>
            <th scope="col" className="px-4 py-2.5 font-medium">Formula</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-carbon-700 bg-carbon-850">
          {METRIC_COLUMNS.map(({ name, label, short }) => {
            const record = metrics[name]
            const provenance = record?.provenance
            return (
              <tr key={name} data-testid={`provenance-${name}`} className="hover:bg-carbon-800/60">
                <th scope="row" className="px-4 py-2.5 font-medium text-zinc-200">
                  <span title={short}>{label}</span>
                </th>
                <td className="px-4 py-2.5">
                  {record ? (
                    <MetricStateBadge record={record} label={label} metricName={name} showReason />
                  ) : (
                    <span className="inline-flex flex-col gap-0.5">
                      <MetricStateBadge record={null} label={label} metricName={name} />
                      <span className="text-[11px] text-zinc-500">Not recorded</span>
                    </span>
                  )}
                </td>
                <td className="px-4 py-2.5 font-mono text-xs text-zinc-300">{provenance ? toolLabel(provenance) : 'Not recorded'}</td>
                <td className="px-4 py-2.5 font-mono text-xs text-zinc-400">{provenance?.evaluator_version ?? 'Not recorded'}</td>
                <td className="px-4 py-2.5 font-mono text-xs text-zinc-400 [overflow-wrap:anywhere]">{provenance?.formula ?? 'Not recorded'}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

/** Full evaluation of one run: metric provenance, coverage, mutation, assertions and oracle provenance. */
export function EvaluationDetail({ run, evaluation, projectId, requestAuthed, onReviewSaved, pendingReeval, evaluationLock }) {
  const metrics = indexMetrics(evaluation)

  return (
    <section aria-labelledby="evaluation-detail-title" className="space-y-4 rounded-lg border border-carbon-700 bg-carbon-900 p-4 sm:p-5">
      <header className="space-y-1">
        <h2 id="evaluation-detail-title" tabIndex={-1} className="text-base font-semibold text-zinc-100 focus:outline-none">
          Run evaluation: <span className="font-mono">{run.function_name}</span> · {run.strategy} · {run.model} · repeat <span className="tabular-nums">{run.repeat}</span>
        </h2>
        <p className="text-xs text-zinc-400">
          {evaluation.execution_id ? `Execution-level evaluation · ${evaluation.execution_id}` : 'Run-level evaluation'} · {' '}
          Evaluated <time dateTime={utc(evaluation.evaluated_at)} className="font-mono tabular-nums">{formatDate(utc(evaluation.evaluated_at))}</time>
          {' · '}Source SHA-256{' '}
          {evaluation.source_sha256
            ? <span className="font-mono text-zinc-300 [overflow-wrap:anywhere]">{evaluation.source_sha256}</span>
            : <span className="italic text-zinc-500">Not recorded (CSV-only experiment)</span>}
        </p>
      </header>

      <ProvenanceTable evaluation={evaluation} />

      <CoverageVisualizationCard coverage={metricValue(metrics.line_coverage)} lineDetails={evaluation.coverage_details} />
      <MutationVisualizationCard mutationScore={metricValue(metrics.mutation_score)}
        mutationDetails={evaluation.mutation_details ?? { mutants: [], summary: {} }} />
      <AssertionQualityCard assertionScore={metricValue(metrics.assertion_quality)}
        assertionDetails={assertionDetailsForCard(evaluation.assertion_details)}
        projectId={projectId} runId={run.id} requestAuthed={requestAuthed} onReviewSaved={onReviewSaved}
        pendingReeval={pendingReeval} evaluationLock={evaluationLock} />
      <OracleProvenancePanel projectId={projectId} runId={run.id} executionId={evaluation.execution_id} requestAuthed={requestAuthed} />
    </section>
  )
}
