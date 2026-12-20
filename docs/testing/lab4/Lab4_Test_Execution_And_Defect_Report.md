# UIT Lab 4 — Test Execution and Defect Report

**Test Quality Lab · SRS v1.2 · 2026-12-20**

[Package index](README.md) · [Unit evidence](unit-execution-evidence.json) · [System evidence](system-execution-evidence.json) · [Deliverables](#deliverables-manifest)

## Executive summary

**One product defect remains open.** In Lab 1 case `BB-053`, both ways of submitting Python source returned HTTP 201 without the ending line of each function. The System log tracks the missing `end_lineno` as `SYS-001`. The next regression check must verify both paste and file upload against `FR-PYS-002`.

| Evidence | Result | Interpretation |
| --- | --- | --- |
| Lab 3 automation and backend | 1,250/1,250 passed | 807 unit, 353 integration and 90 Lab 3 tests. Combined coverage reached 91.92%. |
| Lab 2 unit workbook | 870/870 Passed | 807 unit cases and 63 selected Lab 3 cases. All 18 Unit defects are Closed. |
| Lab 1 black-box workbook | 982/989 executed (99.29%) | 981 Pass, 1 Fail and 7 Untested. The pass rate among executed cases was 99.90%. |
| System checks | 354/354 backend, 708/708 frontend, 6/7 HTTP probes passed | The System log contains 17 defects, with 16 Closed and 1 Open. |
| Isolated Docker Compose API E2E | 55/58 passed | Three fixtures require review after `3cd89fc`. The API run remains partially failing. |

The two logs contain **35 records** (34 Closed, 1 Open, 0 Pending). The same fix can appear at both test levels. Totals count log entries and include historical regressions. The workbook, suite and probe counts overlap and must be read separately.

## Compliance with the eight UIT steps

The steps follow `Lab4-PerformTestAndReport.docx` in order. The supplied `Unit Test Defect Log.xls` and `System Test Defect Log.xls` implement the template referred to in step 1. The links below point to the completed submissions.

| Step | Assignment | Evidence and acceptance check |
| ---: | --- | --- |
| 1 | Inspect the defect template | Compare the `Defects` sheet, merged title, row 3 headers and four dropdowns with the two supplied BIFF8 files. The layout checks are detailed below. |
| 2 | Create both logs | [Unit XLSX](Unit%20Test%20Defect%20Log.xlsx) / [BIFF8 XLS](Unit%20Test%20Defect%20Log.xls) and [System XLSX](System%20Test%20Defect%20Log.xlsx) / [BIFF8 XLS](System%20Test%20Defect%20Log.xls). The root copies match the corresponding files byte for byte. |
| 3 | Perform Lab 3 automation | [Automation script](../../../Lab3_AuthService_Automation.py), [Lab 3 report](../../../Lab3_Automation_Test_Report.xlsx) and [unit run](unit-execution-evidence.json). Match each of the 1,250 `Case Results` rows to a unique JUnit test. |
| 4 | Write Unit Test Case results | [Lab 2 v1.6](../../../Lab2_Unit_Test_Cases.xlsx) records 870 outcomes across 84 Function sheets. Check the `Test Report` totals against the case columns. |
| 5 | Record unit defects | [Unit log](../../../Lab4_Unit_Test_Defect_Log.xlsx), `Defects!A4:H21`. The 18 historical defects link to passing regressions and fix commits. |
| 6 | Perform Lab 1 black-box tests | [System run](system-execution-evidence.json) records backend and frontend results, seven direct HTTP probes, the OpenAPI inventory and the separate API E2E run. |
| 7 | Write System Test Case results | [Lab 1 v1.5](../../../Lab1_Black_Box_Test_Cases.xlsx) records 989 cases. Inspect `Module5` for the failure and `Module14` for the seven untested cases. |
| 8 | Record system defects | [System log](../../../Lab4_System_Test_Defect_Log.xlsx), `Defects!A4:H20`. Trace `BB-053` to the single Open record and the 16 passing regressions to Closed records. |

### Template fidelity

Both logs have one worksheet named `Defects`, with `Bug list` merged across `A1:C2`. Row 3 reads **Defect ID, Module, Description, Type, Severity, Priority, Status, Created Date** in columns A–H. Data starts on row 4. All 35 rows have eight populated fields, an expected result and a creation date of 2026-12-20. No template examples or placeholders remain.

| Column | List validation |
| --- | --- |
| D · Type | User Interface, Business Logic, Feature missing, Coding Logic |
| E · Severity | Fatal, Serious, Medium, Cosmetic |
| F · Priority | Immediately, High, Medium, Low |
| G · Status | Open, Pending, Closed |

The XLSX dropdowns use **Stop** alerts for out-of-list values in `D4:G31` (Unit) and `D4:G30` (System). Both logs allow blank cells in the validation ranges. Every submitted row has a valid selection. Both binary workbooks are OLE containers with BIFF version 80 (BIFF8) and four data-validation records each. The verifier compares the rows across formats and copies, including dates, descriptions and case references.

## Execution environment and governance

| Item | Evidence |
| --- | --- |
| Evaluated application | `feature/lab4-perform-test-and-report` at `4c13253ca44eeb19b16213f95c6d6088f297815f` on 2026-12-20, as recorded by both runners |
| Unit evidence revision | `2dc22bcace6db7d3a502f7a4f8138fbf25cdbca1` |
| System evidence revision | `377c52becdff581014b4902ccd4ccd3e015a1496` |
| Backend snapshot | 141 Python files under `backend/app`, SHA-256 `b4a42dde4fe3d6e955eb622381f5a7e54d6f9f9f077a0479352b8b22ab9f54dd`. The unit builder hashes sorted `path:digest` lines with a trailing newline per file and reports no change during evidence checks. |
| Lab 3 source | `Lab3_AuthService_Automation.py`, SHA-256 `9a1b2079715a4a6d78e162a1cf84c235069b92586e7bc8d962afefa079e1d034` |
| Recorded runners | Lab 3 `Cover!B8` identifies Python 3.12, pytest, JUnit and coverage.py with branch tracking. The raw coverage report identifies coverage.py 7.17.1. The system run used FastAPI TestClient, isolated SQLite fixtures, jsdom and isolated Docker Compose for API E2E. |
| Package verification host | Linux Mint 22.3, x86_64, kernel `7.0.0-44-generic`, Python 3.12.3, Node.js v22.23.3, LibreOffice 24.2.7.2, openpyxl 3.1.2 and xlrd 2.0.2. These are local version checks. Neither evidence JSON includes a complete runner version inventory. |

[Project rules](../../../AGENTS.md) and [SRS notes](../../requirements/srs-notes.md) limit this work to the application. Research, statistical studies, notebooks and campaign acceptance are outside scope.

- **Execution policy.** Untrusted Python remains disabled pending sandbox security review. `SANDBOX_DISABLED` fails closed to `BLOCKED`. Unavailable runtime metrics remain `N/A`. Coverage here measures the application's own regression suite.
- **Prompt policy.** `TBD-04` is unapproved. Only `USER_CUSTOM` prompt versions are in scope. No official L1–L5 text is supplied.
- **Metric integrity.** Across all 10 Phụ lục D metrics, `0.0` is a measured zero, `N/A` indicates unavailable evidence, `FAILED` reports a failed measurement and `TIMEOUT` indicates expiry. None of these states substitutes for another.
- **Secret handling.** Exclude credentials and raw secrets from logs, prompts, reports and exports. The verifier reported zero secret-pattern violations across the workbooks, JSON, Markdown and Lab 4 scripts.

## Steps 3–5 — Lab 3 automation and unit execution

### Step 3 · Match the run to the automation report

The [unit evidence](unit-execution-evidence.json) records a pytest run starting at `2026-12-20T21:32:05.303127+07:00` and lasting 268.785 seconds. All **1,250 tests passed**, with 0 failures, 0 errors and 0 skipped. Ruff passed on `backend/app` and `backend/tests`. mypy passed on all 141 application source files.

| Selected tests | Passed | Evidence |
| --- | ---: | --- |
| `backend/tests/unit` | 807 | 37 test files |
| `backend/tests/integration` | 353 | Also covered by the system runner |
| `Lab3_AuthService_Automation.py` | 90 | Standalone Lab 3 automation |
| **Total** | **1,250** | `Case Results!A5:K1254` in the four-sheet Lab 3 report |

The 1,250 distinct case IDs map one-to-one to JUnit results. The builder uses the full JUnit identity for `UT-489` and summarizes the oversized XML payload (about 4 MB, 200,000 test case tags) for display. Lab 3 `Case Results!A845:K845` contains 494 characters when the 11 cell values are joined with single spaces. Lab 2 `Function48!F60` contains 553 characters. The Lab 3 workbook also contains `Cover`, `Automation Code` and `Test Report`.

| coverage.py measure | Covered | Possible | Coverage |
| --- | ---: | ---: | ---: |
| Statements | 11,252 | 11,923 | 94.37% |
| Branches | 3,006 | 3,588 | 83.78% |
| Combined | 14,258 | 15,511 | 91.92% |

The combined rate divides the sum of covered statements and branches by all possible statements and branches. The displayed rates round to two decimal places.

**Suite boundaries.** Collection with `pytest --collect-only backend/tests -m "not live"` selects 1,161 of 1,173 tests (807 unit + 353 integration + 1 performance), excluding 12 live tests. Lab 3 contributes 90 additional tests outside that tree. The separate sandbox and performance check with uvloop passed 19/19 (18 in `sandbox/tests` plus the same performance test). The 12 deselected pytest tests and the seven untested Lab 1 cases are different inventories.

### Step 4 · Record Lab 2 results

[Lab 2 v1.6](../../../Lab2_Unit_Test_Cases.xlsx) (`TQL_LAB2_UTC_v1.6`) has 87 sheets and 2 charts. Its 84 Function sheets record **870 Passed, 0 Failed, 0 Untested**. Each case column carries an ID in row 9, classification in row 39 and result in row 40. The `Test Report` consolidates the totals.

| Case population | Count |
| --- | ---: |
| Normal (N) | 248 |
| Abnormal (A) | 540 |
| Boundary (B) | 82 |
| **Total** | **870** |

This catalogue contains 807 backend unit cases and 63 selected Lab 3 cases. The revision adds 81 IDs from `UT-728` through `UT-808` and consolidates `UT-087` into `UT-086` following `3cd89fc`.

### Step 5 · Unit Test Defect Log

All **18 defects across 14 Function sheets** were fixed before or at the evaluated revision and retested successfully. The module identifies the primary sheet. A row can cite related cases on other sheets or in Lab 3.

| Dimension | Defects by value |
| --- | --- |
| Module | `Function4` **1**, `Function11` **1**, `Function14` **1**, `Function22` **1**, `Function31` **1**, `Function35` **1**, `Function48` **4**, `Function49` **2**, `Function56` **1**, `Function61` **1**, `Function69` **1**, `Function79` **1**, `Function80` **1**, `Function81` **1** |
| Type | User Interface **0**, Business Logic **3**, Feature missing **0**, Coding Logic **15** |
| Severity | Fatal **0**, Serious **14**, Medium **4**, Cosmetic **0** |
| Priority | Immediately **0**, High **16**, Medium **2**, Low **0** |
| Status | Open **0**, Pending **0**, Closed **18** |

#### Unit traceability

Source anchors and abbreviated fix commits follow the log descriptions. Related filenames without a directory are relative to the preceding source file's directory.

| Defect ID | Module | Cited case IDs | Type | Severity | Priority | Status | Source anchor · fix SHA · finding |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `UD-001` | `Function35` | `UT-141`, `P1-01` | Coding Logic | Medium | Medium | Closed | `backend/app/api/v1/router.py:32-33` · `3713f9f` · System information showed scaffold metadata. |
| `UD-002` | `Function56` | `UT-588`, `UT-590` | Coding Logic | Serious | High | Closed | `backend/app/core/logging.py:131-152` · `faadebb` · Access logging lost the formatter arguments during redaction. |
| `UD-003` | `Function48` | `UT-477` | Coding Logic | Serious | High | Closed | `backend/app/infrastructure/sandbox/launcher.py:79-109,167-168` · `e606448` · Waiting on a full pipe could block large output. |
| `UD-004` | `Function48` | `UT-480` | Coding Logic | Serious | High | Closed | `backend/app/infrastructure/sandbox/launcher.py:176-185` · `e606448` · Cancellation errors could skip container cleanup. |
| `UD-005` | `Function48` | `UT-484` | Coding Logic | Serious | High | Closed | `backend/app/infrastructure/sandbox/launcher.py:131-143` · `e606448` · Cleanup ignored daemon failures with exit code 1. |
| `UD-006` | `Function48` | `UT-490` | Coding Logic | Serious | High | Closed | `backend/app/infrastructure/sandbox/results.py:51-61` · `e606448` · Multiple markers selected the first JUnit report. |
| `UD-007` | `Function49` | `UT-497`, `UT-498`, `UT-499` | Coding Logic | Serious | High | Closed | `backend/app/infrastructure/sandbox/results.py:123-128` · `e606448` · JUnit counts could contradict the pytest exit code. |
| `UD-008` | `Function22` | `UT-268`, `UT-269`, `UT-270` | Coding Logic | Medium | High | Closed | `backend/app/modules/datasets/csv_import.py:114-133` · `38f99aa` · CSV mappings accepted lone surrogates or NaN. |
| `UD-009` | `Function69` | `AUD-CSV-01`, `UT-274` | Coding Logic | Serious | High | Closed | `backend/app/modules/datasets/service.py:53-110` · `38f99aa` · Lone surrogates broke UTF-8 serialization. |
| `UD-010` | `Function4` | `UT-182`, `UT-183` | Business Logic | Serious | High | Closed | `backend/app/modules/auth/account_service.py:93-108, repository.py:99-105` · `d570c86` · A superseded link could still be claimed. |
| `UD-011` | `Function11` | `UT-211`, `UT-212`, `UT-213` | Business Logic | Serious | High | Closed | `backend/app/modules/auth/repository.py:74-90, session_service.py:77,107` · `d570c86` · Concurrent refresh replay or competing refresh and logout calls could consume the same SQLite session twice. |
| `UD-012` | `Function14` | `UT-233`, `UT-234`, `UT-235`, `EM-07` | Business Logic | Medium | High | Closed | `backend/app/modules/auth/validation.py:31-46` · `d570c86` · Oversized email components passed validation. |
| `UD-013` | `Function61` | `UT-627` | Coding Logic | Serious | High | Closed | `backend/app/modules/sources/policy.py:83-89` · `d570c86` · Aliases bypassed checks for forbidden builtins. |
| `UD-014` | `Function31` | `UT-344` | Coding Logic | Medium | Medium | Closed | `backend/app/modules/evaluation/eligibility.py:506-515` · `3cd89fc` · Duration rounding lost millisecond precision. |
| `UD-015` | `Function49` | `UT-505` | Coding Logic | Serious | High | Closed | `backend/app/modules/execution/oracle.py:96-102` · `3cd89fc` · Introduced in `bec0c0f`. The JSON string `"null"` and JSON `null` were indistinguishable. |
| `UD-016` | `Function81` | `UT-769`, `UT-770`, `UT-771`, `UT-772`, `UT-773`, `UT-774`, `UT-775`, `UT-776`, `UT-777`, `UT-778`, `UT-779`, `UT-780`, `UT-781`, `UT-782`, `UT-783`, `UT-784`, `UT-785`, `UT-786`, `UT-787`, `UT-761` | Coding Logic | Serious | High | Closed | `backend/app/core/logging.py:37-116` · `4c13253` · Redaction changed Python arguments and missed nested or duplicate JSON keys. |
| `UD-017` | `Function79` | `UT-748`, `UT-749`, `UT-750`, `UT-751`, `UT-752`, `UT-753`, `UT-754`, `UT-755`, `UT-756`, `UT-757`, `UT-758`, `UT-759`, `UT-760`, `UT-761` | Coding Logic | Serious | High | Closed | `backend/app/modules/audit/backup.py:145-147,627-641, backup_links.py:103-111` · `4c13253` · Restoring frozen rows changed prompt hashes. Exports retained unsafe CSV headers. |
| `UD-018` | `Function80` | `UT-762`, `UT-763`, `UT-764`, `UT-765`, `UT-766`, `UT-767`, `UT-768` | Coding Logic | Serious | High | Closed | `backend/app/modules/evaluation/validity.py:58-69,422-429`, `backend/app/modules/evaluation/service.py:353-365,380-385` · `4c13253` · The parser treated JSON wrappers with blank modules as Python and evaluation counted non-Python JSON as a test artifact. Syntax scoring now returns `N/A` when no Python module is extracted. |

## Steps 6–8 — Black-box and system execution

### Step 6 · Exercise the application

| Check | Result | Scope |
| --- | --- | --- |
| Backend pytest | 354/354 passed in 141.744 s | 353 integration + 1 performance, with 0 failures, errors or skips |
| FastAPI TestClient | 6 Pass, 1 Fail | Seven direct probes with isolated fixtures. Some probes cover two Lab 1 cases. |
| OpenAPI | 65 paths, 78 operations | The [API router](../../../backend/app/api/v1/router.py) includes 12 routers. The inventory has 13 groups when `system` is included for system info, health and readiness. |
| Frontend ESLint | 183 files checked, 0 errors, 0 warnings | The system builder ran `eslint . --format json` in `frontend`. Exit code 0, elapsed time 3.738 s. |
| Frontend Vitest | 708/708 tests passed | 161/161 suites across 55/55 files. The raw Vitest JSON has 55 distinct `testResults[].name` values. `numTotalTestSuites` counts suites. |
| API E2E | 55/58 passed in 153.14 s | Three failures in isolated Docker Compose. The evidence contains no Playwright browser run. |

#### Direct probe outcomes

| Lab 1 cases exercised | Request | Result | Log entry |
| --- | --- | --- | --- |
| `BB-053` | `POST /api/v1/projects/{project_id}/sources` | **Fail** · HTTP 201 on paste and upload, missing `end_lineno` in both responses | `SYS-001` Open |
| `BB-AUD-01` | `GET /api/v1/system/info` | **Pass** · HTTP 200 · Test Quality Lab API 0.1.0 | `SYS-002` Closed |
| `BB-AUD-02` | `POST /api/v1/projects` | **Pass** · HTTP 422 · `INPUT_INVALID` for an empty project name | `SYS-003` Closed |
| `BB-327`, `BB-328` | `POST /api/v1/projects/{project_id}/sources` | **Pass** · `application/octet-stream` → HTTP 413, `text/plain` → HTTP 415 | `SYS-004` Closed |
| `BB-146`, `BB-AUD-03` | `POST /api/v1/projects/{project_id}/datasets` | **Pass** · HTTP 201 · invalid Unicode row marked `invalid` | `SYS-005` Closed |
| `BB-047`, `BB-327` | `OPTIONS /api/v1/projects/{project_id}/sources` | **Pass** · HTTP 200 · `X-Filename` allowed | `SYS-006` Closed |
| `BB-116` | `GET /api/v1/projects/{project_id}/reports/exports/{results,runs}.csv` | **Pass** · `results.csv` → HTTP 200, `runs.csv` → HTTP 200 | `SYS-007` Closed |

Each probe lists every case in `probes[].case_ids`. The dataset probe also exercises `BB-AUD-03` in `SYSTEM-BE`. The log links `SYS-005` to `BB-146` in `DATASET-BE`. The two upload cases for `SYS-006` cover transport. The dedicated preflight regression is `backend/tests/integration/test_sources_api.py:49-61`.

#### API E2E exceptions

The [system evidence](system-execution-evidence.json) classifies these failures as fixture drift after `3cd89fc` under SRS v1.2. They remain failed in the run of `python e2e_tests/run_e2e.py --suite api`. Review the inputs and rerun before claiming a green E2E result.

| Failing test | Response | Recorded fixture issue |
| --- | --- | --- |
| `test_fe06_run_scoped_evaluation_and_assertion_review_persistence` | 404 `NOT_FOUND` | Unevaluated `execution_id` |
| `test_fe02_detect_source_dataset_and_parameter_drift_as_incomparable` | 422 `INPUT_INVALID` | Unlinked `dataset_revision` |
| `test_t4_s1_full_handover_pipeline_mailpit_to_csv_export` | 422 `INPUT_INVALID` | Mismatched CSV `function_name` |

### Step 7 · Record Lab 1 results

[Lab 1 v1.5](../../../Lab1_Black_Box_Test_Cases.xlsx) (`TQL_LAB1_BB_v1.5`) contains 21 module sheets plus `Cover`, `Test case List` and `Test Report`. **Execution was 982/989 (99.29%)** and **pass rate among executed cases was 981/982 (99.90%)**. `LIVE-01` through `LIVE-07` are Untested because they require live services. No case was marked N/A.

All 21 module sheets (`Module1` through `Module21`) allow blank entries in their result dropdowns. Each worksheet XML stores `allowBlank="1"` (`allow_blank=True`). The seven unexecuted cases explicitly show `Untested`. The [system builder](../../../scripts/lab4/build_system_lab4.py) retains baseline Pass entries, updates the failure and live-service rows, and checks the probe links. The system evidence summarizes the supporting runs. It does not map every Lab 1 row to an individual JUnit result.

| Sheet | Lab 1 module | Cases | Executed | Pass | Fail | Untested | N/A | System defects |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Module1 | `AUTH-UI` | 50 | 50 | 50 | 0 | 0 | 0 | 0 |
| Module2 | `PROJECT-UI` | 138 | 138 | 138 | 0 | 0 | 0 | 0 |
| Module3 | `AUTH-BE` | 24 | 24 | 24 | 0 | 0 | 0 | 1 |
| Module4 | `PROJECT-BE` | 17 | 17 | 17 | 0 | 0 | 0 | 0 |
| Module5 | `SOURCE-BE` | 40 | 40 | 39 | 1 | 0 | 0 | 3 |
| Module6 | `DATASET-BE` | 56 | 56 | 56 | 0 | 0 | 0 | 1 |
| Module7 | `AI-CONFIG-BE` | 4 | 4 | 4 | 0 | 0 | 0 | 1 |
| Module8 | `PROMPT-BE` | 11 | 11 | 11 | 0 | 0 | 0 | 0 |
| Module9 | `EXPERIMENT-BE` | 11 | 11 | 11 | 0 | 0 | 0 | 1 |
| Module10 | `GENERATION-BE` | 46 | 46 | 46 | 0 | 0 | 0 | 0 |
| Module11 | `EVALUATION-BE` | 23 | 23 | 23 | 0 | 0 | 0 | 1 |
| Module12 | `REPORT-AUDIT-BE` | 73 | 73 | 73 | 0 | 0 | 0 | 3 |
| Module13 | `SYSTEM-BE` | 5 | 5 | 5 | 0 | 0 | 0 | 2 |
| Module14 | `LIVE-SERVICES` | 7 | 0 | 0 | 0 | 7 | 0 | 0 |
| Module15 | `EXECUTION-BE` | 30 | 30 | 30 | 0 | 0 | 0 | 1 |
| Module16 | `SOURCES-DATASETS-UI` | 54 | 54 | 54 | 0 | 0 | 0 | 0 |
| Module17 | `AI-CONFIG-PROMPTS-UI` | 28 | 28 | 28 | 0 | 0 | 0 | 0 |
| Module18 | `EXPERIMENTS-UI` | 45 | 45 | 45 | 0 | 0 | 0 | 1 |
| Module19 | `GENERATION-UI` | 32 | 32 | 32 | 0 | 0 | 0 | 0 |
| Module20 | `EXECUTIONS-EVAL-UI` | 159 | 159 | 159 | 0 | 0 | 0 | 1 |
| Module21 | `REPORTS-API-UI` | 136 | 136 | 136 | 0 | 0 | 0 | 1 |
| **Total** | **21 modules** | 989 | 982 | 981 | 1 | 7 | 0 | 17 |

### Step 8 · System Test Defect Log

The **17 defects across 12 Lab 1 modules** include 1 Open finding and 16 Closed regressions.

| Dimension | Defects by value |
| --- | --- |
| Module | `AI-CONFIG-BE` **1**, `AUTH-BE` **1**, `DATASET-BE` **1**, `EVALUATION-BE` **1**, `EXECUTION-BE` **1**, `EXECUTIONS-EVAL-UI` **1**, `EXPERIMENT-BE` **1**, `EXPERIMENTS-UI` **1**, `REPORT-AUDIT-BE` **3**, `REPORTS-API-UI` **1**, `SOURCE-BE` **3**, `SYSTEM-BE` **2** |
| Type | User Interface **3**, Business Logic **5**, Feature missing **2**, Coding Logic **7** |
| Severity | Fatal **0**, Serious **9**, Medium **8**, Cosmetic **0** |
| Priority | Immediately **1**, High **12**, Medium **4**, Low **0** |
| Status | Open **1**, Pending **0**, Closed **16** |

#### Open defect · SYS-001 / BB-053

| Field | Finding |
| --- | --- |
| Requirement and location | [Source discovery contract](../../api/contracts/sources.md) (`FR-PYS-002`, lines 14–16) · `SOURCE-BE` · `Module5!A13` · `Defects!A4:H4` |
| Reproduce | POST to `/api/v1/projects/{project_id}/sources` using JSON paste, then raw `text/x-python` upload. Include `f(x)` on lines 1–2 and `g()` on lines 4–5. |
| Actual | Both requests return HTTP 201. Each function has `name`, `line` and `signature`. Neither function has `end_lineno`. |
| Expected and retest | Return `{name, lineno, end_lineno, signature}` for each top-level function and keep the SHA-256 digest on the source version. Verify `(lineno, end_lineno)` pairs `(1, 2)` and `(4, 5)` for both paste and upload. |
| Classification | Feature missing · Medium severity · Medium priority · Open. No fix commit is recorded. |

#### System traceability

| Defect ID | Module | Cited case IDs | Type | Severity | Priority | Status | Source anchor · fix SHA · finding |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `SYS-001` | `SOURCE-BE` | `BB-053` | Feature missing | Medium | Medium | Open | `backend/app/modules/sources/router.py:35-40,100-111`, `backend/app/modules/sources/policy.py:119-122`, `docs/api/contracts/sources.md:14-16` · No fix · Both source submission paths omit `end_lineno`. |
| `SYS-002` | `SYSTEM-BE` | `BB-AUD-01` | Coding Logic | Medium | Medium | Closed | `backend/app/api/v1/router.py:31-33` · `3713f9f` · System information exposed obsolete scaffold metadata. |
| `SYS-003` | `SYSTEM-BE` | `BB-AUD-02` | Coding Logic | Medium | High | Closed | `backend/app/modules/projects/validation.py:37-47`, `backend/app/api/errors.py:51-81` · `6c863c6` · Project validation returned a plain string in place of the structured error object. |
| `SYS-004` | `SOURCE-BE` | `BB-327`, `BB-328` | Coding Logic | Medium | High | Closed | `backend/app/modules/sources/router.py:59-62,80-88` · `d570c86` · Raw upload errors lacked structured responses for HTTP 413 and 415. |
| `SYS-005` | `DATASET-BE` | `BB-146` | Coding Logic | Serious | High | Closed | `backend/app/modules/datasets/service.py:53-110` · `38f99aa` · A lone surrogate in nested JSON caused an unhandled `UnicodeEncodeError`. |
| `SYS-006` | `SOURCE-BE` | `BB-047`, `BB-327` | Coding Logic | Serious | High | Closed | `backend/app/main.py:17`, `backend/tests/integration/test_sources_api.py:49-61` · `4c13253` · CORS rejected the `X-Filename` preflight. The linked cases cover upload transport. The integration test exercises preflight directly. |
| `SYS-007` | `REPORT-AUDIT-BE` | `BB-116` | Feature missing | Medium | High | Closed | `backend/app/modules/reporting/router.py:88-89` · `4c13253` · The CSV export lacked the `/reports/exports/results.csv` alias. |
| `SYS-008` | `REPORT-AUDIT-BE` | `BB-123` | Coding Logic | Serious | Immediately | Closed | `backend/app/core/logging.py:37-116`, `backend/app/modules/audit/backup.py:141-148` · `4c13253` · Redaction missed nested or duplicate JSON secret keys and sensitive CSV headers in backup exports. Preserve non-secret Python `key=` keyword arguments. |
| `SYS-009` | `REPORT-AUDIT-BE` | `BB-329` | Business Logic | Serious | High | Closed | `backend/app/modules/audit/router.py:88-105`, `backend/app/modules/audit/backup_links.py:102-112`, `backend/app/modules/audit/backup.py:141-148,625-641` · `4c13253` · `POST /api/v1/projects/{project_id}/audit/backup-export` produces a bundle with a SHA-256 manifest checksum. `POST /api/v1/audit/backup-restore` remapped frozen dataset IDs and changed historical prompt hashes. |
| `SYS-010` | `AUTH-BE` | `BB-128` | Business Logic | Serious | High | Closed | `backend/app/modules/auth/session_service.py:74-78` · `d570c86` · Concurrent logout and refresh could renew a revoked session. |
| `SYS-011` | `AI-CONFIG-BE` | `BB-124` | Coding Logic | Serious | High | Closed | `backend/app/modules/ai_config/service.py:99-108` · `23bf99d` · Provider header updates containing CR/LF could corrupt the previous configuration. |
| `SYS-012` | `EXPERIMENT-BE` | `BB-201` | Business Logic | Serious | High | Closed | `backend/app/modules/experiments/service.py:133-157`, `backend/app/modules/experiments/validation.py:208-220` · `23bf99d` · Experiment creation and freeze accepted rows whose `function_name` did not match the target. |
| `SYS-013` | `EVALUATION-BE` | `BB-162` | Business Logic | Serious | High | Closed | `backend/tests/integration/test_evaluations_api.py:226-240`, `backend/app/modules/evaluation/schemas.py:15-20` · `bec0c0f` · Public evaluation accepted client-supplied `run_status` = `COMPLETED` and `coverage_report`. |
| `SYS-014` | `EXECUTION-BE` | `BB-193` | Business Logic | Medium | High | Closed | `backend/app/modules/execution/service.py:159-171` · `38f99aa` · Execution accepted generation runs before they reached `COMPLETED`. |
| `SYS-015` | `REPORTS-API-UI` | `FE-556` | User Interface | Serious | High | Closed | `frontend/src/features/reports/ResultsDashboardPage.jsx:112-145` · `38f99aa` · Concurrent HTTP 401 responses on the Results Dashboard triggered logout before a shared refresh could retry the requests. |
| `SYS-016` | `EXECUTIONS-EVAL-UI` | `FE-221` | User Interface | Medium | Medium | Closed | `frontend/src/features/executions/ExecutionDetailModal.jsx:225-254`, `case-evidence.js:3-25` · `3cd89fc` · `ExecutionDetailModal` showed a numeric pass rate after a timeout. The fix withholds the rate and displays `TIMEOUT`. |
| `SYS-017` | `EXPERIMENTS-UI` | `FE-366` | User Interface | Medium | Medium | Closed | `frontend/src/features/experiments/ExperimentSetupPage.jsx:125-134`, `frontend/tests/experiments/ExperimentSetupPage.test.jsx:545-569` · `4c13253` · `ExperimentSetupPage` `CSV_ONLY` mode skipped valid unlinked dataset rows carrying `source_sha256`. |

## Deliverables manifest

**Verification passed** on the assembled package with 0 errors. The verifier scanned 21 files, including all five Markdown documents, and recalculated 11 workbooks with LibreOfficeKit. These checks validate the package even though the recorded application run contains failures.

Paths are relative to the repository root. Each named copy in `docs/testing/lab4/` is byte-identical to the root log of the same format. The [index](README.md) records this report's size and digest. The [release baseline](../release-regression-report.md) also identifies the index.

| Repository path | Version / format | Sheets (charts) | Scope and results | Bytes | SHA-256 |
| --- | --- | ---: | --- | ---: | --- |
| [`Lab1_Black_Box_Test_Cases.xlsx`](../../../Lab1_Black_Box_Test_Cases.xlsx) | v1.5 · XLSX | 24 (0) | 989 cases in 21 modules · 981 Pass, 1 Fail, 7 Untested, 0 N/A | 178,727 | `91bdd08c92c89b8914dfba66207a1986c0b0466abbefc3a3d9d7bae1af6f99fc` |
| [`Lab2_Unit_Test_Cases.xlsx`](../../../Lab2_Unit_Test_Cases.xlsx) | v1.6 · XLSX | 87 (2) | 870 cases in 84 Function sheets · 870 Passed, 0 Failed, 0 Untested | 645,553 | `23344096ba46e0256106cc9826fab952727e3070d1b7c9f380302b9fdf1b431c` |
| [`Lab3_AuthService_Automation.py`](../../../Lab3_AuthService_Automation.py) | SRS v1.2 · Python | — | 90 automated tests | 73,703 | `9a1b2079715a4a6d78e162a1cf84c235069b92586e7bc8d962afefa079e1d034` |
| [`Lab3_Automation_Test_Report.xlsx`](../../../Lab3_Automation_Test_Report.xlsx) | 2026-12-20 · XLSX | 4 (0) | 1,250 PASS, 0 FAIL · 807 unit + 353 integration + 90 Lab 3 | 213,201 | `4acdc3d0e3163da95f33540149eb3bf8376921776f118eb0141e006844e6a945` |
| [`Lab4_Unit_Test_Defect_Log.xlsx`](../../../Lab4_Unit_Test_Defect_Log.xlsx) | 2026-12-20 · XLSX | 1 (0) | 18 defects · 18 Closed | 8,575 | `40726df7c652f8d1b561a1148a056b7f065c9b19e349e76eef9c63be9eb8415d` |
| [`Lab4_Unit_Test_Defect_Log.xls`](../../../Lab4_Unit_Test_Defect_Log.xls) | 2026-12-20 · BIFF8 XLS | 1 (0) | 18 defects · 18 Closed | 17,920 | `d46268e0f8acdec600a75442d0ab297f6bb02e8b62fac577c314fae179bfb176` |
| [`Lab4_System_Test_Defect_Log.xlsx`](../../../Lab4_System_Test_Defect_Log.xlsx) | 2026-12-20 · XLSX | 1 (0) | 17 defects · 1 Open, 16 Closed | 10,754 | `c4b1aad092b86e32f83ac0299e917d6bd11bbf181c03667a9aabba1751fbbe1d` |
| [`Lab4_System_Test_Defect_Log.xls`](../../../Lab4_System_Test_Defect_Log.xls) | 2026-12-20 · BIFF8 XLS | 1 (0) | 17 defects · 1 Open, 16 Closed | 22,528 | `f8e5362b96aa8e58728aa53cd226e7ae75aacbece6eb6311044b09b89019e6e5` |
| [`docs/testing/lab4/Unit Test Defect Log.xlsx`](Unit%20Test%20Defect%20Log.xlsx) | 2026-12-20 · XLSX | 1 (0) | 18 defects · 18 Closed | 8,575 | `40726df7c652f8d1b561a1148a056b7f065c9b19e349e76eef9c63be9eb8415d` |
| [`docs/testing/lab4/Unit Test Defect Log.xls`](Unit%20Test%20Defect%20Log.xls) | 2026-12-20 · BIFF8 XLS | 1 (0) | 18 defects · 18 Closed | 17,920 | `d46268e0f8acdec600a75442d0ab297f6bb02e8b62fac577c314fae179bfb176` |
| [`docs/testing/lab4/System Test Defect Log.xlsx`](System%20Test%20Defect%20Log.xlsx) | 2026-12-20 · XLSX | 1 (0) | 17 defects · 1 Open, 16 Closed | 10,754 | `c4b1aad092b86e32f83ac0299e917d6bd11bbf181c03667a9aabba1751fbbe1d` |
| [`docs/testing/lab4/System Test Defect Log.xls`](System%20Test%20Defect%20Log.xls) | 2026-12-20 · BIFF8 XLS | 1 (0) | 17 defects · 1 Open, 16 Closed | 22,528 | `f8e5362b96aa8e58728aa53cd226e7ae75aacbece6eb6311044b09b89019e6e5` |
| [`docs/testing/lab4/unit-execution-evidence.json`](unit-execution-evidence.json) | 2026-12-20 · JSON | — | 1,250 pytest results summarized · 18 defects | 24,569 | `3a1085979ebcf0c2262b48aa0b557da4daac1abc3ee11a43ea914400b7e8fb6e` |
| [`docs/testing/lab4/system-execution-evidence.json`](system-execution-evidence.json) | 2026-12-20 · JSON | — | 7 probes · 21 modules · 17 defects | 30,597 | `724e9faf6deacae16bbcbac40e97a37f196aabbf81266e2df184656842fcaf79` |
| [`scripts/lab4/build_unit_lab4.py`](../../../scripts/lab4/build_unit_lab4.py) | Python | — | Lab 2, Lab 3 and Unit log builder | 71,301 | `3eb350aad0efb0e5c2fe55117b412eea13e3adf706e7a4a525384e95743c3344` |
| [`scripts/lab4/build_system_lab4.py`](../../../scripts/lab4/build_system_lab4.py) | Python | — | Lab 1 and System log builder | 71,248 | `0d66c402e025fb1406de12da060e2aa1ca726a17f4c9072e3b79b6de847e8bbc` |
| [`scripts/lab4/verify_lab4_deliverables.py`](../../../scripts/lab4/verify_lab4_deliverables.py) | Python | — | Workbook checks and secret scan | 45,909 | `c674a4d0705638e5f51265472736a1eefe7c14db16d0baf5ec972ea9ff730b42` |

## Reproduction and verification

From the repository root, use the backend virtual environment with the test dependencies, Ruff, mypy, openpyxl and xlrd. Install LibreOffice Calc for BIFF8 conversion and formula recalculation. To check the delivered files directly, run

```bash
backend/.venv/bin/python scripts/lab4/verify_lab4_deliverables.py
```

### Rebuild the 2026-12-20 snapshot

Use a checkout containing the builders, the baseline Git history and unchanged application and test sources. The original JUnit XML, coverage JSON and UIT templates are runner inputs outside this package. The following commands use the runner's paths and stage output in a fresh directory. The final copy includes the guides, scripts and report in the verifier's secret scan.

```bash
set -eu
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
scratch=/home/hien/.gemini/antigravity/brain/7fc5cb2b-b804-4631-b48d-47c72bf20985/scratch
backend/.venv/bin/python scripts/lab4/build_unit_lab4.py \
  --target-branch feature/lab4-perform-test-and-report \
  --target-commit 4c13253ca44eeb19b16213f95c6d6088f297815f \
  --execution-date 2026-12-20 \
  --defect-template "$scratch/lab4_xlsx_ref/Unit Test Defect Log.xlsx" \
  --junit-xml /tmp/lab4_unit_runner/junit.xml \
  --coverage-json /tmp/lab4_unit_runner/coverage.json \
  --output-root "$out"
backend/.venv/bin/python scripts/lab4/build_system_lab4.py --output-root "$out"
cp --parents README.md docs/operations/uit-demo-guide.md \
  docs/testing/release-regression-report.md docs/testing/lab4/*.md \
  scripts/lab4/*.py Lab3_AuthService_Automation.py "$out/"
backend/.venv/bin/python scripts/lab4/verify_lab4_deliverables.py --root "$out"
```

- The unit builder reads the baseline Lab 2 and Lab 3 workbooks from Git, checks the date and source snapshot, matches JUnit cases and reruns Ruff and mypy. For a **fresh unit run** in an isolated environment, use `backend/.venv/bin/python scripts/lab4/build_unit_lab4.py --run-pytest --execution-date "$(date +%F)" --output-root "$out"` in place of the first builder command. This replaces the default raw evidence under `/tmp/lab4_unit_runner`. Preserve the originals first.
- The system builder loads Lab 1 from `4c13253`, falling back to the feature branch and then the working copy. It runs the TestClient probes, inspects OpenAPI and runs `eslint . --format json` in `frontend`. Install the frontend dependencies first (`cd frontend && npm ci`). If ESLint is unavailable, the builder records null lint counters. The template is `$scratch/lab4_xlsx_ref/System Test Defect Log.xlsx` or the original `$scratch/lab4_rar/Lab4-PerformTestAndReport/System Test Defect Log.xls`.
- Backend pytest, Vitest and API E2E are separate runs. The system builder checks `/tmp/sys_backend_junit.xml`, `/tmp/sys_frontend_vitest.json` and `/tmp/sys_e2e_api.log` against the 2026-12-20 summaries and uses the recorded summary for each absent file. The measured ESLint duration can change the system JSON digest on a rebuild.
- The manifest identifies the published bytes. Preserve the same interpreter path, raw inputs, templates and tool versions for replay. New timestamps, timings, conversion metadata or evidence paths can change hashes. The verifier checks workbook content and scans for secrets. Compare file sizes and digests separately against the manifest.
