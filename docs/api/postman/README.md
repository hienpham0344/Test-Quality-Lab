# LLM Test Quality Lab API in Postman

Import `test-quality-lab.postman_collection.json` (Collection v2.1) and `local.postman_environment.json`. Select **LLM Test Quality Lab - local** and start the [local stack](../../development/setup.md). The collection contains 94 requests in 12 folders. Choose the requests for your scenario. Some sign out, cancel jobs, delete data or intentionally produce an error.

## Set up a local project

1. Set private local values for `password` and `newPassword` before using **auth**. Register, retrieve the verification link through the Mailpit request, verify and sign in. Successful login sets `accessToken` and `refreshToken`. Protected requests inherit Bearer authentication. Sign in again after logout or password reset. Registration is limited to five requests per minute per IP.
2. In **projects**, send `POST /projects` to set `project_id`. The remaining requests cover listing, reading, editing, revision history and error responses.
3. In **sources**, send either `POST /sources` example. Paste uses JSON and upload sends raw UTF-8 Python with `Content-Type: text/x-python` and `X-Filename: add.py`. Each creates a source and updates `source_id` and `source_revision`. Running both leaves the second selected. List sources, list revisions and get the selected revision with `GET /sources/{{source_id}}/versions/{{source_revision}}`.
4. Run **datasets** in order. The example row refers to `add` and has no embedded code. It becomes selectable after linking the source.

| Request under `/projects/{{project_id}}/datasets` | Result |
|---|---|
| `POST /preview` | Upload raw CSV bytes, inspect headers and physical line 2 without saving. |
| `POST /import?mapping=…` | Resend the same bytes. Map `task_id`, `function_name`, `input_data` and `expected_output` to `task`, `target`, `args` and `expected`. Store `dataset_id` and `dataset_revision`. |
| `POST /{{dataset_id}}/reference` | Link the owned Python revision and revalidate the `preview_only` row. |
| `POST /{{dataset_id}}/selection` | Select `row_numbers: [2]`. Both reference and selection save a new revision and update `dataset_revision`. |
| `GET` on the collection, `GET /{{dataset_id}}` and `GET /{{dataset_id}}/versions/{{dataset_revision}}` | List datasets, read the current dataset and check the selected immutable revision. |

See the [source](../contracts/sources.md) and [dataset](../contracts/datasets.md) contracts for limits and error codes.

## Remaining folders

| Folder | Requests and prerequisites |
|---|---|
| `ai-configs` | Provider catalog, configuration, masked listing, rotation and deletion. Configure `provider_api_key_placeholder` locally before upsert. Restore the provider after deletion if a snapshot needs it. |
| `prompts` | List, version, approve and render project-scoped `USER_CUSTOM` examples, check readiness and finalize a bundle. Official templates remain unbundled under `TBD-04`. |
| `experiments` | Validate, create, list and edit drafts. The example uses row 2 and the stored source and dataset revisions. Creation sets `experiment_id` and freezing sets `snapshot_id`. List and read snapshots. |
| `generation` | Inspect the dashboard, start a job, inspect artifacts and cancel an active job. A live start can contact the configured provider. |
| `executions` | Trigger, list, read and cancel executions. Untrusted execution stays blocked by `SANDBOX_DISABLED`. |
| `evaluations` | Evaluate a run, check rejected client evidence, review assertions and compute generation success. |
| `reports` | Summary, progress with optional `snapshot_id` and `experiment_id`, history, strategy summary and results. Successful CSV checks need matching rows. The collection checks 137 `results.csv` columns, nine fields per metric in `strategy-comparison.csv`, and `422 INPUT_INVALID` for empty exports. Run deletion is destructive and rejects non-terminal states with `409 RUN_INVALID_STATE`. |
| `audit` | Read audit events, check integrity, clean up orphaned artifacts and export or restore backups. |

Keep passwords, tokens and provider keys out of shared files. Clear local values and captured responses before exporting a collection or environment.
