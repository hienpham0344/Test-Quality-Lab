/**
 * Audit action catalogue (backend `AuditAction`, SRS §4.8). Audit rows hold only the action, an optional
 * resource ID and the time: never names, free text or secrets.
 */
export const AUDIT_ACTIONS = [
  ['auth.registered', 'Account registered'],
  ['auth.email_verified', 'Email verified'],
  ['auth.login_succeeded', 'Signed in'],
  ['auth.login_failed', 'Sign-in failed'],
  ['auth.logged_out', 'Signed out'],
  ['auth.password_reset', 'Password reset'],
  ['ai_credential.saved', 'AI credential saved'],
  ['ai_credential.rotated', 'AI credential re-encrypted'],
  ['ai_credential.deleted', 'AI credential deleted'],
  ['prompt_version.created', 'Prompt version created'],
  ['prompt_version.approved', 'Prompt version approved'],
  ['prompt_bundle.finalized', 'Prompt bundle finalized'],
  ['project.created', 'Project created'],
  ['project.updated', 'Project updated'],
  ['experiment.created', 'Experiment created'],
  ['experiment.snapshot_frozen', 'Experiment snapshot frozen'],
  ['generation.started', 'Generation started'],
  ['generation.cancelled', 'Generation cancelled'],
  ['execution.started', 'Execution started'],
  ['execution.cancelled', 'Execution cancelled'],
  ['evaluation.assertion_reviewed', 'Assertion review saved'],
  ['report.result_deleted', 'Result deleted'],
  ['system.artifact_cleanup', 'Orphan artifacts cleaned up'],
  ['system.backup_exported', 'Backup exported'],
  ['system.backup_restored', 'Backup restored'],
]

const LABELS = Object.fromEntries(AUDIT_ACTIONS)

export function actionLabel(action) {
  return LABELS[action] ?? action
}

/**
 * The API has no outcome field: the outcome is part of the action name. Only `*_failed` actions record a
 * failure; every other action is written after the operation succeeded.
 */
export function actionResult(action) {
  return /_failed$/.test(String(action)) ? 'Failure' : 'Success'
}

/** Project actions store the project ID as `resource_id`; other actions have none. */
export function resourceKind(action) {
  return String(action).startsWith('project.') ? 'Project' : null
}
