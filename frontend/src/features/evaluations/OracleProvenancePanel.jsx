import { useQuery } from '@tanstack/react-query'
import { getExecution } from '../../services/api'

const ORACLE_SOURCES = [
  ['DATASET_VERIFIED', 'Dataset, verified'],
  ['DATASET_UNVERIFIED', 'Dataset, not verified'],
  ['REFERENCE_OBSERVED', 'Observed from the reference function'],
  ['QUARANTINED', 'Quarantined (not used)'],
  ['UNAVAILABLE', 'Unavailable (ORACLE_UNAVAILABLE)'],
]

export function OracleSummary({ execution }) {
  const oracle = execution?.oracle
  const summary = oracle?.summary ?? {}
  if (!oracle) return null
  return (
    <>
      {summary.REFERENCE_OBSERVED > 0 && <span className="font-mono text-xs text-amber-300">reference-observed</span>}
      <dl className="grid gap-2 text-xs tabular-nums sm:grid-cols-2 lg:grid-cols-5">
        {ORACLE_SOURCES.map(([key, label]) => (
          <div key={key} className="rounded-lg border border-carbon-700 bg-carbon-900 p-3">
            <dt className="text-zinc-400">{label}</dt>
            <dd className="pt-0.5 font-mono text-zinc-100 tabular-nums">{Number.isInteger(summary[key]) ? summary[key] : 'N/A'}</dd>
          </div>
        ))}
      </dl>
      <p className="text-xs text-zinc-400">
        Reference function run: {oracle.reference_run == null ? 'N/A' : oracle.reference_run ? 'yes' : 'no'}
        {execution.dataset_sha256 && <> · Dataset SHA-256 <span className="font-mono text-zinc-300 [overflow-wrap:anywhere]">{execution.dataset_sha256}</span></>}
      </p>
    </>
  )
}

/** A run-level evaluation has no specific execution from which to infer an oracle. */
export function OracleProvenancePanel({ projectId, runId, executionId, requestAuthed }) {
  const query = useQuery({
    queryKey: ['private', 'evaluations', projectId, 'oracle', runId, executionId],
    enabled: Boolean(executionId),
    queryFn: async ({ signal }) => {
      const execution = await requestAuthed((token) => getExecution(token, projectId, executionId, signal), signal)
      if (execution.id !== executionId || (execution.generation_run_id && execution.generation_run_id !== runId)) {
        throw new Error('Execution mismatch')
      }
      return execution
    },
    retry: false,
    gcTime: 0,
  })

  const execution = query.data
  return (
    <section aria-labelledby={`oracle-${runId}`} className="space-y-3 rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5">
      <h3 id={`oracle-${runId}`} className="text-sm font-semibold text-zinc-100">Oracle provenance (expected outputs)</h3>
      {!executionId && <p className="text-xs text-zinc-400">Run-level evaluation. No test execution is linked to this run evaluation. Oracle provenance: N/A.</p>}
      {query.isLoading && <p role="status" className="text-xs text-zinc-400">Loading oracle provenance…</p>}
      {query.isError && <p role="alert" className="text-xs text-red-300">Could not load the execution linked to this run.</p>}
      {execution && !execution.oracle && (
        <p className="text-xs text-zinc-400">The linked execution ({execution.status}) has no resolved oracle. Oracle provenance: N/A.</p>
      )}
      <OracleSummary execution={execution} />
    </section>
  )
}
