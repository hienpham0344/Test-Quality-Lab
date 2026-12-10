// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ResultsFiltersBar } from '../../src/features/reports/ResultsFiltersBar'
import { EMPTY_HISTORY_FILTERS } from '../../src/features/reports/report-metrics'

let container
let root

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

const render = (props) => act(async () => root.render(<ResultsFiltersBar filters={EMPTY_HISTORY_FILTERS} {...props} />))
const get = (selector) => container.querySelector(selector)

function change(element, value) {
  const proto = element instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype
  Object.getOwnPropertyDescriptor(proto, 'value').set.call(element, value)
  element.dispatchEvent(new Event(element instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }))
}

describe('ResultsFiltersBar (FR-RPT-003, FR-RPT-005)', () => {
  it('offers the server filters with neutral L1-L5 options and tour anchors', async () => {
    await render({ availableModels: ['m-a'], availableProviders: ['groq'], total: 3 })
    const strategies = [...get('[data-testid="filter-strategy-select"]').options].map((option) => option.textContent)
    expect(strategies).toEqual(['All strategies', 'L1', 'L2', 'L3', 'L4', 'L5'])
    const statuses = [...get('[data-testid="filter-status-select"]').options].map((option) => option.value)
    expect(statuses).toEqual(['ALL', 'QUEUED', 'RUNNING', 'COMPLETED', 'FAILED', 'TIMEOUT', 'CANCELLED'])
    expect(get('[data-testid="filter-provider-select"]').textContent).toContain('groq')
    expect(get('[data-testid="filter-model-select"]').textContent).toContain('m-a')
    expect(get('[data-testid="history-total"]').textContent).toBe('3 matching runs')
    expect(get('[data-tour="reports-filters"]')).not.toBeNull()
    expect(get('[data-tour="reports-export"]')).not.toBeNull()
    expect(get('[data-testid="reset-filters-btn"]')).toBeNull()
  })

  it('reports every filter change to the parent', async () => {
    const onFilterChange = vi.fn()
    await render({ onFilterChange })
    await act(async () => change(get('[data-testid="filter-status-select"]'), 'TIMEOUT'))
    expect(onFilterChange).toHaveBeenLastCalledWith({ ...EMPTY_HISTORY_FILTERS, status: 'TIMEOUT' })
    await act(async () => change(get('[data-testid="filter-function-input"]'), 'parse'))
    expect(onFilterChange).toHaveBeenLastCalledWith({ ...EMPTY_HISTORY_FILTERS, functionName: 'parse' })
    await act(async () => change(get('[data-testid="filter-from-input"]'), '2026-01-01'))
    expect(onFilterChange).toHaveBeenLastCalledWith({ ...EMPTY_HISTORY_FILTERS, from: '2026-01-01' })
  })

  it('shows server field errors beside the inputs and the reset action', async () => {
    const onResetFilters = vi.fn()
    await render({ filters: { ...EMPTY_HISTORY_FILTERS, from: '2026-02-01', to: '2026-01-01' }, fieldErrors: { from: 'Must be <= to' }, onResetFilters })
    const from = get('[data-testid="filter-from-input"]')
    expect(from.getAttribute('aria-invalid')).toBe('true')
    expect(get(`#${from.getAttribute('aria-describedby')}`).textContent).toBe('Must be <= to')
    await act(async () => get('[data-testid="reset-filters-btn"]').click())
    expect(onResetFilters).toHaveBeenCalledOnce()
  })

  it('triggers server exports, disables them while exporting and says the CSV follows the filters', async () => {
    const onExportRunsCsv = vi.fn()
    const onExportStrategyCsv = vi.fn()
    await render({ onExportRunsCsv, onExportStrategyCsv, filters: { ...EMPTY_HISTORY_FILTERS, provider: 'groq' } })
    await act(async () => get('[data-testid="export-runs-csv-btn"]').click())
    await act(async () => get('[data-testid="export-strategy-csv-btn"]').click())
    expect(onExportRunsCsv).toHaveBeenCalledOnce()
    expect(onExportStrategyCsv).toHaveBeenCalledOnce()
    expect(get('[data-testid="export-filter-note"]').textContent).toContain('match the filters')
    await render({ exporting: 'runs' })
    expect(get('[data-testid="export-runs-csv-btn"]').disabled).toBe(true)
    expect(get('[data-testid="export-strategy-csv-btn"]').disabled).toBe(true)
  })
})
