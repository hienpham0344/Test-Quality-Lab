# Datasets & CSV Input (UC-05 / SRS §3.5)

CSV upload, server preview, column mapping, server import, row selection snapshots, reference links and revision history.
Contract: `docs/api/contracts/datasets.md`.

## Upload flow (FR-CSV-001..004, 006)

The browser does **not** parse CSV. The same file bytes go to the server twice:

1. **Upload** (`CsvUploadCard.jsx`, `data-tour="datasets-upload"`): pick or drop a file, paste text, or use the
   example CSV (example only, not an official benchmark). Delimiter is "Detect automatically", comma or semicolon.
   The file is sent with `POST /projects/{id}/datasets/preview` (`Content-Type: text/csv`).
2. **Preview** (`HeaderPreviewCard.jsx`, `data-tour="datasets-preview"`): headers, detected delimiter, total row count and
   up to 20 sample rows with their physical `row_number`, exactly as the server returned them.
3. **Mapping** (`ColumnMappingCard.jsx`, `data-tour="datasets-mapping"`): canonical field → CSV header selects with
   alias auto-detection (`column-mapping.js`). `function_name` is required.
4. **Import** (`DatasetImportCard.jsx`): `POST /projects/{id}/datasets/import?mapping=<json>&delimiter=<from preview>` with the
   same file. The server saves revision 1; per-row `valid` / `invalid` / `preview_only` statuses and reasons are shown in
   `DatasetResultsView.jsx`.

`use-csv-import.js` holds the flow state (file, delimiter, preview, mapping, import) and cancels stale previews.

## Errors (`dataset-errors.js`)

Mapped by status + code, never by message text:

| Status / code | UI |
|---|---|
| 401 | `onExpire(session)` |
| 404 | project/dataset not found or no access |
| 413 `CSV_SCHEMA` | file over 20 MiB (NFR-SEC-004) |
| 415 `CSV_SCHEMA` | only raw CSV accepted |
| 422 `CSV_SCHEMA` | server message; `fields` shown beside the input: `file`, `headers`, `rows`, `rows.<line>` under the upload input (as "Line N"), `delimiter` under the delimiter select, `mapping.<field>` under that mapping select (`aria-invalid` + `aria-describedby`), `mapping` above the mapping list |
| 422 `CSV_ROW_INVALID` | selection error message |

## Dataset view (`DatasetResultsView.jsx`)

- Row statuses, reasons, filters, search and selection of valid rows (`POST .../selection`).
- **Reference link** (`ReferenceSourceForm.jsx`): a select of the project's Python sources (`GET /projects/{id}/sources`)
  labelled with the filename saved in this browser at upload time (the API has no source name; otherwise "Source <id prefix>")
  and the latest revision, plus a revision select. The request still sends the UUID: `{source_id, revision}`. Loading, empty,
  error (with retry) and 404 states.
- **Revision history**: "View revision" select calls `GET .../versions/{revision}` and shows that immutable snapshot read-only
  (selection and reference link disabled) until the latest revision is chosen again.
- `data-tour="datasets-list"` marks the saved datasets list.

## Execution policy

FR-CSV-005 (running embedded code) stays **disabled** until the sandbox security review passes. Embedded `python_source` is only
checked statically; runtime status is `N/A`. This is stated on the `python_source` mapping field, in the import step and in the
dataset view.
