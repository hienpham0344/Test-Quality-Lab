import { Modal } from '../../components/common/Modal'
import { useState } from 'react'
import {
  AlertOctagon,
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  ExternalLink,
  FileCode,
  Info,
  ShieldCheck,
  Slash,
  Terminal,
  Timer,
  X,
} from 'lucide-react'
import { ExecutionMetricBadge } from './ExecutionMetricBadge'
import {
  ASSERTION_STATUS_DEFINITIONS,
  formatDuration,
  formatMetricState,
} from './execution-status'
import { explainTestCase, sanitizeLog } from './log-sanitizer'

const UNEXECUTED_STATUSES = new Set(['BLOCKED', 'QUEUED', 'PENDING', 'NOT_RUN', 'UNEXECUTED'])

function hasRecordedField(record, key) {
  return Boolean(record) && Object.hasOwn(record, key) && record[key] !== undefined
}

function RecordedEvidenceBlock({ record, fieldKey, executionRan, sanitizeStrings = false }) {
  if (!hasRecordedField(record, fieldKey)) {
    return (
      <span
        data-testid={`missing-${fieldKey}`}
        className="font-sans italic text-zinc-500"
      >
        {executionRan ? 'Not recorded' : 'Unavailable (execution not run)'}
      </span>
    )
  }

  const value = record[fieldKey]
  if (value === null) {
    return (
      <code data-testid={`json-null-${fieldKey}`} className="font-mono text-zinc-300">
        null
      </code>
    )
  }

  if (typeof value === 'object') {
    return (
      <pre className="whitespace-pre-wrap font-mono leading-relaxed">
        {JSON.stringify(value, null, 2)}
      </pre>
    )
  }

  if (typeof value === 'string') {
    return (
      <pre className="whitespace-pre-wrap font-mono leading-relaxed">
        {value === '' ? '""' : sanitizeStrings ? sanitizeLog(value) : value}
      </pre>
    )
  }

  return (
    <pre className="whitespace-pre-wrap font-mono leading-relaxed tabular-nums">
      {String(value)}
    </pre>
  )
}

export function TestCaseDetailModal({ testCase, executionStatus, onClose, onViewInLogs }) {
  const [copiedTrace, setCopiedTrace] = useState(false)
  const [showEquationInfo, setShowEquationInfo] = useState(false)

  if (!testCase) return null

  const normalizedStatus = (testCase.status || 'SKIPPED').toUpperCase()
  const normalizedExecStatus = (executionStatus || '').toUpperCase()
  const executionRan =
    testCase.execution_ran !== false &&
    !UNEXECUTED_STATUSES.has(normalizedExecStatus) &&
    !UNEXECUTED_STATUSES.has(normalizedStatus)

  const explanation = explainTestCase(testCase)
  const isPassed = normalizedStatus === 'PASSED'
  const isFailed = normalizedStatus === 'FAILED'
  const isError = normalizedStatus === 'ERROR'
  const isTimeout = normalizedStatus === 'TIMEOUT'

  const coverageMetric = formatMetricState(testCase.coverage, { isRate: true })
  const mutationMetric = formatMetricState(testCase.mutation_score, { isRate: true })
  const assertionMetric = formatMetricState(testCase.assertion_score, { isRate: true })
  const testCaseAssertions = Array.isArray(testCase.assertions) ? testCase.assertions : []

  // Only show line traces explicitly reported by the runner; never fabricate placeholder lines.
  const coveredLines = Array.isArray(testCase.covered_lines)
    ? testCase.covered_lines
    : typeof testCase.covered_lines === 'string' && testCase.covered_lines.trim()
      ? [testCase.covered_lines.trim()]
      : []

  const killedMutants = Array.isArray(testCase.killed_mutants) ? testCase.killed_mutants : []

  const handleCopyTraceback = async () => {
    const textToCopy = testCase.traceback || testCase.error || ''
    if (!textToCopy) return
    try {
      await navigator.clipboard.writeText(textToCopy)
      setCopiedTrace(true)
      setTimeout(() => setCopiedTrace(false), 2000)
    } catch {
      // Clipboard API unavailable
    }
  }

  return (
    <Modal labelledBy="test-case-detail-title" onClose={onClose} className="max-w-3xl border-carbon-700 bg-carbon-850">
      <div className="flex max-h-[calc(100dvh-2rem)] flex-col overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-carbon-700 bg-carbon-900 px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <h3 id="test-case-detail-title" className="font-mono text-sm font-semibold text-zinc-100">
              {testCase.name}
            </h3>
            {isPassed && (
              <span className="inline-flex items-center gap-1 rounded border border-emerald-800 bg-emerald-950 px-2 py-0.5 text-xs font-medium text-emerald-200">
                <CheckCircle2 size={12} />
                <span>PASSED</span>
              </span>
            )}
            {isFailed && (
              <span className="inline-flex items-center gap-1 rounded border border-red-800 bg-red-950 px-2 py-0.5 text-xs font-medium text-red-200">
                <AlertOctagon size={12} />
                <span>FAILED</span>
              </span>
            )}
            {isError && (
              <span className="inline-flex items-center gap-1 rounded border border-red-800 bg-red-950 px-2 py-0.5 text-xs font-medium text-red-200">
                <AlertTriangle size={12} />
                <span>ERROR</span>
              </span>
            )}
            {isTimeout && (
              <span className="inline-flex items-center gap-1 rounded border border-amber-800 bg-amber-950 px-2 py-0.5 text-xs font-medium text-amber-200">
                <Timer size={12} />
                <span>TIMEOUT</span>
              </span>
            )}
            {!isPassed && !isFailed && !isError && !isTimeout && (
              <span className="inline-flex items-center gap-1 rounded border border-carbon-600 bg-carbon-800 px-2 py-0.5 text-xs font-medium text-zinc-300">
                <Slash size={12} />
                <span>{normalizedStatus}</span>
              </span>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close dialog"
            data-initial-focus
            className="rounded p-1 text-zinc-400 transition hover:bg-carbon-800 hover:text-zinc-100"
          >
            <X size={18} />
          </button>
        </div>

        {/* Scrollable Content */}
        <div className="space-y-4 overflow-y-auto p-5">
          {/* Diagnostic Explanation Banner */}
          {explanation && (
            <div className={`space-y-1.5 rounded-lg border p-3.5 text-xs ${explanation.badgeClass}`}>
              <div className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
                <Info size={15} className="shrink-0" />
                <span>{explanation.headline}</span>
              </div>
              <p className="leading-relaxed opacity-90">{explanation.description}</p>
              {explanation.recommendation && (
                <div className="mt-2 border-t border-white/10 pt-1.5 text-[11px] font-medium">
                  <span className="text-zinc-100">Recommendation: </span>
                  <span>{explanation.recommendation}</span>
                </div>
              )}
            </div>
          )}

          {/* Key Metrics */}
          <div className="grid grid-cols-2 gap-3 rounded-lg border border-carbon-700 bg-carbon-900 p-3.5 text-xs tabular-nums sm:grid-cols-4">
            <div className="flex flex-col gap-1">
              <span className="text-[11px] text-zinc-400">Duration</span>
              <span className="font-mono font-semibold text-zinc-100 tabular-nums">
                {formatDuration(testCase.duration_ms)}
              </span>
            </div>
            <ExecutionMetricBadge label="Statement Coverage" value={testCase.coverage} isRate={true} />
            <ExecutionMetricBadge label="Mutation Score" value={testCase.mutation_score} isRate={true} />
            <div className="flex flex-col gap-1">
              <span className="text-[11px] text-zinc-400">Sandbox Policy</span>
              <span className="inline-flex items-center gap-1 text-[11px] font-medium text-emerald-300">
                <ShieldCheck size={12} />
                <span>Enforced (Read-only)</span>
              </span>
            </div>
          </div>

          {/* Per-Test Quality & Metric Details (UC-10) */}
          <div
            data-testid="per-test-quality-details"
            className="space-y-3 rounded-lg border border-carbon-700 bg-carbon-900 p-4 text-xs"
          >
            <div className="flex items-center justify-between border-b border-carbon-700 pb-2">
              <div className="flex items-center gap-2">
                <FileCode size={15} className="text-sky-400" />
                <h4 className="font-semibold text-zinc-100">Metric impact &amp; trace details</h4>
              </div>
              <button
                type="button"
                onClick={() => setShowEquationInfo((v) => !v)}
                className="inline-flex cursor-pointer items-center gap-1 text-[11px] text-zinc-400 transition hover:text-zinc-100"
              >
                <Info size={12} />
                <span>{showEquationInfo ? 'Hide Equation' : 'Verify Equation'}</span>
              </button>
            </div>

            {/* Equation Info */}
            {showEquationInfo && (
              <div className="space-y-1 rounded-md border border-carbon-700 bg-carbon-950 p-2.5 font-mono text-[11px] text-zinc-200">
                <p>Statement Coverage = (Executed Statements / Total Executable Statements) &times; 100</p>
                <p>Mutation Score = [Killed / (Killed + Survived)] &times; 100</p>
                <p>Assertion Quality = (Meaningful Reviewed Assertions / Reviewed Assertions) &times; 100</p>
                <p className="pt-1 font-sans text-[10px] text-zinc-400">
                  Provenance verified without synthetic values. Numeric 0 distinguishes genuine unreached code from unevaluated (N/A) or TIMEOUT runs.
                </p>
              </div>
            )}

            <div className="grid grid-cols-1 gap-3 pt-1 sm:grid-cols-3">
              {/* Coverage Impact */}
              <div className="space-y-1.5 rounded-md border border-carbon-700 bg-carbon-850 p-3">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold text-zinc-200">Exercised Statements</span>
                  <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] tabular-nums ${coverageMetric.badgeClass}`}>
                    {coverageMetric.text}
                  </span>
                </div>
                {coverageMetric.state === 'zero' ? (
                  <p className="text-[11px] italic text-zinc-400">
                    0.0% — No statements exercised (test failed or aborted before reaching function body).
                  </p>
                ) : coverageMetric.state === 'numeric' ? (
                  <div className="space-y-1">
                    {coveredLines.length > 0 ? (
                      <>
                        <p className="font-mono text-[11px] text-zinc-200">
                          Lines: {coveredLines.join(', ')}
                        </p>
                        <p className="text-[10px] text-emerald-400">
                          Statement trace recorded by sandbox runner.
                        </p>
                      </>
                    ) : (
                      <p className="text-[11px] italic text-zinc-500">
                        Line trace not recorded
                      </p>
                    )}
                  </div>
                ) : (
                  <p className="text-[11px] italic text-zinc-500">
                    {coverageMetric.text} — Statement instrumentation not available.
                  </p>
                )}
              </div>

              {/* Mutation Impact */}
              <div className="space-y-1.5 rounded-md border border-carbon-700 bg-carbon-850 p-3">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold text-zinc-200">Killed Mutants</span>
                  <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] tabular-nums ${mutationMetric.badgeClass}`}>
                    {mutationMetric.text}
                  </span>
                </div>
                {mutationMetric.state === 'zero' ? (
                  <p className="text-[11px] italic text-zinc-400">
                    0.0% — 0 mutants killed by this test case (all targeted viable mutants survived).
                  </p>
                ) : mutationMetric.state === 'numeric' ? (
                  <div className="space-y-1">
                    {killedMutants.length > 0 ? (
                      <ul className="space-y-0.5 font-mono text-[11px] text-zinc-200">
                        {killedMutants.map((km, idx) => (
                          <li key={idx} className="flex items-center gap-1 text-emerald-300">
                            <CheckCircle2 size={11} className="shrink-0" />
                            <span>
                              {typeof km === 'string'
                                ? km
                                : `${km.id || 'MUT'}: ${km.operator || 'AOR'} (L${km.line ?? '?'})`}
                            </span>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="text-[11px] italic text-zinc-500">
                        Killed mutant IDs not recorded
                      </p>
                    )}
                  </div>
                ) : (
                  <p className="text-[11px] italic text-zinc-500">
                    {mutationMetric.text} — Mutation score not evaluated for this case.
                  </p>
                )}
              </div>

              {/* Assertion Quality Impact */}
              <div className="space-y-1.5 rounded-md border border-carbon-700 bg-carbon-850 p-3">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold text-zinc-200">Assertion Verification</span>
                  <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] tabular-nums ${assertionMetric.badgeClass}`}>
                    {assertionMetric.text}
                  </span>
                </div>
                {testCase.assertions_count === 0 ? (
                  <p className="text-[11px] italic text-amber-300">
                    Assertion-less: 0 assertions detected in this test case.
                  </p>
                ) : assertionMetric.state === 'zero' ? (
                  <p className="text-[11px] italic text-zinc-400">
                    0.0% — 0 meaningful assertions verified among reviewed assertions for this case.
                  </p>
                ) : assertionMetric.state === 'numeric' ? (
                  <div className="space-y-1">
                    <p className="font-mono text-[11px] text-emerald-300">
                      {testCaseAssertions.length > 0 && testCaseAssertions.every((item) => item?.status === 'VERIFIED')
                        ? `${testCaseAssertions.length} invariant assertion${testCaseAssertions.length > 1 ? 's' : ''} verified`
                        : `Reviewed quality score: ${assertionMetric.text}`}
                    </p>
                    <p className="text-[10px] text-zinc-400">
                      Reviewed assertion quality recorded.
                    </p>
                  </div>
                ) : Array.isArray(testCase.assertions) && testCaseAssertions.length === 0 && !testCase.assertion_score ? (
                  <p className="text-[11px] italic text-amber-300">
                    Assertion-less: 0 assertions detected in this test case.
                  </p>
                ) : (
                  <p className="text-[11px] italic text-zinc-500">
                    {assertionMetric.text} — Assertion metrics not evaluated for this case.
                  </p>
                )}
              </div>
            </div>

            {/* Evaluated Assertions Evidence List if present */}
            {testCaseAssertions.length > 0 && (
              <div className="space-y-1.5 border-t border-carbon-700 pt-2.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-300">
                  Evaluated Assertions ({testCaseAssertions.length})
                </span>
                <div className="space-y-1.5 font-mono text-[11px]">
                  {testCaseAssertions.map((ast, idx) => {
                    const stmt = typeof ast === 'string' ? ast : ast?.statement
                    const st = ast?.status ?? 'UNCHECKED'
                    const statusMeta = ASSERTION_STATUS_DEFINITIONS[st] || ASSERTION_STATUS_DEFINITIONS.UNCHECKED
                    return (
                      <div
                        key={idx}
                        className="flex flex-wrap items-center justify-between gap-2 rounded border border-carbon-700 bg-carbon-950 p-2"
                      >
                        <code className="text-zinc-200">{stmt}</code>
                        <span className={`rounded border px-2 py-0.5 text-[10px] ${statusMeta.badgeClass}`}>
                          {statusMeta.label}
                        </span>
                      </div>
                    )
                  })}
                </div>
              </div>
            )}
          </div>

          {/* Inputs & Parameters */}
          <div className="space-y-1.5">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-zinc-300">
              Input Parameters / Invariant Arguments
            </h4>
            <div className="overflow-x-auto rounded-lg border border-carbon-700 bg-carbon-950 p-3 text-xs text-zinc-200">
              <RecordedEvidenceBlock
                record={testCase}
                fieldKey="input"
                executionRan={executionRan}
                sanitizeStrings={true}
              />
            </div>
          </div>

          {/* Expected vs Actual Outputs Comparison */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {/* Expected Output */}
            <div className="space-y-1.5">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-zinc-300">
                Expected Output / Assertion
              </h4>
              <div className="min-h-[60px] overflow-x-auto rounded-lg border border-carbon-700 bg-carbon-950 p-3 text-xs text-zinc-200">
                <RecordedEvidenceBlock
                  record={testCase}
                  fieldKey="expected_output"
                  executionRan={executionRan}
                  sanitizeStrings={true}
                />
              </div>
            </div>

            {/* Actual Output */}
            <div className="space-y-1.5">
              <h4 className={`text-xs font-semibold uppercase tracking-wider ${isFailed || isError ? 'text-red-300' : 'text-zinc-300'}`}>
                Actual Return / Output
              </h4>
              <div
                className={`min-h-[60px] overflow-x-auto rounded-lg border p-3 text-xs ${
                  isFailed || isError
                    ? 'border-red-900 bg-red-950/20 text-red-200'
                    : 'border-carbon-700 bg-carbon-950 text-zinc-200'
                }`}
              >
                <RecordedEvidenceBlock
                  record={testCase}
                  fieldKey="actual_output"
                  executionRan={executionRan}
                  sanitizeStrings={true}
                />
              </div>
            </div>
          </div>

          {/* Stack Trace / Error Details (if present) */}
          {(testCase.traceback || ((isFailed || isError) && testCase.error)) && (
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-red-300">
                  Error Details &amp; Traceback
                </h4>
                <button
                  type="button"
                  onClick={handleCopyTraceback}
                  className="inline-flex items-center gap-1 text-[11px] text-zinc-400 transition hover:text-zinc-100"
                >
                  {copiedTrace ? <Check size={12} className="text-emerald-400" /> : <Copy size={12} />}
                  <span>{copiedTrace ? 'Copied' : 'Copy Trace'}</span>
                </button>
              </div>
              <div className="max-h-48 overflow-x-auto rounded-lg border border-red-900/70 bg-red-950/20 p-3 font-mono text-xs leading-relaxed text-red-200">
                <pre className="whitespace-pre-wrap">
                  {sanitizeLog(testCase.traceback || testCase.error)}
                </pre>
              </div>
            </div>
          )}

          {/* Case Logs Preview / View in Logs Action */}
          {onViewInLogs && (
            <div className="flex items-center justify-between rounded-lg border border-carbon-700 bg-carbon-900 p-3 text-xs">
              <div className="flex items-center gap-2 text-zinc-300">
                <Terminal size={14} className="shrink-0 text-zinc-400" />
                <span>Need to inspect full sandbox execution stream for this case?</span>
              </div>
              <button
                type="button"
                onClick={() => {
                  onClose()
                  onViewInLogs(testCase.name)
                }}
                className="inline-flex cursor-pointer items-center gap-1 rounded-md bg-zinc-100 px-3 py-1 text-xs font-medium text-zinc-950 transition hover:bg-white"
              >
                <span>View in Safe Logs</span>
                <ExternalLink size={12} />
              </button>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex justify-end border-t border-carbon-700 bg-carbon-900 px-5 py-3">
          <button
            type="button"
            onClick={onClose}
            className="cursor-pointer rounded-md border border-carbon-600 bg-carbon-800 px-4 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-carbon-700 hover:text-white"
          >
            Close
          </button>
        </div>
      </div>
    </Modal>
  )
}
