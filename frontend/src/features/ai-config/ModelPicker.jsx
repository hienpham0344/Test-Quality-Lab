import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { Check, ChevronDown, Loader2, RefreshCw } from 'lucide-react'

const sourceLabels = {
  saved_key: 'saved key',
  provided_key: 'entered key',
  public: 'public catalog',
}

const modelIdPattern = /^(?=.*[A-Za-z])[A-Za-z0-9][A-Za-z0-9._:/-]{0,119}$/

export function modelIdError({ provider, model }) {
  if (provider === 'gemini' && /[/:]/.test(model)) {
    return 'Use a Gemini model slug without slashes or colons.'
  }
  if (typeof model !== 'string' || model.includes('..') || !modelIdPattern.test(model)) {
    return 'Enter a model identifier with at least one letter (1–120 safe characters, without spaces or path traversal).'
  }
  return null
}

function formatContextLength(tokens) {
  if (typeof tokens !== 'number' || !Number.isFinite(tokens) || tokens <= 0) return null
  if (tokens >= 1_000_000) {
    const millions = tokens / 1_000_000
    return `${Number.isInteger(millions) ? millions : millions.toFixed(1)}M ctx`
  }
  if (tokens >= 1_000) return `${Math.round(tokens / 1_000)}k ctx`
  return `${tokens} ctx`
}

export function ModelPicker({
  value,
  onChange,
  inputId = 'ai-model',
  required = true,
  onPaste,
  onKeyDown,
  models = [],
  source = null,
  hasLoaded = false,
  loading = false,
  disabled = false,
  providerSelected = false,
  canAutoLoad = false,
  errorText = null,
  onLoadModels,
  noAutoLoadHint = 'Enter an API key above and select Load models, or type a model ID manually.',
  trailingActions = null,
  inputClass,
  buttonClass,
  errorProps = {},
}) {
  const listboxId = useId()
  const containerRef = useRef(null)
  const [open, setOpen] = useState(false)
  const [activeIndex, setActiveIndex] = useState(-1)
  const [showAll, setShowAll] = useState(false)

  const trimmed = value.trim().toLowerCase()
  const exactSelectedMatch = useMemo(
    () => Boolean(trimmed) && models.some((item) => item.id.toLowerCase() === trimmed),
    [models, trimmed],
  )

  const filtered = useMemo(() => {
    if (!trimmed || showAll || exactSelectedMatch) return models
    return models.filter((item) =>
      item.id.toLowerCase().includes(trimmed) || item.label.toLowerCase().includes(trimmed))
  }, [models, trimmed, showAll, exactSelectedMatch])

  useEffect(() => {
    if (!open) return undefined
    function handleOutside(event) {
      if (containerRef.current && !containerRef.current.contains(event.target)) {
        setOpen(false)
        setActiveIndex(-1)
      }
    }
    document.addEventListener('mousedown', handleOutside)
    return () => document.removeEventListener('mousedown', handleOutside)
  }, [open])

  function selectOption(option) {
    onChange(option.id)
    setOpen(false)
    setActiveIndex(-1)
    setShowAll(false)
  }

  function handleListboxKeyDown(event) {
    if (!models.length) return
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setOpen(true)
      setActiveIndex((current) => (current + 1) % Math.max(filtered.length, 1))
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      setOpen(true)
      setActiveIndex((current) => (current <= 0 ? filtered.length - 1 : current - 1))
    } else if (event.key === 'Enter' && open && activeIndex >= 0 && filtered[activeIndex]) {
      event.preventDefault()
      selectOption(filtered[activeIndex])
    } else if (event.key === 'Escape' && open) {
      event.preventDefault()
      setOpen(false)
      setActiveIndex(-1)
    }
  }

  async function handleLoadClick() {
    const loaded = await onLoadModels?.()
    if (loaded) {
      setShowAll(true)
      setOpen(true)
      setActiveIndex(-1)
    }
  }

  const activeOptionId = open && activeIndex >= 0 && filtered[activeIndex]
    ? `${listboxId}-opt-${activeIndex}`
    : undefined

  return (
    <div ref={containerRef} className={trailingActions ? '@container space-y-2' : 'space-y-2'}>
      <div className={trailingActions ? 'flex flex-wrap gap-2' : 'flex flex-col gap-2 sm:flex-row'}>
        <div className={`relative min-w-0 ${trailingActions ? 'basis-full @lg:flex-1' : 'flex-1'}`}>
          <input
            id={inputId}
            type="text"
            role="combobox"
            aria-autocomplete="list"
            aria-expanded={open && models.length > 0}
            aria-controls={listboxId}
            aria-activedescendant={activeOptionId}
            required={required}
            value={value}
            autoComplete="off"
            spellCheck={false}
            placeholder={models.length > 0 ? 'Select an available model or type a model ID' : 'Type a model ID or load available models'}
            onFocus={() => {
              if (models.length > 0) setOpen(true)
            }}
            onChange={(event) => {
              onChange(event.target.value)
              setShowAll(false)
              setActiveIndex(-1)
              if (models.length > 0) setOpen(true)
            }}
            onPaste={onPaste}
            onKeyDown={(event) => {
              handleListboxKeyDown(event)
              if (!event.defaultPrevented) onKeyDown?.(event)
            }}
            className={`${inputClass} ${models.length > 0 ? 'pr-11' : ''} font-mono`}
            {...errorProps}
          />
          {models.length > 0 && (
            <button
              type="button"
              disabled={disabled}
              aria-label={open ? 'Hide available models' : 'Show available models'}
              aria-expanded={open}
              aria-controls={listboxId}
              onClick={() => {
                setShowAll(true)
                setOpen((current) => !current)
                setActiveIndex(-1)
              }}
              className={`absolute right-2 ${trailingActions ? 'top-5 @lg:top-1/2' : 'top-1/2'} -translate-y-1/2 rounded-md p-2 text-zinc-400 hover:text-white focus-visible:outline-2 focus-visible:outline-[#e4e4e7]`}
            >
              <ChevronDown size={16} className={`transition-transform ${open ? 'rotate-180' : ''}`} />
            </button>
          )}
          {open && models.length > 0 && (
            <ul
              id={listboxId}
              role="listbox"
              aria-label="Available models"
              className={`${trailingActions ? '@lg:absolute' : 'absolute'} z-20 mt-1 max-h-64 w-full overflow-y-auto rounded-lg border border-carbon-600 bg-carbon-900 p-1 shadow-xl`}
            >
              {filtered.length === 0 ? (
                <li className="px-3 py-2.5 text-sm text-zinc-400">
                  No matching models. You can keep using this custom model ID.
                </li>
              ) : filtered.map((option, index) => {
                const selected = option.id === value.trim()
                const active = index === activeIndex
                const ctx = formatContextLength(option.context_length)
                const showSubtitle = option.label && option.label !== option.id
                return (
                  <li
                    key={option.id}
                    id={`${listboxId}-opt-${index}`}
                    role="option"
                    aria-selected={selected}
                    onMouseDown={(event) => {
                      event.preventDefault()
                      selectOption(option)
                    }}
                    onMouseEnter={() => setActiveIndex(index)}
                    className={`flex cursor-pointer items-center justify-between gap-3 rounded-md px-3 py-2 text-sm ${
                      active ? 'bg-carbon-700 text-white' : selected ? 'bg-carbon-800 text-white' : 'text-zinc-200 hover:bg-carbon-800'
                    }`}
                  >
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-mono text-xs sm:text-sm">{option.id}</span>
                      {showSubtitle && (
                        <span className="block truncate text-xs text-zinc-400">{option.label}</span>
                      )}
                    </span>
                    <span className="flex shrink-0 items-center gap-2">
                      {ctx && <span className="rounded border border-carbon-700 px-1.5 py-0.5 text-[11px] tabular-nums text-zinc-400">{ctx}</span>}
                      {selected && <Check size={14} aria-hidden="true" className="text-emerald-400" />}
                    </span>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
        <button
          type="button"
          disabled={disabled || !providerSelected || loading}
          onClick={handleLoadClick}
          className={`${buttonClass} inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap`}
        >
          {loading
            ? <Loader2 size={15} aria-hidden="true" className="animate-spin" />
            : <RefreshCw size={15} aria-hidden="true" />}
          {hasLoaded ? 'Refresh models' : 'Load models'}
        </button>
        {trailingActions}
      </div>
      {loading && (
        <p role="status" className="text-xs text-zinc-400">Loading available models…</p>
      )}
      {!loading && errorText && (
        <p role="alert" className="text-xs text-red-400">{errorText}</p>
      )}
      {!loading && !errorText && hasLoaded && models.length > 0 && (
        <p role="status" className="text-xs text-zinc-400">
          {models.length} model{models.length === 1 ? '' : 's'} available
          {sourceLabels[source] ? ` (${sourceLabels[source]})` : ''}. Select one or type a custom ID.
        </p>
      )}
      {!loading && !errorText && hasLoaded && models.length === 0 && (
        <p role="status" className="text-xs text-zinc-400">
          No available models were returned by this provider. Enter a model ID manually.
        </p>
      )}
      {!loading && !errorText && !hasLoaded && providerSelected && !canAutoLoad && (
        <p className="text-xs text-zinc-400">
          {noAutoLoadHint}
        </p>
      )}
    </div>
  )
}
