# Operational Runbook: Backup, Restore, Integrity Verification & `90d`/`30d` Retention

Covers deterministic secret-free project backups (including `PYTHON`, `CSV_WITH_REFERENCE`, and independent **`CSV_ONLY`** snapshots), tamper-evident restore, SHA-256 integrity auditing, orphan artifact cleanup, owner-scoped audit inspection, and automated daily Celery Beat `90-day` / `30-day` retention (`SRS v1.2 §4.5`, `NFR-DAT-001`, `NFR-DAT-002`, `NFR-OBS-001`).

---

## 1. Security & Data-Protection Invariants

1. **Zero-Secret Exports (`BR-12`, `NFR-SEC-003`)**: Project backup bundles (`POST /api/v1/projects/{project_id}/audit/backup-export`) **strictly omit** the `provider_credentials` table (neither plaintext keys, encrypted ciphertexts, key IDs, nor vault envelopes are exported). Every string field in the exported JSON passes through `redact_secrets()`, replacing any accidental bearer tokens or provider key patterns with `[REDACTED]`.
2. **Fail-Closed Checksum & Nullable-UUID Verification (`NFR-DAT-001`)**:
   - Restore (`POST /api/v1/audit/backup-restore`) recomputes the canonical outer `bundle_sha256` **and** every embedded `SourceVersion`, `Dataset.original_sha256` + `DatasetVersion`, `PromptVersion`, and `ExperimentSnapshot` digest (via `app.modules.experiments.frozen.verify_snapshot_hash`, supporting v2 `CSV_ONLY`, v2 Python-source, and v1 legacy snapshots) before opening a write transaction.
   - Nullable UUID references (`source_id: null`, `source_revision_id: null` on `CSV_ONLY` experiments/snapshots, `run_id: null` on snapshot-level metrics, `execution_id: null` on static metrics) round-trip cleanly as JSON `null`, while malformed UUID strings such as `"None"` fail closed with `422 INPUT_INVALID`.
   - Any checksum mismatch, invalid `output_schema` on an `APPROVED` prompt (`ck_prompt_versions_approved_schema`), unknown placeholder, or Python AST safety violation aborts restore with `422 INPUT_INVALID`.
3. **Path-Traversal & Symlink Defense**: Artifact verification, orphan cleanup, run deletion, and `BACKUP_STORAGE_DIR` pruning resolve every candidate path canonically, rejecting symlinks (`is_symlink()`) and paths outside the configured root (`is_relative_to()`), failing closed without following symlinks.
4. **Owner Isolation & Auditability**: All project operations enforce ownership (`404 NOT_FOUND` on unowned resources) and append `AuditEvent` records (`report.result_deleted`, `system.artifact_cleanup`, `system.backup_exported`, `system.backup_restored`).

---

## 2. Application-Level Project Backup & Restore (`PYTHON`, `CSV_WITH_REFERENCE`, and `CSV_ONLY`)

### 2.1 Export a Project Backup Bundle

```bash
curl -sS -X POST \
  -H "Authorization: Bearer <ACCESS_TOKEN>" \
  "http://localhost:8000/api/v1/projects/<PROJECT_ID>/audit/backup-export" \
  -o project-backup.json
```

**Bundle structure (`schema_version: "1.0"`, compatible with Alembic head `20261218_0017`)**:
- `project` & `project_history`: Project metadata and append-only revision history.
- `sources`: All `Source` and `SourceVersion` rows (`code`, `byte_size`, `origin` `PASTE | FILE`, `sha256`). Empty `[]` is valid for pure `CSV_ONLY` projects.
- `datasets`: All `Dataset` (`original_sha256`) and `DatasetVersion` rows (`mapping`, `delimiter`, `schema_version`, `input_rows`, `rows`, `selected_rows`, `sha256`).
- `prompts`: All `PromptTemplate` and `PromptVersion` rows (`strategy`, `origin` `USER_CUSTOM | LEGACY_UNKNOWN`, `schema_version`, `output_schema`, `system_template`, `user_template`, `required_variables`, `sha256`).
- `experiments` & `snapshots`: Draft configurations (`input_mode` `PYTHON | CSV_WITH_REFERENCE | CSV_ONLY`, nullable `source_id`) and immutable `ExperimentSnapshot` + `ExperimentSnapshotRun` matrices (including frozen `CSV_ONLY` per-row `(target_source_sha256, function_name, python_source)` payloads and canonical `snapshot_sha256`).
- `generation_jobs`, `generation_runs` & `generation_attempts`: Job/run lifecycle records and redacted prompt/attempt ledgers.
- `executions`, `metric_records` & `assertion_reviews`: Execution records, append-only `evaluation_key` metric batches (`snapshot_id`, `run_id`, `execution_id`, `unit`, `provenance`), and human assertion reviews.
- `artifact_checksums` & `bundle_sha256`: Manifest of referenced `.py` artifact relative paths/SHA-256 digests and outer canonical SHA-256 checksum.

If an original CSV contains a sensitive header such as `access_token`, the export keeps its digest and omits the raw bytes, even when the import mapping skipped that column.

Restore remaps the snapshot’s dataset reference while keeping the row data used by `{csv_cases}` intact. A subsequent export records `frozen_dataset_id` when the historical ID inside those rows differs from the current dataset ID. This preserves the rendered prompt hash across repeated restores.

### 2.2 Restore a Project Backup Bundle

Restoring creates a **new** project owned by the authenticated user with freshly remapped entity UUIDs so it never collides with existing projects in the same database:

```bash
curl -sS -X POST \
  -H "Authorization: Bearer <ACCESS_TOKEN>" \
  -H "Content-Type: application/json" \
  --data-binary @project-backup.json \
  "http://localhost:8000/api/v1/audit/backup-restore"
```

**Post-Restore Checklist**:
1. Record the returned `project_id` (`201 Created`).
2. Re-configure LLM provider API keys for the restored project via `PUT /api/v1/projects/{new_project_id}/ai-configs/{provider}` (credentials are never included in backups).
3. Run an immediate integrity check (`GET /api/v1/projects/{new_project_id}/audit/integrity`) and confirm `"ok": true` and `"violations": []`.

---

## 3. Infrastructure-Level PostgreSQL + Artifact Volume Backup

When performing full-instance disaster-recovery backups (`NFR-AVL-001`), snapshot PostgreSQL and `ARTIFACT_DIR` together in maintenance/quiesced order:

### 3.1 Consistent Instance Backup

```bash
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_DIR="/var/backups/tql/${TIMESTAMP}"
mkdir -p "${BACKUP_DIR}"

# 1. Dump PostgreSQL with transactional snapshot consistency
pg_dump --format=custom --no-owner --no-privileges \
  --file="${BACKUP_DIR}/postgres.dump" "${DATABASE_URL}"

# 2. Archive on-disk artifact directory without dereferencing symlinks
tar --no-dereference -czf "${BACKUP_DIR}/artifacts.tar.gz" -C /app artifacts

# 3. Record SHA-256 manifest of both archives
(cd "${BACKUP_DIR}" && sha256sum postgres.dump artifacts.tar.gz > SHA256SUMS)
```

### 3.2 Instance Restore Procedure

1. Verify archive checksums before unpacking:
   ```bash
   (cd "${BACKUP_DIR}" && sha256sum --check SHA256SUMS)
   ```
2. Stop API, worker, and beat containers so no concurrent writes occur.
3. Restore PostgreSQL database and verify Alembic schema head (`20261218_0017`):
   ```bash
   pg_restore --clean --if-exists --no-owner --dbname="${DATABASE_URL}" "${BACKUP_DIR}/postgres.dump"
   cd backend && alembic current && alembic upgrade head
   ```
4. Restore `/app/artifacts` with strict ownership and permissions (`0750`), verifying zero symlinks exist:
   ```bash
   find /app/artifacts -type l -print # Must output nothing
   ```
5. Start services and run project integrity checks (`/api/v1/projects/{project_id}/audit/integrity`).

---

## 4. Integrity Verification & Tamper Detection

```bash
curl -sS \
  -H "Authorization: Bearer <ACCESS_TOKEN>" \
  "http://localhost:8000/api/v1/projects/<PROJECT_ID>/audit/integrity"
```

**Response**:
```json
{
  "project_id": "550e8400-e29b-41d4-a716-446655440000",
  "ok": true,
  "checked_records": 12,
  "checked_artifacts": 4,
  "violations": []
}
```

- `IntegrityService` verifies `SourceVersion.sha256`, `Dataset.original_sha256`, `DatasetVersion.sha256`, `PromptVersion.sha256`, `ExperimentSnapshot.snapshot_sha256` (using `frozen.verify_snapshot_hash` across Python-source, `CSV_ONLY`, and legacy v1 snapshots), and on-disk artifact files.
- Violation categories: `hash_mismatch`, `artifact_missing`, `artifact_hash_mismatch`, and `artifact_unsafe_path`.

---

## 5. Orphan Artifact Cleanup & Audit Trail Inspection

### 5.1 Safe Two-Step Orphan Cleanup

Always preview unreferenced files with `dry_run=true` before deleting with `dry_run=false`:

```bash
curl -sS -X POST -H "Authorization: Bearer <ACCESS_TOKEN>" \
  "http://localhost:8000/api/v1/projects/<PROJECT_ID>/audit/cleanup-orphans?dry_run=true"

curl -sS -X POST -H "Authorization: Bearer <ACCESS_TOKEN>" \
  "http://localhost:8000/api/v1/projects/<PROJECT_ID>/audit/cleanup-orphans?dry_run=false"
```

### 5.2 Query Owner-Scoped Audit Events

```bash
curl -sS \
  -H "Authorization: Bearer <ACCESS_TOKEN>" \
  "http://localhost:8000/api/v1/audit-events?action=system.backup_exported&from=2026-12-01&to=2026-12-31&limit=50&offset=0"
```

---

## 6. Automated `90-Day` Log/Audit & `30-Day` Backup Retention (`NFR-OBS-001`, `NFR-DAT-002`)

Per SRS v1.2 §4.5 (`Lưu giữ dữ liệu`), `NFR-OBS-001`, and `NFR-DAT-002`, Celery Beat runs the idempotent task `audit.run_retention` (`audit-run-retention`, daily at **`03:30 UTC`**) implemented in `backend/app/modules/audit/retention.py` (`RetentionService.run_retention_cleanup`).

### 6.1 Retention Policy & Configuration

| Setting (`backend/app/core/config.py`) | Default | Behavior |
|---|---|---|
| `LOG_AUDIT_RETENTION_DAYS` | `90` | Prunes `audit_events` rows with `created_at < now - 90 days`, and scrubs raw log payloads (`logs` / stdout / stderr) on **terminal** `Execution` rows older than `90` days while leaving `Execution` records, status, case counts, cases, oracle provenance, and `MetricRecord` batches **100% intact**. Repeat runs at the same cutoff perform `0` SQL writes. |
| `BACKUP_RETENTION_DAYS` | `30` | Unlinks regular `.json` project backup archive files with `mtime < now - 30 days` inside `BACKUP_STORAGE_DIR` (when configured). |
| `BACKUP_STORAGE_DIR` | `None` (unset) | Dedicated directory for stored `.json` backup archives. When unset or blank, filesystem backup pruning is a **safe no-op**. |

### 6.2 Fail-Closed `BACKUP_STORAGE_DIR` Guardrails & User-Data Protection

- `validate_backup_storage_dir` refuses symlinks (`is_symlink()`), root or system directories (`/`, `/etc`, `/usr`, `/var`, `/home`, `/root`, `/tmp`), the user home directory (`Path.home()`), the repository root, and any path overlapping `ARTIFACT_DIR` or `SANDBOX_WORKDIR`.
- Inside a validated `BACKUP_STORAGE_DIR`, `RetentionService` skips symlink entries, verifies `entry.resolve().is_relative_to(base_resolved)`, and unlinks **only** regular `.json` files strictly older than `BACKUP_RETENTION_DAYS`.
- **User domain data is never auto-expired**: Python sources, CSV datasets, prompt versions, frozen experiment snapshots, generation responses/artifacts, and evaluation metrics persist indefinitely until explicitly deleted by the owner (`UC-13`).
