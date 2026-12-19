# Quality Evaluation, Anti-Spoofing Gate & 10 `Phụ lục D` Metrics API — `FR-EVL-001`–`007`, `UC-09`–`10`

Base path: `/api/v1/projects/{project_id}/evaluations` · All endpoints require `Authorization: Bearer <access_token>` and return identical `404 NOT_FOUND` if `project_id`, `run_id`, `execution_id`, or `snapshot_id` is missing or owned by another user.

## Anti-Spoofing & Non-Execution Security Invariants (`FR-EVL-001`, `NFR-SEC-002`, `BR-03`)

1. **Zero Untrusted Code Execution**: Uploaded Python sources and LLM-generated tests are inspected statically via `ast.parse()`; zero `subprocess`, `pytest`, `mutmut`, `eval`, or `exec` calls run inside the API or evaluation service.
2. **Public HTTP Anti-Spoofing (`extra="forbid"`)**:
   - `POST .../evaluations/runs/{run_id}/evaluate` (`EvaluateRunInput`) uses `extra="forbid"` and accepts **only** `{ "execution_id": "<uuid | null>" }`. Submitting client-supplied `coverage_trace`, `coverage_report`, `mutation_report`, `generated_code`, `source_code`, or `run_status` is rejected with `422 INPUT_INVALID`.
   - `POST .../evaluations/snapshots/{snapshot_id}/generation-success` (and route alias `POST .../evaluations/snapshots/{snapshot_id}/evaluate`, `SnapshotGenerationSuccessInput`) uses `extra="forbid"` and accepts no inline `runs` override.
   - Runtime and runner-collection metrics (`pytest_collection`, `runtime_pass_rate`, `line_coverage`, `branch_coverage`, `mutation_score`, `execution_duration`) derive **exclusively** from internal `Execution.measurement_evidence` verified against the frozen snapshot's `source_sha256` and the run's `artifact_sha256` (hash mismatch -> `MetricState.FAILED`). While `SANDBOX_DISABLED` prevents runner execution, those dynamic metrics fail closed to `N/A`.
3. **Append-Only `evaluation_key` Metric Batches (`BR-03`)**:
   - `MetricRecord` rows are never overwritten in place. Each evaluation pass computes a deterministic SHA-256 `evaluation_key` over `(run_id, execution_id, evaluator_version, review_digest, evidence_digest)` and persists an immutable batch (`uq_metric_records_run_metric_eval_key` / `uq_metric_records_snapshot_metric_eval_key`).

## Metric States (`FR-EVL-001`, `BR-11`)

| State | `numeric_value` | `unit` | `reason` | Semantics |
|---|---|---|---|---|
| `MEASURED` | Finite `float` (`0.0` preserved distinctly, rounded to 2 decimals) | `"percent"` or `"seconds"` | Optional note | Valid denominator (`> 0` for ratios) and measurement completed (e.g. `0.0%` syntax validity, `0.0%` killed mutants with `survived > 0`, `0.0%` meaningful assertions among reviewed assertions). |
| `N/A` | `null` | `"percent"` or `"seconds"` | Non-empty string | Not applicable or ineligible (`SANDBOX_DISABLED`, `denominator == 0`, `0` assertions or unreviewed assertions, no LLM response received, or run still active/cancelled). |
| `FAILED` | `null` | `"percent"` or `"seconds"` | Non-empty redacted string | Measurement tool/runner failed or target/artifact SHA-256 verification mismatched. |
| `TIMEOUT` | `null` | `"percent"` or `"seconds"` | Non-empty redacted string | Generation call or sandbox runner exceeded its hard timeout. |

## All 10 Official `Phụ lục D` Metrics

1. **`structural_validity`** (`percent`, `FR-EVL-005`): `Responses conforming to frozen output_schema / Responses received × 100`. No response received -> `N/A`; schema/extraction failure on received response -> `MEASURED 0.0%`. Comparable only across matching `schema_version`.
2. **`syntax_validity`** (`percent`, `FR-EVL-005`): `Artifacts passing pure ast.parse() syntax check / Artifacts extracted from schema-valid responses × 100` (strictly separated from `target_linked`). No extracted artifact -> `N/A`; Python syntax error -> `MEASURED 0.0%`.
3. **`pytest_collection`** (`percent`, `FR-EVL-005`): `Artifacts collected by pytest runner / Syntax-valid artifacts × 100`. Fails closed to `N/A` under `SANDBOX_DISABLED` (never substituted by static AST test discovery).
4. **`runtime_pass_rate`** (`percent`, `FR-EXE-002`, `FR-EVL-001`): `Passed / (Passed + Failed + Error) × 100` (`Skipped` and `Timeout` excluded from denominator). `denominator == 0`, incomplete suite timeout, or `SANDBOX_DISABLED` -> `N/A`.
5. **`line_coverage`** (Statement Coverage, `percent`, `FR-EVL-003`): `Executed executable target statements / Total executable target statements × 100` (`coverage.py`). `0` statements or `SANDBOX_DISABLED` -> `N/A`.
6. **`branch_coverage`** (`percent`, `FR-EVL-003`): `Executed feasible branch arcs / Total feasible branch arcs × 100` (`coverage.py`, `branch=True`). `0` branches (never coerced to `100%`), missing branch report, or `SANDBOX_DISABLED` -> `N/A`.
7. **`mutation_score`** (`percent`, `FR-EVL-004`, `BR-10`): `Killed / (Killed + Survived) × 100` (`mutmut` across `AOR, ROR, LCR, SDL, UOI`). Tracks `MutantStatus.ERROR` distinct from `INVALID`, requires `baseline_passed == true`, and excludes `TIMEOUT`, `ERROR`, `INVALID`, and confirmed `EQUIVALENT` from denominator (`denominator == 0` or `SANDBOX_DISABLED` -> `N/A`).
8. **`assertion_quality`** (`percent`, `FR-EVL-007`): `Meaningful reviewed assertions (EFFECTIVE) / Reviewed assertions × 100`. Returns **`N/A`** when the artifact contains `0` assertions or `0` reviewed assertions; returns `MEASURED 0.0%` when `>= 1` assertions are reviewed and `0` are meaningful. Static AST classification (`EQUALITY`, `RELATIONAL`, `TYPE`, `IDENTITY`, `INVARIANT`, `EXCEPTION`, `TRIVIAL`) is exposed in `assertion_details` as supporting evidence for human review.
9. **`execution_duration`** (`seconds`, `FR-EXE-003`): `runner_end − runner_start` in seconds (`unit: "seconds"`, excluding queue wait and workspace prep; never falls back to LLM latency). Unexecuted / `SANDBOX_DISABLED` -> `N/A`; runner timeout -> `TIMEOUT`.
10. **`generation_success_rate`** (snapshot-level, `percent`, `FR-EVL-005`; legacy alias `generation_success` retained for compatibility): `Dispatched calls producing >= 1 artifact passing syntax and verified pytest collection / Total dispatched calls (SENT GenerationAttempts) × 100`. Pre-dispatch cancelled/paused runs (`NOT_SENT`) are excluded from the denominator; post-dispatch API failures are included. Fails closed to **`N/A`** while `SANDBOX_DISABLED` prevents verified runner `pytest_collection`.

---

## Endpoints

### 1. Evaluate a Run
`POST /api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate`

- **Request body** (`extra="forbid"`, optional JSON object):
  ```json
  {
    "execution_id": null
  }
  ```
- Resolves the owned `GenerationRun`, its frozen `ExperimentSnapshot` (including `CSV_ONLY` targets), human `AssertionReview` rows, and (when `execution_id` is supplied or an owned execution exists) verified internal `Execution.measurement_evidence`, appending a new `evaluation_key` batch of run-level `MetricRecord` rows and returning `RunEvaluationOutput` (`200 OK`).

### 2. Get Persisted Run Evaluation
`GET /api/v1/projects/{project_id}/evaluations/runs/{run_id}?execution_id=<uuid?>`

- When `execution_id` is provided, filters strictly to metric batches recorded for that `execution_id` without falling back to unrelated run-scoped batches (`404 NOT_FOUND` if none exist).
- Returns `RunEvaluationOutput` (`project_id`, `run_id`, `execution_id`, `snapshot_id`, `evaluation_key`, `source_sha256`, `evaluated_at`, `metric_records`, `assertion_details`, `mutation_details`, `coverage_details`).

### 3. Compute Snapshot Generation Success Rate
`POST /api/v1/projects/{project_id}/evaluations/snapshots/{snapshot_id}/generation-success` (alias: `POST .../snapshots/{snapshot_id}/evaluate`)

- **Request body**: `{}` (`extra="forbid"`).
- Evaluates `SENT` `GenerationAttempt` calls on the snapshot against verified syntax + runner `pytest_collection`, appends a snapshot-scoped `MetricRecord` (`run_id: null`, `snapshot_id`, `metric_name: "generation_success_rate"`), and returns `200 OK` (with `state: "N/A"` under `SANDBOX_DISABLED`).

### 4. Upsert & List Human Assertion Rubric Reviews (`FR-EVL-007`)
- `PUT /api/v1/projects/{project_id}/evaluations/runs/{run_id}/assertion-reviews` — Persists human review labels (`EFFECTIVE | WEAK | TRIVIAL | INCORRECT | N/A`) and secret-redacted `notes` on `(run_id, assertion_id)`, records `AuditEvent("evaluation.assertion_reviewed", resource_id=run_id)`, and refreshes `assertion_quality`.
- `GET /api/v1/projects/{project_id}/evaluations/runs/{run_id}/assertion-reviews` — Lists persisted reviews ordered by `assertion_id` ascending.

## Metric Provenance (`NFR-REP-001`)

Every `MetricRecord` (across `MEASURED`, `N/A`, `FAILED`, and `TIMEOUT`) includes `unit` and `provenance` (`evaluator_version`, exact `formula`, `tool {name, version}`, `parameters`, `inputs {run_id, execution_id, snapshot_id, source_sha256, generated_code_sha256, schema_version}`, `evaluated_at`). Only hashes and identifiers are stored—never raw source text or secrets.
