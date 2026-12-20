# Lab 4 — UIT submission package

**2026-12-20 · SRS v1.2 · `4c13253`**

[Execution and defect report](Lab4_Test_Execution_And_Defect_Report.md) · [Unit evidence](unit-execution-evidence.json) · [System evidence](system-execution-evidence.json) · [Release baseline](../release-regression-report.md)

## Results at a glance

| Evidence | Verified result |
| --- | --- |
| Lab 1 v1.5 | 982/989 executed (99.29%) across 21 modules. 981 Pass, 1 Fail, 7 Untested and 0 N/A. Pass rate among executed cases was 99.90%. |
| Lab 2 v1.6 | 870/870 Passed across 84 Function sheets (248 normal, 540 abnormal, 82 boundary). |
| Lab 3 | 1,250/1,250 passed (807 unit + 353 integration + 90 Lab 3). Coverage was 94.37% statement, 83.78% branch and 91.92% combined. Ruff and mypy passed. |
| System execution | 354/354 backend tests, 6/7 TestClient probes and 708/708 Vitest tests in 161/161 suites across 55/55 files passed. ESLint checked 183 files with 0 errors and 0 warnings. Docker Compose API E2E passed 55/58, with 3 fixture failures after `3cd89fc`. |
| Lab 4 logs | 18 Unit defects (18 Closed) and 17 System defects (1 Open, 16 Closed). The XLSX and BIFF8 XLS copies contain the same records. |

**Open defect.** `BB-053` → `SYS-001`. Source ingestion omits `end_lineno` for functions in both pasted and uploaded Python. The seven `LIVE-01`–`LIVE-07` cases remain Untested. See the [eight-step report](Lab4_Test_Execution_And_Defect_Report.md) for the module totals, case references, fix commits and E2E failures.

## Package manifest

Paths start at the repository root. Open the named files under `docs/testing/lab4/` for the UIT logs. Each root copy has the same bytes as its namesake in this directory. The [release baseline](../release-regression-report.md) records this index's checksum.

| Repository path | Version / format | Sheets (charts) | Scope and results | Bytes | SHA-256 |
| --- | --- | ---: | --- | ---: | --- |
| [`docs/testing/lab4/Lab4_Test_Execution_And_Defect_Report.md`](Lab4_Test_Execution_And_Defect_Report.md) | 2026-12-20 · Markdown | — | 8 steps · 18 Unit and 17 System defects | 35,685 | `bc1219e01d82f4a9d91924af3139466fe17fa1edc37fde1fd81e7ddf2f4baca1` |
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

From the repository root, verify the assembled submission with the backend environment, openpyxl, xlrd and LibreOffice Calc.

```bash
backend/.venv/bin/python scripts/lab4/verify_lab4_deliverables.py
```

To rebuild from the original runner inputs, use the defaults for the 2026-12-20 baseline and UIT templates. The builders write to a temporary directory. The [full procedure](Lab4_Test_Execution_And_Defect_Report.md#reproduction-and-verification) lists the required external inputs, explicit flags and fresh pytest option (`--run-pytest`).

```bash
set -eu
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
backend/.venv/bin/python scripts/lab4/build_unit_lab4.py \
  --junit-xml /tmp/lab4_unit_runner/junit.xml \
  --coverage-json /tmp/lab4_unit_runner/coverage.json --output-root "$out"
backend/.venv/bin/python scripts/lab4/build_system_lab4.py --output-root "$out"
cp --parents README.md docs/operations/uit-demo-guide.md \
  docs/testing/release-regression-report.md docs/testing/lab4/*.md \
  scripts/lab4/*.py Lab3_AuthService_Automation.py "$out/"
backend/.venv/bin/python scripts/lab4/verify_lab4_deliverables.py --root "$out"
```

The system builder runs the probes and `eslint . --format json`. Install frontend dependencies first (`cd frontend && npm ci`). Backend pytest, Vitest and API E2E use recorded summaries. Lint timing can change the system JSON digest. Compare the published files with the manifest above.
