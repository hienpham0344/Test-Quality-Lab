import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useOutletContext, useParams } from 'react-router-dom'
import { Eye, EyeOff, Settings2 } from 'lucide-react'
import { ProjectPageHeader } from '../../components/projects/ProjectPageHeader'
import { formatDate } from '../../lib/format-date'
import {
  ApiError, deleteAiConfig, fetchAiProviderModels, listAiConfigs, listAiProviderModels, listAiProviders, rotateAiConfigEncryption, upsertAiConfig, withSessionRefresh,
} from '../../services/api'
import { modelIdError, ModelPicker } from './ModelPicker'

const parameters = [
  { id: 'temperature', label: 'Temperature', min: 0, max: 2, step: 'any', initial: 0 },
  { id: 'max_tokens', label: 'Max tokens', min: 1, max: 16384, step: 1, initial: 2048 },
  { id: 'top_p', label: 'Top P', min: 0, max: 1, step: 'any', initial: 1 },
  { id: 'seed', label: 'Seed (optional)', min: 0, max: 2147483647, step: 1, initial: '' },
  { id: 'timeout_seconds', label: 'Timeout (seconds)', min: 0, max: 120, step: 'any', initial: 30 },
]

const defaultParams = Object.fromEntries(parameters.map(({ id, initial }) => [id, initial]))
const inputClass = 'min-h-11 w-full rounded-lg border border-carbon-700 bg-carbon-900 px-3 text-sm text-zinc-100 focus:border-zinc-300 focus:outline-none'
const buttonClass = 'min-h-11 rounded-lg border border-carbon-600 px-4 text-sm hover:bg-carbon-800 disabled:opacity-50'
const errorClass = 'text-sm text-red-400'
const actionMessages = {
  save: 'Configuration saved.',
  rotate: 'Credential encryption rotated.',
  delete: 'Credential deleted.',
}

function isApiError(error, status) {
  return error instanceof ApiError && error.status === status
}

function isVaultUnavailable(error) {
  return isApiError(error, 503) && error.code === 'SERVICE_UNAVAILABLE'
}

function formatModelLoadError(error) {
  if (isApiError(error, 401)) return null
  if (error?.fields?.reason === 'timeout') {
    return 'Loading models timed out. Try again or enter a model ID manually.'
  }
  const upstreamStatus = error?.fields?.upstream_status
  if (upstreamStatus === '401' || upstreamStatus === '403') {
    return 'The provider rejected the API key. Check the key or enter a model ID manually.'
  }
  if (isApiError(error, 409) && error.code === 'CREDENTIAL_MISSING') {
    return 'Enter an API key above and select Load models, or type a model ID manually.'
  }
  if (isApiError(error, 422)) {
    return 'Enter an API key of 8–512 characters to load models.'
  }
  return 'Could not load available models. Try again or enter a model ID manually.'
}

function validateConfiguration(form, provider, apiKey, model, params) {
  const errors = {}
  const values = {}
  if (!provider) errors.provider = 'Choose a provider.'
  if (apiKey.length < 8 || apiKey.length > 512) errors.api_key = 'Enter an API key of 8–512 characters.'
  const modelError = modelIdError({ provider, model })
  if (modelError) errors.default_model = modelError

  for (const { id, min, max, step } of parameters) {
    const raw = params[id]
    const value = Number(raw)
    const badInput = form.elements.namedItem(id).validity.badInput
    if (id === 'seed' && raw === '' && !badInput) {
      values[id] = null
    } else if (badInput || raw === '' || !Number.isFinite(value) || value < min || value > max
      || (step === 1 && !Number.isInteger(value)) || (id === 'timeout_seconds' && value === 0)) {
      errors[`default_params.${id}`] = id === 'timeout_seconds'
        ? 'Enter a number greater than 0 and up to 120.'
        : `Enter ${step === 1 ? 'an integer' : 'a number'} from ${min} to ${max}.`
    } else {
      values[id] = value
    }
  }
  return { errors, values }
}

function FieldError({ field, errors }) {
  return errors[field] ? <p id={`ai-error-${field}`} role="alert" className={errorClass}>{errors[field]}</p> : null
}

function fieldErrorProps(field, errors) {
  return errors[field] ? { 'aria-invalid': true, 'aria-describedby': `ai-error-${field}` } : {}
}

export function ProviderConfigurationPage({ session, onExpire, onRefresh }) {
  const { projectId } = useParams()
  const auth = useOutletContext()
  return (
    <ProviderConfiguration key={projectId} projectId={projectId}
      session={session ?? auth?.session} onExpire={onExpire ?? auth?.onExpire} onRefresh={onRefresh ?? auth?.onRefresh} />
  )
}

function ProviderConfiguration({ projectId, session, onExpire, onRefresh }) {
  const queryClient = useQueryClient()
  const secretInput = useRef(null)
  const activeAction = useRef(null)
  const activeModelFetch = useRef(null)
  const [provider, setProvider] = useState('')
  const [model, setModel] = useState('')
  const [params, setParams] = useState(defaultParams)
  const [showSecret, setShowSecret] = useState(false)
  const [errors, setErrors] = useState({})
  const [pending, setPending] = useState(false)
  const [confirmation, setConfirmation] = useState(null)
  const [deletedProviders, setDeletedProviders] = useState([])
  const [actionVaultError, setActionVaultError] = useState(false)
  const [manualModels, setManualModels] = useState(null)
  const [manualModelsLoading, setManualModelsLoading] = useState(false)
  const [manualModelsError, setManualModelsError] = useState(null)
  const [message, setMessage] = useState(null)
  const [expired, setExpired] = useState(false)
  const refreshInFlightRef = useRef(null)
  const expiredSessionRef = useRef(null)
  const hasExpiredRef = useRef(false)

  useEffect(() => {
    if (session?.accessToken) {
      setExpired(false)
      expiredSessionRef.current = null
      hasExpiredRef.current = false
      setMessage((current) => (current?.text === 'Your session has expired. Sign in again.' ? null : current))
    }
  }, [session?.accessToken])

  const enabled = Boolean(projectId && session?.accessToken) && !expired
  const configsKey = ['private', 'ai-configs', projectId]
  const queryOptions = {
    enabled,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: !expired,
    refetchOnReconnect: !expired,
  }

  async function request(call, signal) {
    let attemptedSession = session
    const callWithToken = (token) => {
      signal.throwIfAborted()
      return call(token)
    }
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
      return await withSessionRefresh(session, refreshSession, callWithToken)
    } catch (error) {
      if (!signal?.aborted && isApiError(error, 401)) {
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

  const providersQuery = useQuery({
    ...queryOptions,
    queryKey: ['private', 'ai-providers', projectId],
    queryFn: ({ signal }) => request((token) => listAiProviders(token, projectId, signal), signal),
  })
  const configsQuery = useQuery({
    ...queryOptions,
    queryKey: configsKey,
    queryFn: ({ signal }) => request((token) => listAiConfigs(token, projectId, signal), signal),
  })
  const providers = providersQuery.data ?? []
  const configs = configsQuery.data ?? []
  const listVaultError = isVaultUnavailable(configsQuery.error)
  const vaultUnavailable = listVaultError || actionVaultError
  const savedConfig = configs.find((config) => config.provider === provider)
  const canAutoLoadModels = Boolean(provider) && !vaultUnavailable && (Boolean(savedConfig) || provider === 'openrouter')
  const modelsQuery = useQuery({
    ...queryOptions,
    enabled: enabled && canAutoLoadModels,
    queryKey: ['private', 'ai-provider-models', projectId, provider, savedConfig?.updated_at ?? 'public'],
    queryFn: ({ signal }) => request((token) => listAiProviderModels(token, projectId, provider, signal), signal),
  })
  const activeManualModels = manualModels?.provider === provider ? manualModels : null
  const activeQueryModels = modelsQuery.data?.provider === provider ? modelsQuery.data : null
  const availableModels = activeManualModels?.models ?? activeQueryModels?.models ?? []
  const modelsSource = activeManualModels?.source ?? activeQueryModels?.source ?? null
  const modelsLoaded = Boolean(activeManualModels || activeQueryModels)
  const modelsLoading = manualModelsLoading || (canAutoLoadModels && modelsQuery.isFetching)
  const modelsErrorText = manualModelsError ?? (
    !activeManualModels && modelsQuery.isError && !isApiError(modelsQuery.error, 401)
      ? formatModelLoadError(modelsQuery.error)
      : null
  )

  useEffect(() => {
    if (!expired) return
    activeModelFetch.current?.abort()
    activeModelFetch.current = null
    setManualModels(null)
    setManualModelsLoading(false)
    setManualModelsError(null)
    if (secretInput.current) secretInput.current.value = ''
    setShowSecret(false)
  }, [expired])

  useLayoutEffect(() => {
    const input = secretInput.current
    return () => {
      input.value = ''
      activeAction.current?.abort()
      activeModelFetch.current?.abort()
    }
  }, [])

  function clearSecret() {
    secretInput.current.value = ''
    setShowSecret(false)
  }

  function resetManualModels() {
    activeModelFetch.current?.abort()
    activeModelFetch.current = null
    setManualModels(null)
    setManualModelsLoading(false)
    setManualModelsError(null)
  }

  function selectProvider(id) {
    const saved = configs.find((config) => config.provider === id)
    setProvider(id)
    setModel(saved?.default_model ?? '')
    setParams({ ...defaultParams, ...saved?.default_params, seed: saved?.default_params?.seed ?? '' })
    clearSecret()
    resetManualModels()
    setErrors({})
    setMessage(null)
  }

  async function loadModels() {
    if (!enabled || expired || !provider) return false
    const typedKey = secretInput.current?.value.trim() ?? ''
    setManualModelsError(null)

    if (typedKey) {
      if (typedKey.length < 8 || typedKey.length > 512) {
        setManualModelsError('Enter an API key of 8–512 characters to load models.')
        return false
      }
      activeModelFetch.current?.abort()
      const controller = new AbortController()
      const { signal } = controller
      activeModelFetch.current = controller
      setManualModelsLoading(true)
      try {
        // Keep the unsaved API key out of React Query cache/mutation state.
        const result = await request(
          (token) => fetchAiProviderModels(token, projectId, provider, { api_key: typedKey }, signal),
          signal,
        )
        if (signal.aborted) return false
        setManualModels({
          provider,
          models: Array.isArray(result?.models) ? result.models : [],
          source: result?.source ?? 'provided_key',
        })
        return true
      } catch (error) {
        if (signal.aborted) return false
        if (isApiError(error, 401)) {
          clearSecret()
        } else {
          setManualModelsError(formatModelLoadError(error))
        }
        return false
      } finally {
        if (activeModelFetch.current === controller) activeModelFetch.current = null
        if (!signal.aborted) setManualModelsLoading(false)
      }
    }

    if (canAutoLoadModels) {
      resetManualModels()
      const result = await modelsQuery.refetch()
      return result.isSuccess
    }

    setManualModelsError('Enter an API key above and select Load models, or type a model ID manually.')
    return false
  }

  async function retryVault() {
    const result = await configsQuery.refetch()
    if (result.isSuccess) {
      setActionVaultError(false)
      setDeletedProviders([])
    }
  }

  async function runAction(action, call, applyResult, onSuccess) {
    if (activeAction.current || expired) return
    const controller = new AbortController()
    const { signal } = controller
    activeAction.current = controller
    setPending(true)
    setMessage(null)

    try {
      const result = await request((token) => call(token, signal), signal)
      if (signal.aborted) return
      onSuccess?.()
      await queryClient.cancelQueries({ queryKey: configsKey, exact: true })
      if (signal.aborted) return
      queryClient.setQueryData(configsKey, (previous) => applyResult(previous, result))
      void queryClient.invalidateQueries({ queryKey: configsKey, exact: true })
      setMessage({ text: actionMessages[action] })
    } catch (error) {
      if (signal.aborted) return
      if (isApiError(error, 401)) {
        clearSecret()
      } else if (action !== 'delete' && isVaultUnavailable(error)) {
        setActionVaultError(true)
      } else if (action === 'save' && isApiError(error, 422)) {
        const { model: modelError, ...fields } = error.fields
        setErrors({ ...fields, default_model: fields.default_model ?? modelError })
        setMessage({ error: true, text: 'The server rejected the configuration. Check the form fields.' })
      } else {
        setMessage({ error: true, text: isApiError(error, 404) && action === 'delete'
          ? 'No saved credential was found for this provider.'
          : 'The request failed. Try again.' })
      }
    } finally {
      activeAction.current = null
      if (!signal.aborted) setPending(false)
    }
  }

  function updateConfig(previous = [], config) {
    const known = previous.some((item) => item.provider === config.provider)
    return known
      ? previous.map((item) => item.provider === config.provider ? config : item)
      : [...previous, config]
  }

  function save(event) {
    event.preventDefault()
    if (!enabled || expired || vaultUnavailable || pending) return
    const apiKey = secretInput.current.value.trim()
    const defaultModel = model.trim()
    const validation = validateConfiguration(event.currentTarget, provider, apiKey, defaultModel, params)
    setErrors(validation.errors)
    setMessage(null)
    if (Object.keys(validation.errors).length) return

    // Keep the payload out of React Query mutation state, which stores mutation variables.
    void runAction('save', (token, signal) => upsertAiConfig(token, projectId, provider, {
      api_key: apiKey, default_model: defaultModel, default_params: validation.values,
    }, signal), updateConfig, () => {
      clearSecret()
      resetManualModels()
    })
  }

  function rotate(id) {
    void runAction('rotate', (token, signal) => rotateAiConfigEncryption(token, projectId, id, signal), updateConfig)
  }

  function remove(id) {
    void runAction('delete', (token, signal) => deleteAiConfig(token, projectId, id, signal),
      (previous) => previous?.filter((config) => config.provider !== id),
      () => {
        if (listVaultError) setActionVaultError(true)
        setDeletedProviders((previous) => [...previous, id])
        setConfirmation(null)
      })
  }

  function deleteControls(id, label, buttonText = 'Delete') {
    return confirmation === id ? (
      <div className="space-y-2">
        <p className="text-sm text-zinc-300">Delete the saved credential for {label}?</p>
        <div className="flex flex-wrap gap-2">
          <button type="button" className={`${buttonClass} text-red-300`} disabled={pending || expired} onClick={() => remove(id)}>Confirm delete</button>
          <button type="button" className={buttonClass} disabled={pending} onClick={() => setConfirmation(null)}>Cancel</button>
        </div>
      </div>
    ) : (
      <button type="button" className={`${buttonClass} text-red-300`} disabled={pending || expired} onClick={() => setConfirmation(id)}>
        {buttonText}
      </button>
    )
  }

  return (
    <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-9">
      <ProjectPageHeader projectId={projectId} title="AI provider configuration"
        description="Configure LLM provider models, encrypted vault API credentials, and default generation parameters." />
      <p role="note" data-tour="ai-config-note" className="rounded-lg border border-carbon-700 bg-carbon-850 p-3.5 text-sm text-zinc-300">
        Saving validates key format and encrypts the API key in the server vault. Saving does not call the provider.
      </p>
      {vaultUnavailable && (
        <div className="space-y-2 rounded-lg border border-amber-800 bg-amber-950/30 p-4 text-sm text-amber-200">
          <p role="alert">The server credential vault is unavailable. Ask an administrator to configure <code>CREDENTIAL_ENCRYPTION_KEYS</code>, then retry to check availability.</p>
          <button type="button" className={buttonClass} disabled={configsQuery.isFetching || pending} onClick={retryVault}>Retry</button>
        </div>
      )}
      {expired && <p role="alert" className={errorClass}>Your session has expired. Sign in again.</p>}
      {message && <p role={message.error ? 'alert' : 'status'} className={message.error ? errorClass : 'text-sm text-emerald-300'}>{message.text}</p>}
      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <section aria-labelledby="provider-settings-title" className="min-w-0 rounded-lg border border-carbon-700 bg-carbon-850">
          <h2 id="provider-settings-title" className="flex items-center gap-2.5 border-b border-carbon-700 px-4 py-4 text-base font-semibold text-zinc-100 sm:px-5">
            <Settings2 size={17} aria-hidden="true" className="text-zinc-200" /> Provider settings
          </h2>
          <form noValidate onSubmit={save} className="p-4 sm:p-5">
            <fieldset className="space-y-5" disabled={!enabled || pending || expired}>
              <fieldset data-tour="ai-config-provider" className="space-y-2" disabled={configsQuery.isPending} {...fieldErrorProps('provider', errors)}>
                <legend className="text-sm font-medium text-zinc-200">Provider</legend>
                {providersQuery.isLoading && <p role="status" className="text-sm text-zinc-400">Loading provider catalog…</p>}
                {providersQuery.isError && !isApiError(providersQuery.error, 401) && (
                  <div className="space-y-2">
                    <p role="alert" className={errorClass}>Could not load the provider catalog.</p>
                    <button type="button" className={buttonClass} onClick={() => providersQuery.refetch()}>Retry catalog</button>
                  </div>
                )}
                <div className="grid gap-2 sm:grid-cols-3">
                  {providers.map(({ id, label, auth_scheme }) => (
                    <label key={id} className="flex min-h-12 cursor-pointer items-center gap-2 rounded-lg border border-carbon-700 p-3 text-sm text-zinc-100 has-checked:border-zinc-500 has-checked:bg-carbon-800">
                      <input type="radio" name="ai-provider" value={id} checked={id === provider}
                        onChange={() => selectProvider(id)} className="accent-zinc-200" />
                      <span>{label}<span className="block text-xs text-zinc-400">{auth_scheme}</span></span>
                    </label>
                  ))}
                </div>
                <FieldError field="provider" errors={errors} />
              </fieldset>
              <div data-tour="ai-config-model" className="space-y-2">
                <label htmlFor="ai-model" className="text-sm font-medium text-zinc-200">Model identifier</label>
                <ModelPicker
                  key={provider || 'none'}
                  value={model}
                  onChange={setModel}
                  models={availableModels}
                  source={modelsSource}
                  hasLoaded={modelsLoaded}
                  loading={modelsLoading}
                  disabled={!enabled || pending || expired}
                  providerSelected={Boolean(provider)}
                  canAutoLoad={canAutoLoadModels}
                  errorText={modelsErrorText}
                  onLoadModels={loadModels}
                  inputClass={inputClass}
                  buttonClass={buttonClass}
                  errorProps={fieldErrorProps('default_model', errors)}
                />
                <FieldError field="default_model" errors={errors} />
              </div>
              <div data-tour="ai-config-key" className="space-y-2">
                <label htmlFor="ai-secret" className="text-sm font-medium text-zinc-200">API key</label>
                <div className="relative">
                  <input id="ai-secret" ref={secretInput} type={showSecret ? 'text' : 'password'} required autoComplete="off"
                    spellCheck={false} className={`${inputClass} pr-14`} {...fieldErrorProps('api_key', errors)} />
                  <button type="button" onClick={() => setShowSecret((value) => !value)} aria-label={showSecret ? 'Hide API key' : 'Show API key'}
                    className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-2 text-zinc-400 hover:text-white focus-visible:outline-2 focus-visible:outline-[#e4e4e7]">
                    {showSecret ? <EyeOff size={18} /> : <Eye size={18} />}
                  </button>
                </div>
                <FieldError field="api_key" errors={errors} />
              </div>
              <fieldset data-tour="ai-config-params" className="grid gap-3 sm:grid-cols-3">
                <legend className="mb-2 text-sm font-medium text-zinc-200">Generation parameters</legend>
                {parameters.map(({ id, label, min, max, step }) => {
                  const field = `default_params.${id}`
                  return (
                    <div key={id} className="grid content-start gap-1 text-xs text-zinc-300">
                      <label htmlFor={`ai-${id}`}>{label}</label>
                      <input id={`ai-${id}`} name={id} type="number" min={min} max={max} step={step} value={params[id]}
                        onChange={(event) => setParams({ ...params, [id]: event.target.value })} className={inputClass}
                        {...fieldErrorProps(field, errors)} />
                      <FieldError field={field} errors={errors} />
                    </div>
                  )
                })}
                <FieldError field="default_params" errors={errors} />
              </fieldset>
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-carbon-700 pt-5">
                <button type="button" className={buttonClass} onClick={clearSecret}>Clear key</button>
                <button type="submit" data-tour="ai-config-save" disabled={vaultUnavailable}
                  className="min-h-11 rounded-lg bg-zinc-100 px-5 text-sm font-medium text-zinc-950 hover:bg-white disabled:opacity-50">
                  Save configuration
                </button>
              </div>
            </fieldset>
          </form>
        </section>

        <section aria-labelledby="saved-credentials-title" data-tour="ai-config-saved" className="min-w-0 rounded-lg border border-carbon-700 bg-carbon-850">
          <h2 id="saved-credentials-title" className="border-b border-carbon-700 px-4 py-4 text-base font-semibold text-zinc-100 sm:px-5">Saved credentials</h2>
          <div className="space-y-4 p-4 sm:p-5">
            {configsQuery.isLoading && <p role="status" className="text-sm text-zinc-400">Loading saved credentials…</p>}
            {configsQuery.isError && !listVaultError && !isApiError(configsQuery.error, 401) && (
              <div className="space-y-2">
                <p role="alert" className={errorClass}>Could not load saved credentials.</p>
                <button type="button" className={buttonClass} onClick={() => configsQuery.refetch()}>Retry saved credentials</button>
              </div>
            )}
            {configsQuery.isSuccess && !configs.length && <p className="text-sm text-zinc-400">No saved credentials.</p>}
            {configs.map((config) => (
              <article key={config.provider} className="space-y-3 rounded-lg border border-carbon-700 bg-carbon-900 p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-sm font-semibold text-zinc-100">{config.provider}</h3>
                  {config.needs_rotation && <span className="rounded bg-amber-950 px-2 py-1 text-xs text-amber-200">Needs rotation</span>}
                </div>
                <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 break-words font-mono text-xs tabular-nums text-zinc-300">
                  <dt className="font-sans text-zinc-400">Model</dt><dd>{config.default_model}</dd>
                  <dt className="font-sans text-zinc-400">Key hint</dt><dd>{config.key_hint}</dd>
                  <dt className="font-sans text-zinc-400">Key ID</dt><dd>{config.key_id}</dd>
                  <dt className="font-sans text-zinc-400">Updated</dt><dd><time dateTime={config.updated_at}>{formatDate(config.updated_at)}</time></dd>
                </dl>
                <div className="flex flex-wrap gap-2">
                  <button type="button" className={buttonClass} disabled={pending || expired || vaultUnavailable}
                    onClick={() => rotate(config.provider)}>Rotate Encryption</button>
                  {deleteControls(config.provider, providers.find(({ id }) => id === config.provider)?.label ?? config.provider)}
                </div>
              </article>
            ))}
            {listVaultError && !configsQuery.data && providers.length > 0 && (
              <div className="space-y-2">
                <p className="text-sm text-zinc-400">Saved credentials cannot be listed. You can still delete a credential by provider.</p>
                {providers.filter(({ id }) => !deletedProviders.includes(id)).map(({ id, label }) => (
                  <div key={id} className="flex flex-wrap items-center gap-2">
                    <span>{label}</span>{deleteControls(id, label, 'Delete ' + id)}
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      </div>
    </section>
  )
}

export default ProviderConfigurationPage
