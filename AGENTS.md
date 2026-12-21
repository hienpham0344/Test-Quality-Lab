# Agent instructions — Test Quality Lab

## Product boundaries
- Scope: application only. No research repo, statistical studies or notebooks.
- Follow `docs/requirements/srs-notes.md`. SRS v1.2 remains the external source of truth.
- SRS prompt TBD-04 is not approved: DO NOT invent official L1–L5 templates.
- Untrusted Python execution stays DISABLED by default (`SANDBOX_EXECUTION_ENABLED=false`) until sandbox security review passes.
- Implementing the sandbox runtime & security review artifacts per `infra/security/sandbox-policy.md` is permitted on a dedicated `feature/sandbox-*` branch, subject to all mandatory controls:
  - `backend` and `worker` MUST NEVER mount `/var/run/docker.sock` or run privileged containers; execution must go through a separate authenticated launcher service with image digest allowlisting (`@sha256:`).
  - Sandbox containers enforce `network=none`, non-root `65534:65534`, read-only rootfs, `--cap-drop ALL`, `no-new-privileges`, custom `seccomp`, 1 CPU / 1 GiB RAM / 60s / PIDs & tmpfs `noexec` limits, no host secrets, and anti-forgery separation between untrusted `pytest` and trusted JUnit/coverage/mutation collection.
  - `sandbox/runner/main.py` must still fail closed (exit `78`) whenever invoked directly without an authenticated launcher review context.
  - Enabling live execution (`SANDBOX_EXECUTION_ENABLED=true`) requires `RUN_LIVE_SANDBOX_TESTS=1 pytest tests/live/test_sandbox_isolation_live.py` passing against the pinned image and a human-approved `SANDBOX_SECURITY_REVIEW_ID` recorded in `infra/security/sandbox-policy.md` and `.env`.

## Engineering
- Modular monolith: `router -> service -> repository`, shared adapters in infrastructure.
- Frontend is feature-oriented. Keep logic next to the feature, no duplicated API clients.
- No API keys, credentials, raw secrets in logs, commits, prompts or exports.
- All metric states distinguish numeric zero, N/A, FAILED and TIMEOUT.
- Never claim a test or benchmark was run without evidence.
- Update tests, docs and traceability when implementing requirements.
- Avoid modifying `main`; create `feature/*` branches and reviewed PRs.

## Commands
- `docker compose up --build -d`
- `cd backend && pytest && ruff check app tests`
- `cd frontend && npm run lint && npm test -- --run`