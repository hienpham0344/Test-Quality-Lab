// Appendix D requires a complete suite and traceable, verified outcomes.
// Count observed case rows separately from nullable server totals.
export function summarizeCases(execution) {
  const cases = execution?.cases ?? []
  const counts = { total: cases.length, passed: 0, failed: 0, error: 0, timeout: 0, skipped: 0 }
  for (const item of cases) {
    const key = typeof item?.status === 'string' ? item.status.toLowerCase() : ''
    if (key !== 'total' && Object.hasOwn(counts, key)) counts[key]++
  }

  const unavailable = (reason, state = 'N/A') => ({ ...counts, passRate: null, state, reason })
  const status = execution?.status
  const evidence = execution?.measurement_evidence
  const runtime = evidence?.runtime
  const collection = evidence?.collection
  const states = [status, runtime?.status, evidence?.runner?.status, collection?.status]
  if (states.includes('TIMEOUT') || counts.timeout || execution?.timeout_cases > 0 || runtime?.timeout > 0) {
    return unavailable('The suite or a test case timed out.', 'TIMEOUT')
  }
  if (states.some((state) => state === 'FAILED' || state === 'ERROR')) {
    return unavailable('The runner failed.', 'FAILED')
  }
  if (status !== 'COMPLETED') return unavailable(execution?.error?.code ?? 'Execution has not completed.')
  // A case-level ERROR belongs in the denominator of a completed suite.
  // A runner failure or a timeout prevents a complete measurement.
  const denominator = counts.passed + counts.failed + counts.error
  if (!denominator || denominator + counts.skipped !== counts.total || execution.completed_cases !== counts.total ||
    Object.entries(counts).some(([key, count]) => execution[key + '_cases'] !== count ||
      (runtime && Object.hasOwn(runtime, key) && runtime[key] !== count))) {
    return unavailable('Case results are missing, incomplete or inconsistent.')
  }
  if (evidence?.verified !== true || evidence.valid === false || evidence.complete === false ||
    [runtime, collection, evidence.runner].some((trace) =>
      trace && (trace.verified === false || trace.complete === false || trace.valid === false || trace.status !== 'COMPLETED')) ||
    (collection && (collection.collection_passed !== true || collection.collected_count !== counts.total)) ||
    ['source_sha256', 'artifact_sha256'].some((key) => evidence[key] && evidence[key] !== execution[key])) {
    return unavailable('Runtime evidence is missing or unverified.')
  }
  const oracle = execution.oracle
  const summary = oracle?.summary
  const usable = oracle?.verified === true || [summary?.DATASET_VERIFIED, summary?.REFERENCE_OBSERVED]
    .some((value) => Number.isInteger(value) && value > 0)
  if (!usable || oracle.verified === false || oracle.valid === false || oracle.usable === false ||
    summary?.DATASET_UNVERIFIED || summary?.QUARANTINED || summary?.UNAVAILABLE ||
    (oracle.rows != null && (!Array.isArray(oracle.rows) || !oracle.rows.length || oracle.rows.some((row) =>
      row?.usable !== true || !['DATASET_VERIFIED', 'REFERENCE_OBSERVED'].includes(row.source) ||
      (row.source === 'DATASET_VERIFIED' && row.verified === false))))) {
    return unavailable('Oracle is missing, invalid or unverified.')
  }
  const rounded = (counts.passed * 100 / denominator).toFixed(1)
  const passRate = rounded === '100.0' && counts.passed < denominator ? '<100' : rounded
  return { ...counts, denominator, passRate }
}
