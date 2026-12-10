# Test Quality Lab — User guide

This guide walks a new user through every page of the workspace. It describes what each page is for, the controls that matter, and when to use them.
For API details, limits, release checks and bug triage, see [operations/user-guide-and-release-checks.md](operations/user-guide-and-release-checks.md).

Test Quality Lab asks AI models to write **pytest** tests for your Python code using five prompt strategies (**L1–L5**), and then helps you compare how good those tests are.

> **Help inside the app.** Press **Guide** at the top of any page for a short guided tour of that page. The **Help (?)** menu can replay the tour, open the workflow checklist, or **Reset tours** so every page shows its tour again. Small **?** buttons next to terms such as *freeze* or *mutation score* explain them in one or two sentences.

## The recommended workflow

Do these steps in this order for your first experiment. The **Getting started** checklist on the Overview page links to each one.

1. **Create a project**: a folder for one piece of Python code and everything you test with it.
2. **Add Python source**: paste or upload the code you want tests for.
3. **Configure an AI provider**: choose the AI service and model, and save its API key.
4. **Prepare prompts**: write and approve a prompt version for each strategy level you want to compare.
5. **Upload a dataset** (optional): a CSV of tasks and expected outputs.
6. **Create and freeze an experiment**: choose target functions, models and strategies, then freeze the setup.
7. **Run generation**: the AI writes one test file per run.
8. **Review artifacts**: read the generated test and the automatic checks for each run.
9. **View results and evaluations**: compare strategies, then export the results.

## Important ideas

| Term | Meaning |
|---|---|
| **L1–L5 strategies** | Five prompt strategies: L1 Zero-shot, L2 Few-shot, L3 Chain-of-thought, L4 Self-consistency, L5 Hybrid. A level can be used only after you approve a prompt version for it. |
| **Official templates (TBD-04)** | The official L1–L5 prompt texts are not approved yet. The app ships none. You write, review and approve your own versions per project. |
| **Freeze / snapshot** | Freezing locks an experiment's settings into a read-only snapshot. Every run then uses exactly the same configuration, so results stay comparable. A frozen snapshot cannot be edited; create a new experiment instead. |
| **Run** | One AI call: one model, one strategy, one target function, one repeat. Runs = functions × models × strategies × repeats (limit 1,000). |
| **Branch coverage** | The share of if/else paths in your code that the tests run. Needs test execution. |
| **Mutation score** | The share of small, deliberate bugs ("mutants") the tests catch. Needs test execution. |
| **0 vs N/A vs FAILED vs TIMEOUT** | A number, even 0, means the metric was measured. **N/A** means it does not apply or there is no data yet. **FAILED** means the measuring tool broke. **TIMEOUT** means it ran out of time. They are never the same as zero. |
| **Test execution** | Running AI-written code is risky, so execution is **disabled** until the sandbox passes a security review. Execution runs end as **BLOCKED**, and coverage and mutation score show **N/A**. |

## Signing in

Create an account with **Sign up**, confirm your email address with the link you receive, then **Sign in**. **Forgot password** sends a reset link. Sessions expire after a while; sign in again when asked.

On your first sign-in a short **Welcome** dialog offers a tour. **Take the tour** starts it; **Skip for now** turns off automatic tours (the **Guide** button still works).

## Overview (`/workspace`)

Your home page.

- **New project** (shortcut **Alt + N**) creates a project.
- **Getting started** lists the workflow above. Each step links into your most recent project and explains why it matters. **Hide steps** collapses it. **Key terms** explains the jargon.
- **Recent projects** shows the five projects you updated last.
- **Continue working** has shortcuts into the latest project: Python source, experiment setup and results.

## Projects (`/projects`)

- **New project** opens a short form: a name (required, up to 120 characters) and an optional description.
- The summary cards show totals across your projects.
- **Search**, **sort** and the **cards / table** switch help you find a project.
- Each project can be **opened** or **duplicated** (copies its name and description).

## Create project (`/projects/new`)

Pick a **quick template** or type a name and description. Leave **Go directly to Python source after creating** ticked to jump to the next step. **Create project** (Ctrl/⌘ + Enter) saves it.

## Project details (`/projects/:id`)

- **Project settings** edits the name and description. **Save changes** creates a new revision; **Reset** discards unsaved edits. Editing never changes experiments that were already frozen.
- **History** lists every revision, with date filters, so you can see what changed and when.
- **Project summary** shows how many sources and datasets exist and the latest experiment.
- The sidebar's **Current project** section lists every step for this project, top to bottom.

## Python source (`/projects/:id/sources/new`)

- **Drop or choose .py files**, or paste code into the editor (up to 1 MB per source).
- **Validate and save** checks the syntax, highlights the line of any error, lists the **detected functions** and stores a new version with a fingerprint (SHA-256).
- **Uploaded files** lists saved sources; open one to read it again.
- The code is only read, never run.

## AI provider configuration (`/projects/:id/ai-config`)

- Choose a **provider**, type the **model identifier**, and paste the **API key**.
- The key is **encrypted** on the server and never shown again; only a short hint is kept.
- **Generation parameters** (temperature, max tokens, top P, seed, timeout) are optional defaults. Lower temperature gives more predictable output.
- **Save configuration** checks the format but does **not** call the provider. Problems such as a wrong key, used-up quota, rate limit or timeout appear later as a clear error on the failed generation run (see *Run artifacts*).
- **Saved credentials**: **Rotate Encryption** re-encrypts a key with the newest server key; **Delete** removes it.
- If the page says the credential vault is unavailable, an administrator must configure the server's encryption keys.

## Prompts (`/projects/:id/prompts`)

- The note at the top reminds you that official L1–L5 templates are not approved yet (TBD-04). You write your own.
- **Readiness** shows which levels have an approved version. Experiments can only use approved levels.
- **Allowed placeholders** lists the only variables you may use, such as `{function_name}` and `{function_code}`.
- Select a level under **Strategies**, then **Create new version** with a system template and a user template.
- **Version history**: **Approve** the version experiments should use. To change a prompt, create and approve a new version; frozen experiments keep the version they started with.
- **Render preview** shows exactly what the AI will receive, using sample values.
- **Finalize prompt bundle** (optional) creates and approves a version for every level in one go.

## Datasets (`/projects/:id/datasets`)

Optional, but it lets results be compared with known answers.

1. **Upload** a CSV file or paste its text.
2. Check the **preview** of detected columns and first rows.
3. **Map columns**: tell the app which column holds the function name, input data and expected output. Problem rows are explained line by line.
4. Save. In the **datasets list**, open a dataset to review valid and invalid rows and choose which rows an experiment should use.

Code inside a CSV is never run. A missing reference gives **N/A**, not zero.

## Experiments (`/projects/:id/experiments`)

- **Set up experiment** opens the wizard.
- Filter by **status** and sort by creation time.
- Each row shows the models and strategies, and **run progress** (finished, failed). **Continue setup** resumes a draft; **View results** opens results for that experiment.

## Set up experiment (`/projects/:id/experiments/new`)

Three steps:

1. **Source**: pick a saved Python source and tick the **target functions**.
2. **Configure**: name the experiment, add one or more **models** (saved AI configurations appear as quick picks), choose the **L1–L5 strategies**, set **repeats**, and optionally a **dataset** and parameters. **Estimated runs** on the right shows the total; stay under 1,000.
3. **Review**: check the run matrix, then **Validate** (checks credentials and prompt approvals and links to fix them), **Save Draft**, and **Freeze Snapshot**.

After freezing you are taken to Generation.

## Generation (`/projects/:id/generation`)

- **Start generation**: choose a frozen snapshot and start it. Starting the same snapshot twice does not create duplicate runs.
- **Run progress** shows completed, failed or timed-out, and running runs. The page refreshes on its own; **Pause auto-refresh** while you read.
- **Generation jobs**: one job per start. A queued or running job can be **cancelled** with a short reason.
- **Generation runs**: every run with its model, strategy and status. Filter by status or group by strategy, and open **Artifacts** for a run.

## Run artifacts (`/projects/:id/generation/runs/:runId`)

- **Status** of the run.
- **Why it failed** (for failed runs): the error type, for example a provider key or quota problem, and when it happened.
- **Validation steps**: valid Python, test structure, correct target, test collection. *Executable* stays "Not verified" while execution is disabled. Only runs marked eligible could be executed later.
- **Response details**: safe metadata from the provider.
- **Generated test** and **Raw model response**, each with **Copy** and **Download**.

## Executions (`/projects/:id/executions`)

Test execution is **disabled** until the sandbox passes a security review. You can start an execution for a validated generated test, but it ends as **BLOCKED** and nothing is executed. When execution is enabled, this page will show pass/fail results, coverage, mutation details and safe logs per run, and let you cancel active runs.

## Results and reports (`/projects/:id/results`)

- **Progress**: planned runs compared with finished, failed and running runs.
- **Filters**: narrow by experiment, model, strategy, status or date.
- **History**: every run with its metrics; open a row for details.
- **Strategy comparison**: charts and a table per strategy. The app says when groups are **not comparable** (different code, different conditions, too few runs) instead of naming a winner.
- **Export**: download the results as CSV.
- Coverage and mutation score show **N/A** while execution is disabled.

## Evaluations (`/projects/:id/evaluations`)

Quality metrics for generated tests: validity, generation success, assertion quality and, once execution is enabled, coverage and mutation score. A summary, a legend explaining 0 / N/A / FAILED / TIMEOUT, and a per-run table that shows where each number came from (tool and version).

## Audit log (`/projects/:id/audit` or `/audit`)

A read-only record of important actions, such as creating or editing a project, with time and the item affected. Use the filters to narrow it down. Secrets are never recorded.

## Tips

- Work through the sidebar from top to bottom.
- If validation in the experiment wizard reports missing credentials or unapproved strategies, follow its links to AI configuration or Prompts.
- Replay a tour any time with **Guide**. To see every tour again, open **Help (?) → Reset tours**.
