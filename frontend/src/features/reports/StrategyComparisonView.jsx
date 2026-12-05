import { AlertCircle, Download, Loader2, RefreshCw } from 'lucide-react'
import { StrategyComparabilityNotice } from './StrategyComparabilityNotice'
import { StrategyComparisonCharts } from './StrategyComparisonCharts'
import { StrategyComparisonMatrix } from './StrategyComparisonMatrix'

/**
 * FR-EVL-006 / FR-RPT-004 / BR-11: renders `GET /reports/strategy-summary` as returned. One block per
 * (provider, model, function) group with the server's comparability status, the methodology note, the table
 * and (for COMPARABLE groups only) charts. Nothing here computes, compares or ranks strategies.
 */
export function StrategyComparisonView({
  summary,
  isLoading = false,
  error = null,
  errorMessage = '',
  onRetry = () => {},
  onExportCsv = () => {},
  exporting = false,
}) {
  let content
  if (isLoading) {
    content = <p data-testid="strategy-summary-loading" aria-busy="true" className="text-sm text-slate-400">Loading strategy summary…</p>
  } else if (error) {
    content = (
      <div data-testid="strategy-summary-error" role="alert" className="rounded-xl border border-rose-800/80 bg-rose-950/30 p-5 text-center">
        <AlertCircle size={24} className="mx-auto mb-2 text-rose-400" aria-hidden="true" />
        <p className="text-xs text-rose-200">{errorMessage}</p>
        <button type="button" onClick={onRetry}
          className="mt-3 inline-flex items-center gap-2 rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-700">
          <RefreshCw size={13} aria-hidden="true" /> Retry
        </button>
      </div>
    )
  } else if (!summary?.groups?.length) {
    content = (
      <div data-testid="strategy-summary-empty" className="rounded-xl border border-dashed border-slate-800 bg-slate-900/50 p-8 text-center">
        <h3 className="text-sm font-semibold text-white">No runs to summarise yet</h3>
        <p className="mt-1 text-xs text-slate-400">Strategy groups appear once generation runs exist for this project.</p>
      </div>
    )
  } else {
    content = (
      <div className="space-y-5">
        <p data-testid="strategy-methodology" className="rounded-lg border border-slate-800 bg-slate-950/50 p-3 text-xs text-slate-400">
          <span className="font-semibold text-slate-300">Methodology: </span>{summary.methodology}
        </p>
        {summary.groups.map((group) => (
          <article key={`${group.provider}/${group.model}/${group.function_name}`} data-testid="strategy-group"
            className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/80 p-4">
            <h3 className="text-sm font-semibold text-white">
              {group.provider}/{group.model} <span className="text-slate-500">·</span> <span className="font-mono">{group.function_name}</span>
            </h3>
            <StrategyComparabilityNotice group={group} />
            <StrategyComparisonMatrix group={group} />
            <StrategyComparisonCharts group={group} />
          </article>
        ))}
      </div>
    )
  }

  return (
    <section data-tour="reports-comparison" data-testid="strategy-comparison-view" className="space-y-4" aria-label="Strategy comparison">
      <div className="flex flex-col gap-3 rounded-xl border border-slate-800 bg-slate-900/90 p-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-sm font-semibold text-white">Strategy comparison (L1–L5)</h2>
          <p className="text-xs text-slate-400">
            Values come from the server, grouped by model and function. Coverage describes executed code, not absolute test quality.
          </p>
        </div>
        <button type="button" onClick={onExportCsv} disabled={exporting || !summary?.total_runs}
          data-testid="export-comparison-csv-btn"
          className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50">
          {exporting ? <Loader2 size={13} className="animate-spin" aria-hidden="true" /> : <Download size={13} aria-hidden="true" />}
          Export strategy CSV
        </button>
      </div>
      {content}
    </section>
  )
}
