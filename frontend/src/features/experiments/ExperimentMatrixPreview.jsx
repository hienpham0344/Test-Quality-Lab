import {
  AlertCircle,
  AlertTriangle,
  Calculator,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Copy,
  Download,
  Edit2,
  FileCode2,
  Grid,
  Layers,
  List,
  Search,
  SlidersHorizontal,
} from 'lucide-react'
import { useMemo, useState } from 'react'
import {
  ALL_STRATEGY_KEYS,
  exportPlanToCsv,
  generateRunCombinations,
  RUN_LIMIT,
  STRATEGY_TAXONOMY,
  validateExperimentInput,
} from './matrix-calculator'

const PAGE_SIZE = 25
const runCountFormatter = new Intl.NumberFormat('en-US')

export function ExperimentMatrixPreview({
  source = null,
  sourceLabel = '',
  dataset = null,
  inputMode = 'PYTHON_SOURCE',
  functions = [],
  models = [],
  strategies = [],
  repeats = 1,
  runLimit = RUN_LIMIT,
  onEditStep = null,
  className = '',
}) {
  const [viewMode, setViewMode] = useState('grid') // 'grid' | 'plan'
  const [searchQuery, setSearchQuery] = useState('')
  const [strategyFilter, setStrategyFilter] = useState('ALL')
  const [currentPage, setCurrentPage] = useState(1)
  const [copied, setCopied] = useState(false)

  // Validation
  const validation = useMemo(() => {
    return validateExperimentInput({
      source,
      dataset,
      inputMode,
      functions,
      models,
      strategies,
      repeats,
      runLimit,
    })
  }, [source, dataset, inputMode, functions, models, strategies, repeats, runLimit])

  const { isValid, errors, expectedRuns, cleanRepeats } = validation

  // Generate full run plan combinations
  const allCombinations = useMemo(() => {
    return generateRunCombinations({
      functions,
      models,
      strategies,
      repeats: cleanRepeats,
    })
  }, [functions, models, strategies, cleanRepeats])

  // Filtered combinations for Planned Runs view
  const filteredCombinations = useMemo(() => {
    const query = searchQuery.trim().toLowerCase()
    return allCombinations.filter((item) => {
      const matchesStrategy = strategyFilter === 'ALL' || item.strategyCode === strategyFilter
      if (!matchesStrategy) return false
      if (!query) return true
      return (
        item.functionName.toLowerCase().includes(query) ||
        item.model.toLowerCase().includes(query) ||
        item.strategyCode.toLowerCase().includes(query) ||
        item.strategyName.toLowerCase().includes(query)
      )
    })
  }, [allCombinations, searchQuery, strategyFilter])

  // Pagination for Planned Runs
  const totalPages = Math.max(1, Math.ceil(filteredCombinations.length / PAGE_SIZE))
  const paginatedCombinations = useMemo(() => {
    const start = (currentPage - 1) * PAGE_SIZE
    return filteredCombinations.slice(start, start + PAGE_SIZE)
  }, [filteredCombinations, currentPage])

  // Copy Plan JSON
  const handleCopyJson = async () => {
    try {
      const payload = {
        inputMode,
        source: source ? { id: source.id, revision: source.revision } : null,
        dataset: dataset ? { id: dataset.id, revision: dataset.revision } : null,
        functions,
        models,
        strategies,
        repeats: cleanRepeats,
        totalRuns: expectedRuns,
        combinations: allCombinations,
      }
      await navigator.clipboard.writeText(JSON.stringify(payload, null, 2))
      setCopied(true)
      setTimeout(() => setCopied(false), 2500)
    } catch {
      // Fallback if clipboard permission fails
    }
  }

  // Export Plan CSV
  const handleDownloadCsv = () => {
    const csvContent = exportPlanToCsv(allCombinations, {
      sourceFilename: sourceLabel || source?.id,
      sourceRevision: source?.revision,
      datasetId: dataset?.id,
      datasetRevision: dataset?.revision,
      totalRuns: expectedRuns,
    })
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.setAttribute('download', `experiment-matrix-plan-${source?.id || dataset?.id || 'draft'}.csv`)
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    URL.revokeObjectURL(url)
  }

  const chosenStrategies = ALL_STRATEGY_KEYS.filter((s) => strategies.includes(s))

  return (
    <div
      data-testid="experiment-matrix-preview"
      className={`space-y-6 rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-6 ${className}`}
    >
      {/* Header & Status */}
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-carbon-700 pb-4">
        <div>
          <div className="flex items-center gap-2">
            <h3 className="text-lg font-semibold tracking-tight text-zinc-100">
              Experiment Matrix Preview
            </h3>
            {isValid ? (
              <span
                data-testid="matrix-status-valid"
                className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-0.5 text-xs font-medium text-emerald-300"
              >
                <CheckCircle2 size={13} aria-hidden="true" /> Valid Configuration
              </span>
            ) : expectedRuns > runLimit ? (
              <span
                data-testid="matrix-status-limit-exceeded"
                className="inline-flex items-center gap-1 rounded-full border border-red-500/40 bg-red-500/10 px-2.5 py-0.5 text-xs font-medium text-red-300"
              >
                <AlertCircle size={13} aria-hidden="true" /> Exceeds 1,000 Limit
              </span>
            ) : (
              <span
                data-testid="matrix-status-invalid"
                className="inline-flex items-center gap-1 rounded-full border border-amber-500/40 bg-amber-500/10 px-2.5 py-0.5 text-xs font-medium text-amber-300"
              >
                <AlertTriangle size={13} aria-hidden="true" /> Invalid Configuration
              </span>
            )}
          </div>
          <p className="mt-1 text-xs text-zinc-400">
            Preview of configured Python functions, prompt strategies (L1–L5), LLM models, and planned test runs.
          </p>
        </div>

        {/* Plan Export & Copy Actions */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            data-testid="matrix-copy-json"
            onClick={handleCopyJson}
            disabled={!allCombinations.length}
            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-carbon-700 bg-carbon-800 px-3 text-xs font-medium text-zinc-200 hover:bg-carbon-700 focus-visible:outline-2 focus-visible:outline-[#e4e4e7] disabled:opacity-40"
            title="Copy experiment execution plan as JSON"
          >
            {copied ? <Check size={14} className="text-emerald-400" /> : <Copy size={14} />}
            {copied ? 'Copied JSON' : 'Copy JSON'}
          </button>
          <button
            type="button"
            data-testid="matrix-export-csv"
            onClick={handleDownloadCsv}
            disabled={!allCombinations.length}
            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-carbon-700 bg-carbon-800 px-3 text-xs font-medium text-zinc-200 hover:bg-carbon-700 focus-visible:outline-2 focus-visible:outline-[#e4e4e7] disabled:opacity-40"
            title="Download experiment execution plan as RFC 4180 CSV"
          >
            <Download size={14} /> Export CSV
          </button>
        </div>
      </div>

      {/* Validation Rejection Alert */}
      {errors.length > 0 && (
        <div
          role="alert"
          data-testid="matrix-rejection-alert"
          className="rounded-lg border border-red-800/80 bg-red-950/40 p-4 text-sm text-red-200"
        >
          <div className="flex items-start gap-2.5">
            <AlertCircle size={18} className="mt-0.5 shrink-0 text-red-400" />
            <div className="space-y-1.5">
              <h4 className="font-semibold text-red-300">Invalid Input Configuration</h4>
              <ul className="list-inside list-disc space-y-1 text-xs text-red-200/90">
                {errors.map((error, idx) => (
                  <li key={idx}>{error}</li>
                ))}
              </ul>
              {onEditStep && (
                <div className="mt-2 flex gap-2 pt-1 text-xs">
                  <button
                    type="button"
                    onClick={() => onEditStep(0)}
                    className="inline-flex items-center gap-1 text-red-300 underline hover:text-white"
                  >
                    <Edit2 size={12} /> Edit functions
                  </button>
                  <span className="text-red-500">·</span>
                  <button
                    type="button"
                    onClick={() => onEditStep(1)}
                    className="inline-flex items-center gap-1 text-red-300 underline hover:text-white"
                  >
                    <Edit2 size={12} /> Edit run configuration
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Summary KPI Metric Cards */}
      <div
        data-testid="matrix-summary-cards"
        className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5"
      >
        {/* Total Planned Runs */}
        <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-3 sm:p-4">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>Planned Runs</span>
            <Calculator size={14} className="text-zinc-200" />
          </div>
          <p
            data-testid="matrix-total-runs"
            className={`mt-1.5 text-2xl font-bold tabular-nums tracking-tight ${
              expectedRuns > runLimit ? 'text-red-400' : 'text-zinc-200'
            }`}
          >
            {runCountFormatter.format(expectedRuns)}
          </p>
          <p className="mt-1 text-[11px] text-zinc-400">
            {expectedRuns > runLimit ? 'Limit: 1,000 max' : 'of 1,000 maximum'}
          </p>
        </div>

        {/* Functions */}
        <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-3 sm:p-4">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>Target Functions</span>
            <FileCode2 size={14} className="text-zinc-200" />
          </div>
          <p
            data-testid="matrix-functions-count"
            className="mt-1.5 text-2xl font-bold tabular-nums tracking-tight text-zinc-100"
          >
            {functions.length}
          </p>
          <p className="mt-1 truncate text-[11px] text-zinc-400">
            {functions.length ? functions.map((f) => f.name).join(', ') : 'None selected'}
          </p>
        </div>

        {/* Models */}
        <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-3 sm:p-4">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>LLM Models</span>
            <Layers size={14} className="text-zinc-200" />
          </div>
          <p
            data-testid="matrix-models-count"
            className="mt-1.5 text-2xl font-bold tabular-nums tracking-tight text-zinc-100"
          >
            {models.length}
          </p>
          <p className="mt-1 truncate text-[11px] text-zinc-400">
            {models.length ? models.join(', ') : 'None configured'}
          </p>
        </div>

        {/* Strategies */}
        <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-3 sm:p-4">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>Strategies</span>
            <SlidersHorizontal size={14} className="text-zinc-200" />
          </div>
          <p
            data-testid="matrix-strategies-count"
            className="mt-1.5 text-2xl font-bold tabular-nums tracking-tight text-zinc-100"
          >
            {chosenStrategies.length}
            <span className="text-sm font-normal text-zinc-400"> / 5</span>
          </p>
          <p className="mt-1 truncate text-[11px] text-zinc-400">
            {chosenStrategies.length ? chosenStrategies.join(', ') : 'None selected'}
          </p>
        </div>

        {/* Repeats */}
        <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-3 sm:p-4">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>Repeats</span>
            <span className="text-xs text-zinc-400">×</span>
          </div>
          <p
            data-testid="matrix-repeats-count"
            className="mt-1.5 text-2xl font-bold tabular-nums tracking-tight text-zinc-100"
          >
            {cleanRepeats || '—'}
          </p>
          <p className="mt-1 text-[11px] text-zinc-400">per combination</p>
        </div>
      </div>

      {/* Selected Source & Parameters Capsule */}
      <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-4 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-carbon-700 pb-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium text-zinc-300">
              {inputMode === 'CSV_ONLY' ? 'CSV_ONLY Dataset:' : 'Selected Source:'}
            </span>
            <code className="rounded bg-carbon-800 px-2 py-0.5 font-mono text-zinc-200">
              {inputMode === 'CSV_ONLY'
                ? (dataset?.id || 'None')
                : (sourceLabel || (source ? `Source ${source.id}` : 'None'))}
            </code>
            {(inputMode === 'CSV_ONLY' ? dataset?.revision : source?.revision) && (
              <span className="rounded border border-carbon-700 bg-carbon-800 px-1.5 py-0.5 font-mono text-zinc-400">
                Rev {inputMode === 'CSV_ONLY' ? dataset.revision : source.revision}
              </span>
            )}
          </div>
          {onEditStep && (
            <button
              type="button"
              onClick={() => onEditStep(0)}
              className="inline-flex items-center gap-1 text-xs text-zinc-200 hover:underline"
            >
              <Edit2 size={12} /> Change source or functions
            </button>
          )}
        </div>

        {/* Selected Strategy Pills with Taxonomy Info */}
        <div className="mt-3 space-y-1.5">
          <span className="font-medium text-zinc-400">Configured Prompt Strategies:</span>
          <div className="flex flex-wrap gap-2 pt-1">
            {ALL_STRATEGY_KEYS.map((key) => {
              const strat = STRATEGY_TAXONOMY[key]
              const isSelected = chosenStrategies.includes(key)
              return (
                <div
                  key={key}
                  data-testid={`strategy-badge-${key}`}
                  className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs transition-opacity ${
                    isSelected
                      ? strat.badgeClass
                      : 'border-carbon-700 bg-carbon-850 text-zinc-400 opacity-50'
                  }`}
                  title={`${strat.name}: ${strat.description}`}
                >
                  <span className="font-semibold">{strat.code}</span>
                  {isSelected && <span className="ml-1 text-[10px] text-zinc-200">✓</span>}
                </div>
              )
            })}
          </div>
        </div>
      </div>

      {/* View Mode Toggle & Controls */}
      <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
        <div className="flex items-center rounded-lg border border-carbon-700 bg-carbon-900 p-1">
          <button
            type="button"
            data-testid="tab-matrix-grid"
            onClick={() => setViewMode('grid')}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
              viewMode === 'grid'
                ? 'bg-zinc-100 text-zinc-950'
                : 'text-zinc-400 hover:text-zinc-200'
            }`}
          >
            <Grid size={14} /> Matrix Grid View
          </button>
          <button
            type="button"
            data-testid="tab-matrix-plan"
            onClick={() => {
              setViewMode('plan')
              setCurrentPage(1)
            }}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
              viewMode === 'plan'
                ? 'bg-zinc-100 text-zinc-950'
                : 'text-zinc-400 hover:text-zinc-200'
            }`}
          >
            <List size={14} /> Planned Runs List ({allCombinations.length})
          </button>
        </div>

        {/* Search for Planned Runs view */}
        {viewMode === 'plan' && (
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search
                size={14}
                className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-zinc-400"
              />
              <input
                type="text"
                data-testid="matrix-plan-search"
                value={searchQuery}
                onChange={(e) => {
                  setSearchQuery(e.target.value)
                  setCurrentPage(1)
                }}
                placeholder="Filter runs..."
                className="h-8 rounded-lg border border-carbon-700 bg-carbon-900 pl-8 pr-3 text-xs text-zinc-100 placeholder-zinc-500 focus-visible:outline-2 focus-visible:outline-[#e4e4e7]"
              />
            </div>

            <select
              data-testid="matrix-strategy-filter"
              value={strategyFilter}
              onChange={(e) => {
                setStrategyFilter(e.target.value)
                setCurrentPage(1)
              }}
              className="h-8 rounded-lg border border-carbon-700 bg-carbon-900 px-2 text-xs text-zinc-200 focus-visible:outline-2 focus-visible:outline-[#e4e4e7]"
            >
              <option value="ALL">All Strategies</option>
              {chosenStrategies.map((strat) => (
                <option key={strat} value={strat}>
                  {strat}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {/* View 1: Matrix Grid View */}
      {viewMode === 'grid' && (
        <div data-testid="matrix-grid-view" className="space-y-3">
          {functions.length === 0 || models.length === 0 ? (
            <div className="rounded-lg border border-dashed border-carbon-700 bg-carbon-900 p-6 text-center text-sm text-zinc-400">
              Select at least one function and model to view the matrix grid.
            </div>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-carbon-700 bg-carbon-900">
              <table className="w-full min-w-[640px] border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-carbon-700 bg-carbon-900 text-zinc-400">
                    <th scope="col" className="px-4 py-3 font-medium">
                      Target Function
                    </th>
                    <th scope="col" className="px-4 py-3 font-medium">
                      Model Identifier
                    </th>
                    {ALL_STRATEGY_KEYS.map((key) => {
                      const strat = STRATEGY_TAXONOMY[key]
                      const isChosen = chosenStrategies.includes(key)
                      return (
                        <th
                          key={key}
                          scope="col"
                          className={`px-3 py-3 text-center font-medium ${
                            isChosen ? 'text-zinc-200' : 'text-zinc-400'
                          }`}
                        >
                          <div className="flex flex-col items-center">
                            <span>{strat.code}</span>
                          </div>
                        </th>
                      )
                    })}
                    <th scope="col" className="px-4 py-3 text-right font-medium text-zinc-300">
                      Total Runs
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-carbon-700">
                  {functions.map((fn) =>
                    models.map((model) => {
                      const rowRuns = chosenStrategies.length * cleanRepeats
                      return (
                        <tr
                          key={`${fn.name}-${fn.line}-${model}`}
                          data-testid={`matrix-row-${fn.name}-${model}`}
                          className="hover:bg-carbon-800 transition-colors"
                        >
                          <td className="border-r border-carbon-700 px-4 py-2.5 font-mono text-zinc-200">
                            <div className="font-semibold">{fn.name}</div>
                            <span className="text-[11px] font-normal text-zinc-400">
                              Line {fn.line}
                            </span>
                          </td>
                          <td className="px-4 py-2.5 font-mono text-zinc-200">{model}</td>

                          {ALL_STRATEGY_KEYS.map((key) => {
                            const isChosen = chosenStrategies.includes(key)
                            return (
                              <td
                                key={key}
                                className={`px-3 py-2.5 text-center tabular-nums ${
                                  isChosen
                                    ? 'text-zinc-100 font-medium'
                                    : 'text-zinc-400'
                                }`}
                              >
                                {isChosen ? (
                                  <span className="inline-block rounded bg-carbon-800 px-2 py-0.5 text-zinc-200">
                                    ×{cleanRepeats}
                                  </span>
                                ) : (
                                  <span className="text-zinc-400">—</span>
                                )}
                              </td>
                            )
                          })}

                          <td className="px-4 py-2.5 text-right font-semibold tabular-nums text-zinc-200">
                            {rowRuns}
                          </td>
                        </tr>
                      )
                    })
                  )}
                </tbody>
                <tfoot>
                  <tr className="border-t-2 border-carbon-700 bg-carbon-900 font-semibold text-zinc-200">
                    <td colSpan={2} className="px-4 py-3 text-right">
                      Column Totals:
                    </td>
                    {ALL_STRATEGY_KEYS.map((key) => {
                      const isChosen = chosenStrategies.includes(key)
                      const colRuns = isChosen
                        ? functions.length * models.length * cleanRepeats
                        : 0
                      return (
                        <td
                          key={key}
                          className="px-3 py-3 text-center tabular-nums text-zinc-200"
                        >
                          {isChosen ? runCountFormatter.format(colRuns) : '0'}
                        </td>
                      )
                    })}
                    <td className="px-4 py-3 text-right text-sm tabular-nums text-zinc-200">
                      {runCountFormatter.format(expectedRuns)}
                    </td>
                  </tr>
                </tfoot>
              </table>
            </div>
          )}
        </div>
      )}

      {/* View 2: Planned Runs List View */}
      {viewMode === 'plan' && (
        <div data-testid="matrix-plan-view" className="space-y-3">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>
              Showing {filteredCombinations.length ? (currentPage - 1) * PAGE_SIZE + 1 : 0}–
              {Math.min(currentPage * PAGE_SIZE, filteredCombinations.length)} of{' '}
              {filteredCombinations.length} planned runs
            </span>
            {searchQuery && (
              <button
                type="button"
                onClick={() => setSearchQuery('')}
                className="text-zinc-200 hover:underline"
              >
                Clear filter
              </button>
            )}
          </div>

          <div className="overflow-x-auto rounded-lg border border-carbon-700 bg-carbon-900">
            <table className="w-full min-w-[640px] border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-carbon-700 bg-carbon-900 text-zinc-400">
                  <th scope="col" className="w-16 px-4 py-3 font-medium">
                    #
                  </th>
                  <th scope="col" className="px-4 py-3 font-medium">
                    Target Function
                  </th>
                  <th scope="col" className="px-4 py-3 font-medium">
                    Model
                  </th>
                  <th scope="col" className="px-4 py-3 font-medium">
                    Prompt Strategy
                  </th>
                  <th scope="col" className="px-4 py-3 font-medium">
                    Repetition
                  </th>
                  <th scope="col" className="px-4 py-3 text-right font-medium">
                    Status
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-carbon-700">
                {paginatedCombinations.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-zinc-400">
                      No matching planned runs found.
                    </td>
                  </tr>
                ) : (
                  paginatedCombinations.map((item) => (
                    <tr
                      key={item.runIndex}
                      data-testid={`plan-run-row-${item.runIndex}`}
                      className="hover:bg-carbon-800 transition-colors"
                    >
                      <td className="px-4 py-2.5 font-mono text-zinc-400">{item.runIndex}</td>
                      <td className="px-4 py-2.5">
                        <code className="text-zinc-200 font-semibold">{item.functionName}</code>
                        <span className="ml-2 text-[11px] text-zinc-400">L{item.functionLine}</span>
                      </td>
                      <td className="px-4 py-2.5 font-mono text-zinc-300">{item.model}</td>
                      <td className="px-4 py-2.5">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                            STRATEGY_TAXONOMY[item.strategyCode]?.badgeClass ||
                            'border-carbon-700 bg-carbon-800 text-zinc-300'
                          }`}
                        >
                          {item.strategyName}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 tabular-nums text-zinc-300">
                        #{item.repeatIndex} of {item.totalRepeats}
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        <span className="inline-flex rounded bg-carbon-800 px-2 py-0.5 text-[10px] font-medium text-zinc-400">
                          Planned
                        </span>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {/* Pagination Controls */}
          {totalPages > 1 && (
            <div
              data-testid="matrix-plan-pagination"
              className="flex items-center justify-between border-t border-carbon-700 pt-3 text-xs text-zinc-400"
            >
              <span>
                Page {currentPage} of {totalPages}
              </span>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={currentPage <= 1}
                  onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                  className="inline-flex h-7 items-center gap-1 rounded border border-carbon-700 bg-carbon-800 px-2 text-zinc-200 hover:bg-carbon-700 disabled:opacity-40"
                >
                  <ChevronLeft size={13} /> Prev
                </button>
                <button
                  type="button"
                  disabled={currentPage >= totalPages}
                  onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                  className="inline-flex h-7 items-center gap-1 rounded border border-carbon-700 bg-carbon-800 px-2 text-zinc-200 hover:bg-carbon-700 disabled:opacity-40"
                >
                  Next <ChevronRight size={13} />
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
