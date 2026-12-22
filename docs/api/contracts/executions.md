# Execution Status, Snapshot Input Lock, Safe Logs & Oracle Provenance API — `FR-EXE-001`–`004`, `FR-EVL-002`, `UC-07`–`09`

Base path: `/api/v1/projects/{project_id}/executions` · All endpoints require `Authorization: Bearer <access_token>` and an owned project (`404 NOT_FOUND` on missing or foreign resources).

## Sandbox Security & Fail-Closed Execution Gate (`NFR-SEC-002`)

Untrusted Python execution remains **DISABLED** pending sandbox security sign-off (see [`infra/security/sandbox-policy.md`](../../../infra/security/sandbox-policy.md)):
- `DisabledLauncher` is active by default: every triggered run ends `BLOCKED` with `error.code = "SANDBOX_DISABLED"`, `cases: []`, `duration_ms: null` (never workspace-prep wall-clock time or LLM latency), and no runtime metrics. Nothing is simulated or fabricated.
- Enabling execution requires `SANDBOX_EXECUTION_ENABLED=true`, `SANDBOX_SECURITY_REVIEW_ID`, a `@sha256:` digest-pinned `SANDBOX_IMAGE`, an external privileged launcher service (neither `backend` nor `worker` mounts `/var/run/docker.sock`), and a reviewed runner image (`sandbox/runner/main.py` currently exits with status `78`, which also maps to `BLOCKED`).
- Hardened `SandboxPolicy` (`app/infrastructure/sandbox/policy.py`, stored per run as `sandbox_policy`):
  - Network: `--network none`
  - Root filesystem: read-only (`--read-only`, `noexec` `/tmp` tmpfs)
  - Privileges: non-root UID `65534`, `--cap-drop ALL`, `no-new-privileges`
  - Resource limits: `1` CPU core, `1 GiB` RAM (swap disabled), `60 s` hard timeout

## Statuses & Cancellation Lifecycle (`SRS §3.13`, `FR-EXE-004`)

| Status | Cancellable | Semantics |
|---|---|---|
| `QUEUED` | Yes (immediate -> `CANCELLED`) | Waiting in Celery execution queue |
| `PENDING` | Yes (immediate -> `CANCELLED`) | Pre-launch workspace preparation |
| `RUNNING` | Yes (`-> CANCELLING -> CANCELLED` after worker stop) | Active sandbox runner container |
| `CANCELLING` | No (in-transition) | Termination requested; waiting for worker stop confirmation |
| `CANCELLED` | No (terminal) | Cancelled by owner before completion |
| `COMPLETED` | No (terminal) | Runner finished cleanly (pytest exit `0` or `1`); individual test cases may be `PASSED` or `FAILED` |
| `FAILED` | No (terminal) | Runner error (`RUNNER_ERROR`), `NO_TESTS_COLLECTED` (exit `5`), `WORKSPACE_ERROR`, or `BROKER_ENQUEUE_FAILED` |
| `TIMEOUT` | No (terminal) | Exceeded the `60 s` time limit. See the distinct resource diagnostics below. |
| `BLOCKED` | No (terminal) | Sandbox disabled pending security review (`SANDBOX_DISABLED`); zero code executed |

SRS §3.15 groups time and memory limits under `RUNNER_TIMEOUT`. `NFR-SEC-002` requires stopping on either limit and preserving the specific cause. A timeout records `TIMEOUT`. An out-of-memory (OOM) event at the 1 GiB limit must identify memory exhaustion in the error details, even when the runner uses the shared code and terminal status. Neither event counts as a pass or a killed mutant. With `SANDBOX_DISABLED`, the launcher blocks execution before these limits can be reached.

If a worker loses contact mid-run, `execution.recover_stale` (every 5 minutes) cleans up any container/workspace after `60 s + 5 min` and transitions the run to `FAILED` (`RUNNER_ERROR`) or `CANCELLED` (when a cancel was pending) — never replaying untrusted code and never marking `COMPLETED`.

## Official `Phụ lục D` Runtime & Assertion Metric Equations

Runtime and assertion views in the Execution Detail and Quality Evaluation drawers follow SRS v1.2 `Phụ lục D` strictly (`0.0` vs `N/A` vs `FAILED` vs `TIMEOUT` kept distinct):
- **Runtime Pass Rate (`runtime_pass_rate`)**:
  $$\text{Runtime Pass Rate} = \frac{\text{Passed}}{\text{Passed} + \text{Failed} + \text{Error}} \times 100\%$$
  (`Skipped` and `Timeout` cases are reported separately and excluded from the denominator; `denominator == 0`, incomplete suite timeout, or `BLOCKED` -> `N/A`.)
- **Statement Coverage (`line_coverage`)**:
  $$\text{Statement Coverage} = \frac{\text{Executed Executable Target Statements}}{\text{Total Executable Target Statements}} \times 100\%$$
- **Branch Coverage (`branch_coverage`)**:
  $$\text{Branch Coverage} = \frac{\text{Executed Feasible Branch Arcs}}{\text{Total Feasible Branch Arcs}} \times 100\%$$
- **Mutation Score (`mutation_score`, `BR-10`)**:
  $$\text{Mutation Score} = \frac{\text{Killed}}{\text{Killed} + \text{Survived}} \times 100\%$$
  (`Timeout`, `Error`, `Invalid`, and confirmed `Equivalent` mutants are excluded from the denominator; `Killed + Survived == 0` -> `N/A`.)
- **Assertion Quality (`assertion_quality`)**:
  $$\text{Assertion Quality} = \frac{\text{Meaningful Reviewed Assertions}}{\text{Reviewed Assertions}} \times 100\%$$
  (`0` assertions or unreviewed suite -> `N/A`; reviewed with `0` meaningful -> `MEASURED 0.0%`; static AST assertion traces serve as supporting review evidence.)
- **Execution Duration (`execution_duration`)**:
  $$\text{Execution Duration} = t_{\text{runner\_end}} - t_{\text{runner\_start}}\ \text{(seconds)}$$
  (`duration_ms` is `null` and `execution_duration` is `N/A` whenever the runner did not execute.)

## Endpoints

### 1. List Executions
`GET /api/v1/projects/{project_id}/executions` -> `200 OK` array newest-first (`cases: []`, `logs: []`, `oracle: null` in list summary; full details via `GET .../executions/{execution_id}`). Each execution belongs to its `GenerationRun` (`ON DELETE CASCADE` under `UC-13`).

### 2. Trigger Execution (Frozen Snapshot Input Lock — `BR-03`, `FR-EXP-003`)
`POST /api/v1/projects/{project_id}/executions` (`201 Created`)

```json
{
  "generation_run_id": "run-uuid-optional",
  "suite_name": "Regression Suite Run"
}
```

- **`generation_run_id`**: Must belong to the project and have `validation.eligible == true` (`FR-GEN-004`). When omitted, selects the newest eligible completed run in the project (`422 INPUT_INVALID` if none exists).
- **Strict Frozen Snapshot Input Lock (`409 SNAPSHOT_IMMUTABLE`)**: The execution resolves its target code, `source_sha256`, and `dataset_sha256` strictly from the run's frozen `ExperimentSnapshot` (supporting `PYTHON`, `CSV_WITH_REFERENCE`, and independent **`CSV_ONLY`** snapshots where `snapshot.source_id == null` and target code comes from the frozen embedded `CSV_ONLY` row). Passing any `source_id`, `source_revision`, `dataset_id`, or `dataset_revision` that diverges from the frozen snapshot fails closed with **`409 SNAPSHOT_IMMUTABLE`**.
- **Broker outage (`NFR-REL-002`)**: If Celery enqueue fails, the persisted execution row immediately transitions to `FAILED` (`error = {stage: "queue", code: "BROKER_ENQUEUE_FAILED"}`) and returns `503 SERVICE_UNAVAILABLE` rather than remaining stuck in `QUEUED`.

### 3. Oracle Provenance (`oracle`, `FR-EVL-002`, `BR-07`, `BR-08`, `BR-15`)

`{"rows": [...], "summary": {"DATASET_VERIFIED": n, "DATASET_UNVERIFIED": n, "REFERENCE_OBSERVED": n, "QUARANTINED": n, "UNAVAILABLE": n}, "reference_run": false}`

- **JSON `null` fidelity (`BR-07`)**: Explicit JSON `"null"` in CSV `expected_output` is preserved as the recorded JSON value `null` with `csv` provenance, strictly distinct from missing/blank cells (`UNAVAILABLE`).
- **Honest oracle classification (`BR-08`, `BR-15`)**:
  - `DATASET_VERIFIED`: CSV `expected_output` confirmed against reference execution (`usable: true`, `is_ground_truth: true`).
  - `DATASET_UNVERIFIED`: CSV `expected_output` present without reference execution verification (`usable: false`, **`is_ground_truth: false`** — never treated as verified ground truth while `SANDBOX_DISABLED`).
  - `REFERENCE_OBSERVED`: Output observed by executing the reference function when CSV has no expected value (`usable: true`, **`is_ground_truth: false`** — regression baseline only, never independent ground truth).
  - `QUARANTINED`: CSV `expected_output` contradicts reference function output (`usable: false`, isolated from runtime pass rate and mutation scoring until resolved with audit record).
  - `UNAVAILABLE`: Neither CSV expected value nor reference observation exists (`ORACLE_UNAVAILABLE`, `usable: false`).

### 4. Get Single Execution (`UC-09`)
`GET /api/v1/projects/{project_id}/executions/{execution_id}` -> `200 OK` returning `cases`, `logs`, `oracle`, `source_sha256`, `dataset_sha256`, `artifact_sha256`, `duration_ms` (`null` when unexecuted), and `sandbox_policy`. Unrecorded `covered_lines`, `input`, `expected_output`, or `actual_output` on `cases` remain `null` / empty (never backfilled with synthetic line ranges or inferred strings).

### 5. Cancel Execution (`UC-08`, `FR-EXE-004`)
`POST /api/v1/projects/{project_id}/executions/{execution_id}/cancel` with optional `{"reason": "..."}` -> `200 OK` (`CANCELLED` immediately for `QUEUED`/`PENDING`; `CANCELLING` for `RUNNING` until worker confirms container termination). Non-cancellable states return `409 EXECUTION_CANNOT_BE_CANCELLED`.

## Safe Logs & JUnit Result Boundaries (`FR-EXE-002`, `FR-EXE-003`)

- **Safe `1 MiB` logs**: Entries `{stream: stdout|stderr|system, level: INFO|PASS|FAIL|WARN|SECURITY, message}` pass through `redact_secrets()`, host-path masking (`/workspace`), and control-character stripping. Total serialized output is capped strictly at **`1 MiB` (`1,048,576` bytes) inclusive of the trailing `[log truncated at 1 MiB]` marker**.
- **Bounded JUnit XML**: Parses `<<<TQL-JUNIT-BEGIN>>>...<<<TQL-JUNIT-END>>>` (`<= 2 MiB`, `<= 5000` cases, rejects `DOCTYPE`/`ENTITY` XXE, verifies pytest exit-code consistency, classifies `PASSED | FAILED | ERROR | SKIPPED | TIMEOUT` independently).
