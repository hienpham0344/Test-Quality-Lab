# Evaluations (UC-10, SRS v1.2 §3.10 & Appendix D, FR-EVL-001..007, NFR-REP-001)

Project page at `/projects/:projectId/evaluations` (nav entry "Evaluations" in the current-project menu).
It shows the persisted quality metrics of every generation run of the project across all **10 official SRS v1.2 Appendix D metrics**:
`structural_validity`, `syntax_validity`, `pytest_collection`, `runtime_pass_rate`, `line_coverage` (Statement coverage),
`branch_coverage`, `mutation_score`, `assertion_quality`, `execution_duration` (`s`), and `generation_success_rate` (supporting `generation_success` alias).

## What the page shows
- **Sandbox notice**: runtime metrics (`pytest_collection`, `runtime_pass_rate`, `line_coverage`, `branch_coverage`, `mutation_score`, `execution_duration`) require running generated tests and remain `N/A` while untrusted Python execution is disabled pending sandbox security review.
- **Legend** (`data-tour="evaluations-legend"`): measured value, measured zero (`0.0%` / `0.00 s`), `N/A`, `FAILED`, `TIMEOUT`.
- **Summary** (`data-tour="evaluations-summary"`): run counts and the metric-state counts of the runs on the current page.
- **Runs table** (`data-tour="evaluations-table"`), 10 runs per page: eligibility (FR-EVL-001) and all 10 Appendix D metric badges.
- **Details** of one run: full 10-metric provenance table (state, reason, numerator/denominator, tool name and version, evaluator version, formula), reused Carbon Dark coverage/mutation/assertion cards, and oracle provenance (`N/A` when no execution is linked).
- **Human assertion review** (FR-EVL-007) lets reviewers select `EFFECTIVE`, `WEAK`, `TRIVIAL`, `INCORRECT` or `N/A` and add up to 4,000 characters of notes. Save stays disabled until existing reviews load. **Retry loading reviews** preserves edited fields.
  Save sends `PUT …/assertion-reviews`, then `POST …/evaluate`. The summary, table and details share the result. If evaluation fails, **Retry evaluation** repeats only the POST in its original run or execution scope, even after switching runs and returning on this page.
  The score is the percentage of non-`N/A` reviews marked `EFFECTIVE`. It stays `N/A` without eligible reviews and reads `0.0%` when none of the eligible reviews is effective. Review uses static evidence and works under `SANDBOX_DISABLED`.
- **Generation success rate by snapshot** (FR-EVL-005): computes the snapshot-level metric on demand.

Tests: `frontend/tests/evaluations/`.
