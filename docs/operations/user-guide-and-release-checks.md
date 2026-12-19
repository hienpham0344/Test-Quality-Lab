# User Guide, System Limitations, Release Acceptance Checks & Bug Triage Runbook

Covers operational workflows across `UC-01`–`UC-13` (`SRS v1.2`, `NFR-MNT-001`, `NFR-PRT-001`, `NFR-USB-001`), CSV troubleshooting and oracle interpretation (`SRS §2.6`, `§4.6`), fail-closed security boundaries (`TBD-04` and `SANDBOX_DISABLED`), pre-release acceptance gates (Alembic head `20261218_0017`), and `P0`–`P3` bug triage procedures.

---

## 1. End-to-End User Guide (`UC-01` – `UC-13`)

### 1.1 Account Registration, Email Verification, Sign-In & Session Recovery (`UC-01`, `UC-02`, `UC-12`)

1. **Register (`UC-01`, `FR-AUT-001`)**:
   - Navigate to `/signup` or call `POST /api/v1/auth/register` with a strict RFC `email`, `password` (12–1024 characters), `confirm_password`, and optional `display_name`.
   - The server creates an unverified user account (`PBKDF2-HMAC-SHA256` digest) and enqueues a verification email via Celery (`201 Created`). Re-registering any existing email (verified or unverified) returns a uniform `409 AUTH_DUPLICATE_EMAIL` without probing password digests (`SRS §3.15`).
2. **Verify Email (`UC-01`, `FR-AUT-005`)**:
   - In local development, open Mailpit at `http://localhost:8025` to retrieve `/verify-email#token=<opaque_token>`.
   - The frontend strips the URL fragment from the address bar and sends `POST /api/v1/auth/verify` with `{"token": "..."}`. Verification tokens are valid for **24 hours** and stored only as SHA-256 hashes.
   - To request a replacement link, call `POST /api/v1/auth/verification/request` (or alias `POST /api/v1/auth/verify-email/resend`). Prior active verification links are invalidated only after the replacement link is persisted and queued; final SMTP retry exhaustion records `auth.verification_delivery_failed` in `audit_events` without secrets.
3. **Sign In & Sign Out (`UC-02`, `FR-AUT-002`, `FR-AUT-003`, `FR-AUT-004`)**:
   - Authenticate via `/login` (`POST /api/v1/auth/login`). Unknown emails and wrong passwords return an identical `401 AUTH_INVALID_CREDENTIALS`; unverified accounts return `403 AUTH_EMAIL_NOT_VERIFIED`.
   - **Token lifetimes (`NFR-SEC-001`)**: opaque access tokens expire after **1 hour (`3600` seconds)**; refresh tokens expire after **1 day (`86400` seconds)** and rotate via `POST /api/v1/auth/refresh`.
   - Sign out via `POST /api/v1/auth/logout`. Concurrent `/refresh` and `/logout` requests are serialized via database row locks so a revoked session never mints a live replacement token.
4. **Expired Session & Password Recovery (`UC-12`, `FR-AUT-003`, `FR-AUT-006`)**:
   - On `401 AUTH_SESSION_INVALID`, the client attempts `/auth/refresh` once and otherwise redirects to `/login` while preserving navigation intent.
   - Password recovery (`POST /api/v1/auth/password/forgot` -> `/reset-password#token=<token>` -> `POST /api/v1/auth/password/reset`) uses a **30-minute** single-use token, increments `User.auth_epoch`, and revokes all active sessions for that user.

---

### 1.2 Project Creation, 4-Group Workbench Sidebar & Revision History (`UC-03`, `FR-PRJ-001`–`003`)

1. **Create & Browse Projects (`FR-PRJ-001`, `FR-PRJ-003`)**:
   - From `/projects`, click **New project** (`POST /api/v1/projects`) and enter a trimmed `name` (`1..120` Unicode code points, counted identically in Python and JavaScript `Array.from(name).length`) and optional `description` (`<= 2000` characters).
   - Inside any project, the Carbon Dark sidebar organizes workflow steps into four groups under **Current project**: **Inputs** (`Python Source`, `Datasets`), **Configuration** (`AI Configuration`, `Prompts`, `Experiments`), **Pipeline** (`Generation`, `Executions`), and **Evaluation & Reports** (`Evaluations`, `Results`).
2. **Edit Metadata & Inspect Revision History (`FR-PRJ-002`, `BR-03`)**:
   - Update metadata via `PATCH /api/v1/projects/{project_id}` (with unsaved-edit confirmation on tab/route navigation) and review immutable `ProjectHistory` revisions (`GET /api/v1/projects/{project_id}/history`).
   - **Immutability (`BR-03`)**: Editing project metadata never mutates frozen `ExperimentSnapshot` hashes or historical run results.
3. **Owner Isolation (`FR-AUT-004`)**:
   - Every project-scoped route enforces `owner_id == current_user.id` and returns an identical `404 NOT_FOUND` for missing or foreign IDs.

---

### 1.3 Python Source Upload, `500`-Function AST Discovery & Revisions (`UC-04`, `FR-PYS-001`–`004`)

1. **Upload or Paste Python Code (`FR-PYS-001`, `FR-PYS-004`)**:
   - Paste UTF-8 Python (`application/json` -> `origin = "PASTE"`) or upload a `.py` file (`text/x-python` / `application/octet-stream`, up to **`1 MiB`**, -> `origin = "FILE"`) via `POST /api/v1/projects/{project_id}/sources`.
   - Create subsequent immutable revisions on an existing source via **Save new revision** (`POST /api/v1/projects/{project_id}/sources/{source_id}/versions`) and inspect historical revisions via `GET .../versions` and `GET .../versions/{revision}`.
2. **Static AST Inspection & Fail-Closed Policy (`FR-PYS-002`, `FR-PYS-003`, `BR-09`, `BR-16`)**:
   - Parses and compiles AST (`ast.parse` + `compile(..., "<source>", "exec")`) **without executing uploaded code**, returning top-level synchronous `def` functions (`1..500` functions max; `> 500` or duplicate function names rejected with `422 INPUT_INVALID`) along with line ranges and human-readable **`signature`**.
   - Syntax errors return `422 SOURCE_SYNTAX`. Unsupported constructs return `422 SOURCE_UNSUPPORTED` (allowing only `math`, `cmath`, `decimal`, `fractions`, `itertools`, and `statistics`, while blocking I/O, network, subprocesses, concurrency, `random`/`time`/`datetime`/`uuid` nondeterminism, decorators, `async`/`yield`/`global`/`nonlocal`, and dunder escapes).

---

### 1.4 CSV Dataset Preview, `20 MiB` Limit, Duplicate-Mapping Check & Troubleshooting (`UC-05`, `FR-CSV-001`–`006`, `SRS §2.6`, `§4.6`)

1. **Preview & Strict Column Mapping (`FR-CSV-001`, `FR-CSV-002`, `NFR-SEC-004`)**:
   - Upload a strict UTF-8 (or UTF-8 BOM) CSV file up to **`20 MiB` (`20,971,520` bytes)**, **`10,000` data rows**, and **`256` columns** to `POST /api/v1/projects/{project_id}/datasets/preview` (`,` or `;` delimiter auto-detected or passed explicitly).
   - Import via `POST /api/v1/projects/{project_id}/datasets/import?delimiter=...&mapping=...`. Mapping requires `function_name`; optional canonical targets are `task_id`, `python_source`, `expected_output`, `input_data`, `description`, `task_title`, and `difficulty`.
   - **No duplicate mappings**: Mapping two canonical targets to the same CSV header (or CSV files with empty/duplicate headers after trimming) is blocked in the UI and rejected by the server with **`422 INPUT_INVALID`** (`fields.mapping.<field>`).
   - `Dataset.original_sha256` records the SHA-256 of the raw uploaded CSV bytes, and each `DatasetVersion` persists `mapping`, `delimiter`, and `schema_version`.
2. **Row Validation, Selection & Reference Linking (`FR-CSV-003`–`006`)**:
   - Rows are classified as `valid`, `invalid`, or `preview_only` with physical CSV line numbers (`row_number >= 2`) and explicit reasons. JSON `0`, `false`, and `null` in `expected_output` / `input_data` are preserved distinctly from blank cells.
   - Select valid rows via `POST .../datasets/{dataset_id}/selection` (`422 CSV_ROW_INVALID` if any invalid/preview-only row is included), or link an owned Python source revision via `POST .../datasets/{dataset_id}/reference`.

#### CSV Examples & Troubleshooting Guide (`SRS §2.6`, `Bảng 4-D`)

| Scenario | Illustrative CSV / Request Example | Observed Outcome & How to Fix |
|---|---|---|
| **Valid `CSV_ONLY` row** | `task_id,func_name,python_solution,expected_output`<br>`P01,square,"def square(x): return x * x",9` | Row status `valid`: target function `square` matches embedded `python_source` and passes AST policy. Ready for selection in `CSV_ONLY` or `CSV_WITH_REFERENCE` experiments. |
| **Missing `function_name` cell** | `P02,,"def f(x): return x",1` | Row status `invalid` (`row_number` reported): target function name is blank. Populate `func_name` or exclude the row from selection. |
| **Invalid embedded Python syntax** | `P03,f,"def f(:",1` | Row status `invalid`: embedded `python_source` fails `ast.parse()`. Fix the Python syntax in the CSV cell and re-import. |
| **Disallowed side effect / import in CSV code** | `P04,fetch,"import socket\ndef fetch(): pass",null` | Row status `invalid`: non-allowlisted import/side effect blocked by `FR-PYS-003` (`BR-09`/`BR-16`). Restrict code to pure functions and allowlisted stdlib modules. |
| **Missing reference code (`CSV_ONLY` without code)** | `P05,clamp,,5` (no `python_source` column/cell and no linked `.py` source) | Row status `preview_only`, `runtime_status = N/A`: cannot be selected for generation until you link an owned `.py` source (`POST .../reference`) containing `def clamp(...)`. |
| **Malformed JSON in `expected_output` / `input_data`** | `P06,add,"def add(a,b): return a+b","{bad json"` | Row status `invalid`: complex values must be valid JSON (e.g., `"[1, 2]"`, `"0"`, `"null"`). Fix JSON formatting. |
| **Duplicate column mapping** | Mapping both `description` and `task_title` to CSV header `notes` | Import rejected (`422 INPUT_INVALID` on `fields.mapping`): assign each mapped canonical field to a distinct CSV column, or leave optional fields unmapped. |
| **File > `20 MiB`, > `10,000` rows, or non-UTF-8** | `21 MiB` file or Latin-1 encoded `.csv` | Preview/import rejected (`413` / `422 CSV_SCHEMA`) before creating a dataset: re-save as UTF-8 and split datasets exceeding `20 MiB` or `10,000` data rows. |

---

### 1.5 AI Provider Encrypted Vault & `USER_CUSTOM` Prompt Protocol Gate (`FR-AIC-001`–`005`, `FR-PRM-001`–`003`, `TBD-04`)

1. **Configure Encrypted Provider Credentials (`FR-AIC-001`–`003`, `FR-AIC-005`)**:
   - Configure `groq`, `gemini` (`x-goog-api-key` header only), or `openrouter` via `PUT /api/v1/projects/{project_id}/ai-configs/{provider}` (AES-256-GCM encrypted with `CREDENTIAL_ENCRYPTION_KEYS`, masked `key_hint`, row-locked updates/rotations/deletes).
2. **Author & Approve `USER_CUSTOM` `L1`–`L5` Prompts (`FR-PRM-001`–`003`, `TBD-04`)**:
   - Official `L1`–`L5` prompt templates remain unapproved (`TBD-04`). Strategy slots start `UNAPPROVED` (`current_version = 0`) and expose `tbd04_official_approved: false`.
   - User-created versions are labeled **`origin = "USER_CUSTOM"`**, scanned for raw secrets before saving (`422 PROMPT_SECRET_DETECTED`), restricted to `ALLOWED_PROMPT_VARIABLES`, and **must** carry a valid JSON `output_schema` + `schema_version` (`pytest-module/v1`) consistent across strategies.
   - Approve individual versions (`POST .../approve`) or use the repository bundle workflow helper (`POST .../prompts/bundles/finalize` + `GET .../prompts/readiness`) to create and approve all five `L1`–`L5` `USER_CUSTOM` versions atomically.

---

### 1.6 Experiment Configuration (`PYTHON`, `CSV_WITH_REFERENCE`, `CSV_ONLY`) & Snapshot Freezing (`UC-06`, `FR-EXP-001`–`007`)

1. **Choose Input Mode & Preview Matrix (`FR-EXP-001`, `FR-EXP-002`, `FR-EXP-007`)**:
   - **`PYTHON`**: Select an owned Python source revision and `1..500` AST-verified target functions.
   - **`CSV_WITH_REFERENCE`**: Pair an owned Python source revision with selected valid rows of a CSV dataset (`BR-06` rejects mismatches between selected row functions and selected target functions with `422 INPUT_INVALID`).
   - **`CSV_ONLY` (`source_id: null`)**: Select a CSV dataset whose chosen rows carry valid embedded `python_source`; targets are keyed by `(target_source_sha256, function_name)` (`1..500` targets) without requiring a separate `.py` upload.
   - Planned matrix size (`targets × models × strategies × repeats`) must be `1..1,000` (`422 EXPERIMENT_RUN_LIMIT` if exceeded).
2. **Freeze Immutable Snapshot (`FR-EXP-003`, `FR-EXP-006`, `BR-03`)**:
   - `POST /api/v1/projects/{project_id}/experiments/{experiment_id}/snapshots` row-locks the experiment, checks provider credentials and consistent approved prompt protocols, and freezes an append-only `ExperimentSnapshot` (`409 SNAPSHOT_IMMUTABLE` on any post-freeze edit or execution source/dataset override).

---

### 1.7 Generation Queue, `PAUSED` Cooldown, Strict Completion Gate & Artifact Viewer (`UC-07`–`09`, `FR-GEN-001`–`005`)

1. **Idempotent Launch & `GenerationAttempt` Ledger (`FR-GEN-001`, `FR-PRM-002`)**:
   - `POST /api/v1/projects/{project_id}/generation` (`202 Accepted`) deduplicates `(project_id, request_id)` and records per-attempt dispatch states (`PREPARED -> SENDING -> SENT / NOT_SENT / UNKNOWN`) with `rendered_prompt_redacted` and `rendered_prompt_sha256`.
2. **Quota Cooldown (`PAUSED`) & Serialized Cancellation (`FR-AIC-004`, `FR-EXP-005`)**:
   - Quota or exhausted `429` rate limits (`Retry-After` delta-seconds or HTTP-date) register a cross-job `(owner_id, provider, model)` `ProviderCooldown` and transition unsent runs and the job to **`PAUSED`** (not `FAILED`), reporting `first_failed_ordinal` in `error_summary`.
   - `POST .../generation/jobs/{job_id}/cancel` uses atomic `job -> run` locks so in-flight worker tasks never overwrite cancelled runs.
3. **Strict Static Completion Gate & Artifact Viewer (`FR-GEN-002`–`005`, `UC-09`)**:
   - Runs reach `COMPLETED` **only** when `parsed`, `syntax_valid`, `structure_valid`, and `target_linked` all pass (`executable` remains `NOT_VERIFIED` while `SANDBOX_DISABLED`). Failures at any static validation stage end **`FAILED`** (`ARTIFACT_INVALID`).
   - `GET .../generation/runs/{run_id}/artifacts` exposes the redacted rendered prompt, dispatch attempts table, raw response, parsed pytest module, and per-stage badges.

---

### 1.8 Oracle Provenance (`REFERENCE_OBSERVED` vs `DATASET_UNVERIFIED`) & 10 `Phụ lục D` Metrics (`UC-09`, `UC-10`, `FR-EVL-001`–`007`)

1. **How to Interpret Oracle Provenance (`SRS §2.6`, `FR-EVL-002`, `BR-07`, `BR-08`, `BR-15`)**:
   - **`REFERENCE_OBSERVED` is NOT independent ground truth**: When expected values are obtained by running the reference Python program, they represent *observed behavior of the submitted code* (useful for regression checking), **not** independently verified specification correctness—if the original function has a bug, `REFERENCE_OBSERVED` reflects that bug (`is_ground_truth = false`).
   - **`DATASET_UNVERIFIED`**: When a CSV supplies `expected_output` (including explicit JSON `null`, kept distinct from blank cells) while sandbox execution is disabled, no reference run has confirmed agreement yet, so `usable = false` and `is_ground_truth = false`.
   - **`DATASET_VERIFIED` vs `QUARANTINED`**: Once an approved sandbox runner executes the reference function, matching CSV expectations become `DATASET_VERIFIED` (`is_ground_truth = true`), whereas conflicting CSV rows are isolated as `QUARANTINED` (`usable = false`) from runtime pass rate and mutation scoring until resolved (`BR-15`).
2. **Anti-Spoofing & All 10 Official `Phụ lục D` Metrics (`FR-EVL-001`, `FR-EVL-003`–`007`)**:
   - Public `POST .../evaluations/runs/{run_id}/evaluate` (`extra="forbid"`) accepts only `{"execution_id": ...}` and rejects client-supplied coverage, mutation, or code payloads (`422`).
   - Evaluates and displays all **10 `Phụ lục D` metrics** while keeping `MEASURED` numeric `0.0` strictly distinct from `N/A`, `FAILED`, and `TIMEOUT`:
     1. **Structural Validity** (`structural_validity`, `%`)
     2. **Syntax Validity** (`syntax_validity`, `%` — pure `ast.parse()`, separate from target linkage)
     3. **Pytest Collection** (`pytest_collection`, `%` — `N/A` while `SANDBOX_DISABLED`)
     4. **Runtime Pass Rate** (`runtime_pass_rate`, `%` — `Passed / (Passed + Failed + Error) * 100`; `N/A` when unexecuted)
     5. **Statement Coverage** (`line_coverage`, `%` — `N/A` while `SANDBOX_DISABLED`)
     6. **Branch Coverage** (`branch_coverage`, `%` — `N/A` when `0` branches or `SANDBOX_DISABLED`)
     7. **Mutation Score** (`mutation_score`, `%` — `Killed / (Killed + Survived) * 100`; `N/A` when `0` viable mutants or `SANDBOX_DISABLED`)
     8. **Assertion Quality** (`assertion_quality`, `%` — `Meaningful reviewed / Reviewed * 100`; **`N/A`** when `0` assertions or unreviewed; `0.0%` when reviewed with `0` meaningful)
     9. **Execution Duration** (`execution_duration`, `seconds` — runner monotonic duration; `N/A` when unexecuted, never LLM latency)
     10. **Generation Success Rate** (`generation_success_rate`, `%` — over `SENT` `GenerationAttempt` denominator; `N/A` while `SANDBOX_DISABLED` blocks verified runner collection)

---

### 1.9 Unified Strategy Comparison, 10-Metric CSV Exports, `UC-13` Delete & Retention (`UC-10`, `UC-11`, `UC-13`, `FR-RPT-001`–`006`)

1. **Filter-Scoped Dashboard & Unified Strategy Comparison (`FR-EVL-006`, `FR-RPT-001`–`004`)**:
   - `/reports/summary`, `/reports/results`, `/reports/history`, and `/reports/exports/results.csv` share identical filter semantics (including `search`) so KPI cards always match the filtered table.
   - Check progress with `snapshot_id` and `experiment_id` individually and together. Verify that CSV export is disabled during search debounce and at zero matches. Both export endpoints must reject an empty selection with `422 INPUT_INVALID`. Verify 137 results columns and the min, max and pooled fraction fields for each comparison metric.
   - `StrategySummaryService` powers both `GET /reports/strategy-summary` and `GET /reports/exports/strategy-comparison.csv`, pooling runs only when target SHA-256, function, provider/model, input mode, dataset selection, parameters, `schema_version`, `prompt_version`, and evaluator/tool version match (`COMPARABLE | INCOMPARABLE | INSUFFICIENT_EVIDENCE`), without ranking a "winner".
2. **Transactional `UC-13` Cascade Run Deletion (`FR-RPT-006`, `NFR-DAT-002`)**:
   - `DELETE /api/v1/projects/{project_id}/reports/runs/{run_id}` refuses any run or linked execution in `PENDING`, `QUEUED`, `RUNNING`, `PAUSED` or `CANCELLING` (`409 RUN_INVALID_STATE`), enqueues artifact removal in `artifact_cleanup_outbox`, and atomically deletes linked `AssertionReview`, run/execution `MetricRecord`s, invalidated snapshot aggregate `MetricRecord`s, `Execution`s, `GenerationAttempt`s, `GenerationRun`, and `ReportRunRecord` while recording `report.result_deleted`.
3. **Audit, `CSV_ONLY` Backup/Restore & Automated `90d`/`30d` Retention (`NFR-OBS-001`, `NFR-DAT-001`/`002`)**:
   - `IntegrityService` and `BackupService` verify and round-trip `PYTHON`, `CSV_WITH_REFERENCE`, and `CSV_ONLY` projects without secrets, while Celery Beat runs `audit.run_retention` daily (`90d` audit/execution raw-log scrub + `30d` validated `BACKUP_STORAGE_DIR` `.json` archive pruning; see [`backup-restore.md`](backup-restore.md)).

---

## 2. System Limitations & Enforced Security Boundaries

1. **Application-Only Scope**: Delivers the web application only; offline statistical studies and notebooks belong to a separate research repository (`AGENTS.md`, [`docs/requirements/srs-notes.md`](../requirements/srs-notes.md)).
2. **SRS `TBD-04` Prompt Template Policy**: Official `L1`–`L5` templates remain unapproved (`tbd04_official_approved: false`). Users author and approve `USER_CUSTOM` versions governed by an explicit JSON `output_schema` (`pytest-module/v1`).
3. **Untrusted Python Execution DISABLED (`SANDBOX_DISABLED`)**: Per `AGENTS.md` and [`infra/security/sandbox-policy.md`](../../infra/security/sandbox-policy.md), `DisabledLauncher` is active by default and `sandbox/runner/main.py` exits with status `78`, ending runs as `BLOCKED` (`SANDBOX_DISABLED`) without mounting `/var/run/docker.sock` or executing untrusted code.
4. **Zero-Secret Leakage Guarantee (`BR-12`, `NFR-SEC-003`)**: API keys use AES-256-GCM at rest, `x-goog-api-key` headers for Gemini, pre-save `PROMPT_SECRET_DETECTED` blocking, omission from backups, and recursive `redact_secrets()` across prompts, artifacts, logs, metadata, and CSV exports.

---

## 3. Release Acceptance Checklist (Definition of Done)

### 3.1 Automated Test, Lint & Bundle Size Suite

```bash
# 1. Backend unit + integration suite and Ruff linter
cd backend && pytest && ruff check app tests

# 2. Sandbox fail-closed & isolation policy verification suite
cd .. && pytest sandbox/tests

# 3. Frontend ESLint, Vitest suite, and < 500 kB production chunk build
cd frontend && npm run lint && npm test -- --run && npm run build
```

### 3.2 Container Stack, Database Migrations (`20261218_0017`) & Readiness Check

```bash
# 1. Start or rebuild the Compose stack
docker compose up --build -d

# 2. Verify Alembic schema revision is at head (20261218_0017)
docker compose exec backend alembic current

# 3. Verify health and PostgreSQL/Redis readiness endpoints
curl -fsS http://localhost:8000/health
curl -fsS http://localhost:8000/ready
```

### 3.3 Security, Isolation & Data Integrity Release Gate Checklist

- [ ] **No Committed Secrets**: `git status` and `git diff` contain no `.env` files or real provider keys (`gsk_`, `AIza`, `sk-or-v1-`, `Bearer `).
- [ ] **Fail-Closed Sandbox Verified**: `python3 sandbox/runner/main.py` exits with non-zero status (`78`), and neither `backend` nor `worker` mounts `/var/run/docker.sock`.
- [ ] **SRS v1.2 Input & Session Boundaries Verified**: `1 hour` (`3600s`) access token TTL, `20 MiB` (`20,971,520` bytes) CSV limit, duplicate column-mapping `422`, `1 MiB` / `500`-function Python AST ceiling, and `1,000` planned runs limit.
- [ ] **Anti-Spoofing & 10-Metric Fidelity Verified**: Public `POST .../evaluate` rejects extra fields (`422`), unexecuted runs report `N/A` (never fabricated `100%` pass rate or LLM latency duration), and numeric `0.0` stays distinct from `N/A`, `FAILED`, and `TIMEOUT`.
- [ ] **Cross-Tenant `404` Isolation, CSV Formula Safety & `UC-13` Cascade Delete Verified**: Foreign IDs return `404 NOT_FOUND`; CSV cells starting with `=`, `+`, `-`, `@`, `\t`, `\r` are prefixed with `'`; deleting a terminal run cascades linked executions, metrics, reviews, and `artifact_cleanup_outbox`.
- [ ] **SHA-256 Integrity (`PYTHON` + `CSV_ONLY`), Zero-Secret Backup & Retention Verified**: `GET /api/v1/projects/{id}/audit/integrity` returns `"ok": true`; `backup-export` omits `provider_credentials` and round-trips `CSV_ONLY` snapshots; `audit.run_retention` enforces `90d`/`30d` cleanup safely.

---

## 4. Bug Triage & Severity Classification SOP

### 4.1 Severity Classification Matrix

| Severity | Category | Qualifying Criteria & Examples | Target Response / Resolution Gate |
|---|---|---|---|
| **P0 — Critical / Security & Measurement Honesty** | Security boundary breach, credential exposure, fabricated runtime scores, or outage | • Any path enabling untrusted Python execution while `SANDBOX_DISABLED` is active, or accepting spoofed runtime metrics via public HTTP<br>• Fabricating `passed_cases`, coverage lines, or oracle values without verified runner evidence<br>• Raw API key, password, or session token leaked in API responses, prompts, logs, CSV exports, or backup bundles<br>• Cross-tenant data access or path/symlink traversal outside `ARTIFACT_DIR` or `BACKUP_STORAGE_DIR` | **Immediate release blocker.** Halt deployment, quarantine affected credentials/artifacts, patch and verify before any release. |
| **P1 — High / Data Integrity & Core Flow** | Provenance corruption, metric formula drift, or broken `UC-01`–`UC-13` core path | • Mutation of a frozen `ExperimentSnapshot`, `SourceVersion`, `DatasetVersion`, `PromptVersion`, or `MetricRecord` batch (`BR-03`)<br>• Coercing numeric zero (`0.0` / `0.0%`) to `N/A`, `null`, or `FAILED` across any of the 10 `Phụ lục D` metrics<br>• Orphaned `Execution` or snapshot metric records left behind after `UC-13` run deletion<br>• Bundling invented official `TBD-04` prompt templates or bypassing `output_schema` validation | **Release blocker.** Fix and cover with an automated unit/integration regression test before release sign-off. |
| **P2 — Medium / UX, Filtering & Edge Cases** | Non-critical functional defect with a safe workaround | • Filter chip mismatch, pagination offset defect, or missing inline field error mapping<br>• Unsaved-edit confirmation modal not triggering on a secondary navigation link | Fix in current sprint if low-risk, or document workaround and schedule in the next patch PR. |
| **P3 — Low / Cosmetic & Documentation** | Minor visual polish, copy, or documentation gap | • Minor spacing, copy, or Postman description typo with zero impact on data accuracy or WCAG keyboard operation | Batch into routine maintenance PRs. |

### 4.2 Bug Report, Secret-Free Diagnostics & Regression Policy

1. **Required Context**: Severity (`P0`–`P3`), module, official SRS v1.2 ID (`UC-01`–`UC-13`, `FR-*`, `NFR-*`, `BR-*`), `git rev-parse --short HEAD`, `alembic current` (`20261218_0017`), provenance SHA-256 hashes, and deterministic reproduction steps.
2. **Secret-Free Diagnostics**: Never attach `.env`, `CREDENTIAL_ENCRYPTION_KEYS`, `Bearer` tokens, `x-goog-api-key`, or raw provider keys (`gsk_*`, `AIza*`, `sk-or-v1-*`). Export safe diagnostic bundles via `POST /api/v1/projects/{id}/audit/backup-export`.
3. **Regression Gate**: Every `P0`–`P2` fix requires an automated regression test, green backend/sandbox/frontend checks, and synced updates to [`docs/requirements/traceability.md`](../requirements/traceability.md) and [`docs/testing/acceptance-criteria.md`](../testing/acceptance-criteria.md).
