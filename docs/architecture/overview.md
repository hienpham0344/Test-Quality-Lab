# LLM Test Quality Lab architecture

The SRS v1.2 application uses a feature-oriented React frontend with a shared API client. The FastAPI modular monolith routes requests through `router -> service -> repository` in `backend/app/modules/{domain}`. Shared database, provider and queue adapters live in `backend/app/infrastructure`. Redis and Celery handle background work and scheduled maintenance.

## Data flow

1. Owner-scoped projects store Python and CSV revisions in PostgreSQL. Source inspection uses static AST checks. CSV import preserves the original digest, mappings, row selections and optional reference revision.
2. Experiments freeze input hashes, targets, model parameters and prompt versions into immutable snapshots. The supported input modes are `PYTHON`, `CSV_WITH_REFERENCE` and `CSV_ONLY`.
3. Celery processes generation jobs and records attempts, redacted responses and validation stages. A failed syntax or target-link check ends the run with `FAILED` and `ARTIFACT_INVALID`.
4. Evaluation appends metric batches with provenance. Reports and CSV exports distinguish measured zero, `N/A`, `FAILED` and `TIMEOUT`. Derived artifacts use Docker volumes and must be backed up with the database.

## Approval and execution boundaries

Official `L1`–`L5` slots start `UNAPPROVED` and contain no official prompt text (`TBD-04`). Projects can create, schema-validate, approve and freeze `USER_CUSTOM` versions. Project approval leaves `tbd04_official_approved` false. Statistical studies and the research campaign remain out of scope.

The execution API binds requests to frozen revisions. [Sandbox policy](../../infra/security/sandbox-policy.md) keeps untrusted Python disabled pending launcher security review. `DisabledLauncher` returns `BLOCKED` with `SANDBOX_DISABLED` and no runtime measurement. Neither API nor worker mounts the Docker socket.
