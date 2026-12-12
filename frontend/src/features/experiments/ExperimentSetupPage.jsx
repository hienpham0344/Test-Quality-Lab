import { AlertCircle, ArrowLeft, ArrowRight, Braces, Calculator, Check, ClipboardList, FileCode2, Save, SlidersHorizontal } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useOutletContext, useParams, useSearchParams } from 'react-router-dom'
import { ProjectPageHeader } from '../../components/projects/ProjectPageHeader'
import { GlossaryHint } from '../onboarding/HelpHint'
import {
  ApiError, createProjectExperiment, freezeExperimentSnapshot, getProjectExperiment, getPythonSource,
  listAiConfigs, listAiProviders, listDatasets, listPythonSources, patchProjectExperiment,
  validateExperimentConfig, withSessionRefresh,
} from '../../services/api'
import { storedFilename } from '../sources/UploadedFiles'
import { STRATEGY_TAXONOMY } from '../reports/report-metrics'
import { ExperimentMatrixPreview } from './ExperimentMatrixPreview'

const strategies = STRATEGY_TAXONOMY.map(({ key }) => key)
const steps = [
  { label: 'Source', title: 'Source and functions', hint: 'Choose a saved Python file and the functions to test.', icon: FileCode2 },
  { label: 'Configure', title: 'Run configuration', hint: 'Choose the models, strategies, and repeats for the comparison.', icon: SlidersHorizontal },
  { label: 'Review', title: 'Review draft', hint: 'Review the matrix, validate the configuration, and freeze the saved draft.', icon: ClipboardList },
]
const runLimit = 1000
const inputClass = 'min-h-11 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 text-sm text-slate-100 focus-visible:outline-2 focus-visible:outline-indigo-300'
const buttonClass = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg px-4 text-sm font-medium focus-visible:outline-2 focus-visible:outline-indigo-300 disabled:opacity-50'
const secondary = buttonClass + ' border border-slate-700 text-slate-200 hover:bg-slate-800'
const primary = buttonClass + ' bg-indigo-600 text-white enabled:hover:bg-indigo-500'
const modelLabel = ({ provider, model }) => `${provider}/${model}`
const draftQueryKey = (projectId, id) => ['private', 'experiment-draft', projectId, id]
const statusIs = (error, status) => error instanceof ApiError && error.status === status

const parameterFields = [
  { key: 'temperature', label: 'Temperature', defaultValue: 0, min: 0, max: 2 },
  { key: 'max_tokens', label: 'Max tokens', defaultValue: 2048, min: 1, max: 16384, integer: true },
  { key: 'top_p', label: 'Top P', defaultValue: 1, min: 0, max: 1 },
  { key: 'seed', label: 'Seed (optional)', defaultValue: null, min: 0, max: 2147483647, integer: true },
  { key: 'timeout_seconds', label: 'Timeout (seconds)', defaultValue: 30, min: 0, max: 120, exclusiveMin: true },
]

function draftForm(experiment, sourceId) {
  const config = experiment?.config
  return {
    name: experiment?.name ?? '',
    config: {
      source_id: config?.source_id ?? sourceId ?? '',
      source_revision: config?.source_revision ?? null,
      function_names: config?.function_names ?? [],
      dataset_id: config?.dataset_id ?? null,
      dataset_revision: config?.dataset_revision ?? null,
      selected_rows: config?.selected_rows ?? null,
      models: config?.models ?? [],
      strategies: config?.strategies ?? [],
      repeats: config?.repeats ?? 1,
      parameters: Object.fromEntries(parameterFields.map(({ key, defaultValue }) =>
        [key, config?.parameters?.[key] ?? defaultValue])),
    },
  }
}

function readDraft(key) {
  try {
    const stored = JSON.parse(sessionStorage.getItem(key))
    const config = stored?.form?.config
    if (stored?.version === 2 && typeof stored.form?.name === 'string'
      && typeof config?.source_id === 'string'
      && Array.isArray(config.function_names) && config.function_names.every((name) => typeof name === 'string')
      && Array.isArray(config.models) && config.models.every((model) =>
        typeof model?.provider === 'string' && typeof model.model === 'string')
      && Array.isArray(config.strategies) && config.strategies.every((value) => strategies.includes(value))) {
      return {
        form: draftForm(stored.form),
        legacyModels: Array.isArray(stored.legacyModels)
          ? stored.legacyModels.filter((model) => typeof model === 'string')
          : [],
      }
    }
    if (stored?.version === 1 && typeof stored.source?.id === 'string'
      && Number.isInteger(stored.source.revision) && stored.source.revision > 0
      && Array.isArray(stored.functions) && stored.functions.every((item) => typeof item?.name === 'string')
      && Array.isArray(stored.models) && stored.models.every((model) => typeof model === 'string')
      && Array.isArray(stored.strategies) && stored.strategies.every((value) => strategies.includes(value))
      && Number.isInteger(stored.repeats) && stored.repeats > 0 && stored.repeats <= runLimit) {
      return {
        form: draftForm({ config: {
          source_id: stored.source.id, source_revision: stored.source.revision,
          function_names: [...new Set(stored.functions.map(({ name }) => name))],
          strategies: stored.strategies, repeats: stored.repeats,
        } }),
        legacyModels: [...new Set(stored.models.map((model) => model.trim()).filter(Boolean))],
      }
    }
  } catch {
    // Storage may be unavailable or contain an invalid draft.
  }
  return null
}

function useExperimentQuery(queryKey, session, onRefresh, request, enabled = true, onAttemptedSession) {
  return useQuery({
    queryKey,
    queryFn: ({ signal }) => {
      const refreshSession = onRefresh && (async (staleSession) => {
        const refreshed = await onRefresh(staleSession)
        if (refreshed?.accessToken) onAttemptedSession?.(refreshed)
        return refreshed
      })
      return withSessionRefresh(session, refreshSession, (token) => request(token, signal))
    },
    enabled,
    retry: false,
    gcTime: 0,
  })
}

function ResourceState({ query, label, notFound }) {
  if (query.isPending) return <p role="status" className="text-sm text-slate-300">Loading {label}…</p>
  if (!query.isError) return null
  return (
    <div className="space-y-3">
      <p role="alert" className="text-sm text-rose-300">
        {notFound && statusIs(query.error, 404) ? notFound : `Could not load ${label}.`}
      </p>
      <button type="button" className={secondary} onClick={() => void query.refetch()} disabled={query.isFetching}>Retry</button>
    </div>
  )
}

function ExperimentWizard({ projectId, session, onExpire, onRefresh, sourceId, experiment, startInReview, onSaved }) {
  const path = '/projects/' + encodeURIComponent(projectId)
  const navigate = useNavigate()
  const storageKey = 'test-quality-lab:experiment-draft:' + projectId + (experiment ? ':' + experiment.id : '')
  const [form, setForm] = useState(() => draftForm(experiment, sourceId))
  const [savedForm, setSavedForm] = useState(form)
  const [recovery, setRecovery] = useState(() => readDraft(storageKey))
  const [legacyModels, setLegacyModels] = useState([])
  const [step, setStep] = useState(startInReview ? 2 : 0)
  const [providerChoice, setProviderChoice] = useState('')
  const [modelsText, setModelsText] = useState('')
  const [operation, setOperation] = useState(null)
  const [validation, setValidation] = useState(null)
  const [feedback, setFeedback] = useState(null)
  const [fieldError, setFieldError] = useState(null)
  const pending = useRef(null)
  const heading = useRef(null)
  const latestSession = useRef(session)
  useEffect(() => {
    latestSession.current = session
  }, [session])
  const trackAttemptedSession = (refreshed) => {
    latestSession.current = refreshed
  }
  const { config } = form

  const sources = useExperimentQuery(['private', 'experiment-sources', projectId], session, onRefresh,
    async (token, signal) => {
      const data = await listPythonSources(token, projectId, signal)
      if (!Array.isArray(data)) throw new Error('Invalid source list')
      return data
    }, true, trackAttemptedSession)
  const datasets = useExperimentQuery(['private', 'experiment-datasets', projectId], session, onRefresh,
    (token, signal) => listDatasets(token, projectId, signal), true, trackAttemptedSession)
  const providers = useExperimentQuery(['private', 'experiment-providers', projectId], session, onRefresh,
    (token, signal) => listAiProviders(token, projectId, signal), true, trackAttemptedSession)
  const aiConfigs = useExperimentQuery(['private', 'experiment-ai-configs', projectId], session, onRefresh,
    (token, signal) => listAiConfigs(token, projectId, signal), true, trackAttemptedSession)
  const selectedFile = sources.data?.find(({ id }) => id === config.source_id)
  const selectedSource = config.source_id ? {
    id: config.source_id, revision: config.source_revision ?? selectedFile?.current_revision,
  } : null
  const sourceVersion = useExperimentQuery(
    ['private', 'experiment-source', projectId, selectedSource?.id, selectedSource?.revision], session, onRefresh,
    (token, signal) => getPythonSource(token, projectId, {
      id: selectedSource.id, current_revision: selectedSource.revision,
    }, signal), Boolean(selectedFile && selectedSource?.revision), trackAttemptedSession,
  )

  const expired = [sources, sourceVersion, datasets, providers, aiConfigs].some(({ error }) => statusIs(error, 401))
  useEffect(() => {
    if (expired) onExpire?.(latestSession.current)
  }, [expired, onExpire])
  useEffect(() => () => pending.current?.abort(), [])

  const selectedDataset = datasets.data?.find(({ id }) => id === config.dataset_id)
  const provider = providerChoice || providers.data?.[0]?.id || ''
  const customModel = modelsText.trim()
  const customTarget = customModel && provider ? { provider, model: customModel } : null
  const models = customTarget && !config.models.some((target) => modelLabel(target) === modelLabel(customTarget))
    ? [...config.models, customTarget] : config.models
  const chosenStrategies = strategies.filter((strategy) => config.strategies.includes(strategy))
  const availableFunctions = new Map((sourceVersion.data?.functions ?? []).map((item) => [item.name, item]))
  const selectedFunctions = config.function_names.map((name) => availableFunctions.get(name)).filter(Boolean)
  const missingFunctions = selectedFunctions.length < config.function_names.length
  const sourceReady = sources.isSuccess && sourceVersion.isSuccess && selectedFunctions.length > 0 && !missingFunctions
  const repeats = config.repeats
  const repeatsValid = Number.isInteger(repeats) && repeats > 0 && repeats <= runLimit
  const expectedRuns = repeatsValid ? selectedFunctions.length * models.length * chosenStrategies.length * repeats : 0
  const invalidParameter = parameterFields.find(({ key, min, max, integer, exclusiveMin }) => {
    const value = config.parameters[key]
    if (key === 'seed' && value === null) return false
    return !Number.isFinite(value) || value < min || value > max
      || (integer && !Number.isInteger(value)) || (exclusiveMin && value === min)
  })
  const modelsTooLong = models.some(({ model }) => [...model].length > 120)
  const configurationReady = Boolean(form.name.trim()) && models.length > 0 && models.length <= 50
    && !modelsTooLong && !(customModel && !provider) && chosenStrategies.length > 0
    && repeatsValid && expectedRuns <= runLimit && !invalidParameter

  const payload = { name: form.name.trim(), config: { ...config, source_revision: selectedSource?.revision,
    models, strategies: chosenStrategies } }
  const configKey = JSON.stringify(payload.config)
  const validationResult = validation?.configKey === configKey ? validation.result : null
  const savedFormKey = JSON.stringify(savedForm)
  const clean = Boolean(experiment) && JSON.stringify(payload) === savedFormKey
  const unsaved = JSON.stringify(form) !== savedFormKey || legacyModels.length > 0
  useEffect(() => {
    if (recovery) return
    try {
      if (unsaved) sessionStorage.setItem(storageKey, JSON.stringify({ version: 2, form, legacyModels }))
      else sessionStorage.removeItem(storageKey)
    } catch {
      // Server draft operations still work when storage is unavailable.
    }
  }, [form, legacyModels, recovery, storageKey, unsaved])

  function updateConfig(changes) {
    setForm((current) => ({ ...current, config: { ...current.config, ...changes } }))
    setFieldError(null)
  }

  function goTo(next) {
    setFeedback(null)
    setFieldError(null)
    setStep(next)
    heading.current?.focus()
  }

  function changeSource(id) {
    const source = sources.data.find((item) => item.id === id)
    updateConfig({ source_id: source?.id ?? '', source_revision: source?.current_revision ?? null, function_names: [] })
  }

  function changeDataset(id) {
    const dataset = datasets.data?.find((item) => item.id === id)
    updateConfig({ dataset_id: dataset?.id ?? null, dataset_revision: dataset?.current_revision ?? null, selected_rows: null })
  }

  function addModels(targets) {
    const uniqueModels = new Map(config.models.map((target) => [modelLabel(target), target]))
    for (const target of targets) uniqueModels.set(modelLabel(target), target)
    updateConfig({ models: [...uniqueModels.values()] })
    const added = new Set(targets.map(({ model }) => model))
    setLegacyModels((current) => current.filter((model) => !added.has(model)))
    if (added.has(customModel)) setModelsText('')
  }

  function fail(targetStep, id, message) {
    setStep(targetStep)
    setFieldError({ id, message })
    requestAnimationFrame(() => document.getElementById(id)?.focus())
  }

  function showError(id) {
    return fieldError?.id === id && <p id={id + '-error'} role="alert" className="text-sm text-rose-300">{fieldError.message}</p>
  }

  function checkForm() {
    if (!sourceReady) {
      fail(0, selectedFile ? 'experiment-functions' : 'experiment-source', 'Choose a Python source and at least one available function. Clear selections for any unavailable functions.')
    } else if (!form.name.trim()) fail(1, 'experiment-name', 'Enter an experiment name.')
    else if (customModel && !provider) fail(1, 'experiment-provider', 'Choose a provider for the model.')
    else if (modelsTooLong) fail(1, 'experiment-models', 'Each model identifier must be 120 characters or fewer.')
    else if (!models.length || models.length > 50) fail(1, 'experiment-models', 'Select 1 to 50 models.')
    else if (!chosenStrategies.length) fail(1, 'experiment-strategies', 'Select at least one prompt strategy (L1–L5).')
    else if (!repeatsValid) fail(1, 'experiment-repeats', 'Enter a whole repeat count from 1 to 1,000.')
    else if (expectedRuns > runLimit) fail(1, 'experiment-repeats', 'The matrix exceeds 1,000 runs. Reduce the number of selections or repeats.')
    else if (invalidParameter) fail(1, 'experiment-' + invalidParameter.key, `Enter a valid value for ${invalidParameter.label}.`)
    else return true
    return false
  }

  async function runAction(action) {
    if (pending.current || !checkForm() || (action === 'freeze' && !clean)) return
    const controller = new AbortController()
    const { signal } = controller
    pending.current = controller
    setOperation(action)
    setFeedback(null)

    let attemptedSession = session
    const refreshSession = onRefresh && (async (staleSession) => {
      const refreshed = await onRefresh(staleSession)
      if (refreshed?.accessToken) attemptedSession = refreshed
      return refreshed
    })
    const request = (call) => withSessionRefresh(attemptedSession, refreshSession, call)
    const validate = async () => {
      const result = await request((token) => validateExperimentConfig(token, projectId, payload.config, signal))
      if (!signal.aborted) setValidation({ configKey, result })
      return result
    }
    const showApiError = (error) => {
      if (signal.aborted) return
      if (statusIs(error, 401)) onExpire?.(attemptedSession)
      const fallback = {
        validate: 'Could not validate the experiment.',
        save: 'Could not save the experiment draft.',
        freeze: 'Could not freeze the snapshot.',
      }[action]
      setFeedback({
        message: error instanceof ApiError && error.code ? error.message : fallback,
        fields: statusIs(error, 422) ? Object.entries(error.fields) : [],
      })
    }

    try {
      if (action === 'save') {
        const result = await request((token) => experiment
          ? patchProjectExperiment(token, projectId, experiment.id, payload, signal)
          : createProjectExperiment(token, projectId, payload, signal))
        if (signal.aborted) return
        const saved = draftForm(result)
        setForm(saved)
        setSavedForm(saved)
        setRecovery(null)
        try {
          sessionStorage.removeItem(storageKey)
        } catch {
          // The draft is already saved on the server.
        }
        onSaved(result)
        return
      }

      setValidation(null)
      if (action === 'freeze') {
        const latest = draftForm(await request((token) => getProjectExperiment(token, projectId, experiment.id, signal)))
        if (signal.aborted) return
        if (JSON.stringify(latest) !== savedFormKey) {
          setForm(latest)
          setSavedForm(latest)
          setFeedback({ message: 'The draft changed on the server. Review the updated configuration before freezing.', fields: [] })
          return
        }
      }
      const result = await validate()
      if (signal.aborted || action !== 'freeze' || result.can_freeze !== true) return
      try {
        const snapshot = await request((token) => freezeExperimentSnapshot(token, projectId, experiment.id, signal))
        if (!signal.aborted) navigate(path + '/generation?snapshot=' + encodeURIComponent(snapshot.id))
      } catch (error) {
        if (!statusIs(error, 409) || signal.aborted) throw error
        setValidation(null)
        showApiError(error)
        await validate()
      }
    } catch (error) {
      showApiError(error)
    } finally {
      pending.current = null
      if (!signal.aborted) setOperation(null)
    }
  }

  function advance(event) {
    event.preventDefault()
    if (pending.current) return
    if (step === 0) {
      if (sourceReady) goTo(1)
      else fail(0, 'experiment-functions', 'Choose a Python source and at least one available function.')
    } else if (step === 1 && checkForm()) {
      if (customTarget) addModels([customTarget])
      goTo(2)
    } else if (step === 2) {
      void runAction('save')
    }
  }

  const sourceLabel = (file) => file.filename || storedFilename(projectId, file.id) || 'Source ' + file.id.slice(0, 8)
  const clearFunctionSelection = selectedFunctions.length === availableFunctions.size || missingFunctions
  const activeStep = steps[step]
  const StepIcon = activeStep.icon

  return (
    <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-9">
      <ProjectPageHeader projectId={projectId} title="Set up experiment" description={experiment ? `Editing ${savedForm.name}.`
        : 'Pick the code to test, the AI models and the L1–L5 strategies to compare, then save and freeze the setup so every run uses the same settings.'} />
      {recovery && (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-700 p-3 text-sm text-slate-200">
          <p>An unsaved draft can be recovered from this tab.</p>
          <button type="button" className={secondary} disabled={Boolean(operation)} onClick={() => {
            setForm(recovery.form)
            setLegacyModels(recovery.legacyModels)
            setModelsText('')
            setRecovery(null)
            setValidation(null)
            goTo(0)
          }}>Recover unsaved draft</button>
          <button type="button" className={secondary} disabled={Boolean(operation)}
            onClick={() => setRecovery(null)}>Dismiss</button>
        </div>
      )}
      <div className="rounded-xl border border-slate-800 bg-slate-900">
        <ol aria-label="Setup steps" data-tour="wizard-steps" className="grid grid-cols-3 gap-1 rounded-t-xl border-b border-slate-800 bg-slate-950/40 p-2 sm:gap-2 sm:p-3">
          {steps.map(({ label, icon: Icon }, index) => {
            const completed = index < step
            const current = index === step
            return (
              <li key={label} aria-current={current ? 'step' : undefined}>
                <button type="button" disabled={!completed || Boolean(operation)} onClick={() => goTo(index)}
                  className={`flex min-h-11 w-full items-center justify-center gap-1.5 rounded-lg px-1.5 text-xs font-medium focus-visible:outline-2 focus-visible:outline-indigo-300 sm:gap-2 sm:px-3 sm:text-sm ${current ? 'bg-indigo-600 text-white' : completed ? 'text-slate-200 hover:bg-slate-800' : 'text-slate-400'}`}>
                  {completed ? <Check size={16} aria-label="Completed" className="shrink-0 text-emerald-300" /> : <Icon size={16} aria-hidden="true" className="shrink-0" />}
                  {label}
                </button>
              </li>
            )
          })}
        </ol>
        <div className={`grid min-w-0 ${step < 2 ? 'lg:grid-cols-[minmax(0,1fr)_19rem] xl:grid-cols-[minmax(0,1fr)_22rem]' : ''}`}>
          <form noValidate onSubmit={advance} className="flex min-w-0 flex-col">
            <fieldset aria-label="Experiment configuration" disabled={Boolean(operation)} className="min-w-0 space-y-5 p-4 sm:p-6">
              <div className="border-b border-slate-800 pb-4">
                <h2 ref={heading} tabIndex={-1} className="flex items-center gap-2 text-base font-semibold text-white outline-none">
                  <StepIcon size={18} aria-hidden="true" className="text-indigo-300" /> {activeStep.title}
                </h2>
                <p className="mt-1 text-sm text-slate-400">{activeStep.hint}</p>
              </div>
              {step === 0 && (
                <div data-tour="wizard-source" className="space-y-5">
                  <ResourceState query={sources} label="Python sources" />
                  {sources.isSuccess && !sources.data.length && (
                    <div className="space-y-3 rounded-xl border border-dashed border-slate-700 bg-slate-950/30 p-5">
                      <p className="flex items-center gap-2 text-sm text-slate-300"><FileCode2 size={16} aria-hidden="true" /> No Python sources yet.</p>
                      <Link className={secondary} to={path + '/sources/new'}>Upload Python source</Link>
                    </div>
                  )}
                  {sources.isSuccess && sources.data.length > 0 && (
                    <div className="space-y-2">
                      <label htmlFor="experiment-source" className="block text-sm font-medium text-slate-200">Python source</label>
                      <select id="experiment-source" value={selectedFile?.id ?? ''} aria-describedby={fieldError?.id === 'experiment-source' ? 'experiment-source-error' : undefined} onChange={(event) => changeSource(event.target.value)} className={inputClass}>
                        <option value="">Choose a source</option>
                        {sources.data.map((file) => <option value={file.id} key={file.id}>{sourceLabel(file)}</option>)}
                      </select>
                      {showError('experiment-source')}
                      {selectedSource && !selectedFile && <p role="alert" className="text-sm text-rose-300">The source in the saved draft is unavailable. Choose a different source.</p>}
                      {selectedFile && <p className="text-xs text-slate-400">Revision {selectedSource.revision}</p>}
                      {selectedFile && selectedFile.current_revision !== selectedSource.revision && (
                        <button type="button" className="text-sm text-indigo-300 underline" onClick={() => changeSource(selectedFile.id)}>
                          Use latest revision ({selectedFile.current_revision})
                        </button>
                      )}
                    </div>
                  )}
                  {selectedFile && <ResourceState query={sourceVersion} label="source functions"
                    notFound="The selected source revision is unavailable." />}
                  {selectedFile && sourceVersion.isSuccess && (
                    <fieldset id="experiment-functions" data-tour="wizard-functions" tabIndex={-1} aria-describedby={fieldError?.id === 'experiment-functions' ? 'experiment-functions-error' : undefined} className="min-w-0">
                      <legend className="mb-2 flex items-center gap-2 text-sm font-medium text-slate-200"><Braces size={16} aria-hidden="true" className="text-slate-400" /> Target functions</legend>
                      {availableFunctions.size === 0 ? <p className="text-sm text-slate-400">This source has no selectable functions.</p> : (
                        <>
                          <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-sm">
                            <span className="text-slate-400">{selectedFunctions.length} of {availableFunctions.size} selected</span>
                            <button type="button" className="min-h-9 text-indigo-300 hover:underline focus-visible:outline-2 focus-visible:outline-indigo-300"
                              onClick={() => updateConfig({
                                function_names: clearFunctionSelection ? [] : [...availableFunctions.keys()],
                              })}>{clearFunctionSelection ? 'Clear selection' : 'Select all functions'}</button>
                          </div>
                          <div className="max-h-60 divide-y divide-slate-800 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950/40">
                            {[...availableFunctions.values()].map((item) => (
                              <label key={item.name} className="flex min-h-11 cursor-pointer items-center gap-3 px-3 py-2 text-sm hover:bg-slate-800 has-checked:bg-indigo-950/40">
                                <input type="checkbox" className="size-4 shrink-0 accent-indigo-500" checked={config.function_names.includes(item.name)}
                                  onChange={(event) => updateConfig({
                                    function_names: event.target.checked ? [...config.function_names, item.name]
                                      : config.function_names.filter((name) => name !== item.name),
                                  })} />
                                <code className="min-w-0 flex-1 break-all text-slate-100">{item.name}</code>
                                <span className="shrink-0 text-xs text-slate-400">Line {item.line}</span>
                              </label>
                            ))}
                          </div>
                        </>
                      )}
                      {showError('experiment-functions')}
                    </fieldset>
                  )}
                </div>
              )}
              {step === 1 && (
                <div className="space-y-5">
                  <div className="space-y-2">
                    <label htmlFor="experiment-name" className="block text-sm font-medium text-slate-200">Experiment name</label>
                    <input id="experiment-name" className={inputClass} value={form.name} maxLength={160}
                      onChange={(event) => {
                        setForm({ ...form, name: event.target.value })
                        setFieldError(null)
                      }} />
                    {showError('experiment-name')}
                  </div>
                  <div data-tour="wizard-models" className="space-y-2">
                    <ResourceState query={providers} label="AI providers" />
                    {statusIs(aiConfigs.error, 503) ? (
                      <p role="status" className="text-sm text-slate-300">Saved AI configurations are unavailable. You can add models manually.</p>
                    ) : <ResourceState query={aiConfigs} label="saved AI configurations" />}
                    {aiConfigs.data?.length > 0 && (
                      <div className="space-y-2">
                        <p className="text-sm font-medium text-slate-200">Saved AI models</p>
                        <div className="flex flex-wrap gap-2">
                          {aiConfigs.data.map(({ provider: savedProvider, default_model }) => {
                            const target = { provider: savedProvider, model: default_model }
                            const label = modelLabel(target)
                            return <button key={label} type="button" className={secondary}
                              onClick={() => addModels([target])} disabled={config.models.some((model) => modelLabel(model) === label)}>{label}</button>
                          })}
                        </div>
                      </div>
                    )}
                    {config.models.length > 0 && <ul className="flex flex-wrap gap-2">
                      {config.models.map((target) => {
                        const label = modelLabel(target)
                        return <li key={label} className="max-w-full rounded-md bg-indigo-950 px-2 py-1 text-sm text-indigo-100">
                          <button type="button" aria-label={`Remove ${label}`} className="break-all focus-visible:outline-2"
                            onClick={() => updateConfig({ models: config.models.filter((model) => modelLabel(model) !== label) })}>{label} ×</button>
                        </li>
                      })}
                    </ul>}
                    {legacyModels.length > 0 && (
                      <div className="space-y-2">
                        <p className="text-sm text-slate-300">Choose a provider for each model you want to keep from the recovered draft.</p>
                        <div className="flex flex-wrap gap-2">
                          {legacyModels.map((model) => <button key={model} type="button" className={secondary}
                            onClick={() => setModelsText(model)}>{model}</button>)}
                        </div>
                      </div>
                    )}
                    <label htmlFor="experiment-provider" className="block text-sm font-medium text-slate-200">Provider</label>
                    <select id="experiment-provider" value={provider} className={inputClass}
                      onChange={(event) => { setProviderChoice(event.target.value); setFieldError(null) }}>
                      {!provider && <option value="">Choose a provider</option>}
                      {providers.data?.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
                    </select>
                    {showError('experiment-provider')}
                    <label htmlFor="experiment-models" className="block text-sm font-medium text-slate-200">Model identifier</label>
                    <div className="flex flex-wrap gap-2 sm:flex-nowrap">
                      <input id="experiment-models" value={modelsText} className={inputClass}
                        aria-invalid={fieldError?.id === 'experiment-models'}
                        aria-describedby={fieldError?.id === 'experiment-models' ? 'experiment-models-error' : undefined}
                        onChange={(event) => { setModelsText(event.target.value); setFieldError(null) }}
                        onPaste={(event) => {
                          const values = event.clipboardData.getData('text').split(/\r?\n/).map((value) => value.trim()).filter(Boolean)
                          if (!provider || values.length < 2) return
                          event.preventDefault()
                          const targets = values.map((model) => ({ provider, model }))
                          addModels(customTarget ? [customTarget, ...targets] : targets)
                        }}
                        onKeyDown={(event) => {
                          if (event.key !== 'Enter' || !customTarget) return
                          event.preventDefault()
                          addModels([customTarget])
                        }} />
                      <button type="button" className={secondary + ' shrink-0'} disabled={!customTarget}
                        onClick={() => addModels([customTarget])}>Add model</button>
                    </div>
                    {showError('experiment-models')}
                  </div>
                  <fieldset id="experiment-strategies" data-tour="wizard-strategy" tabIndex={-1} aria-describedby={fieldError?.id === 'experiment-strategies' ? 'experiment-strategies-error' : undefined}>
                    <legend className="mb-2 flex items-center gap-1 text-sm font-medium text-slate-200">Strategies <GlossaryHint term="strategies" /></legend>
                    <button type="button" onClick={() => { updateConfig({ strategies }) }}
                      className="mb-2 text-sm text-indigo-300 hover:underline">Select all L1–L5</button>
                    <div className="flex flex-wrap gap-2">
                      {STRATEGY_TAXONOMY.map(({ key: strategy, label }) => (
                        <label key={strategy} className="flex min-h-11 min-w-16 cursor-pointer items-center justify-center gap-2 rounded-lg border border-slate-700 px-3 text-sm text-slate-200 hover:bg-slate-800 has-checked:border-indigo-500/70 has-checked:bg-indigo-950/50">
                          <input type="checkbox" className="size-4 accent-indigo-500" checked={config.strategies.includes(strategy)}
                            onChange={(event) => updateConfig({
                              strategies: event.target.checked ? [...config.strategies, strategy]
                                : config.strategies.filter((value) => value !== strategy),
                            })} />{label}
                        </label>
                      ))}
                    </div>
                    {showError('experiment-strategies')}
                  </fieldset>
                  <div className="space-y-2">
                    <label htmlFor="experiment-repeats" className="block text-sm font-medium text-slate-200">Repeats per combination</label>
                    <input id="experiment-repeats" type="number" min="1" max={runLimit} step="1" value={repeats}
                      aria-invalid={Boolean(repeats && !repeatsValid) || fieldError?.id === 'experiment-repeats'}
                      aria-describedby={fieldError?.id === 'experiment-repeats' ? 'experiment-repeats-error' : undefined}
                      onChange={(event) => updateConfig({ repeats: event.target.value === '' ? '' : event.target.valueAsNumber })} className={inputClass + ' max-w-44 tabular-nums'} />
                    {showError('experiment-repeats')}
                  </div>
                  <fieldset className="space-y-3">
                    <legend className="text-sm font-medium text-slate-200">Dataset and parameters</legend>
                    <ResourceState query={datasets} label="datasets" />
                    <label htmlFor="experiment-dataset" className="block text-sm text-slate-200">Dataset (optional)</label>
                    <select id="experiment-dataset" value={config.dataset_id ?? ''} className={inputClass}
                      onChange={(event) => changeDataset(event.target.value)}>
                      <option value="">No dataset</option>
                      {config.dataset_id && !selectedDataset && (
                        <option value={config.dataset_id}>{config.dataset_id} · Revision {config.dataset_revision}</option>
                      )}
                      {datasets.data?.map(({ id, current_revision }) => (
                        <option key={id} value={id}>{id} · Revision {id === config.dataset_id ? config.dataset_revision : current_revision}</option>
                      ))}
                    </select>
                    {config.dataset_id && !selectedDataset && datasets.isSuccess && (
                      <p className="text-sm text-rose-300">The dataset in this draft is unavailable.</p>
                    )}
                    {selectedDataset && selectedDataset.current_revision !== config.dataset_revision && (
                      <button type="button" className="text-sm text-indigo-300 underline" onClick={() => changeDataset(selectedDataset.id)}>
                        Use latest dataset revision ({selectedDataset.current_revision})
                      </button>
                    )}
                    <div className="grid gap-3 sm:grid-cols-2">
                      {parameterFields.map(({ key, label, min, max, integer }) => (
                        <div key={key} className="space-y-1">
                          <label htmlFor={`experiment-${key}`} className="block text-sm text-slate-200">{label}</label>
                          <input id={`experiment-${key}`} type="number" step={integer ? 1 : 'any'} min={min} max={max}
                            className={inputClass} value={config.parameters[key] ?? ''}
                            aria-invalid={fieldError?.id === 'experiment-' + key}
                            aria-describedby={fieldError?.id === 'experiment-' + key ? 'experiment-' + key + '-error' : undefined}
                            onChange={(event) => updateConfig({ parameters: {
                              ...config.parameters,
                              [key]: event.target.value === '' ? (key === 'seed' ? null : '') : event.target.valueAsNumber,
                            } })} />
                          {showError('experiment-' + key)}
                        </div>
                      ))}
                    </div>
                  </fieldset>
                </div>
              )}
              {step === 2 && (
                <div className="space-y-6">
                  <ExperimentMatrixPreview
                    source={selectedSource}
                    sourceLabel={selectedFile ? sourceLabel(selectedFile) : ''}
                    functions={selectedFunctions}
                    models={models.map((target, index) => {
                      const label = modelLabel(target)
                      // Preview display keys have a 120-character limit, including the provider.
                      const suffix = `… [${index + 1}]`
                      return label.length <= 120 ? label : label.slice(0, 120 - suffix.length) + suffix
                    })}
                    strategies={chosenStrategies}
                    repeats={repeatsValid ? repeats : 0}
                    runLimit={runLimit}
                    onEditStep={(targetStep) => goTo(targetStep)}
                  />
                </div>
              )}
              {step === 2 && (
                <div className="space-y-2 text-sm text-slate-300">
                  {!sourceReady && <ResourceState query={sources.isSuccess ? sourceVersion : sources} label="source functions" />}
                  <p role="status">{clean ? 'Draft saved.' : 'Save the draft before freezing a snapshot.'}</p>
                  {validationResult && (
                    <div aria-label="Server validation" role="status" className="space-y-1 rounded-lg border border-slate-700 p-3">
                      <p>Validated runs: {validationResult.run_count.toLocaleString()}</p>
                      <p>{validationResult.can_freeze ? 'Ready to freeze.' : 'Snapshot cannot be frozen.'}</p>
                      {validationResult.missing_credentials.length > 0 && (
                        <p>Missing credentials: {validationResult.missing_credentials.join(', ')}.{' '}
                          <Link className="text-indigo-300 underline" to={path + '/ai-config'}>Configure AI credentials</Link>
                        </p>
                      )}
                      {validationResult.unapproved_strategies.length > 0 && (
                        <p>Unapproved strategies: {validationResult.unapproved_strategies.join(', ')}.{' '}
                          <Link className="text-indigo-300 underline" to={path + '/prompts'}>Approve prompts</Link>
                        </p>
                      )}
                    </div>
                  )}
                </div>
              )}
              {feedback && (
                <div role="alert" className="flex items-start gap-2 rounded-lg border border-rose-800/80 bg-rose-950/40 p-3 text-sm text-rose-300">
                  <AlertCircle size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
                  <div>
                    <p>{feedback.message}</p>
                    {feedback.fields.length > 0 && <ul className="mt-1 list-inside list-disc">
                      {feedback.fields.map(([field, message]) => <li key={field}>{field}: {message}</li>)}
                    </ul>}
                  </div>
                </div>
              )}
            </fieldset>
            <footer data-tour="wizard-actions" className="mt-auto flex flex-wrap items-center justify-end gap-2 border-t border-slate-800 bg-slate-950/25 px-4 py-3 sm:px-6">
              {step > 0 && <button type="button" className={secondary} disabled={Boolean(operation)}
                onClick={() => goTo(step - 1)}><ArrowLeft size={16} aria-hidden="true" /> Previous</button>}
              {step < 2 ? (
                <button type="submit" className={primary} disabled={step === 0 && !selectedFile}>
                  Continue <ArrowRight size={16} aria-hidden="true" />
                </button>
              ) : (
                <>
                  <button type="button" className={secondary} disabled={Boolean(operation) || !sourceReady || !configurationReady}
                    onClick={() => void runAction('validate')}>{operation === 'validate' ? 'Validating…' : 'Validate'}</button>
                  <button type="submit" className={secondary} disabled={Boolean(operation) || !sourceReady || !configurationReady || clean}>
                    <Save size={16} aria-hidden="true" /> {operation === 'save' ? 'Saving…' : 'Save Draft'}
                  </button>
                  <GlossaryHint term="freeze" />
                  <button type="button" className={primary} data-tour="wizard-freeze"
                    disabled={Boolean(operation) || !clean || !sourceReady || !configurationReady || validationResult?.can_freeze === false}
                    onClick={() => void runAction('freeze')}>{operation === 'freeze' ? 'Freezing…' : 'Freeze Snapshot'}</button>
                </>
              )}
            </footer>
          </form>
          {step < 2 && (
            <aside aria-label="Run estimate" data-tour="wizard-estimate" className="space-y-4 rounded-b-xl border-t border-slate-800 bg-slate-950/40 p-4 sm:p-6 lg:sticky lg:top-4 lg:self-start lg:rounded-bl-none lg:border-t-0 lg:border-l">
              <div>
                <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-200"><Calculator size={17} aria-hidden="true" className="text-slate-400" /> Estimated runs</h2>
                <p className={`mt-2 text-4xl font-semibold tracking-tight tabular-nums ${expectedRuns > runLimit ? 'text-rose-300' : expectedRuns >= runLimit * 0.8 ? 'text-amber-300' : 'text-white'}`}
                  aria-live="polite">{expectedRuns.toLocaleString()}</p>
                {expectedRuns >= runLimit * 0.8 && <p className="mt-1 text-xs text-amber-200">{expectedRuns > runLimit ? 'Run limit exceeded' : 'Approaching the run limit'}</p>}
              </div>
              <dl className="divide-y divide-slate-800 border-t border-slate-800 text-sm">
                {[
                  ['Functions', selectedFunctions.length],
                  ['Models', models.length],
                  ['Strategies', chosenStrategies.length],
                  ['Repeats', repeatsValid ? repeats : '—'],
                ].map(([label, value]) => (
                  <div key={label} className="flex justify-between gap-2 py-2">
                    <dt className="text-slate-400">{label}</dt><dd className="tabular-nums text-slate-100">{value}</dd>
                  </div>
                ))}
              </dl>
              <p className="text-xs leading-5 text-slate-400">Functions × models × strategies × repeats. Maximum 1,000 runs per draft.</p>
            </aside>
          )}
        </div>
      </div>
    </section>
  )
}

export function ExperimentSetupPage({ session, onExpire, onRefresh }) {
  const { projectId } = useParams()
  const workspace = useOutletContext()
  const refresh = onRefresh ?? workspace?.onRefresh
  const [params, setParams] = useSearchParams()
  const client = useQueryClient()
  const [justCreatedId, setJustCreatedId] = useState(null)
  const experimentId = params.get('experiment')
  const sourceId = experimentId ? null : params.get('source')
  const latestSession = useRef(session)
  useEffect(() => {
    latestSession.current = session
  }, [session])
  const experiment = useExperimentQuery(draftQueryKey(projectId, experimentId), session, refresh,
    (token, signal) => getProjectExperiment(token, projectId, experimentId, signal), Boolean(experimentId),
    (refreshed) => { latestSession.current = refreshed })

  const expired = statusIs(experiment.error, 401)
  useEffect(() => { if (expired) onExpire?.(latestSession.current) }, [expired, onExpire])

  if (experimentId && !experiment.data) {
    return (
      <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-9">
        <ProjectPageHeader projectId={projectId} title="Set up experiment" />
        <ResourceState query={experiment} label="experiment draft" notFound="Experiment draft not found." />
      </section>
    )
  }

  function onSaved(saved) {
    client.setQueryData(draftQueryKey(projectId, saved.id), saved)
    if (experimentId) return
    setJustCreatedId(saved.id)
    setParams((current) => {
      const next = new URLSearchParams(current)
      next.delete('source')
      next.set('experiment', saved.id)
      return next
    }, { replace: true })
  }

  return <ExperimentWizard key={JSON.stringify([projectId, experimentId, sourceId])}
    projectId={projectId} sourceId={sourceId} experiment={experimentId ? experiment.data : null} session={session}
    onExpire={onExpire} onRefresh={refresh} onSaved={onSaved} startInReview={Boolean(experimentId && justCreatedId === experimentId)} />
}
