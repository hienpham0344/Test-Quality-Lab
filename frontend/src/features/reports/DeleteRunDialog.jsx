import { AlertTriangle, Loader2 } from 'lucide-react'
import { Modal } from '../../components/common/Modal'

/**
 * FR-RPT-006 / UC-13: in-app confirmation before `DELETE /reports/runs/{id}`. Shows the deletion scope;
 * "Cancel" (alternate flow) deletes nothing. `errorMessage` is the mapped server error, if any.
 */
export function DeleteRunDialog({ run, isDeleting = false, errorMessage = '', onConfirm, onCancel }) {
  if (!run) return null
  return (
    <Modal labelledBy="delete-run-title" describedBy="delete-run-description" onClose={onCancel} dismissible={!isDeleting}
      className="max-w-md border-carbon-700 bg-carbon-850 p-5">
      <div data-testid="delete-run-dialog" className="space-y-4">
        <div className="flex items-start gap-3">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md border border-red-800 bg-red-950 text-red-300">
            <AlertTriangle size={18} aria-hidden="true" />
          </div>
          <div>
            <h3 id="delete-run-title" className="text-base font-semibold text-zinc-100">Delete run results?</h3>
            <p id="delete-run-description" className="mt-1 text-xs text-zinc-400">
              This permanently deletes the run&apos;s raw response, generated test artifact, executions and every metric derived from it.
              Reports are recomputed afterwards. An audit entry without any content is kept. This cannot be undone.
            </p>
          </div>
        </div>

        <dl className="space-y-1.5 rounded-lg border border-carbon-700 bg-carbon-900 p-3 text-xs">
          <div className="flex justify-between gap-3"><dt className="text-zinc-400">Run ID</dt><dd className="font-mono text-zinc-200">{run.run_id}</dd></div>
          <div className="flex justify-between gap-3"><dt className="text-zinc-400">Function</dt><dd className="font-mono text-zinc-200">{run.function_name}</dd></div>
          <div className="flex justify-between gap-3"><dt className="text-zinc-400">Model / strategy</dt><dd className="font-mono text-zinc-200">{run.model} · {run.strategy}</dd></div>
          <div className="flex justify-between gap-3"><dt className="text-zinc-400">Status</dt><dd className="font-mono text-zinc-200">{run.status}</dd></div>
        </dl>

        {errorMessage && (
          <p role="alert" data-testid="delete-run-error" className="rounded-lg border border-red-800 bg-red-950/50 p-2.5 text-xs text-red-200">
            {errorMessage}
          </p>
        )}

        <div className="flex justify-end gap-2">
          <button type="button" onClick={onCancel} disabled={isDeleting} data-initial-focus data-testid="cancel-delete-run-btn"
            className="min-h-9 cursor-pointer rounded-md border border-carbon-600 bg-carbon-800 px-3.5 text-xs font-medium text-zinc-200 hover:bg-carbon-700 disabled:opacity-50">
            Cancel
          </button>
          <button type="button" onClick={onConfirm} disabled={isDeleting} data-testid="confirm-delete-run-btn"
            className="inline-flex min-h-9 cursor-pointer items-center gap-2 rounded-md bg-red-600 px-3.5 text-xs font-semibold text-white hover:bg-red-500 disabled:opacity-50">
            {isDeleting && <Loader2 size={13} className="animate-spin" aria-hidden="true" />}
            {isDeleting ? 'Deleting…' : 'Delete results'}
          </button>
        </div>
      </div>
    </Modal>
  )
}
