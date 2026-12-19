import { renderToStaticMarkup } from 'react-dom/server'
import { JSDOM } from 'jsdom'
import { describe, expect, it } from 'vitest'
import { Badge, Card } from '../../src/components/common'
import { ListSkeleton } from '../../src/components/common/ListSkeleton'

function render(element) {
  return JSDOM.fragment(renderToStaticMarkup(element)).firstElementChild
}

describe('Carbon primitives', () => {
  it.each([
    [{}, 'p-5'], [{ compact: true }, 'p-4'], [{ variant: 'compact' }, 'p-4'],
    [{ flush: true, compact: true }, 'p-0'], [{ variant: 'flush', compact: true }, 'p-0'],
  ])('selects one padding for %j without leaking component props', (props, padding) => {
    const card = render(<Card {...props} className="extra" data-id="root">Content</Card>)
    expect([...card.classList].filter((token) => token.startsWith('p-'))).toEqual([padding])
    expect(card.classList.contains('extra')).toBe(true)
    expect(card.dataset.id).toBe('root')
    expect(card.matches('[flush], [compact], [variant]')).toBe(false)
  })

  it('renders five distinct badge states and falls back to neutral for unknown variants', () => {
    const styles = ['neutral', 'info', 'success', 'warning', 'danger'].map((variant) => (
      render(<Badge variant={variant} />).className
    ))
    expect(new Set(styles).size).toBe(5)
    for (const variant of [undefined, 'unknown', 'constructor']) {
      const badge = render(<Badge variant={variant} title="Count">0</Badge>)
      expect(badge.tagName).toBe('SPAN')
      expect(badge.className).toBe(styles[0])
      expect(badge.classList.contains('tabular-nums')).toBe(true)
      expect(badge.textContent).toBe('0')
      expect(badge.title).toBe('Count')
    }
  })

  it('announces the skeleton once while hiding its visual rows and columns', () => {
    const skeleton = render(<ListSkeleton label="Loading projects" columns={3} testId="projects" />)
    expect(skeleton.matches('[role="status"][data-testid="projects"]')).toBe(true)
    expect(skeleton.querySelector('.sr-only').textContent).toBe('Loading projects')
    const grid = skeleton.querySelector('[aria-hidden="true"]')
    expect(grid.classList.contains('motion-reduce:animate-none')).toBe(true)
    expect(grid.children).toHaveLength(4)
    for (const row of grid.children) expect(row.children).toHaveLength(3)
  })
})
