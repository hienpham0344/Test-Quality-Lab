# LLM Test Quality Lab — User Guide

This guide walks through every page of the Carbon Dark workbench (`SRS v1.2`). It explains the 4-group project navigation, Python and CSV input workflows (including independent `CSV_ONLY` mode), prompt protocol requirements (`TBD-04`), how to interpret oracle provenance (`reference-observed` vs `DATASET_UNVERIFIED`) and all 10 `Phụ lục D` metrics (`0.0` vs `N/A` vs `FAILED` vs `TIMEOUT`), and how to troubleshoot common CSV errors.

For API contracts, release gates, and bug triage procedures, see [`operations/user-guide-and-release-checks.md`](operations/user-guide-and-release-checks.md).

> **Help inside the app.** Press **Guide** in the top header of any page for an interactive keyboard-accessible guided tour (`Esc` closes, arrow keys / `Enter` step through). Open **Help (?)** to replay a tour, view the workflow checklist, or **Reset tours**. Inline **?** hints explain terms such as *freeze*, *branch coverage*, *mutation score*, and *N/A vs 0.0*.

---

## Recommended Workflow & 4-Group Project Navigation

Once you open a project, the left sidebar groups every workbench screen under **Current project** in execution order:

1. **Inputs**
   - **Python Source** (`/projects/:id/sources/new`): Paste or upload `.py` code (`<= 1 MiB`, up to `500` pure functions) — optional if you run a `CSV_ONLY` experiment with embedded Python solutions.
   - **Datasets** (`/projects/:id/datasets`): Preview, map, validate, and select CSV rows (`<= 20 MiB`, up to `10,000` rows).
2. **Configuration**
   - **AI Configuration** (`/projects/:id/ai-config`): Save encrypted API keys and defaults for `groq`, `gemini`, or `openrouter`.
   - **Prompts** (`/projects/:id/prompts`): Author and approve `USER_CUSTOM` `L1`–`L5` prompt versions with a validated JSON `output_schema` (`pytest-module/v1`).
   - **Experiments** (`/projects/:id/experiments`, `/experiments/new`): Choose `PYTHON`, `CSV_WITH_REFERENCE`, or `CSV_ONLY` mode, preview the planned matrix (`<= 1,000` runs), and **Freeze Snapshot**.
3. **Pipeline**
   - **Generation** (`/projects/:id/generation`, `/generation/runs/:runId`): Dispatch queued LLM calls, monitor `PAUSED` quota cooldowns or cancel active jobs, and inspect redacted rendered prompts, dispatch attempts, raw responses, and parsed pytest modules.
   - **Executions** (`/projects/:id/executions`): Inspect sandbox policy and oracle provenance (live untrusted execution is currently **disabled** pending security review, so runs record `BLOCKED` / `SANDBOX_DISABLED`).
4. **Evaluation & Reports**
   - **Evaluations** (`/projects/:id/evaluations`): Evaluate all 10 `Phụ lục D` metrics and submit human assertion rubric reviews.
   - **Results** (`/projects/:id/results`): Filter run history, compare `L1`–`L5` strategies under matched conditions, download formula-safe CSVs, or delete runs (`UC-13`).

Workspace-wide **Audit Log** (`/audit`) is accessible from the main navigation to review your account's actions and verify project SHA-256 integrity.

---

## Key Concepts & Honest Measurement Rules

| Term | Meaning in Test Quality Lab |
|---|---|
| **`L1`–`L5` & `TBD-04`** | Five prompt strategy slots (`L1`–`L5`). Because official SRS v1.2 `L1`–`L5` templates are not yet approved (`TBD-04`), no official templates ship with the app (`tbd04_official_approved: false`). Every prompt you write is labeled `USER_CUSTOM` and must declare a valid JSON `output_schema` (`pytest-module/v1`) before approval. |
| **Input modes (`PYTHON`, `CSV_WITH_REFERENCE`, `CSV_ONLY`)** | **`PYTHON`** tests functions from a saved `.py` source. **`CSV_WITH_REFERENCE`** pairs a `.py` source with selected CSV rows. **`CSV_ONLY`** (`source_id: null`) runs directly from selected CSV rows that contain valid embedded `python_source` code—no separate `.py` upload needed. |
| **Freeze / Snapshot (`BR-03`)** | Freezing locks code, CSV rows, mapping, models, parameters, and prompt versions into an immutable SHA-256 snapshot (`1..1,000` planned runs). Later edits to project metadata, sources, datasets, or prompts never alter frozen snapshots. |
| **`0.0` vs `N/A` vs `FAILED` vs `TIMEOUT` (`BR-11`)** | **`0.0` (`0.0%`)** is a real `MEASURED` numeric zero (e.g., `0` killed mutants out of `5` viable mutants, or `0` meaningful assertions among reviewed assertions). **`N/A`** means ineligible or not yet measurable (e.g., `0` denominator, `0` reviewed assertions, or `SANDBOX_DISABLED`). **`FAILED`** means the parser/runner/hash check failed. **`TIMEOUT`** means the time limit expired. They are never treated as interchangeable. |
| **`REFERENCE_OBSERVED` vs Ground Truth (`BR-08`)** | When expected outputs come from running the reference Python program (`REFERENCE_OBSERVED`), they represent **observed behavior of the submitted program** for regression checking—**not** independent ground truth (a bug in the reference function will appear in its observed output). Likewise, CSV expected values without reference verification are labeled `DATASET_UNVERIFIED` (`is_ground_truth: false`), and conflicting rows are `QUARANTINED` (`BR-15`). |
| **Sandbox Gate (`SANDBOX_DISABLED`)** | Untrusted Python execution is **disabled** until an external sandbox launcher passes security review. Triggered executions end as **`BLOCKED`** (`SANDBOX_DISABLED`) without running code, and runtime/runner-collection metrics (`Pytest Collection`, `Runtime Pass Rate`, `Statement Coverage`, `Branch Coverage`, `Mutation Score`, `Execution Duration`, `Generation Success Rate`) honestly display **`N/A`**. |

---

## Page-by-Page Guide

### Signing In (`/login`, `/signup`, `/verify-email`, `/forgot-password`, `/reset-password`)
- Register with a valid email and a password of **12–1024 characters**, then open the verification link (valid for **24 hours**; use Mailpit at `http://localhost:8025` locally).
- Access tokens expire after **1 hour**. The browser keeps the rotating refresh token in memory only for security. Its **1 day** TTL allows automatic refresh while the tab stays open. A full browser reload or closing the tab clears it and requires signing in again.
- **Forgot password** sends a **30-minute** single-use reset link and revokes older sessions upon reset.

### Overview (`/workspace`) & Projects (`/projects`, `/projects/:id`)
- Create a project (`Alt + N`, name **1–120 Unicode characters**), search/sort/switch between card and table views, edit project metadata (with unsaved-change protection), and inspect append-only **History** revisions and **Experiments** summaries.

### Python Source (`/projects/:id/sources/new`)
- Upload a `.py` file (`origin: FILE`) or paste UTF-8 code (`origin: PASTE`), up to **`1 MiB`** and **`500` top-level synchronous `def` functions**.
- **Validate and save** checks syntax (`SOURCE_SYNTAX`) and static safety (`SOURCE_UNSUPPORTED` — pure functions and allowlisted stdlib `math`, `cmath`, `decimal`, `fractions`, `itertools`, `statistics` only; no I/O, network, concurrency, or randomness), displays each function's AST **`signature`**, and records a SHA-256 fingerprint.
- Open any saved source to inspect historical revisions or click **Save new revision** to append an updated immutable version without affecting frozen experiments.

### Datasets (`/projects/:id/datasets`) & CSV Troubleshooting
1. Upload a UTF-8 (or UTF-8 BOM) `.csv` file up to **`20 MiB`** and **`10,000` data rows** (`,` or `;` delimiter).
2. Map your CSV headers to canonical fields (`function_name` is required; `python_source`, `expected_output`, `input_data`, `task_id`, `description`, `task_title`, `difficulty` are optional). **Each mapped canonical target must use a distinct CSV column**—duplicate target column mappings are blocked with field errors.
3. Inspect line-by-line validation results (`original_sha256` and `schema_version` are recorded), select valid rows, and optionally link an owned Python source revision for rows that do not embed `python_source`.

| CSV Example | Why It Happens & How to Resolve |
|---|---|
| `task_id=P01; func_name=square; python_solution="def square(x): return x*x"` | **Valid**: Target function `square` is present in embedded code and passes static AST checks; selectable for `CSV_ONLY` or `CSV_WITH_REFERENCE`. |
| `task_id=P02; func_name=; python_solution="def f(x): return x"` | **Invalid row (`Missing function_name`)**: Fill in the mapped `func_name` cell on the reported physical `row_number` or leave the row unselected. |
| `task_id=P03; func_name=f; python_solution="def f(:"` | **Invalid row (`Syntax error`)**: Embedded Python has invalid syntax; fix the cell's Python definition and re-import. |
| `task_id=P04; func_name=f; python_solution=` (no linked `.py`) | **`preview_only` (`runtime_status: N/A`)**: Row has no code. Link an owned `.py` source containing `def f(...)` via **Reference source** before selecting it. |
| Two fields mapped to the same CSV header, or file `> 20 MiB` | **`422 INPUT_INVALID` / `413 CSV_SCHEMA`**: Map each field to its own column and keep UTF-8 CSV uploads within `20 MiB` and `10,000` rows. |

### AI Configuration (`/projects/:id/ai-config`) & Prompts (`/projects/:id/prompts`)
- **AI Configuration**: Save encrypted API keys (`AES-256-GCM`) and default parameters (`temperature`, `max_tokens`, `top_p`, `seed`, `timeout_seconds`) for `groq`, `gemini`, and `openrouter`, rotate encryption keys, or delete stored credentials.
- **Prompts**: Create `USER_CUSTOM` versions for `L1`–`L5` using only allowed placeholders (`{function_name}`, `{function_signature}`, `{function_code}`, `{module_code}`, `{csv_cases}`, `{docstring}`) and a valid JSON `output_schema` (`pytest-module/v1`). Raw API keys/secrets inside templates are rejected before saving (`PROMPT_SECRET_DETECTED`). Approve single versions or use **Finalize prompt bundle** to approve `L1`–`L5` together.

### Experiment Setup (`/projects/:id/experiments/new`) & Generation (`/projects/:id/generation`)
- **Experiment Setup**: Choose **`PYTHON`**, **`CSV_WITH_REFERENCE`**, or **`CSV_ONLY`** (`source_id: null`), pick up to `500` target functions (matching any selected CSV rows), choose models, `L1`–`L5` strategies, and repeats (`<= 1,000` planned runs), inspect the 2D matrix preview, validate readiness, and **Freeze Snapshot**.
- **Generation & Run Artifacts**: Start generation idempotently, monitor `RUNNING`, `PAUSED` (automatic provider quota/rate-limit cooldown showing the first affected run), `CANCELLING`, `COMPLETED`, `FAILED`, and `TIMEOUT` states. Note that only runs passing schema parse, Python syntax, test structure, and target linkage reach `COMPLETED`; invalid outputs end `FAILED` (`ARTIFACT_INVALID`). Open **Artifacts** for any run to inspect the **Redacted rendered prompt**, **Dispatch attempts**, **Generated test**, **Raw model response**, and validation stages (`Executable` / `Pytest collection` show *Not verified — sandbox disabled*).

### Executions (`/projects/:id/executions`), Evaluations (`/projects/:id/evaluations`) & Results (`/projects/:id/results`)
- **Executions**: Shows `BLOCKED` (`SANDBOX_DISABLED`) while untrusted execution is locked, along with frozen snapshot hashes, safe `1 MiB` log streams, and oracle provenance (`DATASET_UNVERIFIED` / `UNAVAILABLE`). Test case modals show `"Not recorded"` rather than guessing unexecuted outputs or coverage lines (while preserving explicit JSON `null`).
- **Evaluations**: Evaluates and displays all **10 `Phụ lục D` metrics** (`Structural Validity`, `Syntax Validity`, `Pytest Collection`, `Runtime Pass Rate`, `Statement Coverage`, `Branch Coverage`, `Mutation Score`, `Assertion Quality`, `Execution Duration`, and snapshot `Generation Success Rate`) with tool/formula provenance and human **Assertion Rubric** review controls (`EFFECTIVE`, `WEAK`, `TRIVIAL`, `INCORRECT`, `N/A`). Note that `Assertion Quality` remains `N/A` until assertions exist and are reviewed.
- **Results**: Filter-scoped KPI cards match your active history filters (including `search`). **Strategy comparison** pools only runs with identical target code, model, dataset selection, parameters, `schema_version`, `prompt_version`, and tool versions (`COMPARABLE` vs `INCOMPARABLE` vs `INSUFFICIENT_EVIDENCE`) and never declares a winner. **Export** downloads formula-safe CSVs (`results.csv` with 137 columns and `strategy-comparison.csv`). History export is disabled while the search settles or when you see `0 matching runs`. Clear filters to export matching data. **Delete** (`UC-13`) refuses active runs and atomically removes the run, linked executions, metrics, assertion reviews, and queued on-disk artifacts.
