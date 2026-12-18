import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { Badge } from '../../components/common'
import { ProjectPageHeader } from '../../components/projects/ProjectPageHeader'
import { GlossaryHint } from '../onboarding/HelpHint'
import {
  ApiError,
  approvePromptVersion,
  createPromptVersion,
  finalizePromptBundle,
  getPromptReadiness,
  listPrompts,
  listPromptVersions,
  normalizePromptVersion,
  renderPromptPreview,
  withSessionRefresh,
} from '../../services/api'

const strategies = ['L1', 'L2', 'L3', 'L4', 'L5']
const placeholders = ['function_name', 'function_signature', 'function_code', 'module_code', 'csv_cases', 'docstring']
export const DEFAULT_SCHEMA_VERSION = 'pytest-module/v1'
export const DEFAULT_OUTPUT_SCHEMA = Object.freeze({
  type: 'object',
  properties: { test_module: { type: 'string', minLength: 1 } },
  required: ['test_module'],
  additionalProperties: false,
})
export const DEFAULT_OUTPUT_SCHEMA_JSON = JSON.stringify(DEFAULT_OUTPUT_SCHEMA, null, 2)

const emptyTemplate = { system_template: '', user_template: '' }
const emptyVersion = {
  ...emptyTemplate,
  notes: '',
  schema_version: DEFAULT_SCHEMA_VERSION,
  output_schema_text: DEFAULT_OUTPUT_SCHEMA_JSON,
}
const emptyBundleEntry = { ...emptyTemplate, review_notes: '', placeholder_verified: false }
const queryOptions = { retry: false, gcTime: 0 }

const panelClass = 'min-w-0 space-y-4 rounded-lg border border-carbon-700 bg-carbon-850 p-4 sm:p-5'
const headingClass = 'text-base font-semibold text-zinc-100'
const focusClass = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]'
const buttonClass = `inline-flex min-h-10 items-center justify-center rounded-lg px-4 text-sm font-medium ${focusClass} disabled:opacity-50`
const primaryButton = `${buttonClass} bg-zinc-100 text-zinc-950 enabled:hover:bg-white`
const secondaryButton = `${buttonClass} border border-carbon-600 bg-carbon-900 text-zinc-200 enabled:hover:bg-carbon-800`
const statusStyles = {
  Approved: 'border-emerald-800 bg-emerald-950 text-emerald-200',
  Unapproved: 'border-amber-800 bg-amber-950 text-amber-200',
  Deprecated: 'border-carbon-600 bg-carbon-800 text-zinc-400',
  Empty: 'border-carbon-600 bg-carbon-800 text-zinc-400',
}
const versionStatuses = { APPROVED: 'Approved', UNAPPROVED: 'Unapproved', DEPRECATED: 'Deprecated' }
const SCHEMA_VERSION_PATTERN = /^[A-Za-z0-9]+(?:[._/-][A-Za-z0-9]+)*$/
const ALLOWED_JSON_SCHEMA_TYPES = new Set(['array', 'boolean', 'integer', 'null', 'number', 'object', 'string'])

function isExpired(error) {
  return error instanceof ApiError && error.status === 401
}

function deepEqualJson(a, b) {
  return JSON.stringify(a) === JSON.stringify(b)
}

export function validateProtocolFields(schemaVersionText, outputSchemaText) {
  const version = String(schemaVersionText ?? '').trim() || DEFAULT_SCHEMA_VERSION
  if (version.length > 64 || !SCHEMA_VERSION_PATTERN.test(version)) {
    return { error: 'Enter a valid schema_version (e.g. pytest-module/v1, up to 64 safe characters).' }
  }
  const rawSchema = String(outputSchemaText ?? '').trim()
  if (!rawSchema) {
    if (version === DEFAULT_SCHEMA_VERSION) {
      return { schema_version: version, output_schema: DEFAULT_OUTPUT_SCHEMA, isDefault: true }
    }
    return { error: 'Custom schema_version requires a valid JSON output_schema object.' }
  }
  let parsed
  try {
    parsed = JSON.parse(rawSchema)
  } catch {
    return { error: 'Output schema must be valid JSON.' }
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return { error: 'Output schema must be a JSON object.' }
  }
  if (Object.hasOwn(parsed, 'type')) {
    const types = Array.isArray(parsed.type) ? parsed.type : [parsed.type]
    if (!types.length || types.some((t) => typeof t !== 'string' || !ALLOWED_JSON_SCHEMA_TYPES.has(t))) {
      return { error: 'Output schema has an invalid JSON Schema "type".' }
    }
  }
  if (Object.hasOwn(parsed, 'properties') && (!parsed.properties || typeof parsed.properties !== 'object' || Array.isArray(parsed.properties))) {
    return { error: 'Output schema "properties" must be a JSON object.' }
  }
  if (Object.hasOwn(parsed, 'required') && (!Array.isArray(parsed.required) || parsed.required.some((item) => typeof item !== 'string'))) {
    return { error: 'Output schema "required" must be an array of property names.' }
  }
  const isDefault = version === DEFAULT_SCHEMA_VERSION && deepEqualJson(parsed, DEFAULT_OUTPUT_SCHEMA)
  return { schema_version: version, output_schema: parsed, isDefault }
}

function versionHasValidProtocol(rawVersion) {
  const normalized = normalizePromptVersion(rawVersion)
  if (!normalized || normalized.origin === 'LEGACY_UNKNOWN') return true
  if (normalized.origin !== 'USER_CUSTOM') return false
  if (!normalized.schema_version && !normalized.output_schema) return true
  if (!normalized.schema_version || !normalized.output_schema) return false
  return !validateProtocolFields(normalized.schema_version, JSON.stringify(normalized.output_schema)).error
}

function isLegacyMissingProtocol(rawVersion) {
  if (!rawVersion) return false
  if (rawVersion.origin === 'LEGACY_UNKNOWN' && (!rawVersion.schema_version || !rawVersion.output_schema)) return true
  return false
}

function PromptError({ error }) {
  if (!error) return null
  let message = 'The prompt request failed. Try again.'
  if (typeof error === 'string') message = error
  if (error instanceof ApiError) {
    const fallback = {
      401: 'Your session has expired. Sign in again.',
      404: 'The project, strategy, or version could not be found.',
      409: 'The prompt request conflicts with the current registry state. Refresh the registry and try again.',
      422: 'Check the submitted values and try again.',
    }[error.status]
    message = fallback ?? message
    if (fallback && error.message && error.message !== `Request failed (${error.status})`) message = error.message
    if (isExpired(error)) message = fallback
    if (error.status === 409 && error.code === 'PROMPT_NOT_APPROVED') {
      message = error.message && !/No current|No approved/i.test(error.message)
        ? error.message
        : 'This strategy has no approved version. Refresh the registry before trying again.'
    }
  }
  const fields = error instanceof ApiError && error.status === 422 ? Object.entries(error.fields ?? {}) : []

  return (
    <div role="alert" className="rounded-lg border border-red-800 bg-red-950/60 px-3 py-2 text-sm text-red-200 [overflow-wrap:anywhere]">
      <p>{message}</p>
      {fields.length > 0 && <ul className="mt-1 list-disc pl-4 font-mono text-xs">
        {fields.map(([field, detail]) => <li key={field}><code>{field}</code> · {detail}</li>)}
      </ul>}
    </div>
  )
}

function ReadinessBanner({ readiness }) {
  return (
    <div role="status" data-tour="prompts-readiness" className={`rounded-lg border px-4 py-3 text-sm ${readiness.all_approved
      ? 'border-emerald-800 bg-emerald-950/50 text-emerald-200'
      : 'border-amber-800 bg-amber-950/40 text-amber-200'}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-semibold">{readiness.all_approved ? 'All five strategies approved' : 'Prompt approvals pending'}</p>
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant="info" className="font-mono">USER_CUSTOM</Badge>
          <Badge variant="warning" className="font-mono">SRS TBD-04: Official templates unapproved</Badge>
        </div>
      </div>
      <p className="mt-1 flex flex-wrap gap-x-5 gap-y-1 text-xs">
        <span>Approved · {readiness.approved_strategies.join(', ') || 'None'}</span>
        <span>Missing approval · {readiness.missing_strategies.join(', ') || 'None'}</span>
      </p>
    </div>
  )
}

function StatusBadge({ status }) {
  return <span className={`rounded border px-2 py-0.5 text-xs font-medium ${statusStyles[status]}`}>{status}</span>
}

function OriginBadge({ origin }) {
  const value = typeof origin === 'string' && origin ? origin : 'USER_CUSTOM'
  return (
    <Badge variant={value === 'USER_CUSTOM' ? 'info' : 'warning'} className="font-mono">
      {value}
    </Badge>
  )
}

function StrategySelector({ slots, selected, onSelect, disabled }) {
  const byStrategy = new Map(slots.map((slot) => [slot.strategy, slot]))
  return (
    <section aria-label="Strategy selector" data-tour="prompts-strategies" className={panelClass}>
      <h2 className={headingClass}>Strategies</h2>
      <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-1">
        {strategies.map((strategy) => {
          const slot = byStrategy.get(strategy)
          const status = slot?.approved_version != null ? 'Approved' : slot?.current_version ? 'Unapproved' : 'Empty'
          const active = selected === strategy
          return (
            <li key={strategy} className="min-w-0">
              <button type="button" aria-pressed={active} onClick={() => onSelect(strategy)} disabled={disabled}
                className={`w-full rounded-lg border px-3 py-2 text-left ${focusClass} ${active
                  ? 'border-zinc-400 bg-carbon-800' : 'border-carbon-700 bg-carbon-900 enabled:hover:border-carbon-600'}`}>
                <span className="flex flex-wrap items-center justify-between gap-1">
                  <span className="font-mono text-sm font-semibold text-zinc-100">{strategy}</span><StatusBadge status={status} />
                </span>
                <span className="mt-1 block font-mono text-xs tabular-nums text-zinc-300">Current · {slot?.current_version ?? 0}</span>
                <span className="block font-mono text-xs tabular-nums text-zinc-400">Approved version · {slot?.approved_version ?? '—'}</span>
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function TextField({ label, value, onChange, required, rows = 3, monospace = false }) {
  return (
    <label className="block space-y-1 text-sm font-medium text-zinc-200">
      <span>{label}</span>
      <textarea value={value} onChange={(event) => onChange(event.target.value)} required={required}
        rows={rows} spellCheck={false} autoComplete="off"
        className={`block w-full resize-y rounded-lg border border-carbon-600 bg-carbon-900 px-3 py-2 text-sm text-zinc-100 ${focusClass} ${monospace ? 'font-mono text-xs' : ''}`} />
    </label>
  )
}

function ProtocolFields({ schemaVersion, outputSchemaText, onSchemaVersionChange, onOutputSchemaChange, idPrefix }) {
  const check = validateProtocolFields(schemaVersion, outputSchemaText)
  return (
    <details className="rounded-lg border border-carbon-700 bg-carbon-900 p-3">
      <summary className={`flex cursor-pointer flex-wrap items-center justify-between gap-2 rounded text-xs font-medium text-zinc-200 ${focusClass}`}>
        <span className="flex items-center gap-2">
          <span>Output protocol & JSON Schema</span>
          <Badge variant="neutral" className="font-mono">{schemaVersion.trim() || DEFAULT_SCHEMA_VERSION}</Badge>
        </span>
        <Badge variant={check.error ? 'danger' : 'success'}>
          {check.error ? 'Invalid schema' : 'Schema valid'}
        </Badge>
      </summary>
      <div className="mt-3 space-y-3">
        <div className="grid gap-1 text-xs font-medium text-zinc-300">
          <label htmlFor={`${idPrefix}-schema-version`}>Schema version</label>
          <input
            id={`${idPrefix}-schema-version`}
            type="text"
            value={schemaVersion}
            onChange={(event) => onSchemaVersionChange(event.target.value)}
            spellCheck={false}
            autoComplete="off"
            placeholder={DEFAULT_SCHEMA_VERSION}
            className={`min-h-9 w-full rounded-lg border border-carbon-600 bg-carbon-950 px-3 font-mono text-xs text-zinc-100 ${focusClass}`}
          />
        </div>
        <div className="grid gap-1 text-xs font-medium text-zinc-300">
          <div className="flex items-center justify-between gap-2">
            <label htmlFor={`${idPrefix}-output-schema`}>Output JSON Schema</label>
            <button
              type="button"
              onClick={() => {
                onSchemaVersionChange(DEFAULT_SCHEMA_VERSION)
                onOutputSchemaChange(DEFAULT_OUTPUT_SCHEMA_JSON)
              }}
              className="text-xs text-zinc-300 underline hover:text-zinc-100"
            >
              Reset default ({DEFAULT_SCHEMA_VERSION})
            </button>
          </div>
          <textarea
            id={`${idPrefix}-output-schema`}
            rows={5}
            value={outputSchemaText}
            onChange={(event) => onOutputSchemaChange(event.target.value)}
            spellCheck={false}
            autoComplete="off"
            className={`block w-full resize-y rounded-lg border border-carbon-600 bg-carbon-950 px-3 py-2 font-mono text-xs text-zinc-100 ${focusClass}`}
          />
        </div>
        {check.error && (
          <p className="text-xs text-red-300">{check.error}</p>
        )}
      </div>
    </details>
  )
}

function TemplateFields({ values, onChange }) {
  return (
    <>
      <TextField label="System template (optional)" value={values.system_template} monospace
        onChange={(text) => onChange('system_template', text)} />
      <TextField label="User template" value={values.user_template} rows={5} required monospace
        onChange={(text) => onChange('user_template', text)} />
    </>
  )
}

function exceedsLimit(text, max) {
  return text.length > max && Array.from(text).length > max
}

function templateError({ system_template, user_template }) {
  if (!user_template.trim()) return 'Enter a user template.'
  if (exceedsLimit(user_template, 32000)) return 'User template must be at most 32,000 characters.'
  if (exceedsLimit(system_template, 16000)) return 'System template must be at most 16,000 characters.'
  return null
}

function TemplateText({ label, value }) {
  return (
    <div>
      <p className="text-xs font-medium text-zinc-400">{label}</p>
      <pre className="mt-1 max-h-72 overflow-auto whitespace-pre-wrap rounded-lg border border-carbon-700 bg-carbon-950 p-3 font-mono text-xs text-zinc-200 [overflow-wrap:anywhere]">{value ?? '—'}</pre>
    </div>
  )
}

function Digest({ label, value }) {
  return <div><dt className="text-xs text-zinc-400">{label}</dt><dd className="break-all font-mono text-xs text-zinc-200">{value}</dd></div>
}

function VersionHistory({ history, onApprove, writing, error, notice }) {
  return (
    <section aria-label="Version history" data-tour="prompts-versions" className={panelClass}>
      <h3 className={headingClass}>Version history</h3>
      <PromptError error={history.error || error} />
      {notice && <p role="status" className="text-sm text-emerald-300">{notice}</p>}
      {history.isPending && <p role="status" className="text-sm text-zinc-400">Loading versions…</p>}
      {history.data?.length === 0 && <p className="text-sm text-zinc-400">No versions yet.</p>}
      {history.data?.length > 0 && <ul className="space-y-2">
        {history.data.map((version) => {
          const legacyBlocked = isLegacyMissingProtocol(version)
          const protocolValid = versionHasValidProtocol(version)
          const canApprove = !legacyBlocked && protocolValid
          return (
            <li key={version.id} className="space-y-2.5 rounded-lg border border-carbon-700 bg-carbon-900 p-3">
              <div className="flex flex-wrap items-center gap-2">
                <p className="mr-auto font-mono text-sm font-semibold text-zinc-100">Version {version.version}</p>
                <OriginBadge origin={version.origin} />
                {version.schema_version && (
                  <Badge variant="neutral" className="font-mono">{version.schema_version}</Badge>
                )}
                <StatusBadge status={versionStatuses[version.status]} />
                {version.status === 'UNAPPROVED' && (
                  <button
                    type="button"
                    disabled={Boolean(writing) || history.isError || !canApprove}
                    title={!canApprove ? 'Legacy version missing USER_CUSTOM output_schema; create a new version with a valid schema.' : undefined}
                    onClick={() => onApprove(version.version)}
                    className={secondaryButton}
                  >
                    Approve v{version.version}
                  </button>
                )}
              </div>
              {legacyBlocked && version.status === 'UNAPPROVED' && (
                <p className="text-xs text-amber-300">
                  Legacy version lacks a validated <code className="font-mono">output_schema</code>; create a new <code className="font-mono">USER_CUSTOM</code> version to approve.
                </p>
              )}
              <details className="text-sm text-zinc-300">
                <summary className={`cursor-pointer rounded text-xs text-zinc-400 hover:text-zinc-200 ${focusClass}`}>View template, schema, and notes</summary>
                <div className="mt-3 space-y-3">
                  <TemplateText label="System template" value={version.system_template} />
                  <TemplateText label="User template" value={version.user_template} />
                  {version.output_schema && (
                    <TemplateText label={`Output schema (${version.schema_version || DEFAULT_SCHEMA_VERSION})`} value={JSON.stringify(version.output_schema, null, 2)} />
                  )}
                  {version.notes && <p className="whitespace-pre-wrap text-xs text-zinc-300 [overflow-wrap:anywhere]">{version.notes}</p>}
                  <dl><Digest label="Template SHA-256" value={version.sha256} /></dl>
                </div>
              </details>
            </li>
          )
        })}
      </ul>}
    </section>
  )
}

function RenderPreview({ projectId, strategy, approved, request }) {
  const [context, setContext] = useState({})
  const [rendered, setRendered] = useState(null)
  const [error, setError] = useState(null)
  const [pending, setPending] = useState(false)
  const activeRequest = useRef(null)
  useEffect(() => () => activeRequest.current?.abort(), [])

  async function preview(event) {
    event.preventDefault()
    if (!approved || activeRequest.current) return
    const controller = new AbortController()
    activeRequest.current = controller
    setPending(true)
    setError(null)
    setRendered(null)
    try {
      const values = Object.fromEntries(approved.required_variables.map((name) => [name, context[name] ?? '']))
      const result = await request((token) => renderPromptPreview(token, projectId, strategy, values, controller.signal))
      if (!controller.signal.aborted) setRendered(result)
    } catch (err) {
      if (!controller.signal.aborted) setError(err)
    } finally {
      activeRequest.current = null
      if (!controller.signal.aborted) setPending(false)
    }
  }

  return (
    <section aria-label="Render preview" data-tour="prompts-preview" className={panelClass}>
      <h3 className={headingClass}>Render preview</h3>
      <p className="text-sm text-zinc-400">{approved
        ? `Using approved v${approved.version} (${approved.schema_version || DEFAULT_SCHEMA_VERSION}). Enter synthetic sample values only.`
        : 'Preview becomes available when an approved version is loaded.'}</p>
      <form onSubmit={preview} className="space-y-3">
        <fieldset disabled={!approved || pending} className="space-y-3">
          {approved?.required_variables.map((name) => (
            <TextField key={name} label={name} value={context[name] ?? ''} rows={2} monospace
              onChange={(value) => setContext((current) => ({ ...current, [name]: value }))} />
          ))}
          <button type="submit" className={primaryButton}>{pending ? 'Rendering…' : 'Render preview'}</button>
        </fieldset>
      </form>
      <PromptError error={error} />
      {rendered && <div className="space-y-3" aria-label="Rendered prompt" role="region">
        <p className="text-sm font-medium text-zinc-200">Rendered version {rendered.version}</p>
        <TemplateText label="Rendered system" value={rendered.rendered_system} />
        <TemplateText label="Rendered user" value={rendered.rendered_user} />
        <dl className="grid gap-3 text-sm sm:grid-cols-2">
          <Digest label="Template SHA-256" value={rendered.template_sha256} />
          <Digest label="Rendered SHA-256" value={rendered.rendered_sha256} />
        </dl>
      </div>}
    </section>
  )
}

function StrategyPanel({ projectId, strategy, slot, history, draft, updateDraft, request, runWrite, writing }) {
  const [createError, setCreateError] = useState(null)
  const [approvalError, setApprovalError] = useState(null)
  const [approvalNotice, setApprovalNotice] = useState('')
  const approved = history.isError ? undefined : history.data?.find(
    (item) => item.version === slot?.approved_version && item.status === 'APPROVED',
  )

  function createVersion(event) {
    event.preventDefault()
    const protocol = validateProtocolFields(draft.schema_version, draft.output_schema_text)
    const error = templateError(draft)
      || (exceedsLimit(draft.notes, 2000) && 'Notes must be at most 2,000 characters.')
      || protocol.error
    if (error) {
      setCreateError(error)
      return
    }
    const payload = {
      system_template: draft.system_template || null,
      user_template: draft.user_template,
      notes: draft.notes || null,
    }
    if (!protocol.isDefault) {
      payload.schema_version = protocol.schema_version
      payload.output_schema = protocol.output_schema
    }
    runWrite('create', (token) => createPromptVersion(token, projectId, strategy, payload), () => updateDraft(emptyVersion), setCreateError)
  }

  function approve(version) {
    setApprovalNotice('')
    const target = history.data?.find((item) => item.version === version)
    if (target && (isLegacyMissingProtocol(target) || !versionHasValidProtocol(target))) {
      setApprovalError('This version does not have a valid USER_CUSTOM output_schema. Create a new version with a valid schema before approving.')
      return
    }
    runWrite('approve', (token) => approvePromptVersion(token, projectId, strategy, version),
      () => setApprovalNotice(`Version ${version} approved.`), setApprovalError)
  }

  return (
    <div className="min-w-0 space-y-4" aria-label={`${strategy} registry`} role="region">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold text-zinc-100">{strategy} prompt</h2>
        <Badge variant="info" className="font-mono">Origin: USER_CUSTOM</Badge>
      </div>
      <section aria-label="Create new version" data-tour="prompts-create" className={panelClass}>
        <h3 className={headingClass}>Create new version</h3>
        <form noValidate onSubmit={createVersion}>
          <fieldset disabled={Boolean(writing)} className="space-y-3">
            <TemplateFields values={draft} onChange={(field, value) => updateDraft({ ...draft, [field]: value })} />
            <ProtocolFields
              idPrefix={`prompt-${strategy}`}
              schemaVersion={draft.schema_version ?? DEFAULT_SCHEMA_VERSION}
              outputSchemaText={draft.output_schema_text ?? DEFAULT_OUTPUT_SCHEMA_JSON}
              onSchemaVersionChange={(schema_version) => updateDraft({ ...draft, schema_version })}
              onOutputSchemaChange={(output_schema_text) => updateDraft({ ...draft, output_schema_text })}
            />
            <TextField label="Notes (optional)" value={draft.notes} onChange={(notes) => updateDraft({ ...draft, notes })} />
            <PromptError error={createError} />
            <button type="submit" className={primaryButton}>{writing === 'create' ? 'Creating…' : 'Create version'}</button>
          </fieldset>
        </form>
      </section>
      <VersionHistory history={history} onApprove={approve} writing={writing} error={approvalError} notice={approvalNotice} />
      <RenderPreview key={approved?.id} projectId={projectId} strategy={strategy} approved={approved} request={request} />
    </div>
  )
}

function BundleFinalize({ projectId, runWrite, writing }) {
  const [entries, setEntries] = useState({})
  const [bundleSchemaVersion, setBundleSchemaVersion] = useState(DEFAULT_SCHEMA_VERSION)
  const [bundleOutputSchemaText, setBundleOutputSchemaText] = useState(DEFAULT_OUTPUT_SCHEMA_JSON)
  const [error, setError] = useState(null)
  const [digest, setDigest] = useState('')
  const confirmed = strategies.every((strategy) => entries[strategy]?.placeholder_verified)

  function updateEntry(strategy, field, value) {
    setEntries((current) => {
      const entry = { ...emptyBundleEntry, ...current[strategy], [field]: value }
      if (field === 'system_template' || field === 'user_template') entry.placeholder_verified = false
      return { ...current, [strategy]: entry }
    })
  }

  function finalize(event) {
    event.preventDefault()
    if (!confirmed) return
    const protocol = validateProtocolFields(bundleSchemaVersion, bundleOutputSchemaText)
    if (protocol.error) {
      setError(protocol.error)
      return
    }
    const payload = []
    for (const strategy of strategies) {
      const entry = entries[strategy]
      const fieldError = templateError(entry)
        || (!entry.review_notes.trim() && 'Enter review notes.')
        || (exceedsLimit(entry.review_notes, 2000) && 'Review notes must be at most 2,000 characters.')
      if (fieldError) {
        setError(`${strategy} · ${fieldError}`)
        return
      }
      const item = { ...entry, strategy, system_template: entry.system_template || null }
      if (!protocol.isDefault) {
        item.schema_version = protocol.schema_version
        item.output_schema = protocol.output_schema
      }
      payload.push(item)
    }

    runWrite('finalize', (token) => finalizePromptBundle(token, projectId, { strategies: payload }), (result) => {
      setDigest(result.bundle_sha256)
      setEntries({})
    }, setError)
  }

  return (
    <details data-tour="prompts-bundle" className={panelClass}>
      <summary className={`cursor-pointer rounded ${headingClass} ${focusClass}`}>Finalize prompt bundle</summary>
      <p className="text-sm text-zinc-400">Create and approve a unified <code className="font-mono text-xs text-zinc-200">USER_CUSTOM</code> version across L1–L5 with a shared output protocol.</p>
      <form noValidate onSubmit={finalize} aria-label="Finalize prompt bundle" className="space-y-4">
        <ProtocolFields
          idPrefix="bundle-protocol"
          schemaVersion={bundleSchemaVersion}
          outputSchemaText={bundleOutputSchemaText}
          onSchemaVersionChange={setBundleSchemaVersion}
          onOutputSchemaChange={setBundleOutputSchemaText}
        />
        <div className="grid gap-4 xl:grid-cols-2">
          {strategies.map((strategy) => {
            const entry = entries[strategy] ?? emptyBundleEntry
            const update = (field, value) => updateEntry(strategy, field, value)
            return (
              <fieldset key={strategy} disabled={Boolean(writing)} className="min-w-0 space-y-3 rounded-lg border border-carbon-700 bg-carbon-900 px-3 pb-3">
                <legend className="px-1 font-mono text-sm font-semibold text-zinc-100">{strategy}</legend>
                <TemplateFields values={entry} onChange={update} />
                <TextField label="Review notes" value={entry.review_notes} required onChange={(value) => update('review_notes', value)} />
                <label className="flex items-center gap-2 text-sm text-zinc-200">
                  <input type="checkbox" checked={entry.placeholder_verified} required className={`accent-zinc-200 ${focusClass}`}
                    onChange={(event) => update('placeholder_verified', event.target.checked)} />
                  I verified the placeholders for {strategy}
                </label>
              </fieldset>
            )
          })}
        </div>
        <PromptError error={error} />
        <button type="submit" disabled={Boolean(writing) || !confirmed} className={primaryButton}>
          {writing === 'finalize' ? 'Finalizing…' : 'Finalize bundle'}
        </button>
      </form>
      {digest && <div role="status" className="text-sm text-emerald-300">
        <p>Bundle finalized.</p><dl className="mt-2"><Digest label="Bundle SHA-256" value={digest} /></dl>
      </div>}
    </details>
  )
}

function PromptRegistry({ projectId, session, onExpire, onRefresh }) {
  const [selected, setSelected] = useState('L1')
  const [drafts, setDrafts] = useState({})
  const [writing, setWriting] = useState(null)
  const [expired, setExpired] = useState(false)
  const writeLock = useRef(false)
  const refreshInFlightRef = useRef(null)
  const expiredSessionRef = useRef(null)
  const hasExpiredRef = useRef(false)
  const queryClient = useQueryClient()
  const queryKey = ['private', 'prompts', projectId]

  useEffect(() => {
    if (session?.accessToken) {
      setExpired(false)
      expiredSessionRef.current = null
      hasExpiredRef.current = false
    }
  }, [session?.accessToken])

  async function request(call) {
    let attemptedSession = session
    const refreshSession = onRefresh && (async (staleSession) => {
      if (!staleSession?.accessToken || hasExpiredRef.current || expiredSessionRef.current) return null
      if (!refreshInFlightRef.current) {
        const inFlight = Promise.resolve(onRefresh(staleSession)).finally(() => {
          Promise.resolve().then(() => {
            if (refreshInFlightRef.current === inFlight) {
              refreshInFlightRef.current = null
            }
          })
        })
        refreshInFlightRef.current = inFlight
      }
      const refreshed = await refreshInFlightRef.current
      if (refreshed?.accessToken) attemptedSession = refreshed
      return refreshed
    })
    try {
      return await withSessionRefresh(session, refreshSession, call)
    } catch (error) {
      if (isExpired(error)) {
        setExpired(true)
        if (!hasExpiredRef.current && expiredSessionRef.current !== attemptedSession) {
          hasExpiredRef.current = true
          expiredSessionRef.current = attemptedSession
          onExpire?.(attemptedSession)
        }
      }
      throw error
    }
  }

  const registry = useQuery({
    ...queryOptions,
    queryKey,
    enabled: Boolean(session?.accessToken && projectId) && !expired,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
    queryFn: ({ signal }) => request(async (token) => {
      const [slots, readiness] = await Promise.all([
        listPrompts(token, projectId, signal), getPromptReadiness(token, projectId, signal),
      ])
      return { slots, readiness }
    }),
  })
  const history = useQuery({
    ...queryOptions,
    queryKey: [...queryKey, 'versions', selected],
    enabled: Boolean(session?.accessToken && projectId) && !expired && registry.isSuccess,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
    queryFn: ({ signal }) => request((token) => listPromptVersions(token, projectId, selected, signal)),
  })
  function refresh() {
    return queryClient.invalidateQueries({ queryKey })
  }

  async function runWrite(action, call, onSuccess, setError) {
    if (writeLock.current || expired) return
    writeLock.current = true
    setWriting(action)
    setError(null)
    try {
      onSuccess(await request(call))
      await refresh()
    } catch (error) {
      setError(error)
    } finally {
      writeLock.current = false
      setWriting(null)
    }
  }

  return (
    <div className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-8">
      <ProjectPageHeader projectId={projectId} title="Prompts"
        description={<>Author and approve project-scoped L1–L5 <code className="font-mono text-xs text-zinc-200">USER_CUSTOM</code> prompt templates and JSON output schemas. <GlossaryHint term="strategies" /></>} actions={(
        <button type="button" onClick={refresh} disabled={expired || registry.isFetching || history.isFetching || Boolean(writing)}
          className={secondaryButton}>Refresh registry</button>
      )} />
      <div role="note" data-tour="prompts-note" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-carbon-700 bg-carbon-850 px-4 py-3 text-sm text-zinc-300">
        <span>
          <strong className="font-semibold text-zinc-100">SRS TBD-04: Official templates unapproved.</strong>{' '}
          Official TBD-04 templates are not bundled; all authored versions are stamped <code className="font-mono text-xs text-zinc-100">USER_CUSTOM</code> and require a valid JSON <code className="font-mono text-xs text-zinc-100">output_schema</code>.
        </span>
      </div>
      {registry.isPending && <p role="status" className="text-sm text-zinc-400">Loading prompt registry…</p>}
      <PromptError error={registry.error || (expired && (history.error || new ApiError(401, 'AUTH_SESSION_INVALID', 'Your session has expired. Sign in again.')))} />
      {registry.data && !expired && registry.error?.status !== 404 && <>
        <ReadinessBanner readiness={registry.data.readiness} />
        <div data-tour="prompts-placeholders" className={panelClass}>
          <h2 className={headingClass}>Allowed placeholders</h2>
          <ul className="flex flex-wrap gap-2 text-xs text-zinc-200">
            {placeholders.map((name) => <li key={name}><code className="inline-block rounded border border-carbon-600 bg-carbon-900 px-2 py-1 font-mono">{`{${name}}`}</code></li>)}
          </ul>
          <p className="text-xs text-zinc-400">Use single braces for template variables and double braces for literal braces.</p>
        </div>
        <BundleFinalize projectId={projectId} runWrite={runWrite} writing={writing} />
        <div className="grid items-start gap-4 lg:grid-cols-[14rem_minmax(0,1fr)]">
          <StrategySelector slots={registry.data.slots} selected={selected} onSelect={setSelected} disabled={Boolean(writing)} />
          <StrategyPanel key={selected} projectId={projectId} strategy={selected} history={history}
            slot={registry.data.slots.find((slot) => slot.strategy === selected)}
            draft={drafts[selected] ?? emptyVersion} updateDraft={(draft) => setDrafts((current) => ({ ...current, [selected]: draft }))}
            request={request} runWrite={runWrite} writing={writing} />
        </div>
      </>}
    </div>
  )
}

export function PromptsManagementPage({ session, onExpire, onRefresh }) {
  const { projectId } = useParams()
  return <PromptRegistry key={projectId} projectId={projectId} session={session} onExpire={onExpire} onRefresh={onRefresh} />
}
