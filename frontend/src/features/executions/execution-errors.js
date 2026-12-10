import { ApiError as AuthApiError } from '../../services/api'

/** Trigger/cancel errors mapped by HTTP status + error code (never by message text). */
export function describeExecutionError(error, action) {
  if (!(error instanceof AuthApiError)) return `Could not ${action}. Check your connection and try again.`
  if (error.status === 503 && error.code === 'SERVICE_UNAVAILABLE') {
    return 'The job queue is unavailable, try again shortly. The attempt was saved as a FAILED run.'
  }
  if (error.status === 404) return 'The project, dataset, source or run was not found, or you no longer have access to it.'
  if (error.status === 409 && error.code === 'EXECUTION_CANNOT_BE_CANCELLED') {
    return error.message || 'This run can no longer be cancelled.'
  }
  if (error.status === 422 && error.code === 'INPUT_INVALID') {
    return error.fields?.generation_run_id || error.message || 'The run request is not valid.'
  }
  if (error.status >= 500) return `The server could not ${action}. Try again later.`
  return error.message || `Could not ${action}.`
}
