import { useId, useState } from 'react'
import { CircleHelp } from 'lucide-react'

/**
 * Small "?" button that explains a piece of jargon.
 * The explanation shows on hover, on keyboard focus and on click/tap (for touch screens).
 * Escape hides it again.
 */
export function HelpHint({ label, children, className = '' }) {
  const [open, setOpen] = useState(false)
  const [pinned, setPinned] = useState(false)
  const id = useId()
  const visible = open || pinned

  return (
    <span className={'relative inline-flex align-middle ' + className}
      onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)}>
      <button type="button" aria-label={'What is ' + label + '?'} aria-describedby={visible ? id : undefined}
        aria-expanded={visible} data-help-hint={label}
        onFocus={() => setOpen(true)} onBlur={() => { setOpen(false); setPinned(false) }}
        onClick={() => setPinned((value) => !value)}
        onKeyDown={(event) => {
          if (event.key !== 'Escape' || !visible) return
          event.stopPropagation()
          setOpen(false)
          setPinned(false)
        }}
        className="grid size-6 place-items-center rounded-full text-slate-400 hover:text-indigo-200 focus-visible:outline-2 focus-visible:outline-indigo-300">
        <CircleHelp size={15} aria-hidden="true" />
      </button>
      {visible && (
        <span id={id} role="tooltip"
          className="absolute top-full left-1/2 z-40 mt-1 w-64 max-w-[calc(100vw-2rem)] -translate-x-1/2 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-left text-xs leading-5 font-normal text-slate-200 shadow-lg">
          <span className="block font-semibold text-white">{label}</span>
          {children}
        </span>
      )}
    </span>
  )
}

/** Plain-English explanations reused by HelpHint across pages. */
export const GLOSSARY = {
  mutationScore: ['Mutation score', 'The share of small, deliberate bugs ("mutants") that the generated tests catch. Higher means the tests check behaviour more strictly. It needs test execution, so it shows N/A while execution is disabled.'],
  branchCoverage: ['Branch coverage', 'The share of if/else paths in your code that the tests actually run. It needs test execution, so it shows N/A while execution is disabled.'],
  metricStates: ['N/A, FAILED and TIMEOUT', 'A number (even 0) means the metric was measured. N/A means it could not apply or no data exists yet. FAILED means the tool broke while measuring. TIMEOUT means it ran out of time. None of these are the same as zero.'],
  freeze: ['Freeze', 'Freezing locks the experiment settings into a read-only snapshot. Every run then uses exactly the same configuration, so results stay comparable. You cannot edit a frozen experiment; create a new one instead.'],
  strategies: ['L1–L5 strategies', 'Five prompt strategies: L1 Zero-shot, L2 Few-shot, L3 Chain-of-thought, L4 Self-consistency and L5 Hybrid. Each level needs an approved prompt version before you can run it. Official templates are not approved yet (TBD-04), so you write and approve your own.'],
}

export function GlossaryHint({ term, className }) {
  const [label, text] = GLOSSARY[term]
  return <HelpHint label={label} className={className}>{text}</HelpHint>
}
