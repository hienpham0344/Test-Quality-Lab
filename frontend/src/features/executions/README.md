# Executions, Test Case Details, Safe Logs & Quality Evaluation (UC-08 / UC-09 / UC-10)

This feature implements the Execution status, test case inspection, safe logs, pass/fail UX, coverage/mutation result visualization, and assertion quality view with metric explanations for Sprint 5 ([#50](https://github.com/hienpham0344/Test-Quality-Lab/issues/50) & [#51](https://github.com/hienpham0344/Test-Quality-Lab/issues/51)) and Sprint 6 ([#58](https://github.com/hienpham0344/Test-Quality-Lab/issues/58) & [#59](https://github.com/hienpham0344/Test-Quality-Lab/issues/59)), fulfilling **UC-08**, **UC-09**, and **UC-10** with the following acceptance criteria:
- **Display status** of test execution runs in real time (`QUEUED`, `PENDING`, `RUNNING`, `COMPLETED`, `CANCELLED`, `FAILED`, `TIMEOUT`, `BLOCKED`).
- **Cancel eligible runs with feedback**: Runs in `QUEUED`, `PENDING`, or `RUNNING` status can be cancelled with immediate visual feedback, cancellation reason recording, and audit logging. Completed, cancelled, failed, and timeout runs cannot be cancelled.
- **Pass / Fail UX Breakdown**: Visual pass rate progress bar (% passed vs failed vs timeout), filter chips (`All`, `Passed`, `Failed`, `Timeout`), search query filtering, and high-visibility status indicators.
- **Coverage & Mutation Result Visualization (UC-10, #58)**:
  - **Line Coverage Visualizer**: Visual coverage gauge, executable statement counts (covered vs missed), exercised line ranges (e.g. `L1-L15`, only when the coverage report includes them; a percentage alone shows "line details not available"), and verified mathematical formula:
    $$\text{Line Coverage} = \frac{\text{Covered Executable Lines}}{\text{Total Executable Lines}} \times 100\%$$
  - **Mutation Testing Visualizer (SRS v1.2 Appendix D & BR-10)**: Fault injection score gauge, viable pool count (`Killed + Survived`, strictly excluding `Timeout`, `Error`, `Invalid`, and `Equivalent`), operator classification (AOR, ROR, LCR, SDL, UOI), and interactive filterable mutants table:
    $$\text{Mutation Score} = \frac{\text{Killed}}{\text{Killed} + \text{Survived}} \times 100\%$$
  - **Per-Test Coverage & Mutant Impact**: Individual test case inspection displaying only runner-recorded line traces and killed mutants; never fabricates placeholder line ranges or expected/actual outputs (`"Not recorded"` / `"Unavailable (execution not run)"`, strictly distinguishing JSON `null` from missing fields).
  - **Source Provenance & Audit Card**: Immutable SHA-256 source hash verification, dataset snapshot tracking, and sandbox isolation audit ensuring Definition of Done (DoD) compliance.
- **Assertion Quality View and Metric Explanations (UC-10, SRS v1.2 Appendix D)**:
  - **Assertion Quality Score**:
    $$\text{Assertion Quality} = \frac{\text{Meaningful Reviewed Assertions}}{\text{Reviewed Assertions}} \times 100\%$$
    Returns `N/A` when a test suite has `0` assertions or has not been reviewed yet (never fabricating `0.0%`), while preserving AST assertion breakdown as supporting evidence.
  - **Assertion Pass Rate & Density**:
    $$\text{Assertion Pass Rate} = \frac{\text{Verified Assertions}}{\text{Total Evaluated Assertions}} \times 100\%$$
    $$\text{Assertion Density} = \frac{\text{Total Assertions}}{\text{Total Test Cases}}$$
  - **Supporting Evidence Table**: Filterable and searchable table of AST assertion expressions with assertion type taxonomy (`Equality`, `Relational`, `Type & Instance`, `Identity & Truthiness`, `Structural Invariant`, `Exception`), assertion strength (`HIGH`, `MEDIUM`, `LOW`), status (`VERIFIED`, `FAILED`, `INEFFECTIVE`, `UNCHECKED`), line location, and test drilldown links.
  - **Unavailable Reasons & Assertion-less Warning**: Explicit handling of unevaluated (`N/A`), timeout (`TIMEOUT`), parsing failure (`FAILED`), and zero score states. Highlights tests without assertions (assertion-less tests) providing false coverage confidence.
  - **Metric Equations & Provenance Verification**: Expandable equations drawer explaining non-synthetic AST extraction and penalization of trivial assertions (`assert True`).
- **Individual Execution & Test Case Inspection (UC-09)**: Drill-down inspection of individual test cases displaying name, status, duration, input parameters, expected output vs actual return value, error tracebacks, and tailored human-readable diagnostic explanations.
- **Safe Log Viewer with Explanations (UC-09)**:
  - Strict sandboxing & sanitization preventing XSS and script injection.
  - Secret redaction (API keys, tokens, auth headers) and host path masking.
  - Stream tabs (`All`, `stdout`, `stderr`, `system`) and log level color coding.
  - Interactive diagnostic explanations for assertion errors, runtime exceptions, resource limits, and sandbox security policy enforcement.
  - Real-time log search, line wrapping toggle, copy safe logs, and `.log` download.
- **Metric State Compliance**: Distinguishes numeric zero (`0.0%` / `0`), `N/A`, `FAILED`, and `TIMEOUT` as required by system architecture rules without fabricated values.
- **Sandbox Security Gate Notice** (`data-tour="executions-banner"`): plain English: execution of generated tests is disabled until the sandbox security review passes; runs you start are recorded as `BLOCKED`; coverage/mutation metrics show `N/A`. There is no way to enable execution from the UI.
- **BLOCKED runs**: own badge (shield icon, tooltip and screen-reader explanation), a "Blocked" filter tab, and a notice on the card and in the detail dialog with `error.code` (`SANDBOX_DISABLED`).
- **Run errors**: `FAILED`/`TIMEOUT` runs with `error.code` show a plain-English reason (`execution-status.js` `EXECUTION_ERROR_EXPLANATIONS`), e.g. `BROKER_ENQUEUE_FAILED` -> "The job queue was unavailable when this run was started".
- **Trigger/cancel errors** (`execution-errors.js`, by status + code): `503 SERVICE_UNAVAILABLE` -> "The job queue is unavailable, try again shortly", closes the dialog and refreshes the run list (the backend saves the attempt as a `FAILED` run); `404`, `409 EXECUTION_CANNOT_BE_CANCELLED`, `422 INPUT_INVALID` (`fields.generation_run_id`), `5xx`; `401` -> `onExpire`.
- **Provenance card**: shows only reported values (`source_sha256`, `dataset_sha256`, `sandbox_policy`); missing values read "Not reported". No placeholder hashes or dataset names.

## Components

- `ExecutionsManager.jsx`: Container component with real-time polling (every 10s), status filter tabs (`All`, `Active`, `Completed`, `Cancelled`, `Failed / Timeout`, `Blocked`), search filter, sandbox security notice, feedback notifications, and modals integration. Opening a run loads `GET .../executions/{id}` (`getExecution`) for cases, logs and error; the list item is shown while it loads or if it fails (with retry). Tour anchors: `executions-banner`, `executions-trigger`, `executions-list`.
- `ExecutionCard.jsx`: Run item card displaying suite name, run ID, status badge, execution progress bar for active runs, key metric badges, cancellation notice banner, and contextual actions.
- `ExecutionDetailModal.jsx`: Inspection modal with tabbed views (`All Overview`, `Quality Evaluation (UC-10)`, `Test Cases (UC-09)`, `Safe Logs (UC-09)`), pass/fail summary bar, filtered test cases table, and integrated quality visualizer and `SafeLogViewer`.
- `QualityEvaluationView.jsx`: Composite quality view combining Line Coverage, Mutation Analysis, Assertion Quality, and Provenance Audit cards.
- `CoverageVisualizationCard.jsx`: Line coverage visualizer with statement counts, range tracing, and metric equation drawer.
- `MutationVisualizationCard.jsx`: Mutation testing visualizer with segmented progress bar, KPI counts, and interactive filterable mutants breakdown table.
- `AssertionQualityCard.jsx`: Assertion quality visualizer with composite score, pass rate, density, assertion-less test warnings, and interactive supporting evidence table.
- `ProvenanceAuditCard.jsx`: Source artifact SHA-256 and dataset snapshot provenance card ensuring non-fabricated data integrity.
- `TestCaseDetailModal.jsx`: Individual test case inspection modal with diagnostic explanation banner, inputs vs outputs comparison, per-test coverage and killed mutant traces, evaluated assertion statements list, formatted traceback, and case-to-log navigation.
- `SafeLogViewer.jsx`: Safe execution log viewer with stream filters (`stdout`, `stderr`, `system`), full-text search, line numbers, inline diagnostic explanations, copy, and log download.
- `ExecutionStatusBadge.jsx`: Color-coded status badge with distinct icons and animations.
- `ExecutionMetricBadge.jsx`: Metric display component differentiating `0%` (numeric zero) vs `N/A` vs `FAILED` vs `TIMEOUT`.
- `CancelExecutionModal.jsx`: Confirmation modal for eligible runs with preset reason choices, custom reason text field, and submit spinner.
- `TriggerExecutionModal.jsx`: Dialog to record a new execution run; states that it will be recorded as `BLOCKED` while the sandbox is disabled.
- `log-sanitizer.js`: Pure functions for log sanitization, secret redaction, host path masking, stream detection, and diagnostic explanation generation.
- `execution-status.js`: Utilities for `isCancellable`, `formatMetricState`, `formatDuration`, `calculateLineCoverage`, `calculateMutationScore`, `calculateAssertionPassRate`, `calculateAssertionDensity`, and `calculateAssertionQualityScore`.

## API Contracts & Endpoints

- `GET /api/v1/projects/:projectId/executions`: List runs for project.
- `POST /api/v1/projects/:projectId/executions`: Submit a new test suite run.
- `GET /api/v1/projects/:projectId/executions/:executionId`: Get run details, individual test cases, and execution logs.
- `POST /api/v1/projects/:projectId/executions/:executionId/cancel`: Abort an eligible run with `{ reason }`. Returns 409 if run is already in terminal state.
