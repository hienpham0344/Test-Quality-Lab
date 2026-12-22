# Prompts registry

`PromptsManagementPage` takes `session`, `onExpire`, and `onRefresh` and reads `projectId` from the workspace route. The integration point is `/projects/:projectId/prompts` under the authenticated workspace and its query provider.

The readiness banner lists approved strategies and those still awaiting approval. Select an L1–L5 slot to see its current version, approved version, and version history. Project owners can author templates, inspect version text and notes, approve individual drafts, and re-approve valid deprecated versions to switch the active version. The required user template allows up to 32,000 characters. The optional system template and notes allow up to 16,000 and 2,000 characters respectively. Official TBD-04 templates remain unapproved. Approval requires a USER_CUSTOM version with a valid schema version and an object schema. The form checks nonempty properties, unique declared required keys and nested schema positions before submission.

The renderer substitutes `{function_name}`, `{function_signature}`, `{function_code}`, `{module_code}`, `{csv_cases}`, and `{docstring}`. Double braces escape literal braces. Render preview uses the approved version and shows both rendered messages and their associated template and render digests. Use synthetic values for the requested context fields.

Finalize prompt bundle creates and approves one new version for each strategy in one API request. Each entry needs a user template, nonblank review notes, and explicit placeholder verification. Changing a template clears that entry's verification. A successful submission displays the bundle SHA-256 and refreshes readiness, the slots, and the selected history.

The registry and preview cover FR-PRM-001–003. Readiness and bundle finalization cover FR-PRM-004. The page's [focused tests](../../../tests/prompts/PromptsManagementPage.test.jsx) exercise these flows against the shared API client with synthetic responses.
