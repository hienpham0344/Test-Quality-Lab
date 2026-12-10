# Audit log (SRS §4.8, NFR-OBS-001, NFR-DAT)

Workspace page at `/audit` (nav entry "Audit log" in the Workspace menu, `data-tour="nav-audit"`).

## Why a workspace route
`GET /api/v1/audit-events` returns the signed-in user's own events and filters only by `action`, `from`, `to`,
`limit` and `offset`. It cannot filter by project, and `resource_id` is set only for `project.created` /
`project.updated`. A per-project route would show misleading data, so the page is workspace-level.

## What the page shows
- **Filters** (`data-tour="audit-filters"`): action (catalogue in `audit-actions.js`), from/to UTC date, rows per page
  (25/50/100). An inverted range is blocked on the client; a server `422 INPUT_INVALID` is also mapped.
- **Table** (`data-tour="audit-table"`): action (label + raw action), resource (project link for project actions),
  time (UTC from the API, shown in local time), result. The API has no outcome field: `*_failed` actions are shown as
  "Failure", all others as "Success" (they are written after the operation succeeded).
- **Paging**: the API returns no total, so the page asks for `limit = pageSize + 1` and enables "Next" only when the
  extra row exists.
- **Verify integrity**: pick an owned project and call `GET /projects/{id}/audit/integrity`; shows OK or the list of
  violations (entity, kind, ID). Hash values are not shown.

No user IDs, names, content or secrets are displayed.

## API (all in `services/api.js`)
`listAuditEvents(token, { action, from, to, limit, offset })`, `verifyProjectIntegrity(token, projectId)`,
`listAllProjects` (existing, for the project picker). Errors are mapped by status + code in `audit-errors.js`.

Tests: `frontend/tests/audit/`.
