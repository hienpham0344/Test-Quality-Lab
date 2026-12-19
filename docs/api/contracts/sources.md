# Python Source Ingestion, Static AST Policy & Versioning API (`FR-PYS-001`–`004`, `UC-04`)

Base URL: `/api/v1/projects/{project_id}/sources` · SRS v1.2: `FR-PYS-001`..`004`, `NFR-SEC-004`, `BR-03`, `BR-09`, `BR-16`, Bảng 3-A, §3.15.

All endpoints require `Authorization: Bearer <access_token>` and an owned project (`404 NOT_FOUND` if the project or source is missing or owned by another user). Uploaded Python code is **never executed** by any backend route.

## Input Limits & Static AST Policy

- **Payload size (`NFR-SEC-004`)**: Strict UTF-8 up to **`1 MiB`** (`1,048,576` bytes; `413 INPUT_INVALID` / `SOURCE_SYNTAX` if exceeded). Empty or whitespace-only payloads are rejected (`422`).
- **Origin tracking (`FR-PYS-001`, `FR-PYS-004`)**:
  - `application/json` body `{"code": "..."}` -> `origin = "PASTE"`.
  - Raw UTF-8 file bytes (`Content-Type: text/x-python` or `application/octet-stream` with an `X-Filename: add.py` header) -> `origin = "FILE"` (non-`.py` filenames are rejected with `422 INPUT_INVALID`).
- **Syntax & compilation check (`FR-PYS-002`)**: Parses via `ast.parse()` and `compile(tree, "<source>", "exec")` without executing bytecode. Syntax failures return structured `422 SOURCE_SYNTAX` with line/column diagnostics in `detail.fields`.
- **Function discovery & `500`-function ceiling (`FR-PYS-002`, `NFR-SEC-004`)**:
  - Discovers top-level synchronous `def` functions (`1..500` valid functions per source; `> 500` functions or duplicate top-level function names are rejected with `422 INPUT_INVALID`).
  - Every discovered function returns `{name, lineno, end_lineno, signature}` where `signature` is the human-readable AST parameter signature (e.g., `"def clamp(x: int, lo: int = 0, hi: int = 10) -> int"`).
- **Fail-closed static safety policy (`FR-PYS-003`, `BR-09`, `BR-16`)**:
  - Allowlisted standard-library imports only: `math`, `cmath`, `decimal`, `fractions`, `itertools`, `statistics`.
  - Rejects (`422 SOURCE_UNSUPPORTED`) non-allowlisted imports, module-level/class-body executable side effects, decorators, `async def`, `yield` / `yield from`, `global` / `nonlocal`, I/O (`print`, `input`, `open`), dynamic evaluation (`eval`, `exec`, `compile`, `__import__`), process/network/concurrency modules (`os`, `sys`, `subprocess`, `socket`, `httpx`, `threading`, `multiprocessing`, `asyncio`), nondeterministic calls (`random`, `time`, `datetime`, `uuid`), and dunder/unsafe attribute access across module, function, default-argument, and comprehension AST nodes.

## Immutability & Versioning (`FR-PYS-004`, `BR-03`)

- `SourceVersion` rows are strictly append-only (`before_update` ORM immutability guard) and store `revision`, `sha256` (UTF-8 byte digest), `byte_size`, `origin` (`PASTE` | `FILE`), `code`, and `created_at`.
- Submitting identical UTF-8 bytes to `POST /sources/{source_id}/versions` is idempotent and returns the current revision without duplicating storage. Submitting modified valid code allocates `revision + 1` while keeping all prior revisions and frozen experiment snapshots intact.

## Endpoints

- `POST /api/v1/projects/{project_id}/sources` (`201 Created`) — Validates Python payload, creates `Source` + `SourceVersion(revision=1)`, and returns source metadata, `origin`, `sha256`, and discovered `functions` (with `signature`).
- `GET /api/v1/projects/{project_id}/sources` (`200 OK`) — Lists source metadata (`id`, `project_id`, `current_revision`, `created_at`, `updated_at`). Use the version endpoints for hashes, origin, code and discovered functions.
- `POST /api/v1/projects/{project_id}/sources/{source_id}/versions` (`200 OK` / `201 Created`) — Appends a new immutable `SourceVersion` (or returns current revision if UTF-8 bytes are unchanged).
- `GET /api/v1/projects/{project_id}/sources/{source_id}/versions` (`200 OK`) — Lists immutable revision metadata (`revision`, `sha256`, `byte_size`, `origin`, `created_at`) newest-first.
- `GET /api/v1/projects/{project_id}/sources/{source_id}/versions/{revision}` (`200 OK`) — Returns full `code`, `origin`, `sha256`, and AST `functions` (including `signature`) for a specific historical revision.
