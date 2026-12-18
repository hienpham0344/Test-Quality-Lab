// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ColumnMappingCard } from '../../src/features/datasets/ColumnMappingCard'

describe('ColumnMappingCard (FR-CSV-002 / M07)', () => {
  let container
  let root
  const headers = ['task_id', 'func_name', 'py_source', 'expected']
  const sampleRow = ['P01', 'square', 'def square(x): return x * x', '25']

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

  it('flags duplicate target column mappings as blocking errors and marks affected selects invalid', async () => {
    const onMappingChange = vi.fn()
    await act(async () => {
      root.render(
        <ColumnMappingCard
          headers={headers}
          sampleRow={sampleRow}
          mapping={{ function_name: 'func_name', task_id: 'func_name' }}
          onMappingChange={onMappingChange}
        />,
      )
    })

    const dupBanner = container.querySelector('[data-testid="mapping-duplicates"]')
    expect(dupBanner).not.toBeNull()
    expect(dupBanner.textContent).toContain('Duplicate column mapping blocks import')
    expect(dupBanner.textContent).toContain('func_name')
    expect(container.querySelector('#mapping-function_name').getAttribute('aria-invalid')).toBe('true')
    expect(container.querySelector('#mapping-task_id').getAttribute('aria-invalid')).toBe('true')
    expect(container.textContent).not.toContain('Column mapping is valid.')
  })

  it('shows valid status and triggers auto-detect mapping without duplicates', async () => {
    let currentMapping = {}
    const rerender = async (mapping) => {
      currentMapping = mapping
      await act(async () => {
        root.render(
          <ColumnMappingCard
            headers={headers}
            sampleRow={sampleRow}
            mapping={currentMapping}
            onMappingChange={(next) => { void rerender(next) }}
          />,
        )
      })
    }

    await rerender({})
    const autoBtn = [...container.querySelectorAll('button')].find((b) => b.textContent.includes('Auto-detect mapping'))
    await act(async () => autoBtn.click())

    expect(currentMapping.function_name).toBe('func_name')
    expect(currentMapping.task_id).toBe('task_id')
    expect(container.querySelector('[data-testid="mapping-duplicates"]')).toBeNull()
    expect(container.textContent).toContain('Column mapping is valid.')
  })
})
