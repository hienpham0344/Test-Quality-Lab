# Release Acceptance Criteria Checklist (SRS v1.2 — Sprints S0–S7 & v1.2 Remediation)

Tracks release acceptance criteria across baseline infrastructure, all `56` Functional Requirements, all `10` `Phụ lục D` metrics, `19` Non-Functional Requirements, security isolation gates (`TBD-04` and `SANDBOX_DISABLED`), and end-to-end regression verification (`SRS v1.2`, Alembic head **`20261218_0017`**).

---

## 1. Infrastructure, Schema Head & Frontend Bundle Gate (`S0` + `v1.2`)

- [x] Carbon Dark React workbench renders live `/health` status, fail-closed sandbox indicator, and 4-group project sidebar (**Inputs**, **Configuration**, **Pipeline**, **Evaluation & Reports**) without WebGL/gradient bloat.
- [x] Route-level `React.lazy` + `vite.config.js` vendor chunk splitting produces **zero JS chunks `>= 500 kB`** on `npm run build`.
- [x] FastAPI serves `/health`, `/ready`, `/docs`, and `/openapi.json`; PostgreSQL 16, Redis 7, Mailpit, Celery `worker`, and Celery `beat` boot cleanly under Docker Compose.
- [x] All `18` Alembic migrations (`20261029_0001` through **`20261218_0017_srs_v12_foundation.py`**) apply cleanly to head (`20261218_0017`) with zero ORM metadata drift.
- [x] Sandbox fails closed (`DisabledLauncher` + `sandbox/runner/main.py` exit `78` -> `BLOCKED` / `SANDBOX_DISABLED`), and neither `backend` nor `worker` mounts `/var/run/docker.sock`.

---

## 2. Authentication, Sessions & Project Workspace (`FR-AUT-001`–`006`, `FR-PRJ-001`–`003`, `NFR-SEC-001`, `UC-01`–`03`, `UC-12`)

- [x] **Registration & Email Verification (`FR-AUT-001`, `FR-AUT-005`, `UC-01`)**:
  - Strict RFC email normalization, 12–1024 character PBKDF2-HMAC-SHA256 password digest, uniform `409 AUTH_DUPLICATE_EMAIL` on duplicate registration, 24h single-use hashed verification tokens, `/verification/request` + `/verify-email/resend` safe link replacement (invalidating prior tokens only after persistence & enqueue), and durable `auth.*_delivery_failed` audit logging.
- [x] **Sign-In, `1h` Access TTL, Refresh Rotation, Logout & Password Recovery (`FR-AUT-002`–`004`, `FR-AUT-006`, `NFR-SEC-001`, `UC-02`, `UC-12`)**:
  - Constant-time login (`401 AUTH_INVALID_CREDENTIALS` / `403 AUTH_EMAIL_NOT_VERIFIED`), opaque access tokens expiring in **1 hour (`3600` seconds)**, refresh tokens expiring in **1 day (`86400` seconds)**, serialized concurrent `refresh` vs `logout` revocation, and 30-minute single-use password reset bumping `User.auth_epoch`.
- [x] **Owner-Scoped Projects & Append-Only Revision History (`FR-PRJ-001`–`003`, `UC-03`)**:
  - Identical `404 NOT_FOUND` on foreign resources, consistent `1..120` Unicode code-point counting across Python and JavaScript (`Array.from`), append-only `project_history`, unsaved-edit discard confirmation, and `X-Total-Count` search/pagination.

---

## 3. Python AST Policy (`500` Functions) & `20 MiB` CSV Ingestion (`FR-PYS-001`–`004`, `FR-CSV-001`–`006`, `NFR-SEC-004`, `UC-04`–`05`)

- [x] **Python Source Upload, Paste, Revisions & Fail-Closed Static AST Policy (`FR-PYS-001`–`004`, `BR-09`, `BR-16`, `UC-04`)**:
  - Accepts UTF-8 Python up to **`1 MiB`** (`origin` `PASTE | FILE`), enforces **`1..500` top-level synchronous `def` functions** (no duplicate names), exposes human-readable AST **`signature`**, supports immutable `SourceVersion` creation (`Save new revision`) and history viewing, returns `422 SOURCE_SYNTAX` on syntax/compile errors, and returns `422 SOURCE_UNSUPPORTED` on side effects, I/O, network, subprocesses, concurrency, `random`/`time`/`datetime`/`uuid` nondeterminism, decorators, `async`/`yield`/`global`/`nonlocal`, or unsafe attributes.
- [x] **CSV Preview, `20 MiB` Ceiling, Duplicate-Mapping `422` & Reference Linking (`FR-CSV-001`–`006`, `UC-05`)**:
  - Enforces strict UTF-8 / UTF-8 BOM up to **`20 MiB` (`20,971,520` bytes)**, **`10,000` data rows**, and **`256` columns**; rejects duplicate target column mappings and duplicate headers with **`422 INPUT_INVALID`** + `fields`; persists `Dataset.original_sha256` and `DatasetVersion.{mapping, delimiter, schema_version}`; preserves JSON `0`, `false`, and `null`; classifies rows (`valid`, `invalid`, `preview_only` / `N/A`); and creates immutable revisions on selection or owned Python source linking.

---

## 4. AI Vault, `USER_CUSTOM` Prompt Protocol Gate & `CSV_ONLY` Frozen Snapshots (`FR-AIC-001`–`005`, `FR-PRM-001`–`003`, `FR-EXP-001`–`007`, `TBD-04`, `UC-06`)

- [x] **AES-256-GCM Provider Credential Vault & Adapters (`FR-AIC-001`–`005`, `NFR-SEC-003`)**:
  - Supports `groq`, `gemini` (`x-goog-api-key` header only), and `openrouter` with row-locked AES-256-GCM keyring storage, rotation, deletion, masked hints, and recursive `redact_secrets()`.
- [x] **`USER_CUSTOM` Prompt Registry & Mandatory Output Schema Gate (`FR-PRM-001`–`003`, `TBD-04`, `BR-12`, `BR-14`)**:
  - Default `L1`–`L5` slots initialize `UNAPPROVED` (`tbd04_official_approved: false`) with zero bundled official `TBD-04` templates; user versions are stamped `origin = "USER_CUSTOM"`, scanned pre-save for secrets (`422 PROMPT_SECRET_DETECTED`), and gated by a validated, consistent JSON `output_schema` + `schema_version` (`pytest-module/v1`) across individual approvals and atomic bundle finalization (`POST /prompts/bundles/finalize`, workflow helper supporting `FR-PRM-001`–`003`).
- [x] **Experiment Matrix (`PYTHON`, `CSV_WITH_REFERENCE`, `CSV_ONLY`) & Immutable Snapshots (`FR-EXP-001`–`007`, `BR-03`–`06`)**:
  - Supports up to `500` target functions, independent **`CSV_ONLY` (`source_id: null`)** experiments keyed by `(target_source_sha256, function_name)`, strict `BR-06` CSV row/target function consistency (`422 INPUT_INVALID`), `<= 1,000` planned runs, row-locked `snapshot_number` freezing, and versioned canonical `snapshot_sha256` immutability.

---

## 5. Generation Lifecycle, Execution Lock, Anti-Spoofing & All 10 `Phụ lục D` Metrics (`FR-GEN-001`–`005`, `FR-EXE-001`–`004`, `FR-EVL-001`–`007`, `UC-07`–`10`)

| Requirement | Application verification |
|---|---|
| `FR-GEN-001` | `VERIFIED (GATED BY TBD-04 & SANDBOX_DISABLED)` |
| `FR-GEN-002` | `VERIFIED (GATED BY TBD-04 & SANDBOX_DISABLED)` |
| `FR-GEN-003` | `VERIFIED (GATED BY TBD-04 & SANDBOX_DISABLED)` |
| `FR-GEN-004` | `VERIFIED (GATED BY TBD-04 & SANDBOX_DISABLED)` |

Verification covers project-scoped, schema-validated `USER_CUSTOM` prompts and static artifact checks. Official `L1`–`L5` campaign acceptance remains pending approval of `TBD-04` and sandbox security review.

- [x] **Generation attempts, cooldown and per-run error handling (`FR-GEN-005`, `FR-AIC-004`, `NFR-REL-001`/`002`)**
  - Atomic `job -> run` claiming, `GenerationAttempt` (`PREPARED -> SENDING -> SENT / NOT_SENT / UNKNOWN`) with `rendered_prompt_redacted`, delta-seconds & HTTP-date `Retry-After`, cross-job `(owner_id, provider, model)` `PAUSED` cooldown, serialized cancellation, and strict static completion gate (syntax/structure/target-link failures end `FAILED` `ARTIFACT_INVALID`, never `COMPLETED`).
- [x] **Execution Snapshot Lock, Safe `1 MiB` Logs & Honest Oracle (`FR-EXE-001`–`004`, `FR-EVL-002`, `BR-07`/`08`/`15`)**:
  - `POST /executions` rejects source/dataset overrides away from the frozen snapshot (`409 SNAPSHOT_IMMUTABLE`), supports `CSV_ONLY` snapshots, leaves `duration_ms = null` when unexecuted, caps logs strictly within `1 MiB` including truncation marker, preserves explicit JSON `"null"`, marks `DATASET_UNVERIFIED` and `REFERENCE_OBSERVED` `is_ground_truth: false`, and renders zero fabricated UI lines/outputs.
- [x] **Anti-Spoofing Evaluation & All 10 Official `Phụ lục D` Metrics (`FR-EVL-001`, `FR-EVL-003`–`007`, `BR-10`, `BR-11`)**:
  - Public `POST .../evaluate` and `POST .../generation-success` (`extra="forbid"`) reject spoofed trace/code fields (`422`), persist append-only `evaluation_key` batches, and compute all **10 `Phụ lục D` metrics** (`structural_validity`, pure `ast.parse` `syntax_validity`, `pytest_collection`, `runtime_pass_rate`, `line_coverage`, `branch_coverage`, `mutation_score`, `assertion_quality`, `execution_duration` in `s`, `generation_success_rate`) keeping `0.0` distinct from `N/A`, `FAILED`, and `TIMEOUT`.

---

## 6. Honest Reporting, Unified Comparison, `UC-13` Cascade Delete, `CSV_ONLY` Backup & Retention (`FR-RPT-001`–`006`, `NFR-DAT-001`/`002`, `NFR-OBS-001`, `UC-10`–`11`, `UC-13`)

- [x] **Honest Filter-Scoped KPIs, Unified `StrategySummaryService` & 10-Metric CSVs (`FR-EVL-006`, `FR-RPT-001`–`005`)**:
  - Zero fabricated pass rates or LLM-latency execution durations; shared filters (including `search`) across `/summary`, `/results`, `/history`, and `results.csv`; single `StrategySummaryService` engine across `/strategy-summary` and `strategy-comparison.csv`; empty CSV exports return `422 INPUT_INVALID`. The dashboard disables export during search debounce and at zero matches. The 137-column results CSV and expanded comparison CSV export all 10 metrics + fractions/units/reasons/provenance.
- [x] **Transactional `UC-13` Cascade Run Deletion (`FR-RPT-006`, `UC-13`)**:
  - Row-locks run & linked executions, refuses `PENDING`, `QUEUED`, `RUNNING`, `PAUSED` and `CANCELLING` states (`409 RUN_INVALID_STATE`), enqueues `artifact_cleanup_outbox`, and cascades deletion across `AssertionReview`, run/execution `MetricRecord`s, invalidated snapshot aggregate `MetricRecord`s, `Execution`s, `GenerationAttempt`s, `GenerationRun`, and `ReportRunRecord` with `report.result_deleted`.
- [x] **`CSV_ONLY` Integrity/Backup & Daily `90d`/`30d` Celery Beat Retention (`NFR-DAT-001`/`002`, `NFR-OBS-001`)**:
  - `IntegrityService` and secret-free `BackupService` verify and round-trip `PYTHON`, `CSV_WITH_REFERENCE`, and `CSV_ONLY` snapshots (`frozen.verify_snapshot_hash`); daily `audit.run_retention` prunes `audit_events` and terminal `Execution` raw log payloads `> 90d` (preserving execution/metric rows) and regular `.json` backups `> 30d` inside validated `BACKUP_STORAGE_DIR`.
- [ ] **Pilot-Environment Pre-Deployment Checks (`Phụ lục I`)**:
  - External sandbox launcher security review (before enabling `SANDBOX_EXECUTION_ENABLED`), Linux pilot host TLS + 20-user p95 load check (`NFR-PERF-001`/`002`), 30-day availability/DR drill (`NFR-AVL-001`), 2-version desktop Chrome/Edge/Firefox matrix (`NFR-CMP-001`), manual WCAG 2.2 AA audit (`NFR-USB-002`), and pilot participant CSV timing study (`NFR-USB-001`).
