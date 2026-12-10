# Test Quality Lab

Web application for generating and evaluating Python tests with LLMs.
This repository contains the **application only**; research notebooks, studies,
and a separate research repository are explicitly out of scope.

## Stack
- Frontend: React, Vite, JavaScript / JSX, React Router, TanStack Query, Tailwind CSS
- API: FastAPI, SQLAlchemy 2, Alembic, PostgreSQL
- Background jobs: Celery with Redis
- Runtime: Docker Compose for local development
- Sandbox: a separate runner image and hardened launch policy; execution is **disabled by default**

## Quick start (requires Docker Engine + Compose)

```bash
cp .env.example .env
# Change local-only passwords before using outside a disposable dev environment.
# Set CREDENTIAL_ENCRYPTION_KEYS in .env first (see docs/development/setup.md 2.1), or AI config answers 503.
docker compose up --build -d
# The backend applies Alembic migrations on start; check with:
docker compose exec backend alembic current
```

- Frontend: http://localhost:5173
- API OpenAPI docs: http://localhost:8000/docs
- API live check: http://localhost:8000/health
- API readiness: http://localhost:8000/ready
- Mailpit: http://localhost:8025

## What is implemented

All data is owner-scoped; API contracts are in `docs/api/contracts/`.

- **Auth:** registration, email verification, login, refresh sessions, password reset.
- **Projects:** metadata with revision history.
- **Python sources:** upload and versioning with static AST inspection (nothing is run).
- **CSV datasets:** UTF-8/BOM preview and import, column mapping, immutable row selections.
- **Experiments:** configuration and frozen SHA-256 snapshots.
- **AI providers:** Groq, Gemini and OpenRouter credentials, encrypted at rest (AES-256-GCM)
  with key rotation; keys are never returned or logged.
- **Prompt registry:** versioned L1–L5 slots with approval, readiness and bundle finalize.
  Official L1–L5 templates are still undecided (SRS TBD-04), so none are bundled: slots start
  `UNAPPROVED` until a user adds and approves their own text.
- **Test generation:** idempotent, cancellable Celery jobs that store redacted responses and
  statically validated pytest artifacts.
- **Evaluation:** static metrics (syntax validity, assertion quality, generation success).
  Runtime metrics such as coverage and mutation score are `N/A` without a verified runtime
  trace; numeric zero, `N/A`, `FAILED` and `TIMEOUT` stay distinct.
- **Reports:** summaries, history, strategy comparison and formula-safe CSV exports.
- **Audit:** audit event log, integrity check, orphan cleanup, backup export and restore.

**Untrusted test execution is disabled** pending the sandbox security review. The
executions API records and queues runs, but the default sandbox launcher is disabled, so
every run ends `BLOCKED` (`SANDBOX_DISABLED`) without executing generated code.
**Do not upload real secrets.**

## Run tests

```bash
cd backend && python -m pip install -r requirements-dev.txt && pytest && ruff check app tests
cd frontend && npm ci && npm run lint && npm test -- --run && npm run build
```

## Git workflow
`main` <- reviewed `feature/*` pull requests. Keep migrations, app changes,
security tests and API contracts in the same PR when appropriate.

See `docs/architecture/overview.md`, `docs/development/setup.md`, and `AGENTS.md`.
For a Supabase connection, see `docs/development/setup.md` before running migrations.
