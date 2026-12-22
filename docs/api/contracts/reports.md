# Results Dashboard, Unified Strategy Comparison, 10-Metric CSV Exports, `UC-13` Cascade Delete & Audit API (`FR-RPT-001`–`006`)

Base path: `/api/v1/projects/{project_id}/reports` (and `/api/v1/audit-events`, `/api/v1/projects/{project_id}/audit/*`) · All routes require `Authorization: Bearer <access_token>` and enforce strict project ownership (`404 NOT_FOUND` on missing or unowned resources).

## Honest Reporting & 10-Metric Projection Invariants (`SRS §4.4`, `§4.7`, `Phụ lục D`, `BR-11`)

1. **Zero Fabricated Runtime Values**:
   - Completed `GenerationRun` rows without an executed sandbox run expose `total_cases: null`, `passed_cases: null`, `duration_ms: null`, `runtime_pass_rate: "N/A"`, and `execution_duration: "N/A"` (`generation_latency_ms` is tracked separately and **never** reported as `execution_duration`).
   - Authoritative `GenerationRun` + latest `Execution` + latest `evaluation_key` `MetricRecord` batches are queried via typed ORM without cross-execution or cross-batch mixing and are never overwritten by legacy `report_runs` rows.
2. **State Fidelity (`0.0` vs `N/A` vs `FAILED` vs `TIMEOUT`)**:
   - Finite numeric `0.0` (`MEASURED`) is preserved distinctly across JSON summaries, history rows, strategy matrices, and RFC 4180 CSV cells.
   - Aggregate sets containing only `FAILED` or `TIMEOUT` records preserve `"FAILED"` / `"TIMEOUT"` rather than collapsing to `"N/A"`.
   - Each result row exposes redacted `metric_reasons` and `metric_provenance` by metric name. Recorded execution duration failures and timeouts retain the evaluator’s reason and versions in JSON and CSV. Execution status supplies a fallback only when the duration record is absent.
3. **All 10 Official `Phụ lục D` Metrics Exposed Everywhere**:
   - `structural_validity`, `syntax_validity`, `pytest_collection`, `runtime_pass_rate`, `line_coverage` (Statement Coverage), `branch_coverage`, `mutation_score`, `assertion_quality`, `execution_duration` (`seconds`), and `generation_success_rate` (plus `generation_success` compatibility alias).
4. **Shared Filter Scope (`run_filter_params` / `normalize_run_filters`)**:
   - `/reports/summary`, `/reports/results`, `/reports/history`, and `/reports/exports/runs.csv` share one normalized filter parser (`experiment_id`, `snapshot_id`, `status` in `QUEUED|RUNNING|PAUSED|COMPLETED|FAILED|TIMEOUT|CANCELLED`, `strategy` in `L1..L5`, `provider`, case-insensitive exact `model`, `function_name`, inclusive UTC `from`/`to`, and substring `search`), ensuring dashboard KPI cards always match the active filtered history table and exported CSV rows.

---

## Reporting Endpoints

### 1. Filter-Scoped Project Summary & KPIs (`FR-RPT-001`, `FR-RPT-003`)
`GET /api/v1/projects/{project_id}/reports/summary` (accepts shared run filter params) -> `200 OK`

Returns filter-scoped run status counts (`total_runs`, `completed_runs`, `failed_runs`, `timeout_runs`, `cancelled_runs`, `queued_runs`, `running_runs`, `progress_pct`), honest aggregate metrics across all 10 `Phụ lục D` metrics (`"N/A"` when unexecuted), comparability status, and `strategy_comparison`.

The summary uses `pass_rate`, `avg_structural_validity`, `avg_syntax_validity`, `avg_pytest_collection`, `avg_coverage`, `avg_branch_coverage`, `avg_mutation_score`, `avg_assertion_quality`, `avg_execution_duration` and `avg_generation_success_rate`. Results rows and CSV headers use the individual metric names above.

### 2. Filtered Results & KPI Bundle (`FR-RPT-001`–`003`)
`GET /api/v1/projects/{project_id}/reports/results` -> `200 OK`

Accepts the shared run filter set (`experiment_id`, `snapshot_id`, `status`, `strategy`, `provider`, `model`, `function_name`, `from`, `to`, `search`) plus `quality`, `sort_by`, and `sort_dir`, returning `{project_id, total_runs, filtered_runs, summary, comparability, strategy_comparison, runs}` where `summary` reflects the active filtered scope.

### 3. Live Run Progress & Unconfirmed Worker Detection (`FR-RPT-001`, `UC-08`)
`GET /api/v1/projects/{project_id}/reports/progress?snapshot_id=<uuid?>&experiment_id=<uuid?>` -> `200 OK`

Both `snapshot_id` and `experiment_id` are optional UUID query parameters. Omit both for project-wide progress, or supply either or both to narrow the scope.

Returns `{project_id, snapshot_id, updated_at, planned_runs, total_runs, by_status, unconfirmed_jobs, mismatch_reason, runs}`. Any active job without heartbeat updates for `> 10` minutes is flagged in `unconfirmed_jobs` and `mismatch_reason` and is never counted as `COMPLETED` (`SRS §3.13`).

### 4. Paginated Run History (`FR-RPT-003`, `UC-09`)
`GET /api/v1/projects/{project_id}/reports/history` -> `200 OK` array newest-first with total matching count in `X-Total-Count` (exposed via CORS). Supports all shared run filters (including `search`), `limit` (`1..200`, default `50`), and `offset` (`>= 0`); invalid filter values return `422 INPUT_INVALID` with `detail.fields`.

### 5. Unified Comparable `L1`–`L5` Strategy Summary (`FR-EVL-006`, `FR-RPT-004`, `FR-PRM-003`, `UC-10`)
`GET /api/v1/projects/{project_id}/reports/strategy-summary?snapshot_id=<uuid?>&experiment_id=<uuid?>&snapshot_ids=<uuid?...>` -> `200 OK`

`StrategySummaryService` (`app/modules/reporting/strategy_summary.py`) is the **single authoritative engine** powering both `GET /reports/strategy-summary` and `GET /reports/exports/strategy-comparison.csv`:
- Groups runs by `(provider, model, target_source_sha256, function_name)` — cleanly separating independent `CSV_ONLY` rows that share a `function_name` but carry distinct embedded `target_source_sha256` digests, and supporting pure `PYTHON` snapshots (`dataset_sha256: null`) without false missing-provenance flags.
- **Strict same-condition comparability gate (`SRS §4.7`, `Phụ lục D`)**: Pools metrics only when every run in the group shares identical `(target_source_sha256, function_name)`, `(provider, model)`, `input_mode`, `dataset_sha256`, sorted `frozen_selected_rows`, frozen generation parameters, output `schema_version`, per-strategy `prompt_version`, and evaluator/formula/tool version.
- Group statuses:
  - `COMPARABLE`: `>= 2` strategies have valid samples under identical conditions; exposes `valid_samples`, `excluded` counts by reason (`N/A`, `FAILED`, `TIMEOUT`, `NOT_EVALUATED`), `mean`, `min`, `max`, and `pooled_numerator` / `pooled_denominator` / `pooled_value` across all 10 `Phụ lục D` metrics.
  - `INCOMPARABLE`: Runs in the group diverge on any condition key (`reasons` lists every mismatch); `mean`/`min`/`max`/`pooled_*` are withheld (`null`) while sample and exclusion counts remain visible.
  - `INSUFFICIENT_EVIDENCE`: Fewer than two strategies have valid samples for comparison or required provenance is absent.
- Strategies are never ranked and no "winner" is declared.

### 6. Sanitized 137-Column Results CSV Export (`FR-RPT-005`, `UC-11`, `BR-12`)
`GET /api/v1/projects/{project_id}/reports/exports/runs.csv` -> `200 OK` (`Content-Type: text/csv; charset=utf-8`, `Content-Disposition` exposed via CORS, RFC 4180 `\r\n`)

- The legacy path `/reports/exports/results.csv` uses the same handler, filters, permissions and attachment filename.
- Uses the shared filters of `/reports/history` without pagination. `runs.csv` has **137 columns**, including `seed_omission_reason`, `timeout_seconds` and `oracle_is_ground_truth`.
- Both CSV endpoints return **`422 INPUT_INVALID`** when no rows match. The JSON error contains `detail.code = "INPUT_INVALID"` and `detail.message = "No matching report rows available to export"`. No CSV attachment is sent.
- `ResultsDashboardPage` disables `export-csv-btn` while the search debounce is pending and when the history count is `0 matching runs`.
- Exports full provenance (`project_id`, `experiment_id`, `snapshot_id`, `snapshot_sha256`, `input_mode`, `source_sha256`, `target_source_sha256`, `dataset_sha256`, `function_name`, `strategy`, `prompt_version`, `prompt_origin`, `prompt_sha256`, `schema_version`, `provider`, `model`, `repeat_index`, frozen generation `temperature`/`max_tokens`/`top_p`/`seed`/`seed_omission_reason`/`timeout_seconds`, `oracle_source`, `oracle_is_ground_truth`), plus **all 10 `Phụ lục D` metrics** with per-metric `value`/`state`, `numerator`, `denominator`, `unit`, `reason`, and `evaluator_version` / `formula_version` / `tool_version`.
- Applies `redact_secrets()` across all text cells, preserves numeric `0.0` unquoted/unprefixed, and neutralizes spreadsheet formula injection by prefixing `'` when `cell.lstrip()` starts with `=`, `+`, `-`, `@` or raw `cell` starts with `\t` or `\r`.

### 7. Sanitized Strategy Comparison CSV Export (`FR-RPT-005`, `UC-10`, `UC-11`)
`GET /api/v1/projects/{project_id}/reports/exports/strategy-comparison.csv` -> `200 OK` (`text/csv; charset=utf-8`)

- Uses the same `StrategySummaryService` as `GET /reports/strategy-summary`. Filters include `snapshot_id`, `experiment_id`, `snapshot_ids`, `model`, `baseline_strategy` and `strategies`. Zero rows return `422 INPUT_INVALID` with the message above.
- Each of the 10 Appendix D metrics uses the nine columns `{metric}_mean`, `{metric}_min`, `{metric}_max`, `{metric}_pooled`, `{metric}_pooled_numerator`, `{metric}_pooled_denominator`, `{metric}_valid_samples`, `{metric}_excluded` and `{metric}_unit`. The CSV suffix `_pooled` corresponds to the JSON field `pooled_value`.
- Condition and provenance columns are included. Text cells receive the same redaction and formula protection as `runs.csv`.

### 8. Transactional `UC-13` Cascade Run Deletion (`FR-RPT-006`, `NFR-DAT-002`)
`DELETE /api/v1/projects/{project_id}/reports/runs/{run_id}` -> `200 OK` (`ReportSummaryOutput`)

1. Verifies project ownership (`404 NOT_FOUND`) and acquires database row locks (`SELECT ... FOR UPDATE`) on the target `GenerationRun`, all linked `Execution` rows, and any matching `ReportRunRecord`.
2. If the run or any linked execution is non-terminal (`PENDING`, `QUEUED`, `RUNNING`, `PAUSED` or `CANCELLING`), deletion fails with **`409 RUN_INVALID_STATE`** and zero side effects (no DB row deleted, no file touched, no audit event written).
3. Validates all referenced on-disk artifact paths (`resolved.is_relative_to(artifact_root)` and `not candidate.is_symlink()`, returning `403 ACCESS_DENIED` on traversal/symlink before mutating DB).
4. **Atomic single-transaction cascade**:
   - Enqueues validated artifact paths into `artifact_cleanup_outbox` for durable worker removal.
   - Deletes all linked `AssertionReview` rows, direct run- and execution-scoped `MetricRecord` batches, invalidated snapshot-level aggregate `MetricRecord` rows (`generation_success_rate` / `generation_success`), linked `Execution` rows (cases, logs, oracle), `GenerationAttempt` rows, the `GenerationRun`, and any `ReportRunRecord`.
   - Appends `AuditEvent("report.result_deleted", resource_id=run_id)` and returns the recomputed `ReportSummaryOutput`.

---

## Audit, `CSV_ONLY`-Aware Integrity/Backup & `90d`/`30d` Retention (`NFR-OBS-001`, `NFR-DAT-001`/`002`)

- `GET /api/v1/audit-events`: Authenticated user's own `AuditEvent` trail newest-first (`action`, inclusive UTC `from`/`to`, `limit` `1..200`, `offset >= 0`; `422 INPUT_INVALID` when `from > to`), returning `{id, user_id, action, resource_id, created_at}` with zero secrets or PII.
- `GET /api/v1/projects/{project_id}/audit/integrity`: Recomputes SHA-256 digests across `SourceVersion`, `Dataset.original_sha256` + `DatasetVersion`, `PromptVersion`, `ExperimentSnapshot` (`frozen.verify_snapshot_hash` supporting v2 `CSV_ONLY`, v2 Python-source, and v1 legacy snapshots), and on-disk artifacts.
- `POST /api/v1/projects/{project_id}/audit/cleanup-orphans?dry_run=true|false`: Symlink-safe two-step orphan artifact cleanup under `<artifact_dir>/<project_id>` (`system.artifact_cleanup`).
- `POST /api/v1/projects/{project_id}/audit/backup-export` & `POST /api/v1/audit/backup-restore`: Secret-free deterministic JSON backup export (`provider_credentials` strictly omitted) and checksum-verified restore supporting full `PYTHON`, `CSV_WITH_REFERENCE`, and **`CSV_ONLY`** (`source_id: null`) projects and Wave 0/v1.2 columns (`system.backup_exported`, `system.backup_restored`).
- **Automated Celery Beat Retention (`audit.run_retention`, daily `03:30 UTC`)**: Idempotently prunes `audit_events` older than `90` days, clears raw log payloads on terminal `Execution` rows older than `90` days while keeping `Execution` records/counts/cases/oracle/`MetricRecord`s intact, and unlinks regular `.json` backup archives older than `30` days strictly inside a validated non-symlink `BACKUP_STORAGE_DIR` (see [`docs/operations/backup-restore.md`](../../operations/backup-restore.md)).
