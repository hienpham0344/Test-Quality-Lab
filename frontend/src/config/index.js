export const APP_CONFIG = {
  name: 'LLM Test Quality Lab',
  version: '0.1.0',
  description: 'Build trustworthy Python test evaluations.',
  apiUrl: import.meta.env.VITE_API_URL || 'http://localhost:8000',
  modules: [
    {
      title: 'Authentication',
      description: 'Register, verify email, sign in and sign out',
      status: 'Available',
    },
    {
      title: 'Python & CSV import',
      description: 'Validate Python functions and CSV test cases',
      status: 'Available',
    },
    {
      title: 'Experiments and L1–L5',
      description: 'Freeze inputs and compare prompt strategies',
      status: 'Available · USER_CUSTOM schema gate (TBD-04 pending)',
    },
    {
      title: 'Reports & metrics',
      description: 'Benchmark comparisons and test quality analytics',
      status: 'Available · sandbox execution gated',
    },
  ],
}
