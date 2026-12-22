// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { StrategyComparisonView } from '../../src/features/reports/StrategyComparisonView'

let container
let root

const cell = (metric, mean, extra = {}) => ({
  metric, unit: 'percent', valid_samples: mean === null ? 0 : 2, excluded: {}, mean,
  min: mean, max: mean, pooled_numerator: null, pooled_denominator: null, pooled_value: null, ...extra,
})

const row = (strategy, coverage, mutation) => ({
  strategy, runs: 2, completed_runs: 2, metrics: [cell('line_coverage', coverage), cell('mutation_score', mutation)],
})

const comparable = {
  provider: 'groq', model: 'model-a', function_name: 'add', status: 'COMPARABLE', reasons: [], condition_keys: ['k1'],
  strategies_with_valid_samples: ['L1', 'L2'],
  // L2 has the higher values on purpose: nothing may mark it as better.
  strategies: [row('L1', 0, 40), row('L2', 90, 95)],
}

const incomparable = {
  provider: 'groq', model: 'model-b', function_name: 'add', status: 'INCOMPARABLE',
  reasons: ['Runs differ in source SHA-256'], condition_keys: ['k1', 'k2'], strategies_with_valid_samples: ['L1', 'L3'],
  strategies: [
    { strategy: 'L1', runs: 1, completed_runs: 1, metrics: [cell('line_coverage', null, { valid_samples: 1, excluded: { TIMEOUT: 1 } })] },
    { strategy: 'L3', runs: 1, completed_runs: 1, metrics: [cell('line_coverage', null, { valid_samples: 1, excluded: { FAILED: 1, 'N/A': 2 } })] },
  ],
}

const insufficient = {
  provider: 'openrouter', model: 'model-c', function_name: 'sub', status: 'INSUFFICIENT_EVIDENCE', reasons: [],
  condition_keys: ['k3'], strategies_with_valid_samples: ['L1'],
  strategies: [
    { strategy: 'L1', runs: 1, completed_runs: 1, metrics: [cell('line_coverage', 55.5)] },
    { strategy: 'L4', runs: 1, completed_runs: 0, metrics: [cell('line_coverage', null, { excluded: { NOT_EVALUATED: 1 } })] },
  ],
}

const summary = {
  project_id: 'p1',
  snapshot_id: null,
  methodology: 'Per-run metric values are pooled only within one model.',
  total_runs: 9,
  groups: [comparable, incomparable, insufficient],
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  container = document.body.appendChild(document.createElement('div'))
  root = createRoot(container)
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  vi.unstubAllGlobals()
})

const render = (props) => act(async () => root.render(<StrategyComparisonView {...props} />))
const get = (selector) => container.querySelector(selector)
const getAll = (selector) => [...container.querySelectorAll(selector)]

function changeSelect(element, value) {
  Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(element, value)
  element.dispatchEvent(new Event('change', { bubbles: true }))
}

describe('StrategyComparisonView (FR-EVL-006, FR-RPT-004, FE-03, BR-11)', () => {
  it('shows loading, error and empty states', async () => {
    await render({ isLoading: true })
    expect(get('[data-testid="strategy-summary-loading"]')).not.toBeNull()
    expect(get('[data-tour="reports-comparison"]')).not.toBeNull()

    const onRetry = vi.fn()
    await render({ error: { status: 404 }, errorMessage: 'The project or run was not found.', onRetry })
    expect(get('[data-testid="strategy-summary-error"]').textContent).toContain('The project or run was not found.')
    await act(async () => get('[data-testid="strategy-summary-error"] button').click())
    expect(onRetry).toHaveBeenCalledOnce()

    await render({ summary: { ...summary, total_runs: 0, groups: [] } })
    expect(get('[data-testid="strategy-summary-empty"]')).not.toBeNull()
    expect(get('[data-testid="export-comparison-csv-btn"]').disabled).toBe(true)
  })

  it('shows each group status exactly as the server returns it, with reasons and methodology', async () => {
    await render({ summary })
    expect(getAll('[data-testid="comparability-status"]').map((node) => node.textContent))
      .toEqual(['COMPARABLE', 'INCOMPARABLE', 'INSUFFICIENT_EVIDENCE'])
    expect(get('[data-testid="comparability-reasons"]').textContent).toContain('Runs differ in source SHA-256')
    expect(get('[data-testid="strategy-methodology"]').textContent).toContain(summary.methodology)
  })

  it('never ranks or highlights a strategy even when changing reference strategy', async () => {
    await render({ summary })
    await act(async () => changeSelect(get('[data-testid="strategy-baseline-select"]'), 'L2'))
    const text = container.textContent
    expect(text).not.toMatch(/\bbest\b|winner|top performer|\bgold\b|award|rank/i)
    expect(get('[class*="amber-400"], [class*="yellow"], svg.lucide-award, svg.lucide-trophy, svg.lucide-crown')).toBeNull()
    const firstGroupRows = getAll('[data-testid="strategy-group"]')[0].querySelectorAll('tbody tr')
    expect([...firstGroupRows].map((tr) => tr.dataset.testid)).toEqual(['strategy-row-L1', 'strategy-row-L2'])
    expect(new Set([...firstGroupRows].map((tr) => tr.className)).size).toBe(1)
  })

  it('keeps 0.0, N/A, Not pooled and exclusion reasons distinct', async () => {
    await render({ summary })
    const [first, second, third] = getAll('[data-testid="strategy-group"]')
    const values = (group) => [...group.querySelectorAll('[data-testid="summary-cell-value"]')].map((node) => `${node.dataset.kind}:${node.textContent}`)
    expect(values(first)).toEqual(['value:0.0%', 'value:40.0%', 'value:90.0%', 'value:95.0%'])
    expect(values(second)).toEqual(['not_pooled:Not pooled', 'not_pooled:Not pooled'])
    expect(values(third)).toEqual(['value:55.5%', 'na:N/A'])
    expect(second.querySelector('[data-testid="excluded-TIMEOUT"]').textContent).toBe('TIMEOUT ×1')
    expect(second.querySelector('[data-testid="excluded-FAILED"]').textContent).toBe('FAILED ×1')
    expect(second.querySelector('[data-testid="excluded-N/A"]').textContent).toBe('N/A ×2')
    expect(third.querySelector('[data-testid="excluded-NOT_EVALUATED"]')).not.toBeNull()
  })

  it('draws charts only for COMPARABLE groups and withholds them otherwise', async () => {
    await render({ summary })
    const [first, second, third] = getAll('[data-testid="strategy-group"]')
    expect(first.querySelector('[data-testid="strategy-comparison-charts"]')).not.toBeNull()
    expect(first.querySelector('[data-testid="chart-value-line_coverage-L1"]').textContent).toContain('0.0%')
    expect(second.querySelector('[data-testid="strategy-comparison-charts"]')).toBeNull()
    expect(second.querySelector('[data-testid="strategy-chart-withheld"]').textContent).toContain('INCOMPARABLE')
    expect(third.querySelector('[data-testid="strategy-chart-withheld"]').textContent).toContain('INSUFFICIENT_EVIDENCE')
  })

  it('filters displayed groups and strategies via neutral controls and forwards 1:1 options on CSV export (FE-03)', async () => {
    const onExportCsv = vi.fn()
    await render({ summary, onExportCsv })

    // Default export forwards undefined model, L1 baseline, and all L1..L5 strategies
    await act(async () => get('[data-testid="export-comparison-csv-btn"]').click())
    expect(onExportCsv).toHaveBeenCalledOnce()
    expect(onExportCsv).toHaveBeenLastCalledWith({
      model: undefined,
      baselineStrategy: 'L1',
      strategies: ['L1', 'L2', 'L3', 'L4', 'L5'],
    })

    // Filter to model-a, switch reference strategy to L2, toggle off L2 (leaving only L1)
    await act(async () => changeSelect(get('[data-testid="strategy-model-filter"]'), 'model-a'))
    expect(getAll('[data-testid="strategy-group"]')).toHaveLength(1)

    await act(async () => changeSelect(get('[data-testid="strategy-baseline-select"]'), 'L2'))
    await act(async () => get('[data-testid="strategy-toggle-L2"]').click())

    const visibleRows = getAll('[data-testid="strategy-group"]')[0].querySelectorAll('tbody tr')
    expect([...visibleRows].map((tr) => tr.dataset.testid)).toEqual(['strategy-row-L1'])
    expect(get('[data-testid="chart-value-line_coverage-L2"]')).toBeNull()
    expect(get('[data-testid="chart-value-line_coverage-L1"]')).toBeNull()
    expect(get('[data-testid="strategy-comparison-charts"]')).toBeNull()
    expect(get('[data-testid="comparability-status"]').textContent).toBe('COMPARABLE')
    expect(get('[data-testid="strategy-chart-withheld"]').textContent).toContain('at least two strategies')
    expect(get('[data-testid="strategy-baseline-select"]').disabled).toBe(true)
    expect(get('[data-testid="export-comparison-csv-btn"]').disabled).toBe(true)
    await act(async () => get('[data-testid="export-comparison-csv-btn"]').click())
    expect(onExportCsv).toHaveBeenCalledOnce()

    // Toggle off L1 as well so 0 visible strategy rows remain in model-a -> disables export
    await act(async () => get('[data-testid="strategy-toggle-L1"]').click())
    expect(get('[data-testid="strategy-filter-empty"]')).not.toBeNull()
    expect(get('[data-testid="export-comparison-csv-btn"]').disabled).toBe(true)
  })

  it('limits charts to functions and metrics with two valid strategies', async () => {
    await render({ summary })
    await act(async () => changeSelect(get('[data-testid="strategy-function-filter"]'), 'add'))
    expect(getAll('[data-testid="strategy-group"]')).toHaveLength(2)
    await act(async () => changeSelect(get('[data-testid="strategy-metric-filter"]'), 'mutation_score'))
    expect(get('[data-testid="chart-value-line_coverage-L1"]')).toBeNull()
    expect(get('[data-testid="chart-value-mutation_score-L1"]')).not.toBeNull()
    await act(async () => changeSelect(get('[data-testid="strategy-function-filter"]'), 'sub'))
    expect(get('[data-testid="strategy-comparison-charts"]')).toBeNull()
    expect(get('[data-testid="export-comparison-csv-btn"]').disabled).toBe(true)
  })

  it('renders all 10 SRS v1.2 Appendix D metrics in matrix and charts including execution_duration in seconds (s)', async () => {
    const tenMetricCells = (offset = 0) => [
      cell('structural_validity', 100),
      cell('syntax_validity', 0 + offset),
      cell('pytest_collection', 80),
      cell('runtime_pass_rate', 75),
      cell('line_coverage', 60),
      cell('branch_coverage', 50),
      cell('mutation_score', 40),
      cell('assertion_quality', null),
      cell('execution_duration', 1.25 + offset, { unit: 'seconds' }),
      cell('generation_success_rate', 90),
    ]
    const tenMetricSummary = {
      project_id: 'p1',
      snapshot_id: null,
      methodology: 'Pooled only under identical conditions.',
      total_runs: 4,
      groups: [{
        provider: 'groq',
        model: 'model-10',
        function_name: 'solve',
        status: 'COMPARABLE',
        reasons: [],
        condition_keys: ['k1'],
        strategies_with_valid_samples: ['L1', 'L2'],
        strategies: [
          { strategy: 'L1', runs: 2, completed_runs: 2, metrics: tenMetricCells(0) },
          { strategy: 'L2', runs: 2, completed_runs: 2, metrics: tenMetricCells(0.5) },
        ],
      }],
    }

    await render({ summary: tenMetricSummary })
    const matrix = get('[data-testid="strategy-comparison-matrix"]')
    expect(matrix.textContent).toContain('Structural Validity (%)')
    expect(matrix.textContent).toContain('Syntax Validity (%)')
    expect(matrix.textContent).toContain('Pytest Collection (%)')
    expect(matrix.textContent).toContain('Runtime Pass Rate (%)')
    expect(matrix.textContent).toContain('Statement Coverage (%)')
    expect(matrix.textContent).toContain('Branch Coverage (%)')
    expect(matrix.textContent).toContain('Mutation Score (%)')
    expect(matrix.textContent).toContain('Assertion Quality (%)')
    expect(matrix.textContent).toContain('Execution Duration (s)')
    expect(matrix.textContent).toContain('Generation Success Rate (%)')
    expect(matrix.textContent).toContain('1.25 s')
    expect(get('[data-testid="chart-value-execution_duration-L1"]').textContent).toContain('1.25 s')
    expect(get('[data-testid="chart-value-syntax_validity-L1"]').textContent).toContain('0.0%')
    expect(get('[data-testid="chart-value-assertion_quality-L1"]')).toBeNull()
    expect(matrix.querySelectorAll('[data-kind="na"]')).toHaveLength(2)
  })
})
