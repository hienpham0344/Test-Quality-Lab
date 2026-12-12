import { AssertionQualityCard } from '../executions/AssertionQualityCard'
import { CoverageVisualizationCard } from '../executions/CoverageVisualizationCard'
import { MutationVisualizationCard } from '../executions/MutationVisualizationCard'
import { formatDate } from '../../lib/format-date'
import { METRIC_LABELS, indexMetrics, metricValue, toolLabel } from './evaluation-metrics'
import { MetricStateBadge } from './MetricStateBadge'
import { OracleProvenancePanel } from './OracleProvenancePanel'

const DETAIL_ORDER = ['syntax_validity', 'assertion_quality', 'line_coverage', 'branch_coverage', 'mutation_score', 'generation_success']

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

function ProvenanceTable({ evaluation }) {
  const metrics = indexMetrics(evaluation)
  const names = DETAIL_ORDER.filter((name) => metrics[name])

  return (
    <div className="overflow-x-auto rounded-xl border border-slate-800">
      <table className="w-full min-w-[56rem] text-left text-sm">
        <caption className="sr-only">Metric states and tool-version provenance</caption>
        <thead className="bg-slate-900 text-xs text-slate-400">
          <tr>
            <th scope="col" className="px-4 py-3 font-medium">Metric</th>
            <th scope="col" className="px-4 py-3 font-medium">Value and reason</th>
            <th scope="col" className="px-4 py-3 font-medium">Tool</th>
            <th scope="col" className="px-4 py-3 font-medium">Evaluator</th>
            <th scope="col" className="px-4 py-3 font-medium">Formula</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-800">
          {names.map((name) => {
            const record = metrics[name]
            const provenance = record.provenance
            return (
              <tr key={name} data-testid={`provenance-${name}`}>
                <th scope="row" className="px-4 py-3 font-medium text-slate-200">{METRIC_LABELS[name] ?? name}</th>
                <td className="px-4 py-3"><MetricStateBadge record={record} label={METRIC_LABELS[name]} showReason /></td>
                <td className="px-4 py-3 font-mono text-xs text-slate-300">{provenance ? toolLabel(provenance) : 'Not recorded'}</td>
                <td className="px-4 py-3 font-mono text-xs text-slate-400">{provenance?.evaluator_version ?? 'Not recorded'}</td>
                <td className="px-4 py-3 text-xs text-slate-400 [overflow-wrap:anywhere]">{provenance?.formula ?? 'Not recorded'}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

/** Full evaluation of one run: metric provenance, coverage, mutation, assertions and oracle provenance. */
export function EvaluationDetail({ run, evaluation, projectId, requestAuthed }) {
  const metrics = indexMetrics(evaluation)

  return (
    <section aria-labelledby="evaluation-detail-title" className="space-y-5 rounded-xl border border-slate-700 bg-slate-950/40 p-4 sm:p-5">
      <header className="space-y-1">
        <h2 id="evaluation-detail-title" tabIndex={-1} className="text-lg font-semibold text-white focus:outline-none">
          Run evaluation: {run.function_name} · {run.strategy} · {run.model} · repeat {run.repeat}
        </h2>
        <p className="text-xs text-slate-400">
          Evaluated <time dateTime={utc(evaluation.evaluated_at)}>{formatDate(utc(evaluation.evaluated_at))}</time>
          {' · '}Source SHA-256 <span className="font-mono text-slate-300 [overflow-wrap:anywhere]">{evaluation.source_sha256}</span>
        </p>
      </header>

      <ProvenanceTable evaluation={evaluation} />

      <CoverageVisualizationCard coverage={metricValue(metrics.line_coverage)} lineDetails={evaluation.coverage_details} />
      <MutationVisualizationCard mutationScore={metricValue(metrics.mutation_score)}
        mutationDetails={evaluation.mutation_details ?? { mutants: [], summary: {} }} />
      <AssertionQualityCard assertionScore={metricValue(metrics.assertion_quality)}
        assertionDetails={assertionDetailsForCard(evaluation.assertion_details)} />
      <OracleProvenancePanel projectId={projectId} runId={run.id} requestAuthed={requestAuthed} />
    </section>
  )
}
