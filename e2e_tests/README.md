# LLM Test Quality Lab — E2E Suite

Self-contained E2E test suite running against an isolated Docker Compose stack (`compose.yaml` + `e2e_tests/compose.e2e.yaml`), `mock_llm`, Mailpit, Celery `worker`/`beat`, and headless Chromium (`@playwright/test`). Untrusted Python execution stays strictly disabled (`SANDBOX_DISABLED` -> `BLOCKED`), user-custom prompts supply validated `output_schema` / `schema_version` (`TBD-04` official templates unbundled), and public evaluation calls follow the strict SRS v1.2 anti-spoofing contract (`extra="forbid"`).

The Tier 2 and 3 metric-state tests use one controlled fixture, `runner_fault` in `api/conftest.py`. It changes only the test’s own blocked execution in the disposable Compose database to model a runner failure or timeout. Evaluation, reports and CSV are checked via HTTP. The fixture never runs user code or writes metric records.

## Prerequisites

- Docker Engine + Docker Compose v2 (`docker compose`)
- Python venv at `backend/.venv/bin/python` (`pytest` + `httpx`)
- Node.js 22+ and `e2e_tests/node_modules` installed once without downloading browsers:
  ```bash
  cd e2e_tests
  PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 PLAYWRIGHT_BROWSERS_PATH=/home/hien/.cache/ms-playwright npm install --no-audit --no-fund
  ```

## Running Tests

Always run from the repository root via `e2e_tests/run_e2e.py`:

```bash
# Run infrastructure smoke (API + Browser)
backend/.venv/bin/python e2e_tests/run_e2e.py --suite infra

# Run all E2E tiers (API + Browser)
backend/.venv/bin/python e2e_tests/run_e2e.py

# Run specific tier or requirement
backend/.venv/bin/python e2e_tests/run_e2e.py --tier 1 --feature FE-05
backend/.venv/bin/python e2e_tests/run_e2e.py --suite api --feature BE-02
backend/.venv/bin/python e2e_tests/run_e2e.py --suite browser --feature FE-01

# Collect/list tests without booting Compose
backend/.venv/bin/python e2e_tests/run_e2e.py --collect-only
```

## Markers & Tags

- Pytest markers (`e2e_tests/pytest.ini`): `infra`, `tier1`, `tier2`, `tier3`, `tier4`, `fe01`, `fe02`, `fe03`, `fe05`, `fe06`, `be01`, `be02`.
- Playwright title tags: `@infra`, `@tier1`..`@tier4`, `@fe01`, `@fe02`, `@fe03`, `@fe05`, `@fe06`, `@be01`, `@be02`.

## Auth Rate-Limit Note

`/api/v1/auth/register` is rate-limited to `5` requests per `60s` per IP. Shared fixtures (`primary_auth` / `getOrCreateSharedUser`) reuse one verified user per run and isolate every test in its own `Project`.
