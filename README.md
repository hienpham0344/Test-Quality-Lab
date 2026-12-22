# LLM Test Quality Lab

The SRS v1.2 application generates Python **pytest** suites from project-scoped, schema-validated `USER_CUSTOM` prompts and evaluates static evidence. Official `L1`–`L5` templates remain unbundled and `UNAPPROVED` under `TBD-04`. Untrusted execution stays disabled (`SANDBOX_DISABLED`) pending security review. See the [UIT demo guide](docs/operations/uit-demo-guide.md) for local registration and Mailpit verification.

This repository contains the **application only**; offline statistical studies, research notebooks, and the separate NCKH research repository are explicitly out of scope (`AGENTS.md`, [`docs/requirements/srs-notes.md`](docs/requirements/srs-notes.md)).

## Stack
- **Frontend**: React 19, Vite, JavaScript / JSX, React Router, TanStack Query, Tailwind CSS — Carbon Dark workbench UI with 4-group project navigation and route-level code splitting (`< 500 kB` per production JS chunk)
- **API**: FastAPI modular monolith (`router -> service -> repository`), SQLAlchemy 2, Alembic (head **`20261218_0017`**), PostgreSQL 16
- **Background jobs**: Celery `worker` + `beat` with Redis 7
- **Runtime**: Docker Compose (`postgres`, `redis`, `mailpit`, `backend`, `worker`, `beat`, `frontend`)
- **Sandbox**: Hardened `SandboxPolicy` and isolated runner image; **untrusted execution is blocked (`SANDBOX_DISABLED`)**

## Quick start (requires Docker Engine + Compose)

```bash
cp .env.example .env
# Change local-only passwords before using outside a disposable dev environment.
# Set CREDENTIAL_ENCRYPTION_KEYS in .env first (see docs/development/setup.md 2.1), or AI config answers 503.
docker compose up --build -d
# The backend applies Alembic migrations on start; confirm schema head (20261218_0017) with:
docker compose exec backend alembic current
```

- Frontend workbench: `http://localhost:5173`
- API OpenAPI docs: `http://localhost:8000/docs`
- API live check: `http://localhost:8000/health`
- API readiness: `http://localhost:8000/ready`
- Mailpit (local email inbox): `http://localhost:8025`

## What is implemented (`SRS v1.2`)

All data is owner-scoped (`404 NOT_FOUND` on foreign resources). Itemized requirement traceability is in [`docs/requirements/traceability.md`](docs/requirements/traceability.md) and module API contracts are in [`docs/api/contracts/`](docs/api/contracts/README.md).

- **Auth (`FR-AUT-001`..`006`, `NFR-SEC-001`):** registration, 24h hashed email verification, login, **`1 hour` (`3600s`) access token TTL**, `1 day` rotating refresh sessions, serialized `refresh` vs `logout` revocation, and 30m password reset.
- **Projects (`FR-PRJ-001`..`003`):** owner-scoped metadata (`1..120` Unicode code points), append-only revision history, and 4-group project sidebar (**Inputs**, **Configuration**, **Pipeline**, **Evaluation & Reports**).
- **Python sources (`FR-PYS-001`..`004`):** paste or `.py` upload up to **`1 MiB`** (`origin`: `PASTE | FILE`), up to **`500` top-level AST functions** with human-readable `signature`, immutable SHA-256 revisions, and fail-closed static safety checks (`SOURCE_SYNTAX` / `SOURCE_UNSUPPORTED`; zero uploaded code is executed).
- **CSV datasets (`FR-CSV-001`..`006`):** strict UTF-8 / UTF-8 BOM preview and import up to **`20 MiB`** and **`10,000` rows**, duplicate-mapping `422` rejection, raw-byte `original_sha256`, immutable row selections, and owned Python reference linking.
- **AI providers (`FR-AIC-001`..`005`):** Groq, Gemini (`x-goog-api-key` header only), and OpenRouter credentials encrypted at rest (`AES-256-GCM`) with KEK rotation; keys are never returned, exported, or logged.
- **Prompt registry (`FR-PRM-001`..`003`, `TBD-04`):** versioned `L1`–`L5` slots, pre-save secret blocking (`PROMPT_SECRET_DETECTED`), mandatory JSON `output_schema` + `schema_version` (`pytest-module/v1`), readiness check, and atomic bundle finalization. **Official `L1`–`L5` prompt templates remain unapproved (`TBD-04`)**: zero official text is bundled (`tbd04_official_approved: false`); user-authored versions are stamped `origin = "USER_CUSTOM"`.
- **Experiments (`FR-EXP-001`..`007`):** supports **`PYTHON`**, **`CSV_WITH_REFERENCE`**, and independent **`CSV_ONLY` (`source_id: null`)** modes (`<= 500` functions, `<= 1,000` planned runs) and freezes immutable SHA-256 snapshots (`BR-03`).
- **Test generation (`FR-GEN-001`..`005`):** idempotent Celery queue, `GenerationAttempt` dispatch ledger with redacted rendered prompt, cross-job `(owner_id, provider, model)` **`PAUSED`** quota cooldown, serialized cancellation, and strict static completion gating (`ARTIFACT_INVALID` -> `FAILED`).
- **Evaluation (`FR-EVL-001`..`007`, `Phụ lục D`):** anti-spoofing public `POST .../evaluate` (`extra="forbid"`), append-only `evaluation_key` metric batches, human assertion rubric review, and all **10 `Phụ lục D` metrics** (`Structural Validity`, `Syntax Validity`, `Pytest Collection`, `Runtime Pass Rate`, `Statement Coverage`, `Branch Coverage`, `Mutation Score`, `Assertion Quality`, `Execution Duration`, `Generation Success Rate`), strictly distinguishing measured `0.0` from `N/A`, `FAILED`, and `TIMEOUT`.
- **Reports & delete (`FR-RPT-001`..`006`):** filter-scoped honest KPIs (zero fabricated pass rates or LLM-latency execution durations), unified `StrategySummaryService` across UI and CSV, formula-safe RFC 4180 exports (`results.csv` with 137 columns and `strategy-comparison.csv`, both rejecting empty selections with `422 INPUT_INVALID`), and transactional **`UC-13` cascade run deletion** (`Execution` + `MetricRecord` + `AssertionReview` + `artifact_cleanup_outbox`).
- **Audit, backup & retention (`NFR-OBS-001`, `NFR-DAT-001`/`002`):** owner-scoped audit log, `CSV_ONLY`-aware SHA-256 integrity check and zero-secret backup/restore, plus daily Celery Beat `90-day` audit/execution-log and `30-day` `BACKUP_STORAGE_DIR` retention.

**Untrusted test execution is disabled (`SANDBOX_DISABLED`)** pending external sandbox security review ([`infra/security/sandbox-policy.md`](infra/security/sandbox-policy.md)). An eligible execution request ends `BLOCKED` (`SANDBOX_DISABLED`) without executing generated code, and dynamic runtime/collection metrics honestly report `N/A`. **Do not upload real secrets.**

## Run tests & quality gates

```bash
(cd backend && python -m pip install -r requirements-dev.txt && pytest && ruff check app tests ../sandbox/tests)
(cd backend && PYTHONPATH=. .venv/bin/pytest -q ../Lab3_AuthService_Automation.py)
(cd frontend && npm ci && npm run lint && npm test -- --run && npm run build)
backend/.venv/bin/python e2e_tests/run_e2e.py --suite infra
backend/.venv/bin/python scripts/lab4/verify_lab4_deliverables.py
```

## Verification & UIT Demo Artifacts

- **UIT Software Verification demo playbook (Vietnamese, 5–10 min):** [`docs/operations/uit-demo-guide.md`](docs/operations/uit-demo-guide.md) (local dev-only demo flow, Mailpit verification, CLI commands, and Q&A defense notes for `SANDBOX_DISABLED` and `TBD-04`).
- **Testing & regression docs:** [`docs/testing/release-regression-report.md`](docs/testing/release-regression-report.md), [`docs/testing/test-strategy.md`](docs/testing/test-strategy.md), and [`docs/testing/acceptance-criteria.md`](docs/testing/acceptance-criteria.md).
- **E2E & API collections:** [`e2e_tests/README.md`](e2e_tests/README.md) (isolated Docker Compose + Playwright suite) and [`docs/api/postman/test-quality-lab.postman_collection.json`](docs/api/postman/test-quality-lab.postman_collection.json).
- **Lab 1–4 deliverables & verified counts (2026-12-20)** — [Lab 4 execution and defect report](docs/testing/lab4/Lab4_Test_Execution_And_Defect_Report.md) · [Package index, checksums and verification](docs/testing/lab4/README.md)
  - [Lab 1 black-box cases](Lab1_Black_Box_Test_Cases.xlsx) v1.5 records 989 cases with 981 Pass, 1 Fail (`BB-053` → `SYS-001`) and 7 Untested.
  - [Lab 2 unit cases](Lab2_Unit_Test_Cases.xlsx) v1.6 records 870 cases with 870 Passed, 0 Failed and 0 Untested.
  - [Lab 3 automation](Lab3_AuthService_Automation.py) supplies 90 tests. The [JUnit-backed report](Lab3_Automation_Test_Report.xlsx) covers 1,250 passing cases (807 unit + 353 integration + 90 Lab 3).
  - **Lab 4 defect logs** in `.xlsx` and BIFF8 `.xls` record 18 Unit defects (18 Closed) and 17 System defects (1 Open, 16 Closed). The open issue is missing `end_lineno` in source ingestion responses.
  - **Current suites** include 1,161 non-live backend `pytest` tests (807 unit + 353 integration + 1 performance), plus 90 Lab 3 and 18 `sandbox/tests` tests. Frontend Vitest passed 708/708 tests in 161/161 suites across 55/55 files. ESLint checked 183 files with 0 errors and 0 warnings.

## Git workflow
`main` <- reviewed `feature/*` pull requests. Keep migrations, app changes, security tests, traceability, and API contracts synchronized in reviewed PRs.

See [`docs/user-guide.md`](docs/user-guide.md), [`docs/operations/user-guide-and-release-checks.md`](docs/operations/user-guide-and-release-checks.md), [`docs/development/setup.md`](docs/development/setup.md), [`docs/architecture/overview.md`](docs/architecture/overview.md), and [`AGENTS.md`](AGENTS.md).
