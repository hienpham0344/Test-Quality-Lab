# Frontend verification

Run `npm run lint`, `npm test -- --run` and `npm run build` inside `frontend/`.
Vitest exercises the shared API client and UI with synthetic responses.
Browser scenarios live in `e2e_tests/browser/` at the repository root.

| SRS v1.2 | Frontend tests | Behavior |
| --- | --- | --- |
| NFR-USA-002 | `home/`, `auth/`, `experiments/`, `reports/` | Navigation, live health, native radios, keyboard tabs |
| FR-PYS-001 | `sources/` | Raw files, JSON editor input, binary sizes and batch retries |
| FR-CSV-003–006, FR-EXP-001–002 | `datasets/`, `experiments/` | CSV null provenance, missing values, preview and embedded row eligibility |
| FR-PRM-001–003, FR-EXP-003–004 | `prompts/`, `experiments/`, `generation/` | USER_CUSTOM validation, changed approvals, immutable snapshot and launch guard |
| FR-EXP-005–006, FR-RPT-001–003 | `generation/`, `executions/`, `reports/` | Ordinals, execution details, cancellation and filtered history |
| FR-EVL-001–004 | `executions/`, `evaluations/` | Verified evidence, incomplete cases, oracle scope and distinct metric states |
| FR-RPT-004–006 | `reports/` | Comparable samples, CSV guards and terminal deletion |
