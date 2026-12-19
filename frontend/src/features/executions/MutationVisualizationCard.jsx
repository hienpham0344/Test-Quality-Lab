import { useState, useMemo } from 'react'
import { CheckCircle2, Dna, Info, Search, ShieldCheck, X } from 'lucide-react'
import {
  MUTANT_STATUS_DEFINITIONS,
  MUTATION_OPERATORS,
  formatMetricState,
} from './execution-status'

export function MutationVisualizationCard({ mutationScore, mutationDetails }) {
  const [statusFilter, setStatusFilter] = useState('all')
  const [searchQuery, setSearchQuery] = useState('')
  const [showEquationInfo, setShowEquationInfo] = useState(false)

  const mutants = useMemo(() => mutationDetails?.mutants || [], [mutationDetails?.mutants])
  const summary = mutationDetails?.summary || {}

  const killedCount = summary.killed ?? mutants.filter((m) => m.status === 'KILLED').length
  const survivedCount = summary.survived ?? mutants.filter((m) => m.status === 'SURVIVED').length
  const timeoutCount = summary.timeout ?? mutants.filter((m) => m.status === 'TIMEOUT').length
  const errorCount = summary.error ?? mutants.filter((m) => m.status === 'ERROR').length
  const invalidCount = summary.invalid ?? mutants.filter((m) => m.status === 'INVALID').length
  const equivalentCount = summary.equivalent ?? mutants.filter((m) => m.status === 'EQUIVALENT').length

  // SRS v1.2 Appendix D & BR-10: Viable mutant denominator is strictly Killed + Survived
  // (excluding Timeout, Error, Invalid, and confirmed Equivalent mutants).
  const totalViable = killedCount + survivedCount
  const excludedCount = timeoutCount + errorCount + invalidCount + equivalentCount
  const totalMutants = totalViable + excludedCount

  const hasExplicitPool =
    mutants.length > 0 ||
    Object.hasOwn(summary, 'killed') ||
    Object.hasOwn(summary, 'survived')
  const effectiveScore =
    hasExplicitPool && totalViable === 0 && typeof mutationScore === 'number'
      ? 'N/A'
      : mutationScore
  const metric = formatMetricState(effectiveScore, { isRate: true })
  const isNumeric = metric.state === 'numeric' || metric.state === 'zero'

  const filteredMutants = useMemo(() => {
    return mutants.filter((m) => {
      if (statusFilter !== 'all' && m.status !== statusFilter) return false
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase().trim()
        const idMatch = (m.id || '').toLowerCase().includes(q)
        const opMatch = (m.operator || '').toLowerCase().includes(q)
        const diffMatch = ((m.original || '') + ' ' + (m.mutated || '')).toLowerCase().includes(q)
        const killerMatch = (m.killed_by || '').toLowerCase().includes(q)
        if (!idMatch && !opMatch && !diffMatch && !killerMatch) return false
      }
      return true
    })
  }, [mutants, statusFilter, searchQuery])

  return (
    <div
      data-testid="mutation-visualization-card"
      className="space-y-4 rounded-lg border border-carbon-700 bg-carbon-850 p-5"
    >
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-carbon-700 pb-3">
        <div className="flex items-center gap-2.5">
          <Dna size={17} className="text-zinc-300" />
          <h4 className="text-sm font-semibold tracking-tight text-zinc-100">
            Mutation testing &amp; fault analysis
          </h4>
          <span
            data-testid="mutation-status-pill"
            className={`rounded border px-2 py-0.5 text-xs tabular-nums ${metric.badgeClass}`}
          >
            {metric.text}
          </span>
          {metric.state === 'zero' && (
            <span className="font-mono text-[11px] text-zinc-400">(zero distinct from N/A)</span>
          )}
        </div>

        <button
          type="button"
          onClick={() => setShowEquationInfo((v) => !v)}
          className="inline-flex cursor-pointer items-center gap-1 text-xs text-zinc-400 transition hover:text-zinc-100"
          title="Verify mutation metric equation and calculation semantics"
        >
          <Info size={13} />
          <span>{showEquationInfo ? 'Hide Equation' : 'Metric Equation'}</span>
        </button>
      </div>

      {/* Metric Equation Explanation Drawer */}
      {showEquationInfo && (
        <div className="space-y-2 rounded-lg border border-carbon-700 bg-carbon-900 p-3.5 text-xs text-zinc-200">
          <div className="flex items-center gap-1.5 font-semibold text-zinc-100">
            <Info size={14} />
            <span>Mutation Score Equation &amp; Mathematical Semantics (SRS v1.2 Appendix D)</span>
          </div>
          <div className="rounded border border-carbon-700 bg-carbon-950 p-2 font-mono text-[11px] text-zinc-100">
            Mutation Score (%) = [Killed / (Killed + Survived)] &times; 100
          </div>
          <p className="text-[11px] leading-relaxed text-zinc-300">
            Per SRS v1.2 Appendix D &amp; BR-10, the viable mutant denominator is strictly{' '}
            <code className="font-mono text-zinc-100">Killed + Survived</code> —{' '}
            <strong>Timeout</strong>, <strong>Error</strong>, <strong>Invalid</strong>, and confirmed{' '}
            <strong>Equivalent</strong> mutants are excluded from the denominator. When{' '}
            <code className="font-mono text-zinc-100">Killed + Survived = 0</code>, the metric is{' '}
            <code className="font-mono text-zinc-100">N/A</code>. Zero score (<code className="font-mono">0.0%</code>)
            reflects evaluated viable mutants with 0 kills, distinct from <code className="font-mono">N/A</code>.
          </p>
        </div>
      )}

      {/* Segmented Progress Bar */}
      {isNumeric ? (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-medium text-zinc-300">Mutant Breakdown &amp; Elimination Rate</span>
            <div className="flex flex-wrap items-center gap-3 font-mono text-[11px] tabular-nums">
              <span className="font-medium text-emerald-400">{killedCount} Killed</span>
              <span className="font-medium text-amber-400">{survivedCount} Survived</span>
              {timeoutCount > 0 && <span className="font-medium text-red-400">{timeoutCount} Timeout (excl.)</span>}
              {errorCount > 0 && <span className="font-medium text-rose-400">{errorCount} Error (excl.)</span>}
              {invalidCount > 0 && <span className="font-medium text-zinc-400">{invalidCount} Invalid (excl.)</span>}
              {equivalentCount > 0 && <span className="font-medium text-zinc-400">{equivalentCount} Equivalent (excl.)</span>}
              <span className="font-semibold text-zinc-100">({metric.text})</span>
            </div>
          </div>

          <div className="flex h-2.5 w-full overflow-hidden rounded-full border border-carbon-700 bg-carbon-950">
            {totalViable > 0 ? (
              <>
                <div
                  className="h-full bg-emerald-500 transition-all"
                  style={{ width: `${(killedCount / totalViable) * 100}%` }}
                  title={`Killed: ${killedCount}`}
                />
                <div
                  className="h-full bg-amber-500 transition-all"
                  style={{ width: `${(survivedCount / totalViable) * 100}%` }}
                  title={`Survived: ${survivedCount}`}
                />
              </>
            ) : (
              <div className="h-full w-full bg-carbon-800" />
            )}
          </div>
        </div>
      ) : (
        <div className="space-y-1 rounded-lg border border-carbon-700 bg-carbon-900 p-4 text-xs text-zinc-400">
          <p className="font-medium text-zinc-200">Mutation Metric Not Evaluated</p>
          <p className="text-[11px]">
            {metric.state === 'timeout'
              ? 'Execution timed out before mutant synthesis and execution finished.'
              : metric.state === 'failed'
                ? 'Mutation engine encountered an error or syntax invalidity.'
                : hasExplicitPool && totalViable === 0 && totalMutants > 0
                  ? 'No viable (Killed + Survived) mutants remained after excluding Timeout, Error, Invalid, or Equivalent mutants.'
                  : 'Execution has not generated mutants or untrusted execution is pending sandbox signoff.'}
          </p>
        </div>
      )}

      {/* Summary KPI Badges */}
      <div className="grid grid-cols-2 gap-3 text-xs tabular-nums sm:grid-cols-4">
        <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-3">
          <span className="text-[11px] text-zinc-400">Killed Mutants</span>
          <p className="pt-0.5 font-mono font-semibold text-emerald-400 tabular-nums">
            {isNumeric ? `${killedCount} killed` : 'N/A'}
          </p>
        </div>
        <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-3">
          <span className="text-[11px] text-zinc-400">Survived Mutants</span>
          <p className="pt-0.5 font-mono font-semibold text-amber-400 tabular-nums">
            {isNumeric ? `${survivedCount} survived` : 'N/A'}
          </p>
        </div>
        <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-3">
          <span className="text-[11px] text-zinc-400">Viable Pool (Killed + Survived)</span>
          <p className="pt-0.5 font-mono font-semibold text-zinc-100 tabular-nums">
            {isNumeric ? `${totalViable} mutants` : 'N/A'}
          </p>
        </div>
        <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-3">
          <span className="text-[11px] text-zinc-400">Excluded Non-Viable</span>
          <p className="flex items-center gap-1 pt-0.5 font-mono text-zinc-300 tabular-nums">
            <ShieldCheck size={12} className="shrink-0 text-emerald-400" />
            <span>{isNumeric || hasExplicitPool ? `${excludedCount} excluded` : 'Mutmut / AST'}</span>
          </p>
        </div>
      </div>

      {/* Mutants Breakdown Table & Filter Controls */}
      {mutants.length > 0 && (
        <div className="space-y-3 pt-1">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-carbon-700 bg-carbon-900 p-2 text-xs">
            <div className="flex flex-wrap items-center gap-1 tabular-nums">
              <button
                type="button"
                onClick={() => setStatusFilter('all')}
                className={`cursor-pointer rounded px-2 py-0.5 text-[11px] font-medium transition ${
                  statusFilter === 'all'
                    ? 'bg-zinc-100 text-zinc-950'
                    : 'text-zinc-400 hover:bg-carbon-800 hover:text-zinc-100'
                }`}
              >
                All ({mutants.length})
              </button>
              <button
                type="button"
                onClick={() => setStatusFilter('KILLED')}
                className={`cursor-pointer rounded px-2 py-0.5 text-[11px] font-medium transition ${
                  statusFilter === 'KILLED'
                    ? 'bg-emerald-800 text-white'
                    : 'text-zinc-400 hover:bg-carbon-800 hover:text-emerald-300'
                }`}
              >
                Killed ({killedCount})
              </button>
              <button
                type="button"
                onClick={() => setStatusFilter('SURVIVED')}
                className={`cursor-pointer rounded px-2 py-0.5 text-[11px] font-medium transition ${
                  statusFilter === 'SURVIVED'
                    ? 'bg-amber-800 text-white'
                    : 'text-zinc-400 hover:bg-carbon-800 hover:text-amber-300'
                }`}
              >
                Survived ({survivedCount})
              </button>
              {timeoutCount > 0 && (
                <button
                  type="button"
                  onClick={() => setStatusFilter('TIMEOUT')}
                  className={`cursor-pointer rounded px-2 py-0.5 text-[11px] font-medium transition ${
                    statusFilter === 'TIMEOUT'
                      ? 'bg-red-800 text-white'
                      : 'text-zinc-400 hover:bg-carbon-800 hover:text-red-300'
                  }`}
                >
                  Timeout ({timeoutCount})
                </button>
              )}
              {errorCount > 0 && (
                <button
                  type="button"
                  onClick={() => setStatusFilter('ERROR')}
                  className={`cursor-pointer rounded px-2 py-0.5 text-[11px] font-medium transition ${
                    statusFilter === 'ERROR'
                      ? 'bg-rose-800 text-white'
                      : 'text-zinc-400 hover:bg-carbon-800 hover:text-rose-300'
                  }`}
                >
                  Error ({errorCount})
                </button>
              )}
              {equivalentCount > 0 && (
                <button
                  type="button"
                  onClick={() => setStatusFilter('EQUIVALENT')}
                  className={`cursor-pointer rounded px-2 py-0.5 text-[11px] font-medium transition ${
                    statusFilter === 'EQUIVALENT'
                      ? 'bg-carbon-700 text-white'
                      : 'text-zinc-400 hover:bg-carbon-800 hover:text-zinc-200'
                  }`}
                >
                  Equivalent ({equivalentCount})
                </button>
              )}
            </div>

            <div className="relative">
              <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-zinc-400" />
              <input
                type="text"
                placeholder="Search mutants..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-40 rounded border border-carbon-600 bg-carbon-950 py-0.5 pl-7 pr-6 text-[11px] text-zinc-100 placeholder-zinc-500 focus:border-zinc-400 focus:outline-none"
              />
              {searchQuery && (
                <button
                  type="button"
                  onClick={() => setSearchQuery('')}
                  className="absolute right-1.5 top-1/2 -translate-y-1/2 text-zinc-400 hover:text-white"
                  aria-label="Clear search"
                >
                  <X size={11} />
                </button>
              )}
            </div>
          </div>

          {filteredMutants.length === 0 ? (
            <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-4 text-center text-xs italic text-zinc-500">
              No mutants match the selected filters.
            </div>
          ) : (
            <div className="overflow-hidden rounded-lg border border-carbon-700">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-carbon-700 bg-carbon-900 text-[11px] text-zinc-400">
                  <tr>
                    <th className="px-3 py-2 font-medium">Mutant ID</th>
                    <th className="px-3 py-2 font-medium">Operator</th>
                    <th className="px-3 py-2 font-medium">Line</th>
                    <th className="px-3 py-2 font-medium">Transformation</th>
                    <th className="px-3 py-2 font-medium">Status</th>
                    <th className="px-3 py-2 font-medium">Killed By / Detail</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-carbon-700/80 font-mono text-[11px] tabular-nums">
                  {filteredMutants.map((m) => {
                    const statusDef = MUTANT_STATUS_DEFINITIONS[m.status] || MUTANT_STATUS_DEFINITIONS.SURVIVED
                    const opDef = MUTATION_OPERATORS[m.operator]

                    return (
                      <tr key={m.id} className="transition hover:bg-carbon-800/70">
                        <td className="px-3 py-2 font-medium text-zinc-100">
                          <span>{m.id}</span>
                        </td>
                        <td className="px-3 py-2">
                          <span
                            className="rounded border border-carbon-600 bg-carbon-800 px-1.5 py-0.5 font-sans text-[10px] text-zinc-300"
                            title={opDef?.name || m.operator}
                          >
                            {m.operator || 'AOR'}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-zinc-400">
                          <span>L{m.line ?? '—'}</span>
                        </td>
                        <td className="px-3 py-2 text-zinc-200">
                          <div className="flex items-center gap-1.5 font-mono">
                            <span className="rounded bg-red-950/60 px-1 text-red-300">
                              {m.original || '—'}
                            </span>
                            <span className="text-zinc-500">&rarr;</span>
                            <span className="rounded bg-emerald-950/60 px-1 text-emerald-300">
                              {m.mutated || '—'}
                            </span>
                          </div>
                        </td>
                        <td className="px-3 py-2">
                          <span
                            className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[10px] font-semibold ${statusDef.badgeClass}`}
                          >
                            {statusDef.label}
                          </span>
                        </td>
                        <td className="px-3 py-2 font-sans text-zinc-400">
                          {m.status === 'KILLED' ? (
                            <div className="flex items-center gap-1 text-emerald-300">
                              <CheckCircle2 size={11} className="shrink-0" />
                              <span className="max-w-[160px] truncate font-mono text-[11px]">
                                {m.killed_by || 'Test suite failure'}
                              </span>
                            </div>
                          ) : m.status === 'TIMEOUT' ? (
                            <span className="text-[11px] text-amber-300">Timeout (excluded from score)</span>
                          ) : m.status === 'ERROR' || m.status === 'INVALID' ? (
                            <span className="text-[11px] text-red-300">Invalid / error (excluded)</span>
                          ) : m.status === 'EQUIVALENT' ? (
                            <span className="text-[11px] text-zinc-400">Equivalent (excluded per BR-10)</span>
                          ) : (
                            <span className="text-[11px] italic text-amber-300/90">
                              Undetected by test suite
                            </span>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
