export const APP_CONFIG = {
  name: 'LLM Test Quality Lab',
  version: '0.1.0',
  description: 'Compare generated Python tests across prompts and models, from source validation to audited results.',
  apiUrl: import.meta.env.VITE_API_URL || 'http://localhost:8000',
  pipelineStages: [
    { title: 'Inputs & AST Policy', detail: 'Check Python source and dataset schemas.' },
    { title: 'Frozen Snapshot', detail: 'Pin inputs, prompts and model settings.' },
    { title: 'Controlled Generation', detail: 'Generate tests from the frozen configuration.' },
    { title: 'Appendix D Evaluation & Audit', detail: 'Review metrics and trace each result.' },
  ],
  workbenchSpecs: [
    { title: 'Immutable provenance', term: 'SHA-256', detail: 'hashes identify the exact inputs behind each run.' },
    { title: 'Schema-validated prompts', term: 'USER_CUSTOM', detail: 'prompts are checked against the input schema.' },
    { title: 'Fail-closed execution', detail: 'The sandbox blocks untrusted Python until security review is complete.' },
    { title: 'Structured audit & reports', detail: 'Trace experiment events and export results as CSV or JSON.' },
  ],
}
