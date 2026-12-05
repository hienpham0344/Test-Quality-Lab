# Evaluations (UC-10, SRS §3.10, FR-EVL-001..007, NFR-REP-001)

Project page at `/projects/:projectId/evaluations` (nav entry "Evaluations" in the current-project menu).
It shows the persisted quality metrics of every generation run of the project.

## What the page shows
- **Sandbox notice**: statement coverage, branch coverage and mutation score need the generated tests to run.
  Untrusted Python execution stays disabled until the sandbox security review passes, so these metrics are usually `N/A`.
  Validity and assertion quality come from static AST analysis (nothing is executed).
- **Legend** (`data-tour="evaluations-legend"`): measured value, measured zero (`0.0%`), `N/A`, `FAILED`, `TIMEOUT`.
- **Summary** (`data-tour="evaluations-summary"`): run counts and the metric-state counts of the runs on the current page.
- **Runs table** (`data-tour="evaluations-table"`), 10 runs per page: eligibility (FR-EVL-001, from the run status),
  validity (`syntax_validity`), assertion quality, statement coverage, branch coverage, mutation score.
  A run with no evaluation (GET returns 404) shows "Not evaluated yet" and an **Evaluate** button
  (`POST .../evaluate` with no body: the backend resolves the run itself; static analysis only).
- **Details** of one run: metric state, reason and numerator/denominator, tool name and version, evaluator version and
  formula (NFR-REP-001); the reused coverage, mutation and assertion cards from `features/executions` (#58/#59);
  oracle provenance (FR-EVL-002) from the execution linked to the run (`generation_run_id`), or `N/A` when none exists.
- **Generation success by snapshot** (FR-EVL-005): computes the snapshot-level metric on demand.

## Metric state rules
`evaluation-metrics.js#metricValue` turns a record into a number only when `state === 'MEASURED'` and the value is
finite. Every other case is the state string (`N/A`, `FAILED`, `TIMEOUT`); a missing record is `N/A`. Nothing unmeasured
is ever shown as `0`. Badges carry `data-metric-state` (`numeric | zero | na | failed | timeout`) and an `aria-label`
that names the state. The assertion card gets `pass_rate: 'N/A'` when the backend sends `null`, because static analysis
never verifies assertions at runtime.

## API (all in `services/api.js`)
| Function | Endpoint |
|---|---|
| `getRunEvaluation` | `GET /projects/{id}/evaluations/runs/{run_id}` |
| `evaluateRun` | `POST /projects/{id}/evaluations/runs/{run_id}/evaluate` |
| `computeSnapshotGenerationSuccess` | `POST /projects/{id}/evaluations/snapshots/{snapshot_id}/generation-success` |
| `getGenerationProgress` (existing) | run list |
| `listExecutions`, `getExecution` (existing) | oracle provenance |

Errors are mapped by status (`401` → session expiry, `404`, `409`, `422`, `429`, other) in `evaluationErrorMessage`.

## Not covered here
- Human assertion rubric reviews (`GET/PUT .../assertion-reviews`) have no UI yet.
- There is no project-level evaluation list endpoint, so evaluations are fetched one run at a time for the visible page.

Tests: `frontend/tests/evaluations/`.
