# Generation Queue, `GenerationAttempt` Ledger, `PAUSED` Cooldown & Strict Artifact Gate (`FR-GEN-001`–`005`, `UC-07`–`09`)

Owner-scoped generation progress dashboard, idempotent Celery job dispatch, atomic worker claiming, quota-cooldown `PAUSED` handling, serialized cancellation, and secret-scrubbed artifact persistence under `/api/v1/projects/{project_id}/generation` (`404 NOT_FOUND` if the project, snapshot, job, or run does not exist or belongs to another user).

Untrusted Python execution remains strictly disabled (`SANDBOX_DISABLED`): generated `.py` test modules are persisted as static UTF-8 files (`{artifact_dir}/{project_id}/{job_id}/{run_id}.py`) after path-containment (`is_relative_to`) and symlink verification.

## Progress Dashboard

`GET /api/v1/projects/{project_id}/generation` returns:

- `launch_enabled: bool` — Whether new generation launches are accepted.
- `approved_snapshots: list[ApprovedSnapshotOption]` — Frozen snapshots belonging to the project (`id`, `experiment_id`, `name`, `snapshot_number`, `input_mode`, `run_count`, `can_start`). `can_start` is `true` only when required provider credentials exist, frozen prompts satisfy protocol validation, and the snapshot has no active (`QUEUED`, `RUNNING`, or `PAUSED`) generation job.
- `jobs: list[GenerationJobOutput]` — Project generation jobs (`id`, `project_id`, `snapshot_id`, `request_id`, `status`, `celery_task_id`, `error_summary`, `cancel_reason`, `cancelled_at`, `created_at`, `updated_at`), where `status` is `QUEUED | RUNNING | PAUSED | CANCELLING | COMPLETED | FAILED | CANCELLED`.
- `runs: list[GenerationRunOutput]` — Generation runs (`id`, `job_id`, `snapshot_id`, `ordinal`, `function_name`, `provider`, `model`, `strategy`, `repeat`, `status`, `attempt_count`, `artifact_eligible`, `validation_failed_stage`, `artifact_sha256`, `error`).
  - Run `status` values include `QUEUED`, `RUNNING`, `PAUSED`, `CANCELLING`, `COMPLETED`, `FAILED`, `TIMEOUT`, `CANCELLED`. Only `COMPLETED`, `FAILED`, `TIMEOUT`, and `CANCELLED` are terminal.
  - Optional `error` contains `stage`, `code`, `message`, and ISO-8601 UTC `occurred_at`, recursively scrubbed via `redact_secrets()`.

`ApprovedSnapshotOption.input_mode` identifies the frozen inputs (`PYTHON`, `CSV_WITH_REFERENCE` or `CSV_ONLY`). `GenerationRunOutput.ordinal` is the one-based position in the frozen run matrix. It stays stable across retries.

For status counts, `GET /api/v1/projects/{project_id}/reports/progress` accepts optional `snapshot_id` and `experiment_id` UUIDs. The [reporting API](reports.md) rejects `DELETE /reports/runs/{run_id}` with `409 RUN_INVALID_STATE` when a run or linked execution is `PENDING`, `QUEUED`, `RUNNING`, `PAUSED` or `CANCELLING`. Both the 137-column `runs.csv` and the expanded `strategy-comparison.csv` return `422 INPUT_INVALID` for an empty selection.

## Idempotent Start (`FR-GEN-001`, `FR-EXP-004`)

`POST /api/v1/projects/{project_id}/generation` (`202 Accepted`) accepts `{snapshot_id, request_id}`:

- Rechecks project ownership (`404 NOT_FOUND`), snapshot membership (`404 NOT_FOUND`), frozen prompt approval & protocol schema (`409 PROMPT_NOT_APPROVED`), and stored provider credentials (`409 CREDENTIAL_MISSING`).
- Deduplicates `(project_id, request_id)` idempotently under serialized per-snapshot locking:
  - Repeating the same `(project_id, request_id)` for the same `snapshot_id` returns `202 Accepted` with the original `job_id` and `deduplicated: true`.
  - Reusing `request_id` for a different `snapshot_id`, or launching while the snapshot already has an active job under another `request_id`, returns `409 GENERATION_CONFLICT`.
- Persists `GenerationJob` + `GenerationRun` rows (`QUEUED`), dispatches Celery task `generation.execute_job`, and records `AuditEvent("generation.started", resource_id=job_id)`.

## Serialized Mid-Batch Cancellation (`FR-EXP-005`, `BR-13`)

`POST /api/v1/projects/{project_id}/generation/jobs/{job_id}/cancel` (`200 OK`) accepts an optional `{reason}` body:

- Acquires atomic `job -> run` row locks so in-flight worker execution and cancellation cannot race:
  - `QUEUED` and `PAUSED` runs transition immediately to `CANCELLED` without dispatching provider calls.
  - If a run is currently `RUNNING`, cancellation coordinates worker stop confirmation before finalizing terminal state so an in-flight worker never overwrites a cancelled run as `COMPLETED`.
  - Repeating cancel on an already `CANCELLED` job is idempotent (`200 OK`); other terminal jobs (`COMPLETED`, `FAILED`) return `409 GENERATION_CONFLICT`.

## `GenerationAttempt` Dispatch Ledger, Retries & `PAUSED` Quota Cooldown (`FR-AIC-004`, `FR-GEN-001`, `FR-GEN-005`)

- **Atomic worker claiming & `GenerationAttempt` tracking**: Each attempt records `attempt_number`, `dispatch_state` (`PREPARED -> SENDING -> SENT | NOT_SENT | UNKNOWN`), `rendered_prompt_redacted` (system + user prompt after `redact_secrets()`), `rendered_prompt_sha256`, timestamps, and sanitized error metadata. Pre-dispatch cancellations/pauses stay `NOT_SENT` and are excluded from the `Generation Success Rate` denominator (`Phụ lục D`).
- **Frozen snapshot rendering (`FR-PRM-002`)**: Renders strictly from `snapshot.frozen_prompts` and frozen Python or `CSV_ONLY` row targets; rejects raw secrets before dispatch (`PROMPT_SECRET_DETECTED`).
- **Error classification & `PAUSED` cooldown**:

  | Provider result | `code` | Run status | Retry | Cooldown / Unsent runs |
  |---|---|---|---|---|
  | `401` / `403` | `PROVIDER_AUTH_FAILED` | `FAILED` | no | no |
  | `402`, or `429` naming quota/billing/credit limit | `PROVIDER_QUOTA_EXHAUSTED` | `FAILED` (triggering run) | no | **Transitions remaining unsent runs & job to `PAUSED`** |
  | rate-limit `429` | `PROVIDER_RATE_LIMITED` | `QUEUED` while retrying, then `FAILED` | yes (`Retry-After` delta-seconds or HTTP-date) | **Transitions remaining unsent runs & job to `PAUSED` once retries exhaust** |
  | `5xx`, network error | `PROVIDER_UNAVAILABLE` | `QUEUED` while retrying, then `FAILED` | yes | no |
  | other `4xx` | `PROVIDER_BAD_REQUEST` | `FAILED` | no | no |
  | request timeout | `PROVIDER_TIMEOUT` | `TIMEOUT` | no | no |
  | malformed/unknown | `UNKNOWN_PROVIDER_ERROR` | `FAILED` (never `COMPLETED`) | no | no |

- A rate-limit response sets a shared cooldown per credential, provider and model. A retry waits at least as long as the cooldown, including the default 60 seconds when `Retry-After` is missing. Redis stores the shared expiry and workers keep a local monotonic fallback. Quota exhaustion or reaching the retry limit pauses unsent sibling runs and records the failure in `job.error_summary` (`NFR-REL-001`).

## Raw Response, Output Schema Parsing & Strict Completion Gate (`FR-GEN-002`–`005`)

- **Raw response & metadata (`FR-GEN-002`, `BR-12`)**: Stores secret-redacted `raw_response` and recursively scrubbed `response_metadata` (`provider`, `model_requested`, `model_returned`, `finish_reason`, `truncated`, `usage`, `latency_ms`, frozen `parameters`, `schema_version`, `system_prompt_sha256`, `user_prompt_sha256`, `response_sha256`, `received_at`).
- **Schema & stage validation (`FR-GEN-003`, `FR-GEN-004`)**: Validates against the frozen `output_schema` (`schema_version`, e.g. `pytest-module/v1`) and records separate stages:
  `generated`, `parsed`, `syntax_valid`, `structure_valid` (non-empty `def test_*`), `target_linked` (references target function), `collected` (`collection_mode: "static-ast"` discovery), and `executable` (`NOT_VERIFIED` while `SANDBOX_DISABLED`).
- Under `pytest-module/v1`, a missing, empty or whitespace-only `test_module` fails parsing. With zero extracted artifacts, `syntax_validity` is `N/A` and its numeric value is `null`. A non-empty module with invalid syntax scores `0.0`.
- **Strict static completion gate (`SRS §4.4`, `NFR-DAT-001`)**: A `GenerationRun` transitions to **`COMPLETED` only when `parsed`, `syntax_valid`, `structure_valid`, and `target_linked` (+ static discovery) all pass**. Any response that fails schema parsing, Python syntax, test structure, or target-function linkage transitions to **`FAILED`** with `error.code = "ARTIFACT_INVALID"` and explicit `validation_failed_stage` on the run and `validation.failed_stage` on the artifact. For syntax failures the pair `error.stage` / `validation.failed_stage` is `syntax` / `syntax_valid`. For missing target calls it is `target_link` / `target_linked`. The redacted response and diagnostics remain available for structural and syntax evaluation.

## Read Run Artifacts, Redacted Prompt & Attempts (`UC-09`, `FR-PRM-002`, `FR-RPT-002`)

`GET /api/v1/projects/{project_id}/generation/runs/{run_id}/artifacts` → `200 OK` (`Cache-Control: no-store`):

```json
{
  "run_id": "uuid",
  "job_id": "uuid",
  "status": "COMPLETED",
  "rendered_prompt_redacted": {
    "system": "You are a Python pytest generator...",
    "user": "Target function: divide(a, b)\n...",
    "rendered_prompt_sha256": "64-hex"
  },
  "attempts": [
    {
      "attempt_number": 1,
      "dispatch_state": "SENT",
      "rendered_prompt_sha256": "64-hex",
      "started_at": "2026-12-18T12:00:00",
      "finished_at": "2026-12-18T12:00:02",
      "error": null
    }
  ],
  "raw_response": "{\"test_module\": \"from target import divide\\n\\ndef test_divide():\\n    assert divide(6, 2) == 3.0\\n\"}",
  "parsed_test": "from target import divide\n\ndef test_divide():\n    assert divide(6, 2) == 3.0\n",
  "response_metadata": {
    "model_returned": "llama-3.3-70b-versatile",
    "finish_reason": "stop",
    "schema_version": "pytest-module/v1",
    "usage": { "prompt_tokens": 92, "completion_tokens": 38, "total_tokens": 130 },
    "latency_ms": 840
  },
  "validation": {
    "schema_version": "pytest-module/v1",
    "collection_mode": "static-ast",
    "eligible": true,
    "failed_stage": null,
    "stages": {
      "generated": "PASSED",
      "parsed": "PASSED",
      "syntax_valid": "PASSED",
      "structure_valid": "PASSED",
      "target_linked": "PASSED",
      "collected": "PASSED",
      "executable": "NOT_VERIFIED"
    },
    "collected_tests": ["test_divide"],
    "reason": null
  },
  "artifact_sha256": "64-hex",
  "error": null
}
```
