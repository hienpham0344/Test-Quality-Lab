# AI Provider Configuration & Adapters (`FR-AIC-001`–`005`)

Owner-scoped endpoints under `/api/v1/projects/{project_id}/ai-configs` store encrypted LLM provider credentials and default generation parameters. Raw API keys are encrypted at rest with AES-256-GCM (`CredentialVault`, envelope `v1:<key_id>:<nonce>:<ciphertext>`, AAD bound to `"{project_id}:{provider}"`) with strict envelope validation and row-locked database mutations, and are never returned in API responses, logs, audit rows, backups, or error messages (`NFR-SEC-003`, `BR-12`).

## Supported Providers (`GET /api/v1/projects/{project_id}/ai-configs/providers`)

Returns `200 OK` with supported pilot provider descriptors (`FR-AIC-001`):
- `groq` — OpenAI-compatible chat completions (`Authorization: Bearer ...`, HTTPS)
- `gemini` — Google Gemini `generateContent` (`x-goog-api-key` HTTP header only; never URL query string)
- `openrouter` — OpenRouter chat completions (`Authorization: Bearer ...`, `HTTP-Referer`, `X-Title`, HTTPS)

## List Configured Credentials (`GET /api/v1/projects/{project_id}/ai-configs`)

Returns `200 OK` array of masked configurations for an owned project (`404 NOT_FOUND` if project does not exist or belongs to another user):
- `id`, `project_id`, `provider`, `default_model`
- `key_id` (active KEK identifier when encrypted), `key_hint` (`"••••••••"` or `"••••••••" + last4`), `needs_rotation` (`bool`)
- `default_params` (`FR-AIC-003`): `{temperature, max_tokens, top_p, seed, timeout_seconds}`
- `created_at`, `updated_at`

## Save or Update Credential (`PUT /api/v1/projects/{project_id}/ai-configs/{provider}`)

Accepts `{api_key, default_model, default_params?}`, row-locks any existing `(project_id, provider)` credential row to serialize concurrent updates/rotations, validates `provider` (`422 PROVIDER_UNSUPPORTED`), model identifier and parameter ranges (`422 INPUT_INVALID`), encrypts `api_key` (`503 SERVICE_UNAVAILABLE` if `CREDENTIAL_ENCRYPTION_KEYS` is not configured), records `AuditEvent("ai_credential.saved")`, and returns `ProviderCredentialOutput`.

## Rotate Encryption Envelope (`POST /api/v1/projects/{project_id}/ai-configs/{provider}/rotate-encryption`)

Row-locks and re-wraps an existing credential from a legacy KEK in `CREDENTIAL_ENCRYPTION_KEYS` to the active primary KEK (`AuditEvent("ai_credential.rotated")`).

## Delete Credential (`DELETE /api/v1/projects/{project_id}/ai-configs/{provider}`)

Row-locks and hard-deletes the stored credential (`204 No Content`) so subsequent requests cannot use it, recording `AuditEvent("ai_credential.deleted")`.

## Quota & Error Classification Integration (`FR-AIC-004`)

Upstream provider errors during `generation.execute_job` are classified across `PROVIDER_AUTH_FAILED` (`401`/`403`), `PROVIDER_QUOTA_EXHAUSTED` (`402` or quota/billing `429`), `PROVIDER_RATE_LIMITED` (`429` honoring both delta-seconds and HTTP-date `Retry-After`), `PROVIDER_UNAVAILABLE` (`5xx`/network), `PROVIDER_BAD_REQUEST` (`4xx`), `PROVIDER_TIMEOUT`, and `UNKNOWN_PROVIDER_ERROR`. Quota or rate-limit exhaustion transitions unsent runs and the job to **`PAUSED`** under a cross-job `(owner_id, provider, model)` `ProviderCooldown` (see [`generation.md`](generation.md)).
