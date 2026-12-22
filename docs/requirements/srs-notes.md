# LLM Test Quality Lab and SRS v1.2

The external SRS v1.2 (28 October 2026) is the source of truth. The [traceability matrix](traceability.md) maps the implemented application, automated checks and outstanding pilot requirements to the specification. The [acceptance criteria](../testing/acceptance-criteria.md) describe the remaining approval gates.

The application supports owner-scoped projects, Python and CSV ingestion, provider configuration, versioned prompts, immutable experiment snapshots, queued generation (including `FR-EXP-004`), static validation, evaluation and reporting. Input limits are 1 MiB per Python file, 500 valid functions, 20 MiB and 10,000 rows per CSV, and 1,000 planned runs per experiment.

- Under `TBD-04`, official `L1`–`L5` templates, examples and the research output schema remain unbundled and `UNAPPROVED`. A project can approve `USER_CUSTOM` versions with a validated `output_schema` and `schema_version`. This verifies the application workflow only. Official campaign acceptance remains pending.
- Untrusted execution stays disabled until the sandbox security review passes. `SANDBOX_DISABLED` yields `BLOCKED` and unavailable runtime metrics remain `N/A`. Numeric zero, `FAILED` and `TIMEOUT` retain distinct meanings.
- The research repository, notebooks, statistical analysis and official campaign are outside the application scope.
