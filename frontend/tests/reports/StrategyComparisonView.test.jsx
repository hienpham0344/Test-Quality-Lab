// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { StrategyComparisonView } from '../../src/features/reports/StrategyComparisonView'

let container
let root

const snapshotRuns = [
  {
    id: 'run-s1-l1',
    snapshot_id: 'snap-11111111',
    dataset_id: 'ds-1',
    dataset_name: 'HumanEval',
    dataset_revision: 1,
    dataset_sha256: 'a'.repeat(64),
    source_sha256: 'b'.repeat(64),
    frozen_parameters: { temperature: 0 },
    condition_key: 'cond-1',
    model: 'GPT-4o',
    strategy: 'L1: Zero-shot',
    status: 'COMPLETED',
    total_cases: 10,
    completed_cases: 10,
    passed_cases: 8,
    metrics: { coverage: 75.0, mutation_score: 70.0, assertion_score: 80.0 },
    duration_ms: 10000,
  },
  {
    id: 'run-s1-l2',
    snapshot_id: 'snap-11111111',
    dataset_id: 'ds-1',
    dataset_name: 'HumanEval',
    dataset_revision: 1,
    dataset_sha256: 'a'.repeat(64),
    source_sha256: 'b'.repeat(64),
    frozen_parameters: { temperature: 0 },
    condition_key: 'cond-1',
    model: 'GPT-4o',
    strategy: 'L2: Few-shot',
    status: 'COMPLETED',
    total_cases: 10,
    completed_cases: 10,
    passed_cases: 9,
    metrics: { coverage: 85.0, mutation_score: 80.0, assertion_score: 90.0 },
    duration_ms: 12000,
  },
  {
    id: 'run-s2-l1',
    snapshot_id: 'snap-22222222',
    dataset_id: 'ds-1',
    dataset_name: 'HumanEval',
    dataset_revision: 2,
    dataset_sha256: 'c'.repeat(64),
    source_sha256: 'b'.repeat(64),
    frozen_parameters: { temperature: 0.7 },
    condition_key: 'cond-2',
    model: 'Claude 3.5 Sonnet',
    strategy: 'L1: Zero-shot',
    status: 'COMPLETED',
    total_cases: 10,
    completed_cases: 10,
    passed_cases: 7,
    metrics: { coverage: 70.0, mutation_score: 60.0, assertion_score: 75.0 },
    duration_ms: 11000,
  },
  {
    id: 'run-s2-l2',
    snapshot_id: 'snap-22222222',
    dataset_id: 'ds-1',
    dataset_name: 'HumanEval',
    dataset_revision: 2,
    dataset_sha256: 'c'.repeat(64),
    source_sha256: 'b'.repeat(64),
    frozen_parameters: { temperature: 0.7 },
    condition_key: 'cond-2',
    model: 'Claude 3.5 Sonnet',
    strategy: 'L2: Few-shot',
    status: 'COMPLETED',
    total_cases: 10,
    completed_cases: 10,
    passed_cases: 8,
    metrics: { coverage: 80.0, mutation_score: 72.0, assertion_score: 85.0 },
    duration_ms: 13000,
  },
]

const snapshots = [
  { id: 'snap-11111111', dataset_name: 'HumanEval', dataset_revision: 1 },
  { id: 'snap-22222222', dataset_name: 'HumanEval', dataset_revision: 2 },
]

function setSelectValue(selectEl, value) {
  const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, 'value').set
  nativeSetter.call(selectEl, value)
  selectEl.dispatchEvent(new Event('change', { bubbles: true }))
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('StrategyComparisonView component (FE-02 & FE-03)', () => {
  it('resets modelFilter to ALL when Snapshot Scope narrows to a snapshot lacking the selected model', async () => {
    const capturedBlobs = []
    const origBlob = global.Blob
    const origCreate = global.URL.createObjectURL
    const origRevoke = global.URL.revokeObjectURL
    class MockBlob {
      constructor(parts, options) {
        capturedBlobs.push(parts.join(''))
        this.parts = parts
        this.options = options
      }
    }
    global.Blob = MockBlob
    global.URL.createObjectURL = vi.fn(() => 'blob:mock-url')
    global.URL.revokeObjectURL = vi.fn()
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})

    try {
      await act(async () => {
        root.render(
          <StrategyComparisonView
            runs={snapshotRuns}
            projectId="proj-123"
            snapshots={snapshots}
          />,
        )
      })

      const modelSelect = container.querySelector('[data-testid="strategy-model-filter"]')
      const snapSelect = container.querySelector('[data-testid="strategy-snapshot-filter"]')
      expect(modelSelect).toBeTruthy()
      expect(snapSelect).toBeTruthy()

      // Select Claude 3.5 Sonnet (only present in snap-22222222)
      await act(async () => {
        setSelectValue(modelSelect, 'Claude 3.5 Sonnet')
      })
      expect(modelSelect.value).toBe('Claude 3.5 Sonnet')
      expect(container.querySelector('[data-testid="comparison-row-L1"]').textContent).toContain('Claude 3.5 Sonnet')

      // Narrow snapshot scope to snap-11111111 (only has GPT-4o)
      await act(async () => {
        setSelectValue(snapSelect, 'snap-11111111')
      })

      // modelFilter must reset to ALL and snap-11111111 GPT-4o runs must appear (not 0 runs)
      expect(modelSelect.value).toBe('ALL')
      const l1Row = container.querySelector('[data-testid="comparison-row-L1"]')
      expect(l1Row.textContent).toContain('GPT-4o')
      expect(l1Row.textContent).not.toContain('Claude 3.5 Sonnet')

      // Exported CSV should reflect Model Filter: ALL and Snapshot Scope: HumanEval rev 1 (snap-111)
      await act(async () => {
        container.querySelector('[data-testid="export-comparison-csv-top-btn"]').click()
      })
      expect(capturedBlobs[0]).toContain('# Model Filter: ALL')
      expect(capturedBlobs[0]).toContain('# Snapshot Scope: HumanEval rev 1 (snap-111)')
    } finally {
      global.Blob = origBlob
      global.URL.createObjectURL = origCreate
      global.URL.revokeObjectURL = origRevoke
    }
  })

  it('auto-shifts baseline on deselection, enforces minimum-1 strategy guard, and resets configuration', async () => {
    await act(async () => {
      root.render(
        <StrategyComparisonView
          runs={snapshotRuns}
          projectId="proj-123"
          snapshots={snapshots}
        />,
      )
    })

    const baselineSelect = container.querySelector('[data-testid="strategy-baseline-select"]')
    expect(baselineSelect.value).toBe('L1')

    // Deselect L1 -> baseline auto-shifts to L2
    await act(async () => {
      container.querySelector('[data-testid="strategy-toggle-L1"]').click()
    })
    expect(baselineSelect.value).toBe('L2')
    expect(container.querySelector('[data-testid="comparison-row-L1"]')).toBeNull()

    // Deselect L3, L4, L5 -> only L2 remains
    await act(async () => {
      container.querySelector('[data-testid="strategy-toggle-L3"]').click()
      container.querySelector('[data-testid="strategy-toggle-L4"]').click()
      container.querySelector('[data-testid="strategy-toggle-L5"]').click()
    })
    expect(container.querySelector('[data-testid="comparison-row-L2"]')).toBeTruthy()

    // Clicking L2 cannot remove the last selected strategy
    await act(async () => {
      container.querySelector('[data-testid="strategy-toggle-L2"]').click()
    })
    expect(container.querySelector('[data-testid="comparison-row-L2"]')).toBeTruthy()

    // Select a model & snapshot, then click Reset Configuration
    await act(async () => {
      setSelectValue(container.querySelector('[data-testid="strategy-model-filter"]'), 'GPT-4o')
      setSelectValue(container.querySelector('[data-testid="strategy-snapshot-filter"]'), 'snap-11111111')
    })
    await act(async () => {
      container.querySelector('[data-testid="reset-comparison-controls-btn"]').click()
    })

    expect(container.querySelector('[data-testid="strategy-model-filter"]').value).toBe('ALL')
    expect(container.querySelector('[data-testid="strategy-snapshot-filter"]').value).toBe('ALL')
    expect(container.querySelector('[data-testid="strategy-baseline-select"]').value).toBe('L1')
    expect(container.querySelector('[data-testid="comparison-row-L1"]')).toBeTruthy()
    expect(container.querySelector('[data-testid="comparison-row-L5"]')).toBeTruthy()
  })
})
