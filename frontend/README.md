# Frontend — Carbon Dark Workbench (`SRS v1.2`)

React 19 with JavaScript / JSX, Vite, React Router, TanStack Query, and Tailwind CSS.

## Design System, Navigation & Bundle Architecture

- **Carbon Dark Workbench UI**: Tokenized monochrome surface hierarchy (`--color-carbon-950..600`, `--font-sans`, `--font-mono`, `.tabular-nums`, `#e4e4e7` `:focus-visible` rings in `src/styles/global.css`) with compact `Card`, `Badge`, native `<dialog>` focus-trapped `Modal`, and `ListSkeleton` primitives (`src/components/common/`). Zero WebGL background shaders or marketing scaffold placeholders.
- **4-Group Project Sidebar (`src/components/layout/WorkspaceLayout.jsx`)**: Under **Current project**, all project routes are organized in workflow order while preserving every URL and `data-tour` onboarding anchor:
  1. **Inputs**: `Python Source`, `Datasets`
  2. **Configuration**: `AI Configuration`, `Prompts`, `Experiments`
  3. **Pipeline**: `Generation`, `Executions`
  4. **Evaluation & Reports**: `Evaluations`, `Results`
- **Route Code-Splitting (`< 500 kB` Chunks)**: `src/routes/index.jsx` uses `React.lazy` + `Suspense` (with `preloadWorkspaceRoutes()`) paired with vendor chunk groups (`react-core`, `router`, `query`, `icons`) in `vite.config.js`, keeping all 18 production JS chunks strictly `< 500 kB`.
- **Single Shared API Client (`src/services/api.js`, re-exported by `src/lib/api.js`)**: Centralized session-refresh wrapper (`1h` access token / `1d` refresh rotation), `PYTHON` / `CSV_WITH_REFERENCE` / `CSV_ONLY` (`source_id: null`) experiment normalization, `USER_CUSTOM` prompt `output_schema` + `schema_version` protocol helpers, filter-scoped `getProjectResults`, and canonical normalization for all **10 `Phụ lục D` metrics** preserving measured `0.0` distinct from `N/A`, `FAILED`, and `TIMEOUT`.
- **Honest `TBD-04` & `SANDBOX_DISABLED` UX**:
  - `PromptsManagementPage.jsx` displays the explicit `SRS TBD-04: Official templates unapproved` notice, stamps user templates `USER_CUSTOM`, and enforces JSON `output_schema` validation without shipping official `L1`–`L5` wording.
  - `ExecutionsManager.jsx`, `ExecutionDetailModal.jsx`, `TestCaseDetailModal.jsx`, `EvaluationsPage.jsx`, and `ResultsDashboardPage.jsx` surface `BLOCKED` / `SANDBOX_DISABLED` honestly, render `"Not recorded"` instead of fabricated coverage lines or inferred outputs (while preserving explicit JSON `null`), and rely solely on server-computed strategy comparisons and formula-safe CSV downloads.

## Structure

- `src/main.jsx`: application bootstrap and providers.
- `src/App.jsx` and `src/routes/index.jsx`: lazy-loaded route tree and session guards.
- `src/features/`: feature modules (`auth`, `workspace`, `projects`, `sources`, `datasets`, `ai-config`, `prompts`, `experiments`, `generation`, `executions`, `evaluations`, `reports`, `audit`, `onboarding`, `home`).
- `src/components/`: `auth/`, `common/`, `home/`, `layout/`, `login/`, `projects/`, `sources/`.
- `src/services/api.js`: sole HTTP API client (one function per backend endpoint; unit-tested in `src/services/api.test.js`).
- `src/hooks/`, `src/config/`, `src/lib/`, `src/styles/`: shared hooks, public config (never store secrets here), helpers, and Carbon Dark CSS tokens.
- `tests/`: Vitest unit, component, and keyboard/ARIA accessibility suites grouped by feature.

The `@/` alias resolves to `src/` in Vite and editor configuration.

## Verification Commands

```sh
npm ci
npm run lint
npm test -- --run
npm run build
```

ESLint checks JS/JSX (`0` errors); Vitest verifies behavior across all feature suites; `npm run build` verifies production bundling and confirms every emitted JS chunk stays `< 500 kB`.
