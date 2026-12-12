import { Database, FileCode, ShieldCheck } from 'lucide-react'

const NOT_REPORTED = 'Not reported'

function reported(...values) {
  const value = values.find((item) => typeof item === 'string' && item.trim())
  return value ?? null
}

function networkLabel(policy) {
  if (!policy || policy.network === undefined || policy.network === null) return NOT_REPORTED
  return ['none', 'disabled'].includes(policy.network) ? 'Disabled' : String(policy.network)
}

function rootFsLabel(policy) {
  if (policy?.read_only_root === true || policy?.root_fs === 'read_only') return 'Read-only'
  if (policy?.read_only_root === false) return 'Writable'
  return NOT_REPORTED
}

function ReportedValue({ value, className = '' }) {
  if (value === null) return <span className="italic text-slate-500">{NOT_REPORTED}</span>
  return <span className={className}>{value}</span>
}

/**
 * Provenance of a run: only values reported by the API are shown. A missing hash, name or policy value
 * is displayed as "Not reported"; nothing is filled in with placeholder evidence.
 */
export function ProvenanceAuditCard({ execution }) {
  if (!execution) return null

  const sourceName = reported(execution.source_name, execution.source_id)
  const sourceHash = reported(execution.source_sha256, execution.evaluation?.source_sha256)
  const datasetName = reported(execution.dataset_name, execution.dataset_id)
  const datasetHash = reported(
    execution.dataset_sha256,
    execution.dataset_snapshot_id,
    execution.evaluation?.snapshot_id,
    execution.snapshot_id,
  )
  const policy = execution.sandbox_policy && typeof execution.sandbox_policy === 'object' ? execution.sandbox_policy : null
  const timeout = Number.isFinite(policy?.timeout_seconds) ? `${policy.timeout_seconds} seconds` : NOT_REPORTED
  const complete = [sourceHash, datasetHash].every((value) => value !== null)

  return (
    <div
      data-testid="provenance-audit-card"
      className="rounded-xl border border-slate-800 bg-slate-900/90 p-5 shadow-sm space-y-4"
    >
      <div className="flex items-center justify-between border-b border-slate-800/80 pb-3">
        <div className="flex items-center gap-2">
          <ShieldCheck size={18} className="text-emerald-400" aria-hidden="true" />
          <h4 className="text-sm font-semibold text-white tracking-tight">
            Source provenance & metric integrity
          </h4>
        </div>
        <span
          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-medium border font-mono ${
            complete
              ? 'bg-emerald-950/60 text-emerald-300 border-emerald-800/80'
              : 'bg-slate-800 text-slate-300 border-slate-700'
          }`}
        >
          {complete ? 'Hashes reported by the server' : 'Provenance incomplete'}
        </span>
      </div>

      <p className="text-xs text-slate-300 leading-relaxed">
        Only values recorded with this run are shown. Missing values are marked &quot;{NOT_REPORTED}&quot; and are never
        replaced with example data.
      </p>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
        <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3.5 space-y-2">
          <div className="flex items-center gap-1.5 font-semibold text-white">
            <FileCode size={14} className="text-cyan-400" aria-hidden="true" />
            <span>Target Source Artifact</span>
          </div>
          <div className="space-y-1 font-mono text-[11px]">
            <p className="text-slate-300">
              <span className="text-slate-500">File: </span>
              <ReportedValue value={sourceName} />
            </p>
            <p className="text-slate-400 truncate" title={sourceHash ?? NOT_REPORTED}>
              <span className="text-slate-500">SHA-256: </span>
              <ReportedValue value={sourceHash} className="text-cyan-300/90" />
            </p>
          </div>
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3.5 space-y-2">
          <div className="flex items-center gap-1.5 font-semibold text-white">
            <Database size={14} className="text-indigo-400" aria-hidden="true" />
            <span>Dataset Snapshot</span>
          </div>
          <div className="space-y-1 font-mono text-[11px]">
            <p className="text-slate-300">
              <span className="text-slate-500">Dataset: </span>
              <ReportedValue value={datasetName} />
            </p>
            <p className="text-slate-400 truncate" title={datasetHash ?? NOT_REPORTED}>
              <span className="text-slate-500">Dataset SHA-256: </span>
              <ReportedValue value={datasetHash} className="text-indigo-300/90" />
            </p>
          </div>
        </div>
      </div>

      <div className="rounded-lg border border-slate-800 bg-slate-950/40 p-3 text-xs space-y-1.5">
        <div className="flex items-center justify-between text-slate-400">
          <span>Sandbox network:</span>
          <span className="font-mono text-slate-200">{networkLabel(policy)}</span>
        </div>
        <div className="flex items-center justify-between text-slate-400">
          <span>Root filesystem:</span>
          <span className="font-mono text-slate-200">{rootFsLabel(policy)}</span>
        </div>
        <div className="flex items-center justify-between text-slate-400">
          <span>Time limit:</span>
          <span className="font-mono text-slate-200">{timeout}</span>
        </div>
        <div className="flex items-center justify-between text-slate-400">
          <span>Metric State Semantics:</span>
          <span className="font-mono text-slate-300">
            Explicit separation of 0.0% (Zero), N/A, TIMEOUT, and FAILED
          </span>
        </div>
      </div>
    </div>
  )
}
