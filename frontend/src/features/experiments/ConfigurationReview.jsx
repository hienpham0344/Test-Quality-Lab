import { listPromptVersions } from '../../services/api'
import { validPromptVersion } from '../prompts/protocol'

export function reviewablePrompt(prompt) {
  return validPromptVersion(prompt) && Number.isInteger(prompt.version) && prompt.version > 0 &&
    /^[a-f0-9]{64}$/i.test(prompt.sha256)
}

export async function approvedPrompts(token, projectId, strategies, signal) {
  return Object.fromEntries(await Promise.all(strategies.map(async (strategy) => {
    const versions = await listPromptVersions(token, projectId, strategy, signal)
    const approved = versions.find((v) => v.strategy === strategy && v.status === 'APPROVED')
    // Keep only review metadata in the query cache, never the authored template.
    return [strategy, reviewablePrompt(approved)
      ? { version: approved.version, sha256: approved.sha256 }
      : null]
  })))
}

export function ConfigurationReview({ models, parameters, prompts, snapshot }) {
  return (
    <section aria-label={snapshot ? 'Frozen snapshot' : 'Generation configuration'}
      className="min-w-0 space-y-2 rounded-lg border border-carbon-700 bg-carbon-900 p-3 text-xs text-zinc-300">
      <h3 className="font-semibold text-zinc-100">{snapshot ? 'Immutable snapshot' : 'Confirm generation configuration'}</h3>
      <p className="break-all">Models · {models?.map(({ provider, model }) => provider + '/' + model).join(', ') || 'N/A'}</p>
      <p className="break-words font-mono">Effective parameters · {Object.entries(parameters ?? {})
        .map(([key, value]) => key + '=' + (value ?? 'unset')).join(' · ') || 'N/A'}</p>
      {Object.entries(prompts ?? {}).map(([strategy, prompt]) => (
        <p key={strategy} className="break-all font-mono">{strategy} {prompt
          ? <>v{prompt.version} · prompt_sha256 {prompt.sha256}</>
          : '· No approved USER_CUSTOM version with a valid schema'}</p>
      ))}
      {snapshot && (
        <details open>
          <summary className="cursor-pointer font-medium text-zinc-100">Frozen snapshot details</summary>
          <p className="mt-1 break-all font-mono">Snapshot ID · {snapshot.id}</p>
          {['snapshot_sha256', 'source_sha256', 'dataset_sha256'].map((key) => (
            <p key={key} className="mt-1 break-all font-mono">{key} · {snapshot[key] ?? 'N/A'}</p>
          ))}
          {[...new Set(snapshot.runs?.map((run) => run.target_source_sha256).filter(Boolean))].map((digest) => (
            <p key={digest} className="mt-1 break-all font-mono">target_source_sha256 · {digest}</p>
          ))}
        </details>
      )}
    </section>
  )
}
