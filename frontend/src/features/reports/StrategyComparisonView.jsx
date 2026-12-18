import { useMemo, useState } from 'react'
import { AlertCircle, Download, Loader2, RefreshCw } from 'lucide-react'
import { STRATEGY_KEYS } from './report-metrics'
import { StrategyComparabilityNotice } from './StrategyComparabilityNotice'
import { StrategyComparisonCharts } from './StrategyComparisonCharts'
import { StrategyComparisonMatrix } from './StrategyComparisonMatrix'

const selectClass =
  'rounded-md border border-carbon-600 bg-carbon-950 px-2.5 py-1.5 text-xs text-zinc-100 focus:border-zinc-400 focus:outline-none'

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
      <p data-testid="strategy-summary-loading" aria-busy="true" className="text-sm text-zinc-400">
        Loading strategy summary…
      </p>
    )
  } else if (error) {
    content = (
      <div
        data-testid="strategy-summary-error"
        role="alert"
        className="rounded-lg border border-red-800 bg-red-950/30 p-5 text-center"
      >
        <AlertCircle size={24} className="mx-auto mb-2 text-red-400" aria-hidden="true" />
        <p className="text-xs text-red-200">{errorMessage}</p>
        <button
          type="button"
          onClick={onRetry}
          className="mt-3 inline-flex cursor-pointer items-center gap-2 rounded-md border border-carbon-600 bg-carbon-800 px-3 py-1.5 text-xs font-medium text-zinc-100 hover:bg-carbon-700"
        >
          <RefreshCw size={13} aria-hidden="true" /> Retry
        </button>
      </div>
    )
  } else if (!summary?.groups?.length) {
    content = (
      <div
        data-testid="strategy-summary-empty"
        className="rounded-lg border border-dashed border-carbon-700 bg-carbon-850 p-6 text-center"
      >
        <h3 className="text-sm font-semibold text-zinc-100">No runs to summarise yet</h3>
        <p className="mt-1 text-xs text-zinc-400">
          Strategy groups appear once generation runs exist for this project.
        </p>
      </div>
    )
  } else {
    content = (
      <div className="space-y-5">
        <div
          data-testid="strategy-comparison-controls"
          className="flex flex-wrap items-end gap-4 rounded-lg border border-carbon-700 bg-carbon-850 p-3.5 text-xs"
        >
          {onSnapshotChange && snapshots.length > 0 && (
            <div>
              <label htmlFor="strategy-snapshot-select" className="mb-1 block text-[11px] font-medium text-zinc-400">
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
            <label htmlFor="strategy-model-filter" className="mb-1 block text-[11px] font-medium text-zinc-400">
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
            <label htmlFor="strategy-baseline-select" className="mb-1 block text-[11px] font-medium text-zinc-400">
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
            <span className="mb-1 block text-[11px] font-medium text-zinc-400">Included strategies</span>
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
                    className={`cursor-pointer rounded-md border px-2.5 py-1 font-mono text-xs transition ${
                      active
                        ? 'border-carbon-600 bg-zinc-100 font-medium text-zinc-950'
                        : 'border-carbon-600 bg-carbon-950 text-zinc-400 hover:text-zinc-200'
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
          className="rounded-lg border border-carbon-700 bg-carbon-900 p-3 text-xs text-zinc-400"
        >
          <span className="font-semibold text-zinc-300">Methodology: </span>
          {summary.methodology}
        </p>

        {visibleStrategiesCount === 0 ? (
          <div
            data-testid="strategy-filter-empty"
            className="rounded-lg border border-dashed border-carbon-700 bg-carbon-850 p-6 text-center text-xs text-zinc-400"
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
                className="space-y-3 rounded-lg border border-carbon-700 bg-carbon-850 p-4"
              >
                <h3 className="text-sm font-semibold text-zinc-100">
                  {group.provider}/{group.model} <span className="text-zinc-500">·</span>{' '}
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
      <div className="flex flex-col gap-3 rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-sm font-semibold text-zinc-100">Strategy comparison (L1–L5)</h2>
          <p className="text-xs text-zinc-400">
            Values come from the server, grouped by model and function across all 10 SRS v1.2 Appendix D metrics. Coverage describes executed code, not absolute test quality.
          </p>
        </div>
        <button
          type="button"
          onClick={handleExportClick}
          disabled={exportDisabled}
          data-testid="export-comparison-csv-btn"
          className="inline-flex min-h-9 cursor-pointer items-center gap-1.5 rounded-md bg-zinc-100 px-3 py-1.5 text-xs font-medium text-zinc-950 hover:bg-white disabled:cursor-not-allowed disabled:opacity-50"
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
