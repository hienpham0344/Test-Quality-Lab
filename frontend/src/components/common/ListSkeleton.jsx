export function ListSkeleton({ label, rows = 4, columns = 1, className = '', testId }) {
  return (
    <div role="status" className={className} data-testid={testId}>
      <span className="sr-only">{label}</span>
      <div aria-hidden="true" className="divide-y divide-carbon-700 rounded-lg border border-carbon-700 bg-carbon-850 motion-safe:animate-pulse motion-reduce:animate-none">
        {Array.from({ length: rows }, (_, row) => (
          <div key={row} className="grid min-h-12 items-center gap-4 px-4 py-3 sm:px-5"
            style={{ gridTemplateColumns: columns === 1 ? '1fr' : `2fr repeat(${columns - 1}, minmax(0, 1fr))` }}>
            {Array.from({ length: columns }, (_, column) => (
              <span key={column} className={`h-3 rounded bg-carbon-800 ${column === 0 ? 'w-3/4' : 'w-2/3'}`} />
            ))}
          </div>
        ))}
      </div>
    </div>
  )
}
