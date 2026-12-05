import { matchPath } from 'react-router-dom'
import { WORKFLOW, nextStepText } from './workflow'

// Tour registry. Each tour belongs to one or more route patterns and is shown once per `version`.
// Bump `version` when a tour changes enough that returning users should see it again.
//
// Step fields:
//   target   `data-tour` anchor name. Leave it out for a centered step (intro, summary).
//   title    short heading.
//   body     one to three plain-English sentences: what it is, why and when to use it.
//   fallback 'center' shows the step centered when the anchor is missing (for example a wizard
//            step that is not open yet). Without it, a step whose anchor is missing is skipped.
//   next     workflow step id (see workflow.js); the engine offers a "Go to …" button for the
//            step that follows it in the recommended order.

const METRIC_STATES = 'A number, even 0, means the metric was measured. N/A means it does not apply or there is no data yet (for example while test execution is disabled). FAILED means the measuring tool broke. TIMEOUT means it ran out of time. Never read N/A, FAILED or TIMEOUT as zero.'

function whatNext(workflowId) {
  return { title: 'What to do next', body: nextStepText(workflowId), next: workflowId }
}

function fullOrder() {
  return {
    title: 'What to do next',
    body: 'Recommended order for a first experiment: ' + WORKFLOW.map(({ title }, index) => `${index + 1}. ${title}`).join(' → ') + '. The Getting started checklist on the Overview page links to each step.',
  }
}

export const TOURS = [
  {
    id: 'workspace',
    version: 1,
    title: 'Overview',
    routes: ['/workspace'],
    steps: [
      { title: 'Welcome to your workspace', body: 'Test Quality Lab lets you ask AI models to write pytest tests for your Python code, using five prompt strategies (L1–L5), and then compare how good those tests are. This page is your starting point.' },
      { target: 'workspace-getting-started', title: 'Getting started checklist', body: 'Follow these steps in order for your first experiment. Each item links to the right page and says why it matters.' },
      { target: 'workspace-new-project', title: 'Create a project', body: 'Everything starts with a project. Use this button (or Alt + N) whenever you want to test a new piece of code.' },
      { target: 'workspace-recent', title: 'Recent projects', body: 'Your five most recently updated projects. Click one to open its details and its own menu of steps.' },
      { target: 'workspace-continue', title: 'Continue working', body: 'Shortcuts into the project you touched last: add source code, set up an experiment or open its results.' },
      { target: 'tour-help-button', title: 'Help is always here', body: 'Press Guide on any page to replay the tour for that page. The Help menu (?) can also reset all tours.' },
      fullOrder(),
    ],
  },
  {
    id: 'projects',
    version: 1,
    title: 'Projects',
    routes: ['/projects'],
    steps: [
      { title: 'Your projects', body: 'A project holds one piece of Python code and everything you test with it: source files, datasets, AI settings, prompts and experiments.' },
      { target: 'projects-create', title: 'New project', body: 'Create a project when you start testing new code. You only need a name; the description is optional.' },
      { target: 'projects-summary', title: 'At a glance', body: 'Totals across all your projects so you can see how much work is in progress.' },
      { target: 'projects-search', title: 'Find a project', body: 'Search by name or description, change the sort order, or switch between cards and a table.' },
      { target: 'projects-list', title: 'Open or duplicate', body: 'Open a project to work on it. Duplicate copies its name and description so you can start a similar project quickly.' },
      whatNext('project'),
    ],
  },
  {
    id: 'project-create',
    version: 1,
    title: 'Create project',
    routes: ['/projects/new'],
    steps: [
      { title: 'Create a project', body: 'Give the project a clear name so you can find it later. You can change the name and description at any time.' },
      { target: 'project-templates', title: 'Quick templates', body: 'Not sure what to write? A template fills in a name and description that you can edit.' },
      { target: 'project-settings', title: 'Name and description', body: 'The name is required (up to 120 characters). Use the description to note the code under test and your goal.' },
      { target: 'project-save', title: 'Create', body: 'Creates the project. Leave "Go directly to Python source" ticked to jump straight to the next step. Shortcut: Ctrl/⌘ + Enter.' },
      whatNext('project'),
    ],
  },
  {
    id: 'project-details',
    version: 1,
    title: 'Project details',
    routes: ['/projects/:projectId'],
    steps: [
      { title: 'Project details', body: 'This is the home page of one project. Edit its details here and use the sidebar to move through the testing steps.' },
      { target: 'project-tabs', title: 'Settings and history', body: 'Project settings edits the name and description. History lists every saved revision, so you can see what changed and when.' },
      { target: 'project-settings', title: 'Edit details', body: 'Change the name or description and press Save changes. Editing details never changes experiments that were already frozen.' },
      { target: 'project-history', title: 'Revision history', body: 'Each save creates a new revision. Filter by date to find a change.' },
      { target: 'project-summary', title: 'Project summary', body: 'How many sources and datasets the project has, and its latest experiment. Click a row to jump there.' },
      { target: 'nav-sources', title: 'Project steps in the sidebar', body: 'The sidebar lists every step for this project, from Python source to Results. Work through them from top to bottom.' },
      whatNext('project'),
    ],
  },
  {
    id: 'sources',
    version: 1,
    title: 'Python source',
    routes: ['/projects/:projectId/sources/new'],
    steps: [
      { title: 'Python source', body: 'Add the Python code you want tests for. The app only reads the code to check syntax and find functions. It never runs it.' },
      { target: 'sources-upload', title: 'Upload files', body: 'Drop or choose one or more .py files. Each file is checked separately before it is saved.' },
      { target: 'sources-editor', title: 'Or paste code', body: 'Paste code directly into the editor. If there is a syntax error, the line is highlighted. Files can be up to 1 MB.' },
      { target: 'sources-save', title: 'Validate and save', body: 'Checks the syntax, lists the functions found and saves a new version. Experiments can only target functions found here.' },
      { target: 'sources-files', title: 'Uploaded files', body: 'Every saved source. Open one to read it again; saving the same file name again creates a new revision.' },
      whatNext('source'),
    ],
  },
  {
    id: 'ai-config',
    version: 1,
    title: 'AI provider configuration',
    routes: ['/projects/:projectId/ai-config'],
    steps: [
      { title: 'AI provider', body: 'Choose which AI service writes your tests. You need at least one saved provider before generation can run.' },
      { target: 'ai-config-provider', title: 'Pick a provider', body: 'Select the AI service you have an account with.' },
      { target: 'ai-config-model', title: 'Model', body: 'Type the exact model name from your provider. Experiments can compare several models later.' },
      { target: 'ai-config-key', title: 'API key, stored encrypted', body: 'Paste your API key. It is encrypted on the server and never shown again; only a short hint is kept so you can recognise it.' },
      { target: 'ai-config-params', title: 'Generation settings', body: 'Optional defaults such as temperature. Lower temperature gives more predictable output, which helps comparisons.' },
      { target: 'ai-config-save', title: 'Save and provider errors', body: 'Saving checks the format but does not call the provider. A wrong key, used-up quota, rate limit or timeout shows up later as a clear error on the failed generation run.' },
      { target: 'ai-config-saved', title: 'Saved credentials', body: 'Rotate re-encrypts a key with the newest server key. Delete removes it. Neither shows the key itself.' },
      whatNext('ai-config'),
    ],
  },
  {
    id: 'prompts',
    version: 1,
    title: 'Prompts',
    routes: ['/projects/:projectId/prompts'],
    steps: [
      { target: 'prompts-note', fallback: 'center', title: 'No official templates yet', body: 'The official L1–L5 prompt templates are not approved yet (open item TBD-04 in the requirements). The app ships none, so you write and approve your own versions for each level.' },
      { target: 'prompts-readiness', title: 'Readiness', body: 'Shows which strategy levels have an approved version. An experiment can only use approved levels.' },
      { target: 'prompts-strategies', title: 'Pick a level', body: 'The five levels are L1 Zero-shot, L2 Few-shot, L3 Chain-of-thought, L4 Self-consistency and L5 Hybrid. Choose a level to see and edit its versions.' },
      { target: 'prompts-create', title: 'Create a version', body: 'Write the system and user templates. Use only the allowed placeholders listed above, such as {function_name}. Each save is a new, unapproved version.' },
      { target: 'prompts-versions', title: 'Review and approve', body: 'Approve the version experiments should use. To change a prompt later, create and approve a new version; frozen experiments keep the version they started with.' },
      { target: 'prompts-preview', title: 'Preview', body: 'Fill in sample values to see exactly what the AI will receive before you run anything.' },
      { target: 'prompts-bundle', title: 'Finalize all at once', body: 'Optional: create and approve a version for every level in one go.' },
      whatNext('prompts'),
    ],
  },
  {
    id: 'datasets',
    version: 1,
    title: 'Datasets',
    routes: ['/projects/:projectId/datasets'],
    steps: [
      { title: 'Datasets', body: 'A dataset is a CSV of tasks, inputs and expected outputs. It is optional, but it lets results be checked against known answers.' },
      { target: 'datasets-upload', title: 'Upload a CSV', body: 'Drop a CSV file or paste its text. Nothing is saved until you confirm the mapping.' },
      { target: 'datasets-preview', title: 'Check the preview', body: 'Look at the detected columns and first rows to make sure the file was read correctly.' },
      { target: 'datasets-mapping', title: 'Map columns', body: 'Tell the app which column holds the function name, the input and the expected output. Rows with problems are explained line by line.' },
      { target: 'datasets-list', title: 'Saved datasets', body: 'Open a saved dataset to review valid and invalid rows and choose which rows an experiment should use.' },
      whatNext('datasets'),
    ],
  },
  {
    id: 'experiments',
    version: 1,
    title: 'Experiments',
    routes: ['/projects/:projectId/experiments'],
    steps: [
      { title: 'Experiments', body: 'An experiment compares prompt strategies (L1–L5) and AI models on the same code, so the only thing that changes is what you want to compare.' },
      { target: 'experiments-new', title: 'Set up an experiment', body: 'Opens the setup wizard: choose code, models and strategies, then freeze the setup.' },
      { target: 'experiments-filters', title: 'Filter and sort', body: 'Show only drafts, frozen or finished experiments, newest or oldest first.' },
      { target: 'experiments-list', title: 'Experiment list', body: 'Drafts can be continued. Once runs exist, open the results from here.' },
      { target: 'experiments-progress', title: 'Run progress', body: 'How many runs finished and how many failed. Failed runs explain why on their artifact page.' },
      whatNext('experiment'),
    ],
  },
  {
    id: 'experiment-wizard',
    version: 1,
    title: 'Set up experiment',
    routes: ['/projects/:projectId/experiments/new'],
    steps: [
      { target: 'wizard-steps', title: 'Three short steps', body: 'Source, Configure, Review. You can go back to a finished step at any time before freezing.' },
      { target: 'wizard-source', fallback: 'center', title: 'Choose the code', body: 'Pick a saved Python source. If the list is empty, add code on the Python source page first.' },
      { target: 'wizard-functions', fallback: 'center', title: 'Target functions', body: 'Tick the functions the AI should write tests for. Fewer functions means fewer runs.' },
      { target: 'wizard-models', fallback: 'center', title: 'Models', body: 'In Configure, add one or more AI models. Saved providers from AI configuration appear as quick picks.' },
      { target: 'wizard-strategy', fallback: 'center', title: 'L1–L5 strategy', body: 'Choose which prompt levels to compare. Each level needs an approved prompt version, or validation will tell you it is missing.' },
      { target: 'wizard-estimate', title: 'Estimated runs', body: 'Functions × models × strategies × repeats. Keep it under the limit of 1,000 runs.' },
      { target: 'wizard-freeze', fallback: 'center', title: 'Validate, save and freeze', body: 'In Review, Validate checks credentials and prompt approvals, Save Draft stores the setup, and Freeze Snapshot locks it so every run uses exactly the same settings. A frozen snapshot cannot be edited.' },
      whatNext('experiment'),
    ],
  },
  {
    id: 'generation',
    version: 1,
    title: 'Generation progress',
    routes: ['/projects/:projectId/generation'],
    steps: [
      { title: 'Generation', body: 'Generation sends your frozen experiment to the AI. Each run asks one model, with one strategy, to write a pytest file for one function.' },
      { target: 'generation-start', title: 'Start generation', body: 'Pick a frozen snapshot and press Start generation. Starting the same snapshot twice does not create duplicate runs.' },
      { target: 'generation-progress', title: 'Run progress', body: 'Completed, failed or timed out, and still running. The page refreshes on its own.' },
      { target: 'generation-jobs', title: 'Jobs', body: 'One job per start. You can cancel a job that is still queued or running, with a short reason.' },
      { target: 'generation-runs', title: 'Runs', body: 'Every run with its model, strategy and status. Filter by status and open Artifacts to see what the AI wrote.' },
      { target: 'generation-refresh', title: 'Refresh', body: 'Pause auto-refresh while you read, or refresh now.' },
      whatNext('generation'),
    ],
  },
  {
    id: 'artifacts',
    version: 1,
    title: 'Run artifacts',
    routes: ['/projects/:projectId/generation/runs/:runId'],
    steps: [
      { title: 'Run artifacts', body: 'Everything one generation run produced, so you can judge the AI output yourself.' },
      { target: 'artifacts-status', title: 'Run status', body: 'Whether the run completed, failed or timed out.' },
      { target: 'artifacts-error', title: 'Why it failed', body: 'For a failed run: the error type (for example a provider key or quota problem) and what to try next.' },
      { target: 'artifacts-validation', title: 'Validation steps', body: 'Automatic checks on the generated file: valid Python, test structure, correct target and test collection. Only files that pass can be executed later.' },
      { target: 'artifacts-parsed-test', title: 'Generated test', body: 'The pytest file the app extracted from the AI response. Copy or download it.' },
      { target: 'artifacts-raw-response', title: 'Raw response', body: 'The AI reply exactly as received, useful when parsing failed.' },
      whatNext('artifacts'),
    ],
  },
  {
    id: 'executions',
    version: 1,
    title: 'Executions',
    routes: ['/projects/:projectId/executions'],
    steps: [
      { title: 'Executions are disabled for now', body: 'Running AI-written code is risky, so test execution stays switched off until the sandbox passes a security review. Any run you start ends as BLOCKED and nothing is executed.' },
      { target: 'executions-banner', title: 'Status banner', body: 'Explains the current execution status and why runs are blocked.' },
      { target: 'executions-trigger', title: 'Start an execution', body: 'Choose a generated test that passed validation. While execution is disabled, the run is recorded as BLOCKED.' },
      { target: 'executions-list', title: 'Execution runs', body: 'Each run with its status. Open one for test results, coverage and mutation details once execution is enabled.' },
      { title: 'N/A, FAILED and TIMEOUT', body: METRIC_STATES },
      whatNext('artifacts'),
    ],
  },
  {
    id: 'results',
    version: 1,
    title: 'Results and reports',
    routes: ['/projects/:projectId/results', '/projects/:projectId/reports'],
    steps: [
      { title: 'Results and reports', body: 'Compare how each strategy and model performed. Coverage and mutation score need test execution, so they show N/A while it is disabled.' },
      { target: 'reports-progress', title: 'Progress', body: 'Planned runs compared with finished, failed and still-running runs.' },
      { target: 'reports-filters', title: 'Filters', body: 'Narrow the results by experiment, model, strategy, status or date.' },
      { target: 'reports-history', title: 'Run history', body: 'Every run with its metrics. Open a row for the details.' },
      { target: 'reports-comparison', title: 'Strategy comparison', body: 'Charts and a table per strategy. The app tells you when groups are not comparable (for example different code or too few runs) instead of naming a winner.' },
      { target: 'reports-export', title: 'Export', body: 'Download the visible results as CSV for your own analysis.' },
      { title: 'Reading the numbers', body: METRIC_STATES },
      whatNext('results'),
    ],
  },
  {
    id: 'evaluations',
    version: 1,
    title: 'Evaluations',
    routes: ['/projects/:projectId/evaluations'],
    steps: [
      { title: 'Evaluations', body: 'Quality metrics for the generated tests: validity, generation success, assertion quality and, once execution is enabled, coverage and mutation score.' },
      { target: 'evaluations-summary', title: 'Summary', body: 'The headline numbers for this project.' },
      { target: 'evaluations-legend', title: 'Metric states', body: METRIC_STATES },
      { target: 'evaluations-table', title: 'Per-run metrics', body: 'Each metric with where it came from (the tool and version), so you can trust and reproduce it.' },
      { target: 'nav-evaluations', title: 'Find it again', body: 'Evaluations is always in the project sidebar.' },
      whatNext('results'),
    ],
  },
  {
    id: 'audit',
    version: 1,
    title: 'Audit log',
    routes: ['/projects/:projectId/audit', '/audit'],
    steps: [
      { title: 'Audit log', body: 'A read-only record of important actions, such as creating or editing a project, with who did it and when. Secrets are never recorded.' },
      { target: 'audit-filters', title: 'Filters', body: 'Narrow the log by action, resource or date.' },
      { target: 'audit-table', title: 'Events', body: 'Each event with its time, action and the item it affected.' },
      { target: 'nav-audit', title: 'Find it again', body: 'The audit log is always available from the sidebar.' },
      fullOrder(),
    ],
  },
]

function specificity(pattern) {
  const segments = pattern.split('/').filter(Boolean)
  const dynamic = segments.filter((segment) => segment.startsWith(':') || segment === '*').length
  return [segments.length - dynamic, segments.length]
}

/** Finds the tour for a pathname. Static segments win over dynamic ones (`/projects/new` over `/projects/:projectId`). */
export function findTourForPath(pathname) {
  let best = null
  for (const tour of TOURS) {
    for (const route of tour.routes) {
      const match = matchPath({ path: route, end: true }, pathname)
      if (!match) continue
      const [fixed, length] = specificity(route)
      if (!best || fixed > best.fixed || (fixed === best.fixed && length > best.length)) {
        best = { tour, params: match.params, fixed, length }
      }
    }
  }
  return best ? { tour: best.tour, params: best.params } : null
}

export function getTour(id) {
  return TOURS.find((tour) => tour.id === id) ?? null
}
