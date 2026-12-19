import { summarizeCases } from './case-evidence'
import { CoverageVisualizationCard } from './CoverageVisualizationCard'
import { MutationVisualizationCard } from './MutationVisualizationCard'
import { AssertionQualityCard } from './AssertionQualityCard'
import { ProvenanceAuditCard } from './ProvenanceAuditCard'

export function QualityEvaluationView({
  execution,
  projectId,
  runId,
  session,
  onRefresh,
  onExpire,
  onInspectCase,
}) {
  if (!execution) return null

  const metrics = execution.metrics || {}
  // Line-level details only when the backend sent them; never derived or invented from the percentage.
  const lineDetails = execution.coverage_details || null

  const mutationDetails = execution.mutation_details ?? { mutants: execution.mutants }
  const details = execution.assertion_details ?? {
    assertions: execution.assertions,
    unavailable_reason: execution.assertion_unavailable_reason,
  }
  const assertions = Array.isArray(details.assertions) ? details.assertions : []
  const cases = summarizeCases(execution)
  const complete = cases.passRate !== null && !cases.error && !cases.skipped && assertions.length > 0 &&
    (details.summary?.total === undefined || details.summary.total === assertions.length) &&
    assertions.every((item) => ['VERIFIED', 'FAILED', 'INEFFECTIVE'].includes(item?.status))
  const reportedRate = details.summary?.pass_rate
  const verified = assertions.filter((item) => item?.status === 'VERIFIED').length
  const calculatedRate = complete ? (verified / assertions.length) * 100 : null
  const consistent = complete && (reportedRate === undefined ||
    (Number.isFinite(reportedRate) && reportedRate.toFixed(1) === calculatedRate.toFixed(1)))
  const passRate = ['FAILED', 'TIMEOUT'].includes(reportedRate) ? reportedRate
    : consistent && (verified === assertions.length || calculatedRate.toFixed(1) !== '100.0') ? calculatedRate : 'N/A'
  const assertionDetails = {
    ...details,
    summary: {
      ...details.summary,
      pass_rate: passRate,
      pass_rate_reason: passRate === 'N/A'
        ? cases.reason ?? details.unavailable_reason ?? 'Incomplete or inconsistent assertion results.'
        : undefined,
      density: details.summary?.density ?? (execution.cases?.length && Array.isArray(details.assertions)
        ? assertions.length / execution.cases.length : 'N/A'),
    },
  }

  return (
    <div data-testid="quality-evaluation-view" className="space-y-6">
      {/* Coverage Visualization Card */}
      <CoverageVisualizationCard
        coverage={metrics.coverage}
        lineDetails={lineDetails}
        sourceName={execution.source_name}
        sandboxPolicy={execution.sandbox_policy}
      />

      {/* Mutation Visualization Card */}
      <MutationVisualizationCard
        mutationScore={metrics.mutation_score}
        mutationDetails={mutationDetails}
        onInspectCase={onInspectCase}
      />

      {/* Assertion Quality Card */}
      <AssertionQualityCard
        assertionScore={metrics.assertion_score}
        assertionDetails={assertionDetails}
        testCases={execution.cases}
        projectId={projectId}
        runId={runId}
        session={session}
        onRefresh={onRefresh}
        onExpire={onExpire}
        onInspectCase={onInspectCase}
      />

      {/* Source Provenance & Audit Card */}
      <ProvenanceAuditCard execution={execution} />
    </div>
  )
}
