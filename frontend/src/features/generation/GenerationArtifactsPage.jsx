import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, Braces, Copy, Download, FileCode2, History, Info, ListChecks, MessageSquareCode, RefreshCw } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'
import { Badge } from '../../components/common'
import { ProjectPageHeader } from '../../components/projects/ProjectPageHeader'
import { downloadBlob } from '../reports/report-metrics'
import { AuthApiError, getGenerationArtifacts, withSessionRefresh } from '../../services/api'

const focusClass = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]'
const buttonClass = `inline-flex min-h-10 items-center justify-center gap-2 rounded-lg border border-carbon-600 bg-carbon-900 px-3.5 text-sm font-medium text-zinc-200 hover:bg-carbon-800 ${focusClass}`

function Artifact({ id, title, text, emptyMessage, theme }) {
  const [copyStatus, setCopyStatus] = useState('')
  const Icon = theme === 'python' ? FileCode2 : theme === 'prompt' ? MessageSquareCode : Braces
  const fileName = theme === 'python'
    ? 'generated-test.py'
    : theme === 'prompt'
      ? 'rendered-prompt-redacted.txt'
      : 'model-response.txt'
  return (
    <section aria-labelledby={id} data-tour={'artifacts-' + id} className="min-w-0 overflow-hidden rounded-lg border border-carbon-700 bg-carbon-850">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-carbon-700 px-4 py-3 sm:px-5">
        <h2 id={id} className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
          <Icon size={16} aria-hidden="true" className="text-zinc-400" /> {title}
        </h2>
        {text?.length > 0 && <div className="flex flex-wrap items-center gap-2 text-sm">
          <button className={buttonClass} type="button" aria-label={`Copy ${title.toLowerCase()}`} onClick={async () => {
            try { await navigator.clipboard.writeText(text); setCopyStatus('Copied') }
            catch { setCopyStatus('Copy failed') }
          }}><Copy size={14} aria-hidden="true" /> Copy</button>
          <button className={buttonClass} type="button" aria-label={`Download ${title.toLowerCase()}`} onClick={() => downloadBlob(text, fileName, 'text/plain;charset=utf-8')}>
            <Download size={14} aria-hidden="true" /> Download
          </button>
          {copyStatus && <span role="status" className="font-mono text-xs text-zinc-300">{copyStatus}</span>}
        </div>}
      </div>
      {text?.length ? (
        <pre tabIndex={0} aria-labelledby={id} className={`max-h-[34rem] overflow-auto whitespace-pre-wrap break-words bg-carbon-950 p-4 font-mono text-xs leading-6 text-zinc-100 ${focusClass} sm:p-5`}>
          <code>{text}</code>
        </pre>
      ) : <p className="bg-carbon-900 p-4 text-sm text-zinc-300 sm:p-5">{emptyMessage}</p>}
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
  pytest_collection: 'Pytest collection (sandbox)',
  executable: 'Runs in sandbox',
}
const SANDBOX_STAGES = new Set(['executable', 'pytest_collection'])
const STAGE_STYLES = {
  PASSED: 'border-emerald-800 bg-emerald-950 text-emerald-200',
  FAILED: 'border-red-800 bg-red-950 text-red-200',
  SKIPPED: 'border-carbon-600 bg-carbon-800 text-zinc-400',
  NOT_VERIFIED: 'border-amber-800 bg-amber-950 text-amber-200',
}
const STAGE_TEXT = {
  PASSED: 'Passed',
  FAILED: 'Failed',
  SKIPPED: 'Skipped',
  NOT_VERIFIED: 'Not verified',
}

function stageDisplayText(stageName, stageState) {
  if (stageState === 'NOT_VERIFIED' && SANDBOX_STAGES.has(stageName)) {
    return 'Not verified (sandbox disabled)'
  }
  return STAGE_TEXT[stageState] ?? stageState
}

function formatWhen(value) {
  const date = value ? new Date(value) : null
  return date && !Number.isNaN(date.getTime()) ? date.toLocaleString() : value || null
}

function formatRedactedPrompt(prompt) {
  if (!prompt) return null
  if (typeof prompt === 'string') return prompt
  if (typeof prompt !== 'object') return String(prompt)
  const parts = []
  const systemText = prompt.rendered_system ?? prompt.system ?? prompt.system_prompt
  const userText = prompt.rendered_user ?? prompt.user ?? prompt.user_prompt
  if (systemText !== undefined || userText !== undefined) {
    if (systemText) parts.push(`# [SYSTEM]\n${systemText}`)
    if (userText) parts.push(`# [USER]\n${userText}`)
    return parts.join('\n\n') || JSON.stringify(prompt, null, 2)
  }
  return JSON.stringify(prompt, null, 2)
}

/** FR-GEN-005 (#41): why the run failed, exactly as recorded; never replaced by a fake response. */
function RunErrorPanel({ error }) {
  return (
    <section aria-labelledby="run-error" data-tour="artifacts-error" className="space-y-2 rounded-lg border border-red-800 bg-red-950/60 p-4 sm:p-5">
      <h2 id="run-error" className="flex items-center gap-2 text-base font-semibold text-red-100">
        <AlertTriangle size={16} aria-hidden="true" /> Why this run failed
      </h2>
      <p className="text-sm text-red-200">
        <span className="font-mono">{error.code}</span>
        {error.stage && <> at stage <span className="font-mono">{error.stage}</span></>}
        {formatWhen(error.occurred_at) && <span className="font-mono text-xs tabular-nums text-red-300"> · {formatWhen(error.occurred_at)}</span>}
      </p>
      <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-red-900 bg-carbon-950 p-3 font-mono text-xs text-red-100">{error.message}</pre>
    </section>
  )
}

/** FR-GEN-003/004 (#40): per-stage static validation; sandbox stages stay Not verified (sandbox disabled). */
function ValidationPanel({ validation }) {
  const stages = validation.stages || {}
  const collected = Array.isArray(validation.collected_tests) ? validation.collected_tests : []
  const orderedKeys = [
    ...Object.keys(STAGE_LABELS).filter((name) => name in stages),
    ...Object.keys(stages).filter((name) => !(name in STAGE_LABELS)),
  ]
  return (
    <section aria-labelledby="validation" data-tour="artifacts-validation" className="space-y-3 rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="validation" className="flex items-center gap-2 text-base font-semibold text-zinc-100">
          <ListChecks size={16} aria-hidden="true" /> Validation steps
        </h2>
        <span className={`rounded border px-2.5 py-0.5 text-xs font-medium ${validation.eligible ? STAGE_STYLES.PASSED : STAGE_STYLES.FAILED}`}>
          {validation.eligible ? 'Eligible for execution' : 'Not eligible for execution'}
        </span>
      </div>
      <ol className="ml-2 border-l border-carbon-600">
        {orderedKeys.map((name) => (
          <li key={name} data-testid={`stage-${name}`}
            className="relative flex items-center justify-between gap-2 py-2 pl-5 text-sm text-zinc-200">
            <span aria-hidden="true" className="absolute -left-[5px] size-2.5 rounded-full border border-carbon-950 bg-carbon-600" />
            <span>{STAGE_LABELS[name] ?? name}</span>
            <span className={`rounded border px-2 py-0.5 font-mono text-xs font-medium ${STAGE_STYLES[stages[name]] ?? STAGE_STYLES.SKIPPED}`}>
              {stageDisplayText(name, stages[name])}
            </span>
          </li>
        ))}
      </ol>
      {validation.reason && <p className="text-sm text-red-200">{validation.reason}</p>}
      {collected.length > 0 && (
        <p className="text-sm text-zinc-300">
          Collected tests: <span className="font-mono text-xs text-zinc-100">{collected.join(', ')}</span>
        </p>
      )}
    </section>
  )
}

/** FR-GEN-002 (#39): what the provider returned. */
function ResponseDetails({ metadata, promptSha256, artifactSha256 }) {
  const usage = metadata?.usage || {}
  const rows = [
    ['Provider', metadata?.provider],
    ['Model requested', metadata?.model_requested],
    ['Model returned', metadata?.model_returned],
    ['Finish reason', metadata?.finish_reason],
    ['Truncated', metadata?.truncated === true ? 'Yes (hit the token limit)' : metadata?.truncated === false ? 'No' : null],
    ['Tokens (prompt / completion / total)',
      [usage.prompt_tokens, usage.completion_tokens, usage.total_tokens].some((v) => typeof v === 'number')
        ? [usage.prompt_tokens, usage.completion_tokens, usage.total_tokens].map((v) => (typeof v === 'number' ? v : '–')).join(' / ')
        : null],
    ['Latency', typeof metadata?.latency_ms === 'number' ? `${metadata.latency_ms} ms` : null],
    ['Received', formatWhen(metadata?.received_at)],
    ['Rendered Prompt SHA-256', promptSha256],
    ['Response SHA-256', metadata?.response_sha256],
    ['Artifact SHA-256', artifactSha256],
  ].filter(([, value]) => value !== null && value !== undefined && value !== '')
  if (!rows.length) return null
  return (
    <section aria-labelledby="response-details" data-tour="artifacts-response" className="space-y-3 rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5">
      <h2 id="response-details" className="flex items-center gap-2 text-base font-semibold text-zinc-100">
        <Info size={16} aria-hidden="true" /> Response details
      </h2>
      <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
        {rows.map(([label, value]) => (
          <div key={label} className="min-w-0">
            <dt className="text-xs text-zinc-400">{label}</dt>
            <dd className="break-all font-mono text-xs tabular-nums text-zinc-100">{String(value)}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

function AttemptsHistoryPanel({ attempts }) {
  if (!Array.isArray(attempts) || attempts.length === 0) return null
  const dispatchVariant = (state) => {
    if (state === 'SENT') return 'success'
    if (state === 'NOT_SENT') return 'neutral'
    if (state === 'UNKNOWN') return 'warning'
    return 'info'
  }
  return (
    <section aria-labelledby="attempts-history" data-testid="attempts-history" className="space-y-3 rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="attempts-history" className="flex items-center gap-2 text-base font-semibold text-zinc-100">
          <History size={16} aria-hidden="true" /> Dispatch attempts
        </h2>
        <Badge variant="neutral" className="font-mono">{attempts.length} {attempts.length === 1 ? 'attempt' : 'attempts'}</Badge>
      </div>
      <div className="overflow-x-auto rounded-lg border border-carbon-700">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-carbon-700 bg-carbon-900 text-zinc-400">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">Attempt</th>
              <th scope="col" className="px-3 py-2 font-medium">Dispatch state</th>
              <th scope="col" className="px-3 py-2 font-medium">Timestamps</th>
              <th scope="col" className="px-3 py-2 font-medium">Prompt SHA-256</th>
              <th scope="col" className="px-3 py-2 font-medium">Outcome</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-carbon-700 font-mono tabular-nums text-zinc-200">
            {attempts.map((attempt) => (
              <tr key={attempt.id ?? attempt.attempt_no}>
                <td className="px-3 py-2">#{attempt.attempt_no}</td>
                <td className="px-3 py-2">
                  <Badge variant={dispatchVariant(attempt.dispatch_state)} className="font-mono">
                    {attempt.dispatch_state}
                  </Badge>
                </td>
                <td className="px-3 py-2 text-zinc-300">
                  {formatWhen(attempt.dispatched_at || attempt.created_at) ?? '—'}
                </td>
                <td className="px-3 py-2 text-zinc-300" title={attempt.rendered_prompt_sha256 || undefined}>
                  {attempt.rendered_prompt_sha256 ? `${attempt.rendered_prompt_sha256.slice(0, 12)}…` : '—'}
                </td>
                <td className="px-3 py-2">
                  {attempt.error_info?.code
                    ? <span className="text-red-300">{attempt.error_info.code}</span>
                    : attempt.artifact_sha256
                      ? <span className="text-emerald-300">Artifact {attempt.artifact_sha256.slice(0, 10)}…</span>
                      : '—'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

export function GenerationArtifactsPage({ session, onExpire, onRefresh }) {
  const { projectId, runId } = useParams()
  const [activeTab, setActiveTab] = useState('all')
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

  const latestAttemptPrompt = Array.isArray(query.data?.attempts)
    ? [...query.data.attempts].reverse().find((a) => a?.rendered_prompt_redacted)?.rendered_prompt_redacted
    : null
  const redactedPromptObj = query.data?.rendered_prompt_redacted ?? latestAttemptPrompt ?? null
  const redactedPromptText = formatRedactedPrompt(redactedPromptObj)
  const hasRedactedPrompt = Boolean(redactedPromptText)

  const tabs = [
    ['all', 'All artifacts'],
    ['parsed', 'Generated test'],
    ['raw', 'Raw response'],
    ...(hasRedactedPrompt ? [['prompt', 'Redacted rendered prompt']] : []),
  ]
  const resolvedTab = tabs.some(([id]) => id === activeTab) ? activeTab : 'all'

  return (
    <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-8">
      <ProjectPageHeader projectId={projectId} title="Generation artifacts"
        description={<>Run <span className="font-mono text-zinc-200">{runId}</span>. Inspect static validation, dispatch attempts, redacted prompt, and generated pytest output.</>}
        actions={<Link to={`/projects/${encodeURIComponent(projectId)}/generation`} className={buttonClass}>Back to generation</Link>} />
      {(query.isPending || status === 401 || (query.isError && query.isFetching)) &&
        <p role="status" className="text-sm text-zinc-300">Loading generation artifacts…</p>}
      {query.isError && !query.isFetching && status !== 401 && (
        <div className="space-y-3 rounded-lg border border-red-800 bg-red-950/60 p-4">
          <p role="alert" className="text-sm text-red-200">{errorMessage ?? 'Could not load generation artifacts.'}</p>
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
            <p data-tour="artifacts-status" className="text-sm text-zinc-300">
              Status: <span data-testid="run-status" className="font-mono font-semibold text-zinc-100">{query.data.status}</span>
            </p>
            {query.data.status === 'COMPLETED' && query.data.validation?.eligible === true && (
              <Link
                to={`/projects/${encodeURIComponent(projectId)}/executions?runId=${encodeURIComponent(runId)}`}
                className={`inline-flex min-h-10 items-center justify-center gap-2 rounded-lg bg-zinc-100 px-4 text-sm font-medium text-zinc-950 hover:bg-white ${focusClass}`}
              >
                Run in Executions
              </Link>
            )}
          </div>
          {query.data.error && <RunErrorPanel error={query.data.error} />}
          {query.data.validation && <ValidationPanel validation={query.data.validation} />}
          {(query.data.response_metadata || query.data.rendered_prompt_sha256 || query.data.artifact_sha256) && (
            <ResponseDetails
              metadata={query.data.response_metadata}
              promptSha256={query.data.rendered_prompt_sha256}
              artifactSha256={query.data.artifact_sha256}
            />
          )}
          <AttemptsHistoryPanel attempts={query.data.attempts} />

          {tabs.length > 1 && (
            <div role="tablist" aria-label="Artifact views" className="flex flex-wrap gap-1.5 border-b border-carbon-700 pb-2">
              {tabs.map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={resolvedTab === id}
                  onClick={() => setActiveTab(id)}
                  className={`min-h-8 rounded-md px-3 text-xs font-medium ${focusClass} ${
                    resolvedTab === id
                      ? 'border border-carbon-600 bg-carbon-800 text-zinc-100'
                      : 'text-zinc-400 hover:bg-carbon-850 hover:text-zinc-200'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          )}

          {(resolvedTab === 'all' || resolvedTab === 'parsed') && (
            <Artifact id="parsed-test" title="Generated test" theme="python" text={query.data.parsed_test}
              emptyMessage="No parsed test is available for this run." />
          )}
          {(resolvedTab === 'all' || resolvedTab === 'raw') && (
            <Artifact id="raw-response" title="Raw model response" theme="response" text={query.data.raw_response}
              emptyMessage="No raw model response is available for this run." />
          )}
          {hasRedactedPrompt && (resolvedTab === 'all' || resolvedTab === 'prompt') && (
            <Artifact id="rendered-prompt" title="Redacted rendered prompt" theme="prompt" text={redactedPromptText}
              emptyMessage="No redacted rendered prompt is recorded for this run." />
          )}
        </div>
      )}
    </section>
  )
}
