import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { Check, Circle, ClipboardCheck, Eraser, Eye, EyeOff, Settings2 } from 'lucide-react'
import openaiLogo from './logos/openai.svg'
import anthropicLogo from './logos/anthropic.svg'
import geminiLogo from './logos/gemini-color.svg'
import { ProjectPageHeader } from '../../components/projects/ProjectPageHeader'

const PROVIDERS = [
  { id: 'openai', label: 'OpenAI', logo: openaiLogo, monochrome: true, models: ['gpt-4o', 'gpt-4o-mini'] },
  { id: 'anthropic', label: 'Anthropic', logo: anthropicLogo, monochrome: true, models: ['claude-sonnet-4-6', 'claude-haiku-4-5-20251001'] },
  { id: 'google', label: 'Google Gemini', logo: geminiLogo, models: ['gemini-3.8-flash', 'gemini-3.5-flash-lite'] },
]
const parameters = [
  { id: 'temperature', label: 'Temperature', min: 0, max: 2, step: 'any' },
  { id: 'max-tokens', label: 'Max tokens', min: 1, max: 16384, step: 1 },
  { id: 'seed', label: 'Seed', min: 0, max: 2147483647, step: 1 },
]

export function ProviderConfigurationPage() {
  const { projectId } = useParams()
  const [provider, setProvider] = useState('')
  const [model, setModel] = useState('')
  const [params, setParams] = useState({})
  const selectedProvider = PROVIDERS.find(({ id }) => id === provider)
  const [secret, setSecret] = useState('')
  const [showSecret, setShowSecret] = useState(false)
  const [touched, setTouched] = useState(false)
  const [validated, setValidated] = useState(false)

  const providerError = !provider ? 'Choose a provider.' : ''
  const modelError = !model.trim() ? 'Model identifier is required.' : model.trim().length > 120 ? 'Model identifier is too long.' : ''
  const secretError = !secret.trim() ? 'API key is required.' : secret.trim().length < 8 ? 'API key appears too short.' : ''
  const valid = !providerError && !modelError && !secretError

  function update(field, value) {
    field(value)
    setValidated(false)
  }

  function validate(event) {
    event.preventDefault()
    setTouched(true)
    if (!valid) return
    setSecret('')
    setShowSecret(false)
    setTouched(false)
    setValidated(true)
  }

  return (
    <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-9">
      <ProjectPageHeader projectId={projectId} title="AI provider configuration"
        description="Choose an AI provider and check the model identifier and API key fields locally." />
      <p role="note" className="rounded-lg border border-amber-800/60 bg-amber-950/30 p-4 text-sm text-amber-200">This page checks field formats on this device. It does not save settings or verify the key with the provider.</p>
      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <section aria-labelledby="provider-settings-title" className="min-w-0 rounded-xl border border-slate-800 bg-slate-900">
          <h2 id="provider-settings-title" className="flex items-center gap-2.5 border-b border-slate-800 px-4 py-4 text-base font-semibold text-white sm:px-5">
            <Settings2 size={17} aria-hidden="true" className="text-indigo-300" /> Provider settings
          </h2>
          <form onSubmit={validate} className="space-y-5 p-4 sm:p-5">
            <fieldset className="space-y-2">
              <legend className="text-sm font-medium text-slate-200">Provider</legend>
              <div className="grid gap-2 sm:grid-cols-3">
                {PROVIDERS.map(({ id, label, logo, monochrome }) => (
                  <label key={id} className="flex min-h-12 cursor-pointer items-center gap-2 rounded-lg border border-slate-700 p-3 text-sm text-white has-checked:border-indigo-400 has-checked:bg-indigo-950">
                    <input type="radio" name="ai-provider" value={id} checked={id === provider}
                      onChange={() => update(setProvider, id)} className="accent-indigo-500" />
                    <img src={logo} alt="" className={`size-4 shrink-0 ${monochrome ? 'invert' : ''}`} />{label}
                  </label>
                ))}
              </div>
              {touched && providerError && <p role="alert" className="text-xs text-rose-400">{providerError}</p>}
            </fieldset>
            <div className="space-y-2">
              <label htmlFor="ai-model" className="text-sm font-medium text-slate-200">Model identifier <span className="text-rose-400">*</span></label>
              <input id="ai-model" type="text" list="ai-model-suggestions" value={model} onChange={(event) => update(setModel, event.target.value)}
                autoComplete="off" placeholder="Enter a model identifier" maxLength={121}
                aria-invalid={Boolean(touched && modelError)}
                className="w-full min-h-11 rounded-lg border border-slate-700 bg-slate-950 px-3 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500" />
              <p className="text-xs text-slate-400">Choose a suggested model or enter a custom identifier.</p>
              <datalist id="ai-model-suggestions">{selectedProvider?.models.map((id) => <option key={id} value={id} />)}</datalist>
              {touched && modelError && <p role="alert" className="text-xs text-rose-400">{modelError}</p>}
            </div>
            <div className="space-y-2">
              <label htmlFor="ai-secret" className="text-sm font-medium text-slate-200">API key <span className="text-rose-400">*</span></label>
              <div className="relative">
                <input id="ai-secret" type={showSecret ? 'text' : 'password'} value={secret}
                  onChange={(event) => update(setSecret, event.target.value)} autoComplete="off"
                  spellCheck={false} aria-invalid={Boolean(touched && secretError)}
                  placeholder="Enter key for local validation only"
                  className="w-full min-h-11 rounded-lg border border-slate-700 bg-slate-950 px-3 pr-14 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500" />
                <button type="button" onClick={() => setShowSecret((value) => !value)}
                  aria-label={showSecret ? 'Hide API key' : 'Show API key'}
                  className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-2 text-slate-400 hover:text-white focus-visible:outline-2 focus-visible:outline-indigo-300">
                  {showSecret ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>
              {touched && secretError && <p role="alert" className="text-xs text-rose-400">{secretError}</p>}
            </div>
            <fieldset className="grid gap-3 sm:grid-cols-3">
              <legend className="mb-2 text-sm font-medium text-slate-200">Generation parameters (optional)</legend>
              {parameters.map(({ id, label, ...bounds }) => (
                <label key={id} className="grid gap-1 text-xs text-slate-300">
                  {label}
                  <input type="number" {...bounds} value={params[id] ?? ''} placeholder="Default"
                    onChange={(event) => update(setParams, { ...params, [id]: event.target.value })}
                    className="min-h-11 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 text-sm text-slate-100" />
                </label>
              ))}
            </fieldset>
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-800 pt-5">
              <button type="button" onClick={() => { setSecret(''); setValidated(false); setShowSecret(false) }}
                className="inline-flex min-h-11 rounded-lg border border-slate-600 px-4 text-sm text-slate-300 hover:bg-slate-800 items-center gap-2"><Eraser size={16} aria-hidden="true" className="shrink-0" /> Clear key</button>
              <button type="submit" className="inline-flex min-h-11 rounded-lg bg-indigo-600 px-5 text-sm font-medium text-white hover:bg-indigo-500 focus-visible:outline-2 focus-visible:outline-indigo-300 items-center gap-2"><Check size={16} aria-hidden="true" className="shrink-0" /> Validate fields</button>
            </div>
          </form>
        </section>

        <section aria-labelledby="provider-validation-title" className="min-w-0 rounded-xl border border-slate-800 bg-slate-900">
          <h2 id="provider-validation-title" className="flex items-center gap-2.5 border-b border-slate-800 px-4 py-4 text-base font-semibold text-white sm:px-5">
            <ClipboardCheck size={17} aria-hidden="true" className="text-indigo-300" /> Local validation
          </h2>
          <div className="space-y-4 p-4 sm:p-5">
            <ul className="divide-y divide-slate-800 rounded-lg border border-slate-800 bg-slate-950 text-sm">
              {[
                ['Provider selected', !providerError],
                ['Model identifier format', !modelError],
                ['API key format', validated || !secretError],
              ].map(([label, ready]) => (
                <li key={label} className="flex items-center gap-2 px-3 py-2.5 text-slate-200">
                  {ready ? <Check size={16} aria-hidden="true" className="text-emerald-400" /> : <Circle size={16} aria-hidden="true" className="text-slate-500" />}
                  <span className="sr-only">{ready ? 'Ready: ' : 'Pending: '}</span>{label}
                </li>
              ))}
            </ul>
            {validated ? (
              <p role="status" className="rounded-lg border border-emerald-800 bg-emerald-950/30 p-3 text-sm text-emerald-300">
                Fields passed local validation. The key was cleared. Configuration was not saved.
              </p>
            ) : <p className="text-sm text-slate-400">Validate fields to check the values you entered.</p>}
          </div>
        </section>
      </div>
    </section>
  )
}

export default ProviderConfigurationPage
