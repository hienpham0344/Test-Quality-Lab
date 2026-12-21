import { AlertCircle, ArrowLeft, ArrowRight, Braces, Calculator, Check, ClipboardList, Database, FileCode2, Save, SlidersHorizontal } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useOutletContext, useParams, useSearchParams } from 'react-router-dom'
import { Badge } from '../../components/common'
import { ProjectPageHeader } from '../../components/projects/ProjectPageHeader'
import { GlossaryHint } from '../onboarding/HelpHint'
import {
  ApiError, createProjectExperiment, freezeExperimentSnapshot, getDatasetVersion, getProjectExperiment, getPythonSource,
  listAiConfigs, listAiProviderModels, listAiProviders, listDatasets, listPythonSources, patchProjectExperiment,
  validateExperimentConfig, withSessionRefresh,
} from '../../services/api'
import { modelIdError, ModelPicker } from '../ai-config/ModelPicker'
import { storedFilename } from '../sources/UploadedFiles'
import { STRATEGY_TAXONOMY } from '../reports/report-metrics'
import { approvedPrompts, ConfigurationReview } from './ConfigurationReview'
import { ExperimentMatrixPreview } from './ExperimentMatrixPreview'
import { MAX_TARGET_FUNCTIONS, RUN_LIMIT } from './matrix-calculator'

const strategies = STRATEGY_TAXONOMY.map(({ key }) => key)
const steps = [
  { label: 'Source', title: 'Target input and functions', hint: 'Choose a Python source file or CSV_ONLY dataset with embedded Python rows, then select up to 500 target functions.', icon: FileCode2 },
  { label: 'Configure', title: 'Run configuration', hint: 'Choose LLM models, L1–L5 user prompt strategies, and repeats for comparison.', icon: SlidersHorizontal },
  { label: 'Review', title: 'Review draft', hint: 'Verify the run matrix, validate server readiness, and freeze an immutable snapshot.', icon: ClipboardList },
]
const runLimit = RUN_LIMIT
const functionLimit = MAX_TARGET_FUNCTIONS
const focusClass = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]'
const inputClass = `min-h-10 w-full rounded-lg border border-carbon-600 bg-carbon-900 px-3 text-sm text-zinc-100 ${focusClass}`
const buttonClass = `inline-flex min-h-10 items-center justify-center gap-2 rounded-lg px-4 text-sm font-medium ${focusClass} disabled:opacity-50`
const secondary = buttonClass + ' border border-carbon-600 bg-carbon-900 text-zinc-200 hover:bg-carbon-800'
const primary = buttonClass + ' bg-zinc-100 text-zinc-950 enabled:hover:bg-white'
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

function modelTargetsError(targets) {
  const modelsTooLong = targets.some(({ model }) => typeof model === 'string' && [...model].length > 120)
  if (modelsTooLong) return 'Each model identifier must be 120 characters or fewer.'
  for (const target of targets) {
    const error = modelIdError(target)
    if (error) return error
  }
  return null
}

function inferInputMode(experiment) {
  if (experiment?.input_mode === 'CSV_ONLY') return 'CSV_ONLY'
  const cfg = experiment?.config
  if (cfg && cfg.source_id === null && cfg.dataset_id) return 'CSV_ONLY'
  return 'PYTHON_SOURCE'
}

function draftForm(experiment, sourceId) {
  const config = experiment?.config
  const isCsvOnly = inferInputMode(experiment) === 'CSV_ONLY'
  return {
    name: experiment?.name ?? '',
    inputMode: isCsvOnly ? 'CSV_ONLY' : 'PYTHON_SOURCE',
    config: {
      source_id: isCsvOnly ? null : (config?.source_id ?? sourceId ?? ''),
      source_revision: isCsvOnly ? null : (config?.source_revision ?? null),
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
      && (typeof config?.source_id === 'string' || config?.source_id === null)
      && Array.isArray(config.function_names) && config.function_names.every((name) => typeof name === 'string')
      && Array.isArray(config.models) && config.models.every((model) =>
        typeof model?.provider === 'string' && typeof model.model === 'string')
      && Array.isArray(config.strategies) && config.strategies.every((value) => strategies.includes(value))) {
      return {
        form: {
          ...draftForm(stored.form),
          inputMode: stored.form.inputMode === 'CSV_ONLY' || config.source_id === null ? 'CSV_ONLY' : 'PYTHON_SOURCE',
        },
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

function extractCsvOnlyTargets(datasetData) {
  const functionsMap = new Map()
  const targetsByKey = new Map()
  const validRows = []
  if (!datasetData || typeof datasetData !== 'object') {
    return { functionsMap, targetsByKey, validRows, defaultSelectedRows: [] }
  }
  const rawSelection = Array.isArray(datasetData.selected_rows) && datasetData.selected_rows.length > 0
    ? new Set(datasetData.selected_rows)
    : null
  const rows = Array.isArray(datasetData.rows) ? datasetData.rows : []
  const linked = datasetData.reference_source_id || datasetData.reference_revision
    || datasetData.source_version_id || datasetData.reference_sha256
  for (const row of rows) {
    if (!row || row.status !== 'valid' || !row.function_name) continue
    const embedded = row.has_embedded_source === undefined
      ? row.source_origin === 'embedded' || (row.source_origin == null && Boolean(row.source_sha256) && !linked)
      : row.has_embedded_source === true
    if (!embedded || row.source_origin === 'reference') continue
    validRows.push(row)
    if (rawSelection && !rawSelection.has(row.row_number)) continue
    const name = row.function_name
    const digest = row.source_sha256 || `row-${row.row_number}`
    const existing = functionsMap.get(name)
    if (!existing) {
      functionsMap.set(name, {
        name,
        line: row.row_number,
        rowNumbers: [row.row_number],
        digests: new Set([digest]),
      })
    } else {
      existing.rowNumbers.push(row.row_number)
      existing.digests.add(digest)
    }
    const targetKey = `${digest}:${name}`
    if (!targetsByKey.has(targetKey)) {
      targetsByKey.set(targetKey, { name, line: row.row_number, digest })
    }
  }
  const defaultSelectedRows = rawSelection
    ? validRows.filter((r) => rawSelection.has(r.row_number)).map((r) => r.row_number)
    : validRows.map((r) => r.row_number)
  return { functionsMap, targetsByKey, validRows, defaultSelectedRows }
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
  if (query.isPending) return <p role="status" className="text-sm text-zinc-300">Loading {label}…</p>
  if (!query.isError) return null
  return (
    <div className="space-y-3">
      <p role="alert" className="text-sm text-red-300">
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
  const { config, inputMode } = form
  const isCsvOnly = inputMode === 'CSV_ONLY'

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
  const provider = providerChoice || providers.data?.[0]?.id || ''
  const savedConfig = provider && aiConfigs.data?.find((cfg) => cfg.provider === provider)
  const hasSavedKey = Boolean(savedConfig)
  const canAutoLoad = Boolean(provider && (hasSavedKey || provider === 'openrouter'))
  const modelsQuery = useExperimentQuery(
    ['private', 'ai-provider-models', projectId, provider, savedConfig?.updated_at ?? 'public'], session, onRefresh,
    (token, signal) => listAiProviderModels(token, projectId, provider, signal), canAutoLoad, trackAttemptedSession,
  )
  const catalog = modelsQuery.data?.provider === provider ? modelsQuery.data : null
  const modelsErrorText = modelsQuery.isError && !statusIs(modelsQuery.error, 401)
    ? 'Could not load available models. Try again or enter a model ID manually.'
    : null

  const selectedFile = !isCsvOnly ? sources.data?.find(({ id }) => id === config.source_id) : null
  const selectedSource = !isCsvOnly && config.source_id ? {
    id: config.source_id, revision: config.source_revision ?? selectedFile?.current_revision,
  } : null
  const sourceVersion = useExperimentQuery(
    ['private', 'experiment-source', projectId, selectedSource?.id, selectedSource?.revision], session, onRefresh,
    (token, signal) => getPythonSource(token, projectId, {
      id: selectedSource.id, current_revision: selectedSource.revision,
    }, signal), Boolean(!isCsvOnly && selectedFile && selectedSource?.revision), trackAttemptedSession,
  )

  const selectedDataset = datasets.data?.find(({ id }) => id === config.dataset_id)
  const selectedDatasetRef = config.dataset_id ? {
    id: config.dataset_id,
    revision: config.dataset_revision ?? selectedDataset?.current_revision ?? null,
  } : null
  const datasetVersion = useExperimentQuery(
    ['private', 'experiment-dataset-version', projectId, selectedDatasetRef?.id, selectedDatasetRef?.revision],
    session,
    onRefresh,
    (token, signal) => getDatasetVersion(token, projectId, selectedDatasetRef.id, selectedDatasetRef.revision, signal),
    Boolean(isCsvOnly && selectedDataset && selectedDatasetRef?.revision),
    trackAttemptedSession,
  )

  const chosenStrategies = strategies.filter((strategy) => config.strategies.includes(strategy))
  const prompts = useExperimentQuery(
    ['private', 'experiment-prompts', projectId, chosenStrategies], session, onRefresh,
    (token, signal) => approvedPrompts(token, projectId, chosenStrategies, signal),
    step === 2 && chosenStrategies.length > 0, trackAttemptedSession,
  )
  const promptsReady = prompts.isSuccess && !prompts.isFetching && chosenStrategies.every((key) => prompts.data[key])
  const expired = [sources, sourceVersion, datasets, datasetVersion, providers, aiConfigs, modelsQuery, prompts]
    .some(({ error }) => statusIs(error, 401))
  useEffect(() => {
    if (expired) onExpire?.(latestSession.current)
  }, [expired, onExpire])
  useEffect(() => () => pending.current?.abort(), [])

  const customModel = modelsText.trim()
  const customTarget = customModel && provider ? { provider, model: customModel } : null
  const models = customTarget && !config.models.some((target) => modelLabel(target) === modelLabel(customTarget))
    ? [...config.models, customTarget] : config.models

  const csvTargets = isCsvOnly ? extractCsvOnlyTargets(datasetVersion.data) : null
  const availableFunctions = isCsvOnly
    ? (csvTargets?.functionsMap ?? new Map())
    : new Map((sourceVersion.data?.functions ?? []).map((item) => [item.name, item]))

  const selectedFunctions = config.function_names.map((name) => availableFunctions.get(name)).filter(Boolean)
  const missingFunctions = selectedFunctions.length < config.function_names.length
  const overFunctionLimit = selectedFunctions.length > functionLimit

  // In CSV_ONLY mode, distinct (target_source_sha256, function_name) pairs drive the run matrix count.
  const distinctTargets = isCsvOnly
    ? [...(csvTargets?.targetsByKey?.values() ?? [])].filter((t) => config.function_names.includes(t.name))
    : selectedFunctions
  const matrixFunctions = isCsvOnly
    ? distinctTargets.map((t, idx) => ({
      name: distinctTargets.filter((x) => x.name === t.name).length > 1 ? `${t.name} [${String(t.digest).slice(0, 6) || idx + 1}]` : t.name,
      line: t.line,
    }))
    : selectedFunctions

  const csvSelectedRows = isCsvOnly
    ? (Array.isArray(config.selected_rows) && config.selected_rows.length > 0
      ? config.selected_rows.filter((number) => selectedFunctions.some((fn) => fn.rowNumbers.includes(number)))
      : selectedFunctions.flatMap((fn) => fn.rowNumbers ?? []).sort((a, b) => a - b))
    : config.selected_rows

  const sourceReady = isCsvOnly
    ? Boolean(csvSelectedRows.length && datasets.isSuccess && selectedDataset && datasetVersion.isSuccess && selectedFunctions.length > 0 && !missingFunctions && !overFunctionLimit && distinctTargets.length <= functionLimit)
    : Boolean(sources.isSuccess && sourceVersion.isSuccess && selectedFunctions.length > 0 && !missingFunctions && !overFunctionLimit)

  const repeats = config.repeats
  const repeatsValid = Number.isInteger(repeats) && repeats > 0 && repeats <= runLimit
  const targetMultiplier = isCsvOnly ? distinctTargets.length : selectedFunctions.length
  const expectedRuns = repeatsValid ? targetMultiplier * models.length * chosenStrategies.length * repeats : 0
  const invalidParameter = parameterFields.find(({ key, min, max, integer, exclusiveMin }) => {
    const value = config.parameters[key]
    if (key === 'seed' && value === null) return false
    return !Number.isFinite(value) || value < min || value > max
      || (integer && !Number.isInteger(value)) || (exclusiveMin && value === min)
  })
  const invalidModelTarget = modelTargetsError(models)
  const configurationReady = Boolean(form.name.trim()) && models.length > 0 && models.length <= 50
    && !invalidModelTarget && !(customModel && !provider) && chosenStrategies.length > 0
    && repeatsValid && expectedRuns <= runLimit && !invalidParameter

  const payloadConfig = isCsvOnly
    ? {
      ...config,
      source_id: null,
      source_revision: null,
      dataset_id: selectedDatasetRef?.id ?? null,
      dataset_revision: selectedDatasetRef?.revision ?? null,
      selected_rows: csvSelectedRows?.length ? csvSelectedRows : null,
      models,
      strategies: chosenStrategies,
    }
    : {
      ...config,
      source_revision: selectedSource?.revision,
      models,
      strategies: chosenStrategies,
    }
  const payload = { name: form.name.trim(), config: payloadConfig }
  const reviewKey = (versions) => JSON.stringify([payload.config, versions])
  const configKey = reviewKey(prompts.data)
  const validationResult = validation?.configKey === configKey ? validation.result : null
  const savedCompareTarget = { name: savedForm.name.trim(), config: savedForm.config }
  const savedFormKey = JSON.stringify(savedCompareTarget)
  const clean = Boolean(experiment) && JSON.stringify(payload) === savedFormKey
  const unsaved = JSON.stringify({ name: form.name, inputMode: form.inputMode, config: form.config }) !== JSON.stringify({ name: savedForm.name, inputMode: savedForm.inputMode, config: savedForm.config }) || legacyModels.length > 0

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

  function switchInputMode(nextMode) {
    if (nextMode === inputMode || operation) return
    setFieldError(null)
    setFeedback(null)
    setValidation(null)
    if (nextMode === 'CSV_ONLY') {
      setForm((current) => ({
        ...current,
        inputMode: 'CSV_ONLY',
        config: {
          ...current.config,
          source_id: null,
          source_revision: null,
          function_names: [],
          selected_rows: null,
        },
      }))
    } else {
      setForm((current) => ({
        ...current,
        inputMode: 'PYTHON_SOURCE',
        config: {
          ...current.config,
          source_id: '',
          source_revision: null,
          function_names: [],
          selected_rows: null,
        },
      }))
    }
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
    updateConfig({
      dataset_id: dataset?.id ?? null,
      dataset_revision: dataset?.current_revision ?? null,
      selected_rows: null,
      ...(isCsvOnly ? { function_names: [] } : {}),
    })
  }

  function toggleFunction(fnName, checked) {
    const nextNames = checked
      ? [...config.function_names, fnName]
      : config.function_names.filter((name) => name !== fnName)
    if (isCsvOnly) {
      const nextRows = nextNames
        .map((name) => availableFunctions.get(name))
        .filter(Boolean)
        .flatMap((fn) => fn.rowNumbers ?? [])
        .sort((a, b) => a - b)
      updateConfig({ function_names: nextNames, selected_rows: nextRows.length ? nextRows : null })
    } else {
      updateConfig({ function_names: nextNames })
    }
  }

  function toggleAllFunctions(clearAll) {
    const nextNames = clearAll ? [] : [...availableFunctions.keys()].slice(0, functionLimit)
    if (isCsvOnly) {
      const nextRows = nextNames
        .map((name) => availableFunctions.get(name))
        .filter(Boolean)
        .flatMap((fn) => fn.rowNumbers ?? [])
        .sort((a, b) => a - b)
      updateConfig({ function_names: nextNames, selected_rows: nextRows.length ? nextRows : null })
    } else {
      updateConfig({ function_names: nextNames })
    }
  }

  function tryAddModels(targets) {
    const error = modelTargetsError(targets)
    if (error) return fail(1, 'experiment-models', error)
    addModels(targets)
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
    return fieldError?.id === id && <p id={id + '-error'} role="alert" className="text-sm text-red-300">{fieldError.message}</p>
  }

  function checkForm() {
    if (!sourceReady) {
      if (overFunctionLimit || distinctTargets.length > functionLimit) {
        fail(0, 'experiment-functions', `Select at most ${functionLimit} target functions.`)
      } else if (isCsvOnly) {
        fail(0, selectedDataset ? 'experiment-functions' : 'experiment-csv-dataset', 'Choose a CSV dataset with valid embedded Python rows and select at least one target function.')
      } else {
        fail(0, selectedFile ? 'experiment-functions' : 'experiment-source', 'Choose a Python source and at least one available function. Clear selections for any unavailable functions.')
      }
    } else if (!form.name.trim()) fail(1, 'experiment-name', 'Enter an experiment name.')
    else if (customModel && !provider) fail(1, 'experiment-provider', 'Choose a provider for the model.')
    else if (invalidModelTarget) fail(1, 'experiment-models', invalidModelTarget)
    else if (!models.length || models.length > 50) fail(1, 'experiment-models', 'Select 1 to 50 models.')
    else if (!chosenStrategies.length) fail(1, 'experiment-strategies', 'Select at least one prompt strategy (L1–L5).')
    else if (!repeatsValid) fail(1, 'experiment-repeats', 'Enter a whole repeat count from 1 to 1,000.')
    else if (expectedRuns > runLimit) fail(1, 'experiment-repeats', 'The matrix exceeds 1,000 runs. Reduce the number of selections or repeats.')
    else if (invalidParameter) fail(1, 'experiment-' + invalidParameter.key, `Enter a valid value for ${invalidParameter.label}.`)
    else return true
    return false
  }

  async function runAction(action) {
    if (pending.current || !checkForm() || (action === 'freeze' && (!clean || !promptsReady))) return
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
    const validate = async (versions = prompts.data) => {
      const result = await request((token) => validateExperimentConfig(token, projectId, payload.config, signal))
      if (!signal.aborted) setValidation({ configKey: reviewKey(versions), result })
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
      if (action === 'validate') {
        const refreshed = await prompts.refetch({ throwOnError: true })
        if (!signal.aborted) await validate(refreshed.data)
        return
      }
      if (action === 'freeze') {
        const latest = draftForm(await request((token) => getProjectExperiment(token, projectId, experiment.id, signal)))
        if (signal.aborted) return
        if (JSON.stringify({ name: latest.name.trim(), config: latest.config }) !== savedFormKey) {
          setForm(latest)
          setSavedForm(latest)
          setFeedback({ message: 'The draft changed on the server. Review the updated configuration before freezing.', fields: [] })
          return
        }
      }
      const result = await validate()
      if (signal.aborted || action !== 'freeze') return
      const confirmed = await prompts.refetch({ throwOnError: true })
      if (signal.aborted) return
      if (JSON.stringify(confirmed.data) !== JSON.stringify(prompts.data)) {
        setValidation(null)
        setFeedback({ message: 'Prompt versions changed. Review the updated versions and hashes before freezing.', fields: [] })
        return
      }
      if (result.can_freeze !== true) return
      try {
        const snapshot = await request((token) => freezeExperimentSnapshot(token, projectId, experiment.id, signal))
        if (!signal.aborted) navigate(path + '/generation?snapshot=' + encodeURIComponent(snapshot.id))
      } catch (error) {
        if (!statusIs(error, 409) || signal.aborted) throw error
        setValidation(null)
        showApiError(error)
        const refreshed = await prompts.refetch()
        if (!signal.aborted) await validate(refreshed.data)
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
      else if (overFunctionLimit || distinctTargets.length > functionLimit) {
        fail(0, 'experiment-functions', `Select at most ${functionLimit} target functions.`)
      } else if (isCsvOnly) {
        fail(0, 'experiment-functions', 'Choose a CSV dataset with valid embedded Python rows and at least one target function.')
      } else {
        fail(0, 'experiment-functions', 'Choose a Python source and at least one available function.')
      }
    } else if (step === 1 && checkForm()) {
      if (customTarget) addModels([customTarget])
      goTo(2)
    } else if (step === 2) {
      void runAction('save')
    }
  }

  const sourceLabel = (file) => file.filename || storedFilename(projectId, file.id) || 'Source ' + file.id.slice(0, 8)
  const clearFunctionSelection = selectedFunctions.length === Math.min(availableFunctions.size, functionLimit) || missingFunctions
  const activeStep = steps[step]
  const StepIcon = activeStep.icon
  const step0ReadyToClick = isCsvOnly ? Boolean(selectedDataset) : Boolean(selectedFile)

  return (
    <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-8">
      <ProjectPageHeader projectId={projectId} title="Set up experiment" description={experiment ? `Editing ${savedForm.name}.`
        : 'Configure target inputs (Python source or CSV_ONLY dataset), LLM models, and L1–L5 user prompt strategies, then freeze an immutable snapshot.'} />
      {recovery && (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-carbon-700 bg-carbon-850 p-3 text-sm text-zinc-200">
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
      <div className="rounded-lg border border-carbon-700 bg-carbon-850">
        <ol aria-label="Setup steps" data-tour="wizard-steps" className="grid grid-cols-3 gap-1 rounded-t-lg border-b border-carbon-700 bg-carbon-900 p-2 sm:gap-2 sm:p-3">
          {steps.map(({ label, icon: Icon }, index) => {
            const completed = index < step
            const current = index === step
            return (
              <li key={label} aria-current={current ? 'step' : undefined}>
                <button type="button" disabled={!completed || Boolean(operation)} onClick={() => goTo(index)}
                  className={`flex min-h-10 w-full items-center justify-center gap-1.5 rounded-lg px-1.5 text-xs font-medium ${focusClass} sm:gap-2 sm:px-3 sm:text-sm ${current ? 'bg-zinc-100 text-zinc-950' : completed ? 'text-zinc-200 hover:bg-carbon-800' : 'text-zinc-400'}`}>
                  {completed ? <Check size={15} aria-label="Completed" className="shrink-0 text-emerald-300" /> : <Icon size={15} aria-hidden="true" className="shrink-0" />}
                  {label}
                </button>
              </li>
            )
          })}
        </ol>
        <div className={`grid min-w-0 ${step < 2 ? 'lg:grid-cols-[minmax(0,1fr)_19rem] xl:grid-cols-[minmax(0,1fr)_22rem]' : ''}`}>
          <form noValidate onSubmit={advance} className="flex min-w-0 flex-col">
            <fieldset aria-label="Experiment configuration" disabled={Boolean(operation)} className="min-w-0 space-y-5 p-4 sm:p-5">
              <div className="border-b border-carbon-700 pb-3.5">
                <h2 ref={heading} tabIndex={-1} className="flex items-center gap-2 text-base font-semibold text-zinc-100 outline-none">
                  <StepIcon size={17} aria-hidden="true" className="text-zinc-300" /> {activeStep.title}
                </h2>
                <p className="mt-1 text-sm text-zinc-400">{activeStep.hint}</p>
              </div>
              {step === 0 && (
                <div data-tour="wizard-source" className="space-y-5">
                  <fieldset className="space-y-2">
                    <legend className="text-xs font-medium uppercase tracking-wide text-zinc-400">Input mode</legend>
                    <div role="radiogroup" aria-label="Input mode" className="grid gap-2 sm:grid-cols-2">
                      <label
                        className={`cursor-pointer focus-within:outline-2 flex items-start gap-2.5 rounded-lg border p-3 text-left text-sm ${focusClass} ${
                          !isCsvOnly ? 'border-zinc-400 bg-carbon-800 text-zinc-100' : 'border-carbon-700 bg-carbon-900 text-zinc-300 hover:border-carbon-600'
                        }`}
                      >
                        <input type="radio" name="input-mode" value="PYTHON_SOURCE" checked={!isCsvOnly}
                          onChange={() => switchInputMode('PYTHON_SOURCE')} className="sr-only" />
                        <FileCode2 size={16} aria-hidden="true" className="mt-0.5 shrink-0 text-zinc-300" />
                        <span>
                          <span className="block font-medium">Python source (+ optional CSV)</span>
                          <span className="mt-0.5 block text-xs text-zinc-400">Target functions from a saved <code className="font-mono">.py</code> file.</span>
                        </span>
                      </label>
                      <label
                        className={`cursor-pointer focus-within:outline-2 flex items-start gap-2.5 rounded-lg border p-3 text-left text-sm ${focusClass} ${
                          isCsvOnly ? 'border-zinc-400 bg-carbon-800 text-zinc-100' : 'border-carbon-700 bg-carbon-900 text-zinc-300 hover:border-carbon-600'
                        }`}
                      >
                        <input type="radio" name="input-mode" value="CSV_ONLY" checked={isCsvOnly}
                          onChange={() => switchInputMode('CSV_ONLY')} className="sr-only" />
                        <Database size={16} aria-hidden="true" className="mt-0.5 shrink-0 text-zinc-300" />
                        <span>
                          <span className="flex items-center gap-1.5 font-medium">
                            CSV_ONLY dataset <Badge variant="neutral" className="font-mono">CSV_ONLY</Badge>
                          </span>
                          <span className="mt-0.5 block text-xs text-zinc-400">Standalone CSV rows with embedded <code className="font-mono">python_source</code> (<code className="font-mono">source_id: null</code>).</span>
                        </span>
                      </label>
                    </div>
                  </fieldset>

                  {!isCsvOnly ? (
                    <>
                      <ResourceState query={sources} label="Python sources" />
                      {sources.isSuccess && !sources.data.length && (
                        <div className="space-y-3 rounded-lg border border-dashed border-carbon-600 bg-carbon-900 p-5">
                          <p className="flex items-center gap-2 text-sm text-zinc-300"><FileCode2 size={16} aria-hidden="true" /> No Python sources yet.</p>
                          <div className="flex flex-wrap gap-2">
                            <Link className={secondary} to={path + '/sources/new'}>Upload Python source</Link>
                            {datasets.data?.length > 0 && (
                              <button type="button" className={secondary} onClick={() => switchInputMode('CSV_ONLY')}>
                                Use CSV_ONLY dataset instead
                              </button>
                            )}
                          </div>
                        </div>
                      )}
                      {sources.isSuccess && sources.data.length > 0 && (
                        <div className="space-y-2">
                          <label htmlFor="experiment-source" className="block text-sm font-medium text-zinc-200">Python source</label>
                          <select id="experiment-source" value={selectedFile?.id ?? ''} aria-describedby={fieldError?.id === 'experiment-source' ? 'experiment-source-error' : undefined} onChange={(event) => changeSource(event.target.value)} className={inputClass}>
                            <option value="">Choose a source</option>
                            {sources.data.map((file) => <option value={file.id} key={file.id}>{sourceLabel(file)}</option>)}
                          </select>
                          {showError('experiment-source')}
                          {selectedSource && !selectedFile && <p role="alert" className="text-sm text-red-300">The source in the saved draft is unavailable. Choose a different source.</p>}
                          {selectedFile && <p className="font-mono text-xs tabular-nums text-zinc-400">Revision {selectedSource.revision}</p>}
                          {selectedFile && selectedFile.current_revision !== selectedSource.revision && (
                            <button type="button" className="text-sm text-zinc-200 underline hover:text-white" onClick={() => changeSource(selectedFile.id)}>
                              Use latest revision ({selectedFile.current_revision})
                            </button>
                          )}
                        </div>
                      )}
                      {selectedFile && <ResourceState query={sourceVersion} label="source functions"
                        notFound="The selected source revision is unavailable." />}
                    </>
                  ) : (
                    <>
                      <ResourceState query={datasets} label="datasets" />
                      {datasets.isSuccess && !datasets.data?.length && (
                        <div className="space-y-3 rounded-lg border border-dashed border-carbon-600 bg-carbon-900 p-5">
                          <p className="flex items-center gap-2 text-sm text-zinc-300"><Database size={16} aria-hidden="true" /> No CSV datasets uploaded yet.</p>
                          <Link className={secondary} to={path + '/datasets'}>Upload CSV dataset</Link>
                        </div>
                      )}
                      {datasets.isSuccess && datasets.data?.length > 0 && (
                        <div className="space-y-2">
                          <label htmlFor="experiment-csv-dataset" className="block text-sm font-medium text-zinc-200">CSV_ONLY dataset</label>
                          <select
                            id="experiment-csv-dataset"
                            value={selectedDataset?.id ?? ''}
                            aria-describedby={fieldError?.id === 'experiment-csv-dataset' ? 'experiment-csv-dataset-error' : undefined}
                            onChange={(event) => changeDataset(event.target.value)}
                            className={inputClass}
                          >
                            <option value="">Choose a CSV dataset</option>
                            {datasets.data.map(({ id, current_revision }) => (
                              <option key={id} value={id}>{id} · Revision {id === config.dataset_id && config.dataset_revision ? config.dataset_revision : current_revision}</option>
                            ))}
                          </select>
                          {showError('experiment-csv-dataset')}
                          {config.dataset_id && !selectedDataset && (
                            <p role="alert" className="text-sm text-red-300">The dataset in the saved draft is unavailable.</p>
                          )}
                          {selectedDataset && selectedDataset.current_revision !== selectedDatasetRef?.revision && (
                            <button type="button" className="text-sm text-zinc-200 underline hover:text-white" onClick={() => changeDataset(selectedDataset.id)}>
                              Use latest dataset revision ({selectedDataset.current_revision})
                            </button>
                          )}
                        </div>
                      )}
                      {selectedDataset && <ResourceState query={datasetVersion} label="dataset rows"
                        notFound="The selected dataset revision is unavailable." />}
                    </>
                  )}

                  {((!isCsvOnly && selectedFile && sourceVersion.isSuccess) || (isCsvOnly && selectedDataset && datasetVersion.isSuccess)) && (
                    <fieldset id="experiment-functions" data-tour="wizard-functions" tabIndex={-1} aria-describedby={fieldError?.id === 'experiment-functions' ? 'experiment-functions-error' : undefined} className="min-w-0">
                      <legend className="mb-2 flex items-center gap-2 text-sm font-medium text-zinc-200">
                        <Braces size={16} aria-hidden="true" className="text-zinc-400" /> Target functions
                        <span className="font-mono text-xs tabular-nums text-zinc-400">(max {functionLimit})</span>
                      </legend>
                      {availableFunctions.size === 0 ? (
                        <p className="text-sm text-zinc-400">
                          {isCsvOnly
                            ? 'This dataset revision has no valid selected rows with embedded python_source.'
                            : 'This source has no selectable functions.'}
                        </p>
                      ) : (
                        <>
                          <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-sm">
                            <span className="font-mono text-xs tabular-nums text-zinc-400">
                              {selectedFunctions.length} of {availableFunctions.size} selected (limit {functionLimit})
                            </span>
                            <button type="button" className={`min-h-8 text-xs font-medium text-zinc-200 underline hover:text-white ${focusClass}`}
                              onClick={() => toggleAllFunctions(clearFunctionSelection)}>
                              {clearFunctionSelection ? 'Clear selection' : 'Select all functions'}
                            </button>
                          </div>
                          <div className="max-h-60 divide-y divide-carbon-700 overflow-y-auto rounded-lg border border-carbon-700 bg-carbon-900">
                            {[...availableFunctions.values()].map((item) => (
                              <label key={item.name} className="flex min-h-10 cursor-pointer items-center gap-3 px-3 py-2 text-sm hover:bg-carbon-800 has-checked:bg-carbon-800">
                                <input type="checkbox" className="size-4 shrink-0 accent-zinc-200" checked={config.function_names.includes(item.name)}
                                  onChange={(event) => toggleFunction(item.name, event.target.checked)} />
                                <code className="min-w-0 flex-1 break-all font-mono text-xs text-zinc-100">{item.signature || item.name}</code>
                                <span className="shrink-0 font-mono text-xs tabular-nums text-zinc-400">
                                  {isCsvOnly
                                    ? `${item.rowNumbers.length} ${item.rowNumbers.length === 1 ? 'row' : 'rows'}`
                                    : `Line ${item.line}`}
                                </span>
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
                    <label htmlFor="experiment-name" className="block text-sm font-medium text-zinc-200">Experiment name</label>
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
                      <p role="status" className="text-sm text-zinc-300">Saved AI configurations are unavailable. You can add models manually.</p>
                    ) : <ResourceState query={aiConfigs} label="saved AI configurations" />}
                    {aiConfigs.data?.length > 0 && (
                      <div className="space-y-2">
                        <p className="text-sm font-medium text-zinc-200">Saved AI models</p>
                        <div className="flex flex-wrap gap-2">
                          {aiConfigs.data.map(({ provider: savedProvider, default_model }) => {
                            const target = { provider: savedProvider, model: default_model }
                            const label = modelLabel(target)
                            return <button key={label} type="button" className={secondary + ' font-mono text-xs'}
                              onClick={() => tryAddModels([target])} disabled={config.models.some((model) => modelLabel(model) === label)}>{label}</button>
                          })}
                        </div>
                      </div>
                    )}
                    {config.models.length > 0 && <ul className="flex flex-wrap gap-2">
                      {config.models.map((target) => {
                        const label = modelLabel(target)
                        return <li key={label} className="max-w-full rounded-md border border-carbon-600 bg-carbon-800 px-2.5 py-1 font-mono text-xs text-zinc-100">
                          <button type="button" aria-label={`Remove ${label}`} className={`break-all ${focusClass}`}
                            onClick={() => updateConfig({ models: config.models.filter((model) => modelLabel(model) !== label) })}>{label} ×</button>
                        </li>
                      })}
                    </ul>}
                    {legacyModels.length > 0 && (
                      <div className="space-y-2">
                        <p className="text-sm text-zinc-300">Choose a provider for each model you want to keep from the recovered draft.</p>
                        <div className="flex flex-wrap gap-2">
                          {legacyModels.map((model) => <button key={model} type="button" className={secondary + ' font-mono text-xs'}
                            onClick={() => setModelsText(model)}>{model}</button>)}
                        </div>
                      </div>
                    )}
                    <label htmlFor="experiment-provider" className="block text-sm font-medium text-zinc-200">Provider</label>
                    <select id="experiment-provider" value={provider} className={inputClass}
                      onChange={(event) => { setProviderChoice(event.target.value); setModelsText(''); setFieldError(null) }}>
                      {!provider && <option value="">Choose a provider</option>}
                      {providers.data?.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
                    </select>
                    {showError('experiment-provider')}
                    <label htmlFor="experiment-models" className="block text-sm font-medium text-zinc-200">Model identifier</label>
                    <ModelPicker
                      key={provider}
                      inputId="experiment-models"
                      required={false}
                      value={modelsText}
                      onChange={(value) => { setModelsText(value); setFieldError(null) }}
                      models={catalog?.models}
                      source={catalog?.source}
                      hasLoaded={Boolean(catalog)}
                      loading={modelsQuery.isFetching}
                      disabled={expired}
                      providerSelected={Boolean(provider)}
                      canAutoLoad={canAutoLoad}
                      noAutoLoadHint="Save an API key in AI Providers or select Load models, or type a model ID manually."
                      errorText={modelsErrorText}
                      onLoadModels={async () => (await modelsQuery.refetch()).isSuccess}
                      inputClass={inputClass}
                      buttonClass={secondary}
                      errorProps={{
                        'aria-invalid': fieldError?.id === 'experiment-models',
                        'aria-describedby': fieldError?.id === 'experiment-models' ? 'experiment-models-error' : undefined,
                      }}
                      onPaste={(event) => {
                        const values = event.clipboardData.getData('text').split(/\r?\n/).map((value) => value.trim()).filter(Boolean)
                        if (!provider || values.length < 2) return
                        event.preventDefault()
                        const targets = values.map((model) => ({ provider, model }))
                        tryAddModels(customTarget ? [customTarget, ...targets] : targets)
                      }}
                      onKeyDown={(event) => {
                        if (event.key !== 'Enter' || !customTarget) return
                        event.preventDefault()
                        tryAddModels([customTarget])
                      }}
                      trailingActions={
                        <button type="button" className={secondary + ' shrink-0'} disabled={!customTarget}
                          onClick={() => tryAddModels([customTarget])}>Add model</button>
                      }
                    />
                    {showError('experiment-models')}
                  </div>
                  <fieldset id="experiment-strategies" data-tour="wizard-strategy" tabIndex={-1} aria-describedby={fieldError?.id === 'experiment-strategies' ? 'experiment-strategies-error' : undefined}>
                    <legend className="mb-2 flex items-center gap-1 text-sm font-medium text-zinc-200">Strategies <GlossaryHint term="strategies" /></legend>
                    <button type="button" onClick={() => { updateConfig({ strategies }) }}
                      className="mb-2 text-xs font-medium text-zinc-200 underline hover:text-white">Select all L1–L5</button>
                    <div className="flex flex-wrap gap-2">
                      {STRATEGY_TAXONOMY.map(({ key: strategy, label }) => (
                        <label key={strategy} className="flex min-h-10 min-w-16 cursor-pointer items-center justify-center gap-2 rounded-lg border border-carbon-600 bg-carbon-900 px-3 font-mono text-sm text-zinc-200 hover:bg-carbon-800 has-checked:border-zinc-400 has-checked:bg-carbon-800">
                          <input type="checkbox" className="size-4 accent-zinc-200" checked={config.strategies.includes(strategy)}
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
                    <label htmlFor="experiment-repeats" className="block text-sm font-medium text-zinc-200">Repeats per combination</label>
                    <input id="experiment-repeats" type="number" min="1" max={runLimit} step="1" value={repeats}
                      aria-invalid={Boolean(repeats && !repeatsValid) || fieldError?.id === 'experiment-repeats'}
                      aria-describedby={fieldError?.id === 'experiment-repeats' ? 'experiment-repeats-error' : undefined}
                      onChange={(event) => updateConfig({ repeats: event.target.value === '' ? '' : event.target.valueAsNumber })} className={inputClass + ' max-w-44 font-mono tabular-nums'} />
                    {showError('experiment-repeats')}
                  </div>
                  <fieldset className="space-y-3">
                    <legend className="text-sm font-medium text-zinc-200">Dataset and parameters</legend>
                    {isCsvOnly ? (
                      <div className="rounded-lg border border-carbon-700 bg-carbon-900 p-3 text-xs text-zinc-300">
                        <span className="font-medium text-zinc-100">CSV_ONLY dataset:</span>{' '}
                        <code className="font-mono">{selectedDatasetRef?.id}</code> (Revision {selectedDatasetRef?.revision ?? '—'}, {csvSelectedRows?.length ?? 0} selected rows)
                      </div>
                    ) : (
                      <>
                        <ResourceState query={datasets} label="datasets" />
                        <label htmlFor="experiment-dataset" className="block text-sm text-zinc-200">Dataset (optional)</label>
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
                          <p className="text-sm text-red-300">The dataset in this draft is unavailable.</p>
                        )}
                        {selectedDataset && selectedDataset.current_revision !== config.dataset_revision && (
                          <button type="button" className="text-sm text-zinc-200 underline hover:text-white" onClick={() => changeDataset(selectedDataset.id)}>
                            Use latest dataset revision ({selectedDataset.current_revision})
                          </button>
                        )}
                      </>
                    )}
                    <div className="grid gap-3 sm:grid-cols-2">
                      {parameterFields.map(({ key, label, min, max, integer }) => (
                        <div key={key} className="space-y-1">
                          <label htmlFor={`experiment-${key}`} className="block text-sm text-zinc-200">{label}</label>
                          <input id={`experiment-${key}`} type="number" step={integer ? 1 : 'any'} min={min} max={max}
                            className={inputClass + ' font-mono tabular-nums'} value={config.parameters[key] ?? ''}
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
                <div className="space-y-5">
                  <ResourceState query={prompts} label="approved prompt versions" />
                  <ConfigurationReview models={validationResult?.normalized_config?.models ?? models}
                    parameters={validationResult?.normalized_config?.parameters ?? config.parameters} prompts={prompts.data} />
                  {prompts.isSuccess && !promptsReady && !prompts.isFetching && (
                    <Link className="text-sm underline" to={path + '/prompts'}>Review USER_CUSTOM prompt approvals</Link>
                  )}
                  <ExperimentMatrixPreview
                    source={selectedSource}
                    sourceLabel={selectedFile ? sourceLabel(selectedFile) : ''}
                    dataset={selectedDatasetRef}
                    inputMode={inputMode}
                    functions={matrixFunctions}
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
                <div className="space-y-2 text-sm text-zinc-300">
                  {!sourceReady && (
                    <ResourceState
                      query={isCsvOnly ? (datasets.isSuccess ? datasetVersion : datasets) : (sources.isSuccess ? sourceVersion : sources)}
                      label={isCsvOnly ? 'dataset rows' : 'source functions'}
                    />
                  )}
                  <p role="status">{clean ? 'Draft saved.' : 'Save the draft before freezing a snapshot.'}</p>
                  {validationResult && (
                    <div aria-label="Server validation" role="status" className="space-y-1 rounded-lg border border-carbon-700 bg-carbon-900 p-3">
                      <p className="tabular-nums">Validated runs: {validationResult.run_count.toLocaleString()}</p>
                      <p>{validationResult.can_freeze && promptsReady ? 'Ready to freeze.' : 'Snapshot cannot be frozen.'}</p>
                      {validationResult.missing_credentials.length > 0 && (
                        <p>Missing credentials: {validationResult.missing_credentials.join(', ')}.{' '}
                          <Link className="text-zinc-100 underline hover:text-white" to={path + '/ai-config'}>Configure AI credentials</Link>
                        </p>
                      )}
                      {validationResult.unapproved_strategies.length > 0 && (
                        <p>Unapproved strategies: {validationResult.unapproved_strategies.join(', ')}.{' '}
                          <Link className="text-zinc-100 underline hover:text-white" to={path + '/prompts'}>Approve prompts</Link>
                        </p>
                      )}
                    </div>
                  )}
                </div>
              )}
              {feedback && (
                <div role="alert" className="flex items-start gap-2 rounded-lg border border-red-800 bg-red-950/60 p-3 text-sm text-red-200">
                  <AlertCircle size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
                  <div>
                    <p>{feedback.message}</p>
                    {feedback.fields.length > 0 && <ul className="mt-1 list-inside list-disc font-mono text-xs">
                      {feedback.fields.map(([field, message]) => <li key={field}>{field}: {message}</li>)}
                    </ul>}
                  </div>
                </div>
              )}
            </fieldset>
            <footer data-tour="wizard-actions" className="mt-auto flex flex-wrap items-center justify-end gap-2 border-t border-carbon-700 bg-carbon-900 px-4 py-3 sm:px-5">
              {step > 0 && <button type="button" className={secondary} disabled={Boolean(operation)}
                onClick={() => goTo(step - 1)}><ArrowLeft size={16} aria-hidden="true" /> Previous</button>}
              {step < 2 ? (
                <button type="submit" className={primary} disabled={step === 0 && !step0ReadyToClick}>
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
                    disabled={Boolean(operation) || !clean || !promptsReady || !sourceReady || !configurationReady || validationResult?.can_freeze === false}
                    onClick={() => void runAction('freeze')}>{operation === 'freeze' ? 'Freezing…' : 'Freeze Snapshot'}</button>
                </>
              )}
            </footer>
          </form>
          {step < 2 && (
            <aside aria-label="Run estimate" data-tour="wizard-estimate" className="space-y-4 rounded-b-lg border-t border-carbon-700 bg-carbon-900 p-4 sm:p-5 lg:sticky lg:top-4 lg:self-start lg:rounded-bl-none lg:border-t-0 lg:border-l">
              <div>
                <h2 className="flex items-center gap-2 text-sm font-semibold text-zinc-200"><Calculator size={16} aria-hidden="true" className="text-zinc-400" /> Estimated runs</h2>
                <p className={`mt-2 font-mono text-3xl font-semibold tracking-tight tabular-nums ${expectedRuns > runLimit ? 'text-red-300' : expectedRuns >= runLimit * 0.8 ? 'text-amber-300' : 'text-zinc-100'}`}
                  aria-live="polite">{expectedRuns.toLocaleString()}</p>
                {expectedRuns >= runLimit * 0.8 && <p className="mt-1 text-xs text-amber-200">{expectedRuns > runLimit ? 'Run limit exceeded' : 'Approaching the run limit'}</p>}
              </div>
              <dl className="divide-y divide-carbon-700 border-t border-carbon-700 text-sm">
                {[
                  ['Mode', isCsvOnly ? 'CSV_ONLY' : 'Python'],
                  [isCsvOnly ? 'Targets' : 'Functions', targetMultiplier],
                  ['Models', models.length],
                  ['Strategies', chosenStrategies.length],
                  ['Repeats', repeatsValid ? repeats : '—'],
                ].map(([label, value]) => (
                  <div key={label} className="flex justify-between gap-2 py-2">
                    <dt className="text-zinc-400">{label}</dt><dd className="font-mono tabular-nums text-zinc-100">{value}</dd>
                  </div>
                ))}
              </dl>
              <p className="text-xs leading-5 text-zinc-400">Targets (max {functionLimit}) × models × strategies × repeats. Maximum 1,000 runs per draft.</p>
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
      <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-8">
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
