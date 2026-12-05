# Reports & Results Feature (UC-11, UC-13 / FR-RPT-001, 003, 004, 005, 006, FR-EVL-006, BR-11)

The Results & Reports page (`/projects/:projectId/results` and `/reports`) shows run progress, the filtered run
history, the comparable L1–L5 strategy summary, server CSV exports and run deletion. Every figure comes from the
server; the frontend does not aggregate metrics, compare strategies or rank them.

## Data sources (all through `src/services/api.js`)

| UI part | Endpoint | API function | SRS |
|---|---|---|---|
| Progress overview | `GET /projects/{id}/reports/progress` (polled every 10 s) | `getReportProgress` | FR-RPT-001 |
| KPI cards, per-run metric badges, Inspect drilldown | `GET /projects/{id}/reports/results` (`summary`, `runs`) | `getProjectResults` | FR-RPT-001/002 |
| History table + filters | `GET /projects/{id}/reports/history` (`X-Total-Count`) | `getReportHistory` | FR-RPT-003 |
| Strategy comparison tab | `GET /projects/{id}/reports/strategy-summary` | `getStrategySummary` | FR-EVL-006, FR-RPT-004 |
| Export runs CSV | `GET /projects/{id}/reports/exports/runs.csv` | `downloadRunsCsv` | FR-RPT-005 |
| Export strategy CSV | `GET /projects/{id}/reports/exports/strategy-comparison.csv` | `downloadStrategyComparisonCsv` | FR-RPT-005 |
| Delete run results | `DELETE /projects/{id}/reports/runs/{run_id}` | `deleteReportRun` | FR-RPT-006 |

Errors are `ApiError` (`status`, `code`, `fields`) and are mapped by status + code in `reportErrorMessage`
(`report-metrics.js`), never by message text. A 401 from any report call triggers `onExpire`.

## Components

- **`ResultsDashboardPage.jsx`**: tabs ("Progress & history", "Strategy comparison"), queries, debounced filters
  (300 ms), paging (25 per page), exports and the delete flow. The `?experiment=` URL parameter becomes the
  `experiment_id` history filter.
- **`ResultsProgressOverview.jsx`**: planned vs created vs finished runs, a progress bar measured against the
  planned matrix, per-status counts (buttons that set the history status filter), an UNCONFIRMED warning listing
  stale jobs and the server `mismatch_reason` (unconfirmed jobs are never shown as completed), and the server KPI
  values (pass rate, average coverage, mutation score, assertion quality).
- **`ResultsFiltersBar.jsx`**: status, strategy (`L1`..`L5`), provider, model, function, from/to (UTC dates).
  Server 422 `fields` are shown beside the matching input. Holds the two server CSV export buttons; the runs CSV
  endpoint only accepts status, strategy and model, so the bar says which active filters the CSV does not apply.
- **`ResultsHistoryTable.jsx`**: run, experiment + snapshot, status (+ error code), model/provider, strategy,
  coverage and mutation badges (from `/reports/results` by run id), created/finished, Inspect and Delete. Delete is
  disabled for `QUEUED`/`RUNNING` runs (UC-13 exception flow).
- **`DeleteRunDialog.jsx`**: in-app confirmation (shared `Modal`, not `window.confirm`) showing the deletion
  scope. Cancel deletes nothing; confirm calls `DELETE`, then every report query of the project is invalidated.
  A failed delete keeps the dialog open with the mapped error.
- **`StrategyComparisonView.jsx`** + **`StrategyComparabilityNotice.jsx`** + **`StrategyComparisonMatrix.jsx`** +
  **`StrategyComparisonCharts.jsx`**: one block per server group (provider, model, function). The group status
  is shown verbatim (`COMPARABLE`, `INCOMPARABLE`, `INSUFFICIENT_EVIDENCE`) with the server reasons and
  methodology. Each cell shows the mean (or `N/A` without valid samples, or `Not pooled` when the server withholds
  values for an INCOMPARABLE group), `n` valid samples, range, pooled numerator/denominator and exclusions by
  reason (`N/A`, `FAILED`, `TIMEOUT`, `NOT_EVALUATED`). Charts are drawn only for COMPARABLE groups, in server
  order, with one neutral colour. No strategy is highlighted, ranked or called "best".
- **`report-metrics.js`**: presentation helpers only (filter → query mapping, progress figures from server
  counts, cell formatting, error mapping, blob download). Neutral `STRATEGY_TAXONOMY` (`L1`..`L5`).

## Rules kept

- Metric states `0.0`, `N/A`, `FAILED`, `TIMEOUT` are always visually distinct (badge class and `data-state`).
- SRS TBD-04: no official L1–L5 template exists, so levels have neutral labels (no technique names).
- Exports are the server files (formula-safe, secret-free); there is no client-built CSV or JSON export.

## Guided-tour anchors

`data-tour="reports-filters"` (filter grid), `"reports-progress"` (progress overview, in every state),
`"reports-history"` (history section, in every state), `"reports-comparison"` (comparison tab),
`"reports-export"` (export buttons in the filters bar).

## Known gaps (backend)

- `runs.csv` does not accept `provider`, `function_name`, `from`/`to` or `experiment_id`, so an export can
  contain more runs than the filtered history.
- `Content-Disposition` is not in the CORS `expose_headers`; on a cross-origin setup the browser hides it and the
  UI falls back to `project-<id>-runs.csv` / `project-<id>-strategy-comparison.csv`.
- `DELETE /reports/runs/{id}` does not refuse `QUEUED`/`RUNNING` runs (UC-13 exception flow); the UI disables
  Delete for them, but the API itself still accepts the call.
- Progress and KPI cards are project-wide even when the page is opened for one experiment.

## Tests

`frontend/tests/reports/`: `reports-api.test.js` (each API function, success + error codes),
`ResultsDashboardPage.test.jsx` (integration: endpoints, filters, 422, 401, export blob, delete confirm/cancel/
error, comparison tab), `ResultsProgressOverview.test.jsx`, `ResultsFiltersBar.test.jsx`,
`ResultsHistoryTable.test.jsx`, `StrategyComparisonView.test.jsx` (statuses verbatim, no ranking/highlight, value
states), `report-metrics.test.js`.
