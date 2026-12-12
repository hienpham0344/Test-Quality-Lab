import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, Braces, Copy, Download, FileCode2, Info, ListChecks, RefreshCw } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'
import { ProjectPageHeader } from '../../components/projects/ProjectPageHeader'
import { downloadBlob } from '../reports/report-metrics'
import { AuthApiError, getGenerationArtifacts, withSessionRefresh } from '../../services/api'

const buttonClass = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg border border-slate-700 px-4 text-sm font-medium text-slate-200 hover:bg-slate-800 focus-visible:outline-2 focus-visible:outline-indigo-300'

function Artifact({ id, title, text, emptyMessage, theme }) {
  const [copyStatus, setCopyStatus] = useState('')
  const Icon = theme === 'python' ? FileCode2 : Braces
  const fileName = theme === 'python' ? 'generated-test.py' : 'model-response.txt'
  return (
    <section aria-labelledby={id} data-tour={'artifacts-' + id} className="min-w-0 overflow-hidden rounded-xl border border-slate-800 bg-slate-900">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-4 py-3 sm:px-5">
        <h2 id={id} className="flex items-center gap-2 font-semibold text-slate-100">
          <Icon size={17} aria-hidden="true" className="text-slate-400" /> {title}
        </h2>
        {text?.length > 0 && <div className="flex flex-wrap items-center gap-2 text-sm">
          <button className={buttonClass} type="button" aria-label={`Copy ${title.toLowerCase()}`} onClick={async () => {
            try { await navigator.clipboard.writeText(text); setCopyStatus('Copied') }
            catch { setCopyStatus('Copy failed') }
          }}><Copy size={14} aria-hidden="true" /> Copy</button>
          <button className={buttonClass} type="button" aria-label={`Download ${title.toLowerCase()}`} onClick={() => downloadBlob(text, fileName, 'text/plain;charset=utf-8')}>
            <Download size={14} aria-hidden="true" /> Download
          </button>
          {copyStatus && <span role="status" className="text-xs text-slate-300">{copyStatus}</span>}
        </div>}
      </div>
      {text?.length ? (
        <pre tabIndex={0} aria-labelledby={id} className="max-h-[34rem] overflow-auto whitespace-pre-wrap break-words bg-slate-950 p-4 font-mono text-sm leading-6 text-slate-100 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-indigo-300 sm:p-5">
          <code>{text}</code>
        </pre>
      ) : <p className="bg-slate-950/80 p-4 text-sm text-slate-300 sm:p-5">{emptyMessage}</p>}
    </section>
  )
}

// FR-GEN-003/004 (#40): stage order matches backend app/modules/generation/artifacts.py STAGES.
const STAGE_LABELS = {
  generated: 'Response received',
  parsed: 'Test code extracted',
  syntax_valid: 'Python syntax valid',
  structure_valid: 'Test structure valid',
  target_linked: 'Calls the target function',
  collected: 'Tests collected (static)',
  executable: 'Runs in sandbox',
}
const STAGE_STYLES = {
  PASSED: 'border-emerald-700/70 bg-emerald-950/60 text-emerald-200',
  FAILED: 'border-rose-700/70 bg-rose-950/60 text-rose-200',
  SKIPPED: 'border-slate-700 bg-slate-900 text-slate-400',
  NOT_VERIFIED: 'border-amber-700/70 bg-amber-950/50 text-amber-200',
}
const STAGE_TEXT = { PASSED: 'Passed', FAILED: 'Failed', SKIPPED: 'Skipped', NOT_VERIFIED: 'Not verified' }

function formatWhen(value) {
  const date = value ? new Date(value) : null
  return date && !Number.isNaN(date.getTime()) ? date.toLocaleString() : value || null
}

/** FR-GEN-005 (#41): why the run failed, exactly as recorded; never replaced by a fake response. */
function RunErrorPanel({ error }) {
  return (
    <section aria-labelledby="run-error" data-tour="artifacts-error" className="space-y-2 rounded-xl border border-rose-800/70 bg-rose-950/40 p-4 sm:p-5">
      <h2 id="run-error" className="flex items-center gap-2 text-base font-semibold text-rose-100">
        <AlertTriangle size={17} aria-hidden="true" /> Why this run failed
      </h2>
      <p className="text-sm text-rose-200">
        <span className="font-mono">{error.code}</span>
        {error.stage && <> at stage <span className="font-mono">{error.stage}</span></>}
        {formatWhen(error.occurred_at) && <span className="text-rose-300/80"> · {formatWhen(error.occurred_at)}</span>}
      </p>
      <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-slate-950/70 p-3 font-mono text-xs text-rose-100">{error.message}</pre>
    </section>
  )
}

/** FR-GEN-003/004 (#40): per-stage static validation; "Runs in sandbox" stays Not verified while it is disabled. */
function ValidationPanel({ validation }) {
  const stages = validation.stages || {}
  const collected = Array.isArray(validation.collected_tests) ? validation.collected_tests : []
  return (
    <section aria-labelledby="validation" data-tour="artifacts-validation" className="space-y-3 rounded-xl border border-slate-700 bg-slate-900/70 p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="validation" className="flex items-center gap-2 text-base font-semibold text-slate-100">
          <ListChecks size={17} aria-hidden="true" /> Validation steps
        </h2>
        <span className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${validation.eligible ? STAGE_STYLES.PASSED : STAGE_STYLES.FAILED}`}>
          {validation.eligible ? 'Eligible for execution' : 'Not eligible for execution'}
        </span>
      </div>
      <ol className="ml-2 border-l border-slate-700">
        {Object.keys(STAGE_LABELS).filter((name) => name in stages).map((name) => (
          <li key={name} data-testid={`stage-${name}`}
            className="relative flex items-center justify-between gap-2 py-2 pl-5 text-sm text-slate-200">
            <span aria-hidden="true" className="absolute -left-[5px] size-2.5 rounded-full border border-slate-950 bg-slate-500" />
            <span>{STAGE_LABELS[name]}</span>
            <span className={`rounded-full border px-2 py-0.5 text-xs font-semibold ${STAGE_STYLES[stages[name]] ?? STAGE_STYLES.SKIPPED}`}>{STAGE_TEXT[stages[name]] ?? stages[name]}</span>
          </li>
        ))}
      </ol>
      {validation.reason && <p className="text-sm text-rose-200">{validation.reason}</p>}
      {collected.length > 0 && (
        <p className="text-sm text-slate-300">
          Collected tests: <span className="font-mono text-slate-100">{collected.join(', ')}</span>
        </p>
      )}
    </section>
  )
}

/** FR-GEN-002 (#39): what the provider returned. Prompts are shown only as hashes. */
function ResponseDetails({ metadata }) {
  const usage = metadata.usage || {}
  const rows = [
    ['Provider', metadata.provider],
    ['Model requested', metadata.model_requested],
    ['Model returned', metadata.model_returned],
    ['Finish reason', metadata.finish_reason],
    ['Truncated', metadata.truncated === true ? 'Yes (hit the token limit)' : metadata.truncated === false ? 'No' : null],
    ['Tokens (prompt / completion / total)',
      [usage.prompt_tokens, usage.completion_tokens, usage.total_tokens].some((v) => typeof v === 'number')
        ? [usage.prompt_tokens, usage.completion_tokens, usage.total_tokens].map((v) => (typeof v === 'number' ? v : '–')).join(' / ')
        : null],
    ['Latency', typeof metadata.latency_ms === 'number' ? `${metadata.latency_ms} ms` : null],
    ['Received', formatWhen(metadata.received_at)],
    ['Response SHA-256', metadata.response_sha256],
  ].filter(([, value]) => value !== null && value !== undefined && value !== '')
  return (
    <section aria-labelledby="response-details" data-tour="artifacts-response" className="space-y-3 rounded-xl border border-slate-700 bg-slate-900/70 p-4 sm:p-5">
      <h2 id="response-details" className="flex items-center gap-2 text-base font-semibold text-slate-100">
        <Info size={17} aria-hidden="true" /> Response details
      </h2>
      <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
        {rows.map(([label, value]) => (
          <div key={label} className="min-w-0">
            <dt className="text-xs text-slate-400">{label}</dt>
            <dd className="break-all font-mono text-slate-100">{String(value)}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

export function GenerationArtifactsPage({ session, onExpire, onRefresh }) {
  const { projectId, runId } = useParams()
  const query = useQuery({
    queryKey: ['private', 'generation-artifacts', projectId, runId],
    queryFn: async ({ signal }) => {
      let attemptedSession = session
      const refreshSession = onRefresh && (async (staleSession) => {
        const refreshed = await onRefresh(staleSession)
        if (refreshed?.accessToken) attemptedSession = refreshed
        return refreshed
      })
      try {
        return await withSessionRefresh(session, refreshSession, (token) =>
          getGenerationArtifacts(token, projectId, runId, signal)
        )
      } catch (error) {
        if (error instanceof AuthApiError && error.status === 401) onExpire?.(attemptedSession)
        throw error
      }
    },
    enabled: Boolean(session?.accessToken && projectId && runId),
    retry: false,
    gcTime: 0,
  })
  const status = query.error?.status

  const errorMessage = {
    403: 'You do not have permission to view these artifacts.',
    404: 'Artifacts are not available for this run.',
    501: 'The artifact service is not available yet.',
  }[status]

  return (
    <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-9">
      <ProjectPageHeader projectId={projectId} title="Generation artifacts"
        description={<>Run <span className="font-mono">{runId}</span>. Check the test the AI wrote and whether it passed the automatic checks.</>}
        actions={<Link to={`/projects/${encodeURIComponent(projectId)}/generation`} className={buttonClass}>Back to generation</Link>} />
      {(query.isPending || status === 401 || (query.isError && query.isFetching)) &&
        <p role="status" className="text-sm text-slate-300">Loading generation artifacts…</p>}
      {query.isError && !query.isFetching && status !== 401 && (
        <div className="space-y-3 rounded-xl border border-rose-800/70 bg-rose-950/40 p-4">
          <p role="alert" className="text-sm text-rose-200">{errorMessage ?? 'Could not load generation artifacts.'}</p>
          {status !== 403 && (
            <button type="button" onClick={() => void query.refetch()} className={buttonClass}>
              <RefreshCw size={16} aria-hidden="true" /> Retry
            </button>
          )}
        </div>
      )}
      {query.isSuccess && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p data-tour="artifacts-status" className="text-sm text-slate-300">
              Status: <span data-testid="run-status" className="font-semibold text-slate-100">{query.data.status}</span>
            </p>
            {query.data.status === 'COMPLETED' && query.data.validation?.eligible === true && (
              <Link
                to={`/projects/${encodeURIComponent(projectId)}/executions?runId=${encodeURIComponent(runId)}`}
                className="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 text-sm font-medium text-white hover:bg-indigo-500 focus-visible:outline-2 focus-visible:outline-indigo-300"
              >
                Run in Executions
              </Link>
            )}
          </div>
          {query.data.error && <RunErrorPanel error={query.data.error} />}
          {query.data.validation && <ValidationPanel validation={query.data.validation} />}
          {query.data.response_metadata && <ResponseDetails metadata={query.data.response_metadata} />}
          <Artifact id="parsed-test" title="Generated test" theme="python" text={query.data.parsed_test}
            emptyMessage="No parsed test is available for this run." />
          <Artifact id="raw-response" title="Raw model response" theme="response" text={query.data.raw_response}
            emptyMessage="No raw model response is available for this run." />
        </div>
      )}
    </section>
  )
}
