# Versioned Prompt Registry, Output Protocol Gate, Readiness & Bundle Finalization (`FR-PRM-001`–`003`)

Manages owner-scoped `L1`–`L5` prompt strategy versions, user-custom output protocol validation, approval states, bundle review finalization, and deterministic rendering under `/api/v1/projects/{project_id}/prompts` (`404 NOT_FOUND` if the project does not exist or belongs to another user).

> **Traceability Note**: SRS v1.2 defines three prompt functional requirements (`FR-PRM-001`, `FR-PRM-002`, `FR-PRM-003`). `GET /prompts/readiness` and `POST /prompts/bundles/finalize` are repository workflow helpers supporting `FR-PRM-001`–`FR-PRM-003` and do not introduce an extra SRS FR identifier.

## SRS `TBD-04` Policy, Prompt Origin & Output Schema Gate

- **Unapproved official templates (`TBD-04`, `BR-14`)**: Official `L1`–`L5` prompt wording, few-shot examples, and official research output schema remain unapproved in SRS v1.2 (`Phụ lục F`). On first access for a project, `PromptRegistryService.ensure_default_strategies(project_id)` seeds empty metadata slots for `L1`–`L5` with `current_version = 0`, `approved_version = null`, and `status = "UNAPPROVED"`. Zero official template text is bundled or pre-approved anywhere.
- **`origin` & `tbd04_official_approved`**:
  - Every user-authored `PromptVersion` is stamped with `origin = "USER_CUSTOM"` and exposes `tbd04_official_approved: false` on version and readiness payloads.
  - Legacy pre-v1.2 prompt versions lacking an output schema were migrated to `origin = "LEGACY_UNKNOWN"` and `status = "UNAPPROVED"` by migration `20261218_0017` and cannot be approved (`ck_prompt_versions_approved_schema`).
- **Mandatory `output_schema` & `schema_version` (`FR-PRM-001`, `FR-PRM-003`)**:
  - Every `USER_CUSTOM` version stores a validated JSON Schema `output_schema` and `schema_version` (defaulting `pytest-module/v1` to the canonical validated JSON Schema when omitted on creation via `resolve_user_protocol`).
  - `require_consistent_protocol` enforces a valid, matching protocol (`protocol_key`) across `approve`, `bundles/finalize`, `experiments.freeze`, and `generation` dispatch so `L1`–`L5` runs remain structurally comparable (`FR-PRM-003`).
- **Pre-Save Secret Gate (`BR-12`)**:
  - `system_template` and `user_template` are scanned before database persistence; raw API keys or bearer secrets fail closed with `422 INPUT_INVALID` (`PROMPT_SECRET_DETECTED` field error) before any draft or bundle row is written. Reviewer `notes` / `review_notes` pass through `redact_secrets()` before storage.

## Endpoints

- `GET /api/v1/projects/{project_id}/prompts` — Lists `L1`–`L5` strategy summaries (`id`, `strategy`, `title`, `current_version`, `approved_version`, `status`, `tbd04_official_approved: false`, `updated_at`).
- `GET /api/v1/projects/{project_id}/prompts/readiness` — Returns `{project_id, all_approved, approved_strategies, missing_strategies, tbd04_official_approved: false}` across `L1`–`L5`.
- `POST /api/v1/projects/{project_id}/prompts/bundles/finalize` — Accepts `PromptBundleFinalizeInput` (`strategies` containing the exact set `L1`–`L5`, each with `system_template`, `user_template`, `schema_version` / `output_schema`, non-empty `review_notes`, and `placeholder_verified: true`). Rejects secrets (`PROMPT_SECRET_DETECTED`), validates placeholders and cross-strategy protocol consistency (`require_consistent_protocol`) before mutating state, row-locks templates, atomically creates and approves all 5 `USER_CUSTOM` versions in a single transaction (flushing deprecation of prior `APPROVED` versions so `uq_prompt_versions_approved` is always satisfied without mutating historical text or hashes), records `AuditEvent("prompt_bundle.finalized")`, and returns `{project_id, bundle_sha256, tbd04_official_approved: false, versions}`.
- `GET /api/v1/projects/{project_id}/prompts/{strategy}/versions` — Lists immutable `PromptVersion` history newest-first (`version`, `status`, `origin`, `schema_version`, `output_schema`, `sha256`, `tbd04_official_approved`).
- `POST /api/v1/projects/{project_id}/prompts/{strategy}/versions` — Row-locks the strategy template and registers a new immutable `UNAPPROVED` `USER_CUSTOM` version (`201 Created`). Rejects raw secrets (`PROMPT_SECRET_DETECTED`), validates `output_schema` + `schema_version`, validates placeholders against `ALLOWED_PROMPT_VARIABLES` (`function_name`, `function_signature`, `function_code`, `module_code`, `csv_cases`, `docstring`), blocks attribute/index format traversal (`422 INPUT_INVALID`), computes canonical `sha256`, and records `AuditEvent("prompt_version.created")`.
- `POST /api/v1/projects/{project_id}/prompts/{strategy}/versions/{version}/approve` — Row-locks the template, verifies `output_schema` + `schema_version` validity (`422` if missing/`LEGACY_UNKNOWN`), flushes deprecation (`DEPRECATED`) of any prior `APPROVED` version without mutating historical text or hashes, marks `version` as `APPROVED`, and records `AuditEvent("prompt_version.approved")`.
- `POST /api/v1/projects/{project_id}/prompts/{strategy}/render` — Renders the active `APPROVED` version deterministically (`template_sha256`, `rendered_sha256`, `rendered_system`, `rendered_user`). Blocks unapproved strategies with `409 PROMPT_NOT_APPROVED`.
