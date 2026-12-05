// The recommended order for a first experiment. Used by the Getting started panel,
// the welcome dialog and the "What to do next" step at the end of every tour.
// `path` is relative to a project (`/projects/:projectId`), except for the first step.
export const WORKFLOW = [
  {
    id: 'project',
    title: 'Create a project',
    path: null,
    description: 'A project is a folder for one piece of Python code and everything you test with it.',
  },
  {
    id: 'source',
    title: 'Add Python source',
    path: '/sources/new',
    description: 'Paste or upload the code you want tests for. The app checks the syntax and lists its functions.',
  },
  {
    id: 'ai-config',
    title: 'Configure an AI provider',
    path: '/ai-config',
    description: 'Pick the AI service and model that will write tests, and save its API key. Keys are stored encrypted.',
  },
  {
    id: 'prompts',
    title: 'Prepare prompts',
    path: '/prompts',
    description: 'Write and approve a prompt version for each strategy level (L1–L5) you want to compare.',
  },
  {
    id: 'datasets',
    title: 'Upload a dataset',
    path: '/datasets',
    description: 'Optional: upload a CSV of tasks and expected outputs so results can be checked against known answers.',
  },
  {
    id: 'experiment',
    title: 'Create and freeze an experiment',
    path: '/experiments/new',
    description: 'Choose target functions, models and strategies, then freeze the setup so every run is comparable.',
  },
  {
    id: 'generation',
    title: 'Run generation',
    path: '/generation',
    description: 'Start the frozen snapshot. The AI writes one pytest file per run and you can follow progress live.',
  },
  {
    id: 'artifacts',
    title: 'Review artifacts',
    path: '/generation',
    description: 'Open a finished run to read the generated test, the raw AI response and the automatic checks.',
  },
  {
    id: 'results',
    title: 'View results and evaluations',
    path: '/results',
    description: 'Compare strategies with filters, history and charts, then export the results as CSV.',
  },
]

/** Builds the link for a workflow step. Without a project, every step points at the projects list. */
export function workflowHref(step, projectId) {
  if (!step.path || !projectId) return '/projects'
  return '/projects/' + encodeURIComponent(projectId) + step.path
}

/** One-paragraph "what to do next" text for the end of a tour. */
export function nextStepText(currentId) {
  const index = WORKFLOW.findIndex(({ id }) => id === currentId)
  const order = WORKFLOW.map(({ title }, position) => `${position + 1}. ${title}`).join(' → ')
  if (index === -1) return `Recommended order: ${order}.`
  const next = WORKFLOW[index + 1]
  const where = `You are at step ${index + 1} of ${WORKFLOW.length}.`
  return next
    ? `${where} Next: ${next.title.toLowerCase()}. ${next.description} Full order: ${order}.`
    : `${where} That is the whole workflow. To compare something new, start again with a new experiment.`
}

export function nextWorkflowStep(currentId) {
  const index = WORKFLOW.findIndex(({ id }) => id === currentId)
  return index === -1 ? null : WORKFLOW[index + 1] ?? null
}
