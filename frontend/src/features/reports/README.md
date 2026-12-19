# Reports & Results Feature (UC-11, UC-13 / FR-RPT-001..006, FR-EVL-006, BR-11, SRS v1.2 Appendix D)

The Results & Reports page (`/projects/:projectId/results` and `/reports`) shows run progress, filter-scoped KPI summaries,
filtered run history across all **10 SRS v1.2 Appendix D metrics**, comparable L1–L5 strategy summaries, server CSV exports,
and run deletion. Every figure and CSV export comes exclusively from the server; the frontend never computes strategy comparison
pools, generates CSVs client-side, or ranks strategies.

## Guided-tour anchors
`data-tour="reports-filters"`, `"reports-progress"`, `"reports-history"`, `"reports-comparison"`, `"reports-export"`.

## Rules kept
- All 10 Appendix D metrics (`structural_validity`, `syntax_validity`, `pytest_collection`, `runtime_pass_rate`, `line_coverage`, `branch_coverage`, `mutation_score`, `assertion_quality`, `execution_duration` in `s`, `generation_success_rate`) render with visually unmistakable `0.0%` / `0.00 s` / `N/A` / `FAILED` / `TIMEOUT` Carbon Dark badges.
- Active history filter parameters are forwarded to `GET /reports/results` (`getProjectResults`) so KPI cards reflect the filtered scope (`M21`).
- `CSV_ONLY` runs (`source_id == null`) display cleanly without broken links or all-zero placeholder hashes.
- SRS TBD-04: neutral `L1`–`L5` labels only (no unapproved technique names).

Progress uses the selected experiment and snapshot. Search applies to history, summaries and
run export. Export waits for the matching row count and requires at least one result.
Inspection loads the execution referenced by the result. Cancellation targets that
execution or the generation job named by the action. Active runs cannot be deleted.

Comparison charts require at least two strategies with valid samples for the displayed
metric under the same comparable conditions. Function and metric selectors affect
the view. The server CSV supports scope, model, baseline and strategy filters.

See [the report tests](../../../tests/reports/).
