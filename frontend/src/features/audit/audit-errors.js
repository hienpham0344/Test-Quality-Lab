import { ApiError } from '../../services/api'

/** User-facing message chosen by status + code (never by message text). */
export function auditErrorMessage(error, context = 'events') {
  if (!(error instanceof ApiError)) return 'Could not reach the server. Check your connection and try again.'
  if (error.status === 401) return 'Your session expired. Sign in again.'
  if (error.status === 422 && error.code === 'INPUT_INVALID') {
    if (error.fields?.from) return 'The start date must be on or before the end date.'
    return 'One of the filters is not valid. Use dates in the YYYY-MM-DD format.'
  }
  if (error.status === 404) return context === 'integrity' ? 'This project was not found, or you do not have access to it.' : 'Not found.'
  if (error.status === 429) return 'Too many requests. Wait a moment and try again.'
  if (context === 'integrity') return 'The integrity check could not be completed. Try again later.'
  if (context === 'projects') return 'Could not load your projects.'
  return 'Could not load the audit log. Try again later.'
}
