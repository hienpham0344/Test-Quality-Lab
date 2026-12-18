# Onboarding: guided tours, welcome dialog, Getting started and help hints

Helps a new user understand every workspace page. No extra npm packages: the tour engine is plain React.

## Pieces

| File | What it does |
|---|---|
| `TourProvider.jsx` | Mounted once in `WorkspaceLayout`. Finds the tour for the current route, shows the welcome dialog on first sign-in, auto-starts a page tour on the first visit, and renders the running tour. |
| `TourOverlay.jsx` | The engine: spotlight around the target, popover (`role="dialog"`, `aria-modal`, labelled title and body, "Step N of M"), Next / Back / Skip tour / Finish, keyboard (Esc closes, ← / → and Enter move), focus trap and focus return, scroll into view, repositions on resize, scroll and page changes, honours `prefers-reduced-motion`, docks to the bottom below 640 px. |
| `tours.js` | The registry: one entry per page, keyed by route pattern (`matchPath`). `findTourForPath(pathname)` prefers static segments (`/projects/new` over `/projects/:projectId`). |
| `workflow.js` | The recommended order (project → source → AI provider → prompts → dataset → experiment → generation → artifacts → results). Used by the Getting started panel, the welcome dialog and every tour's last step. |
| `tour-storage.js` | localStorage flags: finished tours (`id → version`), welcome seen, auto-start on/off. Only ids, numbers and flags are stored. |
| `tour-context.js` | `useTours()` → `{ currentTour, activeTourId, startTour(id?), resetTours() }`. Safe outside the provider (does nothing). |
| `WelcomeModal.jsx` | First sign-in dialog: "Take the tour" or "Skip for now" (skip turns auto-start off; the Guide button still works). |
| `GettingStartedPanel.jsx` | Workflow checklist on the Overview page, linking into the most recent project, plus a "Key terms" row. |
| `HelpHint.jsx` | One small `?` button with a tooltip (hover, focus, tap; Esc hides). `GlossaryHint term="…"` reuses the shared `GLOSSARY` texts (mutation score, branch coverage, N/A / FAILED / TIMEOUT, freeze, L1–L5). |
| `nav-tour-id.js` | Gives every sidebar link a `nav-<tab>` anchor derived from its path, so new links (Evaluations, Audit) get one automatically. |

Entry points: the **Guide** button in the workspace header (`data-tour="tour-help-button"`) starts the current page's tour; the **Help (?)** menu has "Take the tour of this page", "View project workflow" and "Reset tours".

## Anchor naming

The responsive workspace sidebar uses one navigation tree. Project links are
grouped under Inputs, Configuration, Pipeline and Evaluation & Reports.
Keep each tour anchor unique across breakpoints. The shell stays mounted while
a lazy route loads inside the main content area.
`tests/audit/workspace-navigation.test.jsx` checks link order, destinations,
active states and unique tour anchors.

Put `data-tour="<tab>-<element>"` on the element a step points at. Lower-case words joined by `-`.

- Tabs: `workspace`, `projects`, `project` (details/editor), `sources`, `ai-config`, `prompts`, `datasets`, `experiments`, `wizard` (experiment setup), `generation`, `artifacts`, `executions`, `reports`, `evaluations`, `audit`.
- Sidebar links: `nav-<tab>` (automatic, see `nav-tour-id.js`). Header: `tour-help-button`.
- Examples: `projects-create`, `sources-editor`, `ai-config-provider`, `prompts-versions`, `experiments-new`, `wizard-strategy`, `generation-start`, `generation-runs`, `artifacts-validation`.

Anchors are part of the page's contract with its tour. If you rename or remove one, update `tours.js`.

## Add a step

1. Add `data-tour="<tab>-<element>"` to the element.
2. Add a step to the page's tour in `tours.js`:
   ```js
   { target: 'prompts-preview', title: 'Preview', body: 'One to three plain sentences: what it is, why and when to use it.' }
   ```
   - No `target` → centered step (intros, summaries).
   - Target missing at runtime → the step is skipped. Add `fallback: 'center'` to show it centered instead (for example a wizard step that is not open yet).
3. Keep 4–8 steps per tour and end with `whatNext('<workflow id>')` (or `fullOrder()`).
4. Bump the tour's `version` if returning users should see the change.
5. Run `npm test -- --run tests/onboarding`.

## Add a tour for a new page

Add an entry to `TOURS` with a unique `id`, `version: 1`, a `title` (shown as "Title · Step N of M" and in the Guide button label), `routes` (route patterns as in `routes/index.jsx`) and `steps`. `tests/onboarding/tours-registry.test.js` fails if a workspace route in `routes/index.jsx` has no tour.

## Rules

- Plain English, short sentences. Explain *why* and *when*, not only *what*.
- Never write official L1–L5 prompt template text (SRS TBD-04 is not approved). Say that users create and approve their own versions.
- Do not suggest that test execution works: it stays disabled until the sandbox security review passes, and runs end `BLOCKED`.
- Metric states: numeric zero, `N/A`, `FAILED` and `TIMEOUT` are different things; say so.
- Page tests run with onboarding switched off (`tests/setup.js` marks the welcome as seen and auto-start off). `tests/onboarding` clears storage to test it.
