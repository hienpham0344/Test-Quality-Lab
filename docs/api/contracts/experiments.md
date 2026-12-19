# Experiment Configuration, `CSV_ONLY` Mode & Immutable Snapshots (`FR-EXP-001`–`007`, `UC-06`)

Owner-scoped endpoints under `/api/v1/projects/{project_id}/experiments` validate experiment configurations across `PYTHON`, `CSV_WITH_REFERENCE`, and independent `CSV_ONLY` input modes, persist editable drafts, freeze immutable snapshots with versioned cryptographic provenance hashes, and expose snapshot history.

## Input Modes, Validation & Matrix Rules

- **Input modes (`FR-EXP-001`, `FR-EXP-002`, `FR-CSV-005`, SRS §4.6 Bảng 4-C2)**:
  1. **`PYTHON`**: Owned `source_id` + `source_revision` (`dataset_id: null`) and `1..500` AST-verified `function_names` (`MAX_TARGET_FUNCTIONS = 500`).
  2. **`CSV_WITH_REFERENCE`**: Owned `source_id` + `source_revision` paired with an owned CSV `dataset_id` + `dataset_revision` and non-empty valid `selected_rows` (`422 CSV_ROW_INVALID` if any selected row has `status != "valid"`).
  3. **`CSV_ONLY` (`source_id: null`)**: Independent CSV-only experiment without a separate `.py` source upload. Joins `DatasetVersion.input_rows` + `rows` by physical `row_number`, verifies every selected row carries valid embedded `python_source` passing AST compilation, static safety policy (`FR-PYS-003`), and target function existence, and derives distinct `(target_source_sha256, function_name)` targets (`1..500`).
- **Strict Row/Function Alignment (`BR-06`)**: Selected CSV rows whose `function_name` is outside the selected target functions (and, in `CSV_ONLY` mode, selected target functions missing from selected rows) are rejected explicitly with `422 INPUT_INVALID` rather than silently dropped.
- **Models & Strategies (`FR-EXP-001`, `FR-EXP-007`)**: `>= 1` distinct `(provider, model)` pairs (`groq`, `gemini`, `openrouter`) and `>= 1` distinct strategies in `L1`–`L5` (canonicalized in `L1..L5` order).
- **Planned Run Limit (`NFR-SEC-004`, Bảng 3-A)**: `run_count = len(targets) * len(models) * len(strategies) * repeats` must satisfy `1 <= run_count <= 1000` (`MAX_PLANNED_RUNS = 1000`; `422 EXPERIMENT_RUN_LIMIT` if exceeded).

## Freezing & Immutability (`FR-EXP-003`, `FR-EXP-006`, `BR-03`)

`POST /api/v1/projects/{project_id}/experiments/{experiment_id}/snapshots` (`201 Created`):
1. Row-locks the parent `Experiment` (`SELECT ... FOR UPDATE`) so concurrent freeze requests allocate strictly monotonic `snapshot_number` values without collision.
2. Verifies encrypted provider credentials exist for every selected provider (`409 CREDENTIAL_MISSING`); stores only `credential_key_id` and masked `credential_key_hint` (never raw secrets).
3. Verifies every selected strategy has an `APPROVED` `PromptVersion` (`409 PROMPT_NOT_APPROVED`) with a valid, consistent output protocol (`output_schema` + `schema_version` via `require_consistent_protocol`).
4. Freezes Python source or per-row `CSV_ONLY` embedded `(target_source_sha256, function_name, python_source)` targets, CSV `original_sha256`/mapping/rows/selection, model targets, generation parameters, prompt versions (`origin`, `schema_version`, rendered prompt SHA-256 hashes), `run_hash` per planned run (`experiment_snapshot_runs`), and versioned canonical `snapshot_sha256` (`app.modules.experiments.frozen`).
5. `ExperimentSnapshot` and `ExperimentSnapshotRun` rows are strictly append-only (`409 SNAPSHOT_IMMUTABLE` on any update/delete attempt or any post-freeze `Execution` source/dataset override). Subsequent project metadata edits, source/dataset revisions, prompt approvals, or draft edits never alter previously frozen snapshots.

## Project Experiment List (`FR-PRJ-003`, `FR-EXP-006`)

`GET /api/v1/projects/{project_id}/experiments` → `200` array of experiments (`ExperimentOutput` plus derived summary). Total match count is returned in `X-Total-Count` (exposed via CORS).

| Query | Values | Default |
|---|---|---|
| `status` | `DRAFT`, `READY`, `QUEUED`, `RUNNING`, `PAUSED`, `COMPLETED`, `FAILED`, `CANCELLED` | none (all) |
| `order` | `desc` or `asc` by `created_at`, tie-break by `id` | `desc` |
| `limit` | `1`–`100` | `100` |
| `offset` | `>= 0` | `0` |

Extra fields per item:
- `input_mode`: `"PYTHON"`, `"CSV_WITH_REFERENCE"`, or `"CSV_ONLY"` (`source_id` is `null` for `CSV_ONLY`).
- `status` (derived): `DRAFT` (no frozen snapshot), `READY` (frozen, no generation job), then from generation jobs where active/paused jobs take precedence (`RUNNING`, `QUEUED`, `PAUSED`), otherwise the latest job's terminal state (`COMPLETED` / `FAILED` / `CANCELLED`).
- `runs_total`, `runs_done` (`COMPLETED`), `runs_failed` (`FAILED` + `TIMEOUT`), plus draft `run_count`.

Errors: `401` without a valid token; identical `404 NOT_FOUND` for missing or unowned projects; `422 INPUT_INVALID` with `fields.status|order|limit|offset`.
