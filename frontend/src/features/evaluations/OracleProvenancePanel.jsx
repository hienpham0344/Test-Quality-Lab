import { useQuery } from '@tanstack/react-query'
import { getExecution, listExecutions } from '../../services/api'

const ORACLE_SOURCES = [
  ['DATASET_VERIFIED', 'Dataset, verified'],
  ['DATASET_UNVERIFIED', 'Dataset, not verified'],
  ['REFERENCE_OBSERVED', 'Observed from the reference function'],
  ['QUARANTINED', 'Quarantined (not used)'],
  ['UNAVAILABLE', 'Unavailable (ORACLE_UNAVAILABLE)'],
]

/** Latest execution linked to the generation run, with its detail (the oracle is only in the detail). */
async function loadOracle(requestAuthed, projectId, runId, signal) {
  const executions = await requestAuthed((token) => listExecutions(token, projectId, signal), signal)
  const linked = executions.filter((item) => item.generation_run_id === runId)
  if (!linked.length) return { execution: null }
  const latest = linked.reduce((a, b) => (String(b.created_at ?? '') > String(a.created_at ?? '') ? b : a))
  const execution = await requestAuthed((token) => getExecution(token, projectId, latest.id, signal), signal)
  return { execution }
}

/** FR-EVL-002: where the expected outputs used for pass/fail and mutation come from. */
export function OracleProvenancePanel({ projectId, runId, requestAuthed }) {
  const query = useQuery({
    queryKey: ['private', 'evaluations', projectId, 'oracle', runId],
    queryFn: ({ signal }) => loadOracle(requestAuthed, projectId, runId, signal),
    retry: false,
    gcTime: 0,
  })

  const execution = query.data?.execution
  const oracle = execution?.oracle
  const summary = oracle?.summary ?? {}

  return (
    <section aria-labelledby={`oracle-${runId}`} className="space-y-3 rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5">
      <h3 id={`oracle-${runId}`} className="text-sm font-semibold text-zinc-100">Oracle provenance (expected outputs)</h3>
      {query.isPending && <p role="status" className="text-xs text-zinc-400">Loading oracle provenance…</p>}
      {query.isError && <p role="alert" className="text-xs text-red-300">Could not load the execution linked to this run.</p>}
      {query.isSuccess && !execution && (
        <p className="text-xs text-zinc-400">No test execution is linked to this run, so no oracle was resolved. Oracle provenance: N/A.</p>
      )}
      {query.isSuccess && execution && !oracle && (
        <p className="text-xs text-zinc-400">
          The linked execution ({execution.status}) has no resolved oracle. This is expected while test execution is disabled. Oracle provenance: N/A.
        </p>
      )}
      {oracle && (
        <>
          <dl className="grid gap-2 text-xs tabular-nums sm:grid-cols-2 lg:grid-cols-5">
            {ORACLE_SOURCES.map(([key, label]) => (
              <div key={key} className="rounded-lg border border-carbon-700 bg-carbon-900 p-3">
                <dt className="text-zinc-400">{label}</dt>
                <dd className="pt-0.5 font-mono text-zinc-100 tabular-nums">{Number.isInteger(summary[key]) ? summary[key] : 'N/A'}</dd>
              </div>
            ))}
          </dl>
          <p className="text-xs text-zinc-400">
            Reference function run: {oracle.reference_run ? 'yes' : 'no'}
            {execution.dataset_sha256 && <> · Dataset SHA-256 <span className="font-mono text-zinc-300 [overflow-wrap:anywhere]">{execution.dataset_sha256}</span></>}
          </p>
        </>
      )}
    </section>
  )
}
