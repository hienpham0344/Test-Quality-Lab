import { Modal } from '../../components/common/Modal'
import { useEffect, useMemo, useRef, useState } from 'react'
import { AlertTriangle, Play, RefreshCw, ShieldAlert, X } from 'lucide-react'

export function TriggerExecutionModal({
  runs = [],
  snapshots = [],
  datasets = [],
  sources = [],
  initialRunId = null,
  isLoadingRuns = false,
  runsError = null,
  onRetryRuns,
  onConfirm,
  onClose,
  isSubmitting = false,
}) {
  const eligibleRuns = useMemo(
    () => runs.filter((r) => r.status === 'COMPLETED' && r.artifact_eligible === true),
    [runs],
  )
  const snapshotById = useMemo(
    () => new Map(snapshots.map((s) => [s.id, s])),
    [snapshots],
  )

  const [suiteName, setSuiteName] = useState('Benchmark Suite Run')
  const [generationRunId, setGenerationRunId] = useState('')
  const [overrideSnapshot, setOverrideSnapshot] = useState(false)
  const [datasetId, setDatasetId] = useState('')
  const [sourceId, setSourceId] = useState('')
  const prevInitialRunIdRef = useRef(initialRunId)

  useEffect(() => {
    const initialChanged = initialRunId !== prevInitialRunIdRef.current
    prevInitialRunIdRef.current = initialRunId

    if (eligibleRuns.length === 0) {
      if (generationRunId !== '') setGenerationRunId('')
      return
    }

    const initialIsEligible = Boolean(initialRunId && eligibleRuns.some((r) => r.id === initialRunId))
    if (initialChanged && initialIsEligible) {
      setGenerationRunId(initialRunId)
      return
    }

    const currentStillEligible = Boolean(generationRunId && eligibleRuns.some((r) => r.id === generationRunId))
    if (!currentStillEligible) {
      setGenerationRunId(initialIsEligible ? initialRunId : eligibleRuns[0].id)
    }
  }, [eligibleRuns, initialRunId, generationRunId])

  const selectedRun = useMemo(
    () => eligibleRuns.find((r) => r.id === generationRunId) || null,
    [eligibleRuns, generationRunId],
  )
  const selectedSnapshot = selectedRun ? snapshotById.get(selectedRun.snapshot_id) : null
  const selectedDataset = useMemo(
    () => datasets.find((d) => d.id === datasetId) || null,
    [datasets, datasetId],
  )
  const selectedSource = useMemo(
    () => sources.find((s) => s.id === sourceId) || null,
    [sources, sourceId],
  )

  function handleOverrideToggle(checked) {
    setOverrideSnapshot(checked)
    if (!checked) {
      setDatasetId('')
      setSourceId('')
    }
  }

  function handleSubmit(e) {
    e.preventDefault()
    if (isSubmitting || !generationRunId) return
    onConfirm({
      generationRunId,
      suiteName: suiteName.trim() || 'Benchmark Suite Run',
      datasetId: overrideSnapshot && datasetId ? datasetId : null,
      sourceId: overrideSnapshot && sourceId ? sourceId : null,
    })
  }

  return (
    <Modal labelledBy="trigger-modal-title" onClose={onClose} dismissible={!isSubmitting} className="max-w-lg border-indigo-900/60 relative p-6">
      <button
        type="button"
        onClick={onClose}
        disabled={isSubmitting}
        aria-label="Close dialog"
        className="absolute top-4 right-4 text-slate-400 hover:text-white transition disabled:opacity-50"
      >
        <X size={18} />
      </button>

      <div className="flex items-start gap-3">
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-indigo-950/80 text-indigo-400 border border-indigo-800">
          <Play size={18} />
        </div>
        <div>
          <h3 id="trigger-modal-title" className="text-base font-semibold text-white">
            Launch Execution Run
          </h3>
          <p className="mt-1 text-xs text-slate-400">
            Submit an isolated test execution job for a validated generation artifact.
          </p>
        </div>
      </div>

      {/* Security notice */}
      <div className="mt-4 rounded-lg border border-amber-800/60 bg-amber-950/30 p-3 text-xs text-amber-300/90 flex items-start gap-2">
        <ShieldAlert size={16} className="shrink-0 mt-0.5 text-amber-400" />
        <span>
          Untrusted Python execution is currently disabled: execution of generated tests is disabled until the sandbox
          security review passes. This run will be recorded as BLOCKED, nothing will be executed, and coverage and
          mutation metrics will show N/A.
        </span>
      </div>

      <form onSubmit={handleSubmit} className="mt-4 space-y-4">
        <div>
          <label htmlFor="suite-name-input" className="block text-xs font-medium text-slate-300">
            Suite / Run Name:
          </label>
          <input
            id="suite-name-input"
            data-initial-focus
            type="text"
            value={suiteName}
            onChange={(e) => setSuiteName(e.target.value)}
            placeholder="e.g. Prompt L1 Evaluation"
            maxLength={120}
            required
            className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
          />
        </div>

        {/* Eligible Generation Run Selector */}
        <div className="space-y-2">
          <label htmlFor="generation-run-select" className="block text-xs font-medium text-slate-300">
            Generated Test Artifact (Eligible Completed Runs):
          </label>

          {isLoadingRuns && eligibleRuns.length === 0 ? (
            <p className="rounded-md border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs text-slate-400">
              Loading eligible generation runs…
            </p>
          ) : runsError ? (
            <div className="rounded-md border border-rose-800/70 bg-rose-950/40 p-3 text-xs text-rose-200 space-y-2">
              <p>{runsError.message || 'Failed to load eligible generation runs.'}</p>
              {onRetryRuns && (
                <button
                  type="button"
                  onClick={onRetryRuns}
                  className="inline-flex items-center gap-1.5 rounded border border-rose-700/80 bg-rose-900/40 px-2.5 py-1 text-[11px] font-medium text-rose-100 hover:bg-rose-800/60 transition cursor-pointer"
                >
                  <RefreshCw size={12} />
                  <span>Retry loading runs</span>
                </button>
              )}
            </div>
          ) : eligibleRuns.length === 0 ? (
            <div
              data-testid="no-eligible-runs-notice"
              className="rounded-md border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-400"
            >
              No eligible generated test artifacts found. Complete a generation run that passes all static validation checks first.
            </div>
          ) : (
            <>
              <select
                id="generation-run-select"
                value={generationRunId}
                onChange={(e) => setGenerationRunId(e.target.value)}
                className="w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white focus:border-indigo-500 focus:outline-none"
              >
                {eligibleRuns.map((r) => {
                  const snapName = snapshotById.get(r.snapshot_id)?.name
                  return (
                    <option key={r.id} value={r.id}>
                      {r.function_name || 'test'} · {r.model || 'model'} · {r.strategy || 'strategy'} #{r.repeat ?? 1}
                      {snapName ? ` · ${snapName}` : ''} ({r.id.slice(0, 8)})
                    </option>
                  )
                })}
              </select>

              {selectedRun && (
                <div
                  data-testid="selected-artifact-summary"
                  className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-[11px] text-slate-300 space-y-1 font-mono"
                >
                  <div className="flex flex-wrap justify-between gap-2">
                    <span className="text-slate-400">Run ID:</span>
                    <span className="text-white">{selectedRun.id}</span>
                  </div>
                  <div className="flex flex-wrap justify-between gap-2">
                    <span className="text-slate-400">Snapshot:</span>
                    <span className="text-indigo-300">{selectedSnapshot?.name ?? selectedRun.snapshot_id ?? 'N/A'}</span>
                  </div>
                  <div className="flex flex-wrap justify-between gap-2">
                    <span className="text-slate-400">Target / Model / Strategy:</span>
                    <span className="text-slate-200">
                      {selectedRun.function_name || 'N/A'} · {selectedRun.model || 'N/A'} · {selectedRun.strategy || 'N/A'}
                    </span>
                  </div>
                  <div className="flex flex-wrap justify-between gap-2">
                    <span className="text-slate-400">Artifact SHA-256:</span>
                    <span className="text-cyan-300 truncate max-w-[260px]" title={selectedRun.artifact_sha256 || 'N/A'}>
                      {selectedRun.artifact_sha256 || 'N/A'}
                    </span>
                  </div>
                </div>
              )}
            </>
          )}
        </div>

        {/* Frozen Snapshot Default vs Explicit Override */}
        <div className="space-y-3 rounded-lg border border-slate-800 bg-slate-950/40 p-3">
          {!overrideSnapshot && (
            <p data-testid="frozen-snapshot-default-notice" className="text-xs text-emerald-300/90">
              Using frozen snapshot source &amp; dataset (default).
            </p>
          )}

          <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
            <input
              id="override-snapshot-toggle"
              type="checkbox"
              checked={overrideSnapshot}
              onChange={(e) => handleOverrideToggle(e.target.checked)}
              className="accent-indigo-500"
            />
            <span>Override frozen snapshot inputs with current revision</span>
          </label>

          {overrideSnapshot && (
            <div className="space-y-3 pt-1">
              <div
                data-testid="override-warning-banner"
                className="rounded-md border border-amber-800/70 bg-amber-950/40 p-2.5 text-[11px] text-amber-200 flex items-start gap-2"
              >
                <AlertTriangle size={14} className="shrink-0 mt-0.5 text-amber-400" />
                <span>
                  Overriding frozen snapshot inputs replaces the snapshot-pinned source or dataset with the latest current revision.
                </span>
              </div>

              <div>
                <label htmlFor="dataset-select" className="block text-xs font-medium text-slate-300">
                  Override Dataset (optional):
                </label>
                <select
                  id="dataset-select"
                  value={datasetId}
                  onChange={(e) => setDatasetId(e.target.value)}
                  className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white focus:border-indigo-500 focus:outline-none"
                >
                  <option value="">Use frozen snapshot dataset</option>
                  {datasets.map((d) => (
                    <option key={d.id} value={d.id}>
                      Dataset #{d.id.slice(0, 8)} (current rev {d.current_revision})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label htmlFor="source-select" className="block text-xs font-medium text-slate-300">
                  Override Python Source (optional):
                </label>
                <select
                  id="source-select"
                  value={sourceId}
                  onChange={(e) => setSourceId(e.target.value)}
                  className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white focus:border-indigo-500 focus:outline-none"
                >
                  <option value="">Use frozen snapshot source</option>
                  {sources.map((s) => (
                    <option key={s.id} value={s.id}>
                      Source #{s.id.slice(0, 8)}{s.current_revision != null ? ` (current rev ${s.current_revision})` : ''}
                    </option>
                  ))}
                </select>
              </div>

              <div data-testid="override-revision-summary" className="text-[11px] font-mono text-amber-200/90 space-y-0.5">
                <p>
                  Dataset override:{' '}
                  {selectedDataset
                    ? `${selectedDataset.id} (rev ${selectedDataset.current_revision})`
                    : 'Frozen snapshot dataset'}
                </p>
                <p>
                  Source override:{' '}
                  {selectedSource
                    ? `${selectedSource.id}${selectedSource.current_revision != null ? ` (rev ${selectedSource.current_revision})` : ''}`
                    : 'Frozen snapshot source'}
                </p>
              </div>
            </div>
          )}
        </div>

        <div className="mt-6 flex items-center justify-end gap-3 pt-2">
          <button
            type="button"
            onClick={onClose}
            disabled={isSubmitting}
            className="px-3.5 py-1.5 rounded-lg border border-slate-700 bg-slate-800 text-xs font-medium text-slate-300 hover:bg-slate-700 hover:text-white transition cursor-pointer"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={isSubmitting || !generationRunId}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-indigo-600 text-xs font-medium text-white hover:bg-indigo-500 transition cursor-pointer disabled:opacity-50"
          >
            <Play size={13} />
            <span>{isSubmitting ? 'Submitting…' : 'Start Execution'}</span>
          </button>
        </div>
      </form>
    </Modal>
  )
}
