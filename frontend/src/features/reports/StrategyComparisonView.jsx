import { useMemo, useState } from 'react'
import { AlertCircle, Download, Loader2, RefreshCw } from 'lucide-react'
import { STRATEGY_KEYS } from './report-metrics'
import { StrategyComparabilityNotice } from './StrategyComparabilityNotice'
import { StrategyComparisonCharts } from './StrategyComparisonCharts'
import { StrategyComparisonMatrix } from './StrategyComparisonMatrix'

const selectClass =
  'rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none'

/**
 * FR-EVL-006 / FR-RPT-004 / FE-03 / BR-11: renders `GET /reports/strategy-summary` as returned. One block per
 * (provider, model, function) group with the server's comparability status, the methodology note, the table
 * and (for COMPARABLE groups only) charts. Neutral filter controls align displayed groups/strategies 1:1 with
 * the exported strategy CSV. Nothing here computes, compares or ranks strategies.
 */
export function StrategyComparisonView({
  summary,
  isLoading = false,
  error = null,
  errorMessage = '',
  onRetry = () => {},
  onExportCsv = () => {},
  exporting = false,
  snapshots = [],
  selectedSnapshotId = 'ALL',
  onSnapshotChange = null,
}) {
  const [selectedModel, setSelectedModel] = useState('ALL')
  const [baselineStrategy, setBaselineStrategy] = useState('L1')
  const [selectedStrategies, setSelectedStrategies] = useState(STRATEGY_KEYS)

  const uniqueModels = useMemo(() => {
    const groups = summary?.groups ?? []
    return [...new Set(groups.map((group) => group.model).filter(Boolean))]
  }, [summary?.groups])

  const effectiveModel =
    selectedModel !== 'ALL' && uniqueModels.includes(selectedModel) ? selectedModel : 'ALL'

  const filteredGroups = useMemo(() => {
    const groups = summary?.groups ?? []
    const modelScoped =
      effectiveModel === 'ALL' ? groups : groups.filter((group) => group.model === effectiveModel)
    return modelScoped.map((group) => ({
      ...group,
      strategies: (group.strategies ?? []).filter((row) => selectedStrategies.includes(row.strategy)),
    }))
  }, [summary?.groups, effectiveModel, selectedStrategies])

  const visibleStrategiesCount = useMemo(
    () => filteredGroups.reduce((acc, group) => acc + group.strategies.length, 0),
    [filteredGroups],
  )

  function toggleStrategy(strategyKey) {
    setSelectedStrategies((prev) => {
      const nextSet = new Set(prev)
      if (nextSet.has(strategyKey)) {
        nextSet.delete(strategyKey)
      } else {
        nextSet.add(strategyKey)
      }
      return STRATEGY_KEYS.filter((key) => nextSet.has(key))
    })
  }

  function handleExportClick() {
    onExportCsv({
      model: effectiveModel === 'ALL' ? undefined : effectiveModel,
      baselineStrategy,
      strategies: selectedStrategies,
    })
  }

  let content
  if (isLoading) {
    content = (
      <p data-testid="strategy-summary-loading" aria-busy="true" className="text-sm text-slate-400">
        Loading strategy summary…
      </p>
    )
  } else if (error) {
    content = (
      <div
        data-testid="strategy-summary-error"
        role="alert"
        className="rounded-xl border border-rose-800/80 bg-rose-950/30 p-5 text-center"
      >
        <AlertCircle size={24} className="mx-auto mb-2 text-rose-400" aria-hidden="true" />
        <p className="text-xs text-rose-200">{errorMessage}</p>
        <button
          type="button"
          onClick={onRetry}
          className="mt-3 inline-flex items-center gap-2 rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-700"
        >
          <RefreshCw size={13} aria-hidden="true" /> Retry
        </button>
      </div>
    )
  } else if (!summary?.groups?.length) {
    content = (
      <div
        data-testid="strategy-summary-empty"
        className="rounded-xl border border-dashed border-slate-800 bg-slate-900/50 p-8 text-center"
      >
        <h3 className="text-sm font-semibold text-white">No runs to summarise yet</h3>
        <p className="mt-1 text-xs text-slate-400">
          Strategy groups appear once generation runs exist for this project.
        </p>
      </div>
    )
  } else {
    content = (
      <div className="space-y-5">
        <div
          data-testid="strategy-comparison-controls"
          className="flex flex-wrap items-end gap-4 rounded-xl border border-slate-800 bg-slate-900/70 p-3.5 text-xs"
        >
          {onSnapshotChange && snapshots.length > 0 && (
            <div>
              <label htmlFor="strategy-snapshot-select" className="mb-1 block text-[11px] font-medium text-slate-400">
                Snapshot scope
              </label>
              <select
                id="strategy-snapshot-select"
                data-testid="strategy-snapshot-select"
                value={selectedSnapshotId}
                onChange={(event) => onSnapshotChange(event.target.value)}
                className={selectClass}
              >
                <option value="ALL">All snapshots</option>
                {snapshots.map((snap, idx) => (
                  <option key={snap.id} value={snap.id}>
                    {snap.snapshot_number ? `Snapshot #${snap.snapshot_number}` : `Snapshot #${idx + 1}`}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div>
            <label htmlFor="strategy-model-filter" className="mb-1 block text-[11px] font-medium text-slate-400">
              Model filter
            </label>
            <select
              id="strategy-model-filter"
              data-testid="strategy-model-filter"
              value={effectiveModel}
              onChange={(event) => setSelectedModel(event.target.value)}
              className={selectClass}
            >
              <option value="ALL">All models</option>
              {uniqueModels.map((model) => (
                <option key={model} value={model}>
                  {model}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="strategy-baseline-select" className="mb-1 block text-[11px] font-medium text-slate-400">
              Reference strategy
            </label>
            <select
              id="strategy-baseline-select"
              data-testid="strategy-baseline-select"
              value={baselineStrategy}
              onChange={(event) => setBaselineStrategy(event.target.value)}
              className={selectClass}
            >
              {STRATEGY_KEYS.map((key) => (
                <option key={key} value={key}>
                  {key}
                </option>
              ))}
            </select>
          </div>

          <div>
            <span className="mb-1 block text-[11px] font-medium text-slate-400">Included strategies</span>
            <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Included strategies">
              {STRATEGY_KEYS.map((key) => {
                const active = selectedStrategies.includes(key)
                return (
                  <button
                    key={key}
                    type="button"
                    data-testid={`strategy-toggle-${key}`}
                    aria-pressed={active}
                    onClick={() => toggleStrategy(key)}
                    className={`rounded-md border px-2.5 py-1 font-mono text-xs transition cursor-pointer ${
                      active
                        ? 'border-indigo-700 bg-indigo-950/70 text-indigo-200'
                        : 'border-slate-700 bg-slate-950 text-slate-500 hover:text-slate-300'
                    }`}
                  >
                    {key}
                  </button>
                )
              })}
            </div>
          </div>
        </div>

        <p
          data-testid="strategy-methodology"
          className="rounded-lg border border-slate-800 bg-slate-950/50 p-3 text-xs text-slate-400"
        >
          <span className="font-semibold text-slate-300">Methodology: </span>
          {summary.methodology}
        </p>

        {visibleStrategiesCount === 0 ? (
          <div
            data-testid="strategy-filter-empty"
            className="rounded-xl border border-dashed border-slate-800 bg-slate-900/50 p-6 text-center text-xs text-slate-400"
          >
            No strategies match the current filter selection. Enable one or more strategies (L1–L5) above to view summary rows.
          </div>
        ) : (
          filteredGroups
            .filter((group) => group.strategies.length > 0)
            .map((group) => (
              <article
                key={`${group.provider}/${group.model}/${group.function_name}`}
                data-testid="strategy-group"
                className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/80 p-4"
              >
                <h3 className="text-sm font-semibold text-white">
                  {group.provider}/{group.model} <span className="text-slate-500">·</span>{' '}
                  <span className="font-mono">{group.function_name}</span>
                </h3>
                <StrategyComparabilityNotice group={group} />
                <StrategyComparisonMatrix group={group} />
                <StrategyComparisonCharts group={group} />
              </article>
            ))
        )}
      </div>
    )
  }

  const exportDisabled =
    exporting ||
    !summary?.total_runs ||
    (Boolean(summary?.groups?.length) && visibleStrategiesCount === 0)

  return (
    <section
      data-tour="reports-comparison"
      data-testid="strategy-comparison-view"
      className="space-y-4"
      aria-label="Strategy comparison"
    >
      <div className="flex flex-col gap-3 rounded-xl border border-slate-800 bg-slate-900/90 p-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-sm font-semibold text-white">Strategy comparison (L1–L5)</h2>
          <p className="text-xs text-slate-400">
            Values come from the server, grouped by model and function. Coverage describes executed code, not absolute test quality.
          </p>
        </div>
        <button
          type="button"
          onClick={handleExportClick}
          disabled={exportDisabled}
          data-testid="export-comparison-csv-btn"
          className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {exporting ? (
            <Loader2 size={13} className="animate-spin" aria-hidden="true" />
          ) : (
            <Download size={13} aria-hidden="true" />
          )}
          Export strategy CSV
        </button>
      </div>
      {content}
    </section>
  )
}
