# Release Regression Report — Sprint 7 & Phase 0/1 E2E Verification (`feature/e2e-stabilization-and-workflow`)

## 1. Executive Summary

This report records the evidence-backed release regression verification for **Test Quality Lab** across Sprints 1 through 7 (`S1 -> S7`) plus Phase 0 stabilization and Phase 1 End-to-End Frontend ↔ Backend workflow wiring. All backend unit/integration/Lab 3 automation suites, static lint checks, dual-locale frontend suites, production builds, and LibreOffice formula QA checks executed and passed with zero errors.

| Verification Suite | Command Executed | Result | Test Count / Coverage | Duration |
| :--- | :--- | :--- | :--- | :--- |
| **Backend + Lab 3 Full Suite + Coverage** | `PYTHONPATH=backend backend/.venv/bin/python Lab3_AuthService_Automation.py --output-dir outputs/backend-labs-latest` | **PASSED** | `712 passed` (`440` unit + `209` integration + `63` Lab 3; `6` live deselected) · **94.88%** stmt (`7,510/7,915`), **81.97%** branch (`1,559/1,902`), **92.38%** combined | `392.43s` |
| **Backend Ruff Lint** | `cd backend && .venv/bin/ruff check app tests ../Lab3_AuthService_Automation.py` | **PASSED** | `All checks passed!` (`0 errors`) | `< 1s` |
| **Frontend ESLint Check** | `cd frontend && npx eslint . --max-warnings 0` | **PASSED** | `0 errors, 0 warnings` | `~2s` |
| **Frontend Vitest (`en_US.UTF-8` & `vi_VN.UTF-8`)** | `cd frontend && LC_ALL=en_US.UTF-8 npm test -- --run && LC_ALL=vi_VN.UTF-8 npm test -- --run` | **PASSED** | `39 test files passed`, `437 tests passed` (both locales) | `43.88s` |
| **Frontend Production Build** | `cd frontend && npm run build` | **PASSED** | `1778 modules transformed` (`vite build`) | `13.28s` |
| **Test Lab Workbooks (Lab 1–3) Formula QA** | `soffice --headless --convert-to xlsx` + `openpyxl` formula audit | **PASSED** | Lab 1: `658` cases (`650 Pass, 1 Fail [BB-AUD-03], 7 Untested [Live]`); Lab 2: `503/503 Pass`; Lab 3: `712/712 Pass`; **`0` formula errors** across `91` sheets | `~15s` |

> **Scope & Limitations**: SQLite/in-memory and `MockLLMAdapter` fixtures are used for automated suites; 6 live tests (`RUN_LIVE_AUTH_TESTS=1`), live PostgreSQL/Redis/Celery/SMTP full-stack runs, and live external LLM API calls were not run in this pass. Untrusted Python sandbox execution remains **DISABLED by default** (`DisabledLauncher` -> `BLOCKED`) pending security review (`#45–#49`), and `compose.yaml` preserves `artifacts:/app/artifacts:ro` on `backend` per `NFR-SEC-002` (`sandbox/tests/test_isolation_policy.py`, `18/18 passed`); async worker artifact deletion is tracked for Phase 2. Official `TBD-04` L1–L5 prompt copy is not invented or bundled. `mypy app ../Lab3_AuthService_Automation.py` passed with **0 errors across all 133 source files**.

---

## 2. End-to-End Multi-Sprint Coverage Matrix (`S1 -> S7`)

Implemented in [`backend/tests/integration/test_release_regression_s7.py`](../../backend/tests/integration/test_release_regression_s7.py):

| Sprint / Scope | Requirement IDs | Verified Capabilities & Assertions | Test Class / Method | Status |
| :--- | :--- | :--- | :--- | :--- |
| **S1: Auth & Projects** | `FR-ACC-001..004`, `FR-PRJ-001..003` | User registration, email verification link delivery, JWT login (`access_token`), project creation (`POST /api/v1/projects`), metadata patching (`PATCH /api/v1/projects/{id}`), and revision history tracking (`GET /api/v1/projects/{id}/history`). | `TestEndToEndReleaseRegressionS1ToS7::test_full_s1_to_s7_pipeline_regression` | **PASS** |
| **S2: Python AST Sources & CSV Datasets** | `FR-PYS-001..004`, `FR-CSV-001..006` | UTF-8 Python upload (`POST /sources`), AST function discovery (`clamp`, `scale`), UTF-8 BOM CSV preview (`POST /datasets/preview`) and mapped import (`POST /datasets/import`), Python source reference linking (`POST /datasets/{id}/reference`) with `execution_enabled=False`, row selection (`POST /datasets/{id}/selection`), and immutable SHA-256 dataset versioning. | `TestEndToEndReleaseRegressionS1ToS7::test_full_s1_to_s7_pipeline_regression` | **PASS** |
| **S3: AI Credentials, L1–L5 Prompts & Frozen Snapshots** | `FR-AIC-001..004`, `FR-PRM-001..004`, `FR-EXP-001..005`, `BR-03` | AES-256-GCM encrypted AI provider credential storage (`PUT /ai-configs/groq`, AAD `project_id:provider`) with masked `key_hint` (`••••••••...`), non-official L1–L5 prompt creation/approval and bundle finalization (`POST /prompts/bundles/finalize`, SRS TBD-04 compliant), experiment validation (`POST /experiments/validate`), experiment creation (`POST /experiments`), immutable SHA-256 snapshot freezing (`POST /experiments/{id}/snapshots`), and verification that post-freeze project metadata edits never alter frozen snapshot hashes. | `TestEndToEndReleaseRegressionS1ToS7::test_full_s1_to_s7_pipeline_regression` | **PASS** |
| **S4: Idempotent Generation & Redacted Artifacts** | `FR-GEN-001..005`, `NFR-REL-001`, `NFR-SEC-002` | Generation job dispatch (`POST /generation` -> `202 Accepted`), idempotent duplicate `request_id` deduplication, concurrent distinct `request_id` locking (`409 GENERATION_CONFLICT`), execution via `MockLLMAdapter` and `GenerationExecutionService`, pre-send prompt secret rejection (`PROMPT_SECRET_DETECTED`), vault-independent GET/artifacts/cancel, broker-failure retry reconciliation, secret scrubbing (`[REDACTED]`) before writing `.py` artifacts to disk, and SHA-256 artifact checksum verification. | `test_release_regression_s7.py` + `test_generation_artifacts_and_errors.py` | **PASS** |
| **S5 / S6: Sandbox Policy, Coverage, Provenance & Rubric Review** | `FR-EXE-001..004`, `FR-EVL-001..004`, `FR-AST-001..003`, `NFR-REP-001`, `BR-01`, `BR-02` | Fail-closed sandbox execution API (`DisabledLauncher` -> `BLOCKED`, `SandboxPolicy` resource/isolation limits, JUnit XML parser, oracle provenance), AST syntax validity and assertion quality evaluation (`POST /evaluations/runs/{id}/evaluate`), statement + branch coverage (`coverage.py`) and SHA-256 provenance (`provenance.py`), fail-closed `N/A` when sandbox is disabled without runtime trace, verified-trace `0.0%` vs `80.0%` line coverage and `50.0%` mutation score, human assertion rubric review (`PUT /assertion-reviews`) with secret redaction, and snapshot generation success rate (`POST /evaluations/snapshots/{id}/generation-success`). | `test_executions_api.py`, `test_coverage_and_provenance.py`, `test_release_regression_s7.py` | **PASS** |
| **S7: Reporting, Comparability, CSV Export, Audit & Backup** | `FR-RPT-001..006`, `FR-AUD-001..003`, `NFR-REL-003` | Live summary (`GET /reports/summary`), filtered results (`GET /reports/results`), run progress (`GET /reports/progress`), filtered history (`GET /reports/history`), comparable L1–L5 strategy summary (`GET /reports/strategy-summary`), comparability status transitions (`COMPATIBLE` -> `CAUTION` -> `INCOMPARABLE` -> `COMPATIBLE` after `DELETE /reports/runs/{id}`), sanitized RFC 4180 CSV exports (`runs.csv`, `strategy-comparison.csv`), audit trail verification (`GET /audit-events`), SHA-256 integrity check (`GET /audit/integrity`), and secret-free backup export/restore round-trip (`POST /audit/backup-export` & `POST /audit/backup-restore`). | `test_report_history_and_strategy_summary.py`, `test_reports_and_audit_api.py`, `test_release_regression_s7.py` | **PASS** |
| **Phase 0 & Phase 1: Stabilization & E2E Frontend Wiring** | `FR-AIC-*`, `FR-PRM-*`, `FR-EXP-*`, `FR-GEN-*`, `FR-PRJ-002` | `Intl.NumberFormat('en-US')` locale-independent matrix formatting; `ProjectEditorPage` hydration guard (`hydratedProjectId`); 0 ESLint warnings; `/api/v1/system/info` `{name, version}`; `compose.yaml` preserves `artifacts:ro` without Docker socket (`sandbox/tests` `18/18`); `mypy` `0` errors across 133 files; 18 shared API wrappers (`api.js` with reflected `api_key` redaction); AI Config Vault UI (`ProviderConfigurationPage`); Prompts L1–L5 UI (`PromptsManagementPage` without TBD-04 copy) + backend savepoint bootstrap; Experiment Wizard server validate/create/patch/freeze (`ExperimentSetupPage`); Generation `?snapshot=`, jobs/cancel & `withSessionRefresh` (`GenerationProgressPage`). | `phase1ApiClient.test.js`, `ProviderConfigurationPage.test.jsx`, `PromptsManagementPage.test.jsx`, `ExperimentSetupPage.test.jsx`, `GenerationProgressPage.test.jsx`, `Lab3_AuthService_Automation.py` (`EXE-*`, `COV-*`, `P1-*`) | **PASS** |

---

## 3. Metric State & Zero-vs-NA Regression Verification

Verified in `TestMetricStateAndZeroVsNaRegression::test_zero_vs_na_failed_and_timeout_across_evaluation_reporting_and_csv`:

1. **Snapshot Generation Success (`0` evaluated runs vs `0.0%` valid runs)**:
   - Before any planned runs are evaluated, `POST /evaluations/snapshots/{id}/generation-success` returns `state="N/A"` and `numeric_value=None` (never `0.0`).
2. **Finite Numeric Zero (`0.0`) Preservation**:
   - A completed run containing only trivial assertions (`assert True`) and a verified 0-line coverage trace produces `assertion_quality = 0.0` (`state="MEASURED"`) and `line_coverage = 0.0` (`state="MEASURED"`), while `mutation_score` without a runtime report remains `state="N/A"`, `numeric_value=None`.
   - In Python/JSON responses, `0.0` is strictly a `float` (`isinstance(val, float) and not isinstance(val, bool) and val == 0.0`), never coerced to `"N/A"`, `None`, or `False`.
3. **Strict Distinction Across `0.0`, `N/A`, `FAILED`, and `TIMEOUT`**:
   - Evaluation endpoints (`/evaluations/runs/{id}`), reporting summary (`/reports/summary`), reporting results (`/reports/results`), and both CSV exports (`/reports/exports/runs.csv` and `/reports/exports/strategy-comparison.csv`) preserve exact state tokens:
     - `L1` (measured zero coverage & assertion quality, unmeasured mutation): `line_coverage="0.0"`, `assertion_quality="0.0"`, `mutation_score="N/A"`.
     - `L2` (provider failure): `line_coverage="FAILED"`, `mutation_score="FAILED"`, `assertion_quality="FAILED"`.
     - `L3` (provider timeout): `line_coverage="TIMEOUT"`, `mutation_score="TIMEOUT"`, `assertion_quality="TIMEOUT"`.

---

## 4. Security, Privacy & Cross-Tenant Isolation Regression

Verified in `TestSecurityAndCrossTenantIsolationRegression::test_cross_tenant_404_isolation_secret_redaction_csv_formulas_and_tampered_backup`:

- **Cross-Tenant `404` Isolation**:
  - Authenticated `User B` (`tenant-b-sec@example.com`) receives `404 Not Found` across all `User A` endpoints: project detail/patch/history, source list/detail, dataset list/detail/versions, AI config list, prompt list/detail, experiment list/detail/snapshots, generation dashboard/start/cancel, evaluation detail/evaluate/assertion-reviews, reporting summary/results/CSV exports/delete, and project audit integrity/backup-export.
  - `GET /api/v1/audit-events` returns strictly caller-owned audit records (`all(ev["user_id"] == user_b_id)`).
- **Secret Redaction (`[REDACTED]`)**:
  - Reflected provider API keys in HTTP `401` and timeout error payloads, LLM-generated `.py` test artifacts, assertion review notes, and exported CSV error columns are scrubbed via `redact_secrets` before persistence or serialization.
- **CSV Formula Injection Neutralization (RFC 4180)**:
  - All dangerous leading characters (`=`, `+`, `-`, `@`, `\t`, `\r`) in exported CSV cells (e.g. `=CMD|' /C calc'!A0`, `+SUM(1,1)`, `-2+3+cmd`, `@SUM(A1:A2)`, `\t=1+1`, `\r=1+1`) are prefixed with a leading single quote (`'`) while CRLF (`\r\n`) line endings are enforced.
- **Backup Credential Exclusion & Tamper Rejection**:
  - `POST /api/v1/projects/{id}/audit/backup-export` omits `provider_credentials`, `ai_configs`, plaintext keys, and AES-256-GCM envelopes (`v1:k1:...`).
  - `POST /api/v1/audit/backup-restore` rejects tampered `bundle_sha256`, modified source code payloads, or injected `provider_credentials` keys with `422 INPUT_INVALID`.

---

## 5. Command Output Evidence

### 5.1 Backend + Lab 3 Full Regression, Coverage & Ruff Check

```text
$ PYTHONPATH=backend backend/.venv/bin/python Lab3_AuthService_Automation.py --output-dir outputs/backend-labs-latest
TOTAL                                                      7915    405   1902    285    92%
Coverage XML written to file /home/hien/Project/Test-Quality-Lab/outputs/backend-labs-latest/coverage.xml
Coverage JSON written to file /home/hien/Project/Test-Quality-Lab/outputs/backend-labs-latest/coverage.json
712 passed, 6 deselected, 1 warning in 392.43s (0:06:32)

$ cd /home/hien/Project/Test-Quality-Lab/backend && .venv/bin/ruff check app tests ../Lab3_AuthService_Automation.py
All checks passed!
```

### 5.2 Frontend Lint, Dual-Locale Vitest Suite & Production Build

```text
$ cd /home/hien/Project/Test-Quality-Lab/frontend && npx eslint . --max-warnings 0 && LC_ALL=en_US.UTF-8 npm test -- --run && LC_ALL=vi_VN.UTF-8 npm test -- --run && npm run build

Test Files  39 passed (39)
     Tests  437 passed (437)
✓ 1778 modules transformed.
✓ built in 13.28s
```

Key frontend & accessibility regression suites verified within the 39 test files (`437 passed` under both `en_US.UTF-8` and `vi_VN.UTF-8`):
- **Phase 1 E2E Workflow & Secret Hygiene**: `phase1ApiClient.test.js`, `ProviderConfigurationPage.test.jsx`, `PromptsManagementPage.test.jsx`, `ExperimentSetupPage.test.jsx`, `GenerationProgressPage.test.jsx`.
- **Keyboard Focus Trap, Escape Dismissal & ARIA Roles**: `Modal.test.jsx`, `ProjectsDashboard.test.jsx`, `ProjectEditorPage.test.jsx`, `ExecutionDetailModal.test.jsx`, `ResultsDashboardPage.test.jsx`.
- **Metric State Rendering (`0.0%` vs `N/A` vs `FAILED` vs `TIMEOUT`)**: `report-metrics.test.js`, `ResultsProgressOverview.test.jsx`, `StrategyComparisonCharts.test.jsx`, `StrategyComparisonTable.test.jsx`, `QualityEvaluationView.test.jsx`.
- **Secret Redaction & Log Sanitization in UI**: `log-sanitizer.test.js`, `GenerationProgressPage.test.jsx`, `SourceAndProviderPages.test.jsx`.
