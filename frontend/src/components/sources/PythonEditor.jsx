import { useEffect, useMemo, useRef, useState } from 'react'
import './python-editor.css'

const tokens = /(?<comment>#[^\n]*)|(?<string>"""(?:\\[\s\S]|(?!""")[\s\S])*(?:"""|$)|'''(?:\\[\s\S]|(?!''')[\s\S])*(?:'''|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?)|(?<keyword>\b(?:False|None|True|and|as|assert|async|await|break|class|continue|def|del|elif|else|except|finally|for|from|global|if|import|in|is|lambda|nonlocal|not|or|pass|raise|return|try|while|with|yield)\b)|(?<number>\b(?:0[xX][\da-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|\d[\d_]*(?:\.[\d_]*)?(?:[eE][+-]?[\d_]+)?)[jJ]?)|(?<call>\b[A-Za-z_]\w*(?=[ \t]*\())/g
const colors = {
  comment: 'text-slate-400',
  string: 'text-emerald-300',
  keyword: 'text-violet-300',
  number: 'text-amber-300',
  call: 'text-sky-300',
}

function highlight(code) {
  const parts = []
  let offset = 0
  for (const token of code.matchAll(tokens)) {
    const kind = Object.keys(colors).find((key) => token.groups[key] !== undefined)
    parts.push(code.slice(offset, token.index))
    parts.push(<span key={token.index} className={colors[kind]}>{token[0]}</span>)
    offset = token.index + token[0].length
  }
  parts.push(code.slice(offset) + '\n')
  return parts
}

export function PythonEditor({ value, errorLine, ...props }) {
  const [viewport, setViewport] = useState({ top: 0, height: 336 })
  const lineCount = useMemo(() => value.split('\n').length, [value])
  const firstLine = Math.min(lineCount, Math.floor(viewport.top / 24) + 1)
  const visibleLines = Math.max(0, Math.min(lineCount - firstLine + 1, Math.ceil(viewport.height / 24) + 1))
  const preview = useRef(null)
  const input = useRef(null)
  useEffect(() => {
    const editor = input.current
    if (!editor || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => setViewport({ top: editor.scrollTop, height: editor.clientHeight }))
    observer.observe(editor)
    return () => observer.disconnect()
  }, [])
  useEffect(() => {
    const editor = input.current
    if (!editor || !errorLine) return
    const top = (errorLine - 1) * 24 + 16
    if (top < editor.scrollTop || top + 24 > editor.scrollTop + editor.clientHeight) {
      editor.scrollTop = Math.max(0, top - editor.clientHeight / 2)
    }
  }, [errorLine])
  // Keep large pasted files responsive by avoiding thousands of token elements.
  const highlighted = useMemo(() => value && value.length <= 60_000 ? highlight(value) : null, [value])

  function syncScroll(event) {
    setViewport({ top: event.currentTarget.scrollTop, height: event.currentTarget.clientHeight })
    if (!preview.current) return
    preview.current.scrollTop = event.currentTarget.scrollTop
    preview.current.scrollLeft = event.currentTarget.scrollLeft
  }

  return (
    <div className="relative overflow-hidden rounded-lg bg-slate-950">
      {errorLine > 0 && <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 h-6 bg-rose-900/45"
        style={{ top: 17 + (errorLine - 1) * 24 - viewport.top }} />}
      <div aria-hidden="true" className="pointer-events-none absolute inset-y-px left-px z-10 w-12 overflow-hidden border-r border-slate-700 bg-slate-950 text-right font-mono text-xs leading-6 text-slate-400">
        <div className="absolute inset-x-0 pr-2" style={{ top: 16 + (firstLine - 1) * 24 - viewport.top }}>
          {Array.from({ length: visibleLines }, (_, index) => {
            const line = firstLine + index
            return <div key={line} className={line === errorLine ? 'bg-rose-950 text-rose-200' : ''}>{line}</div>
          })}
        </div>
      </div>
      {highlighted && (
        <pre ref={preview} aria-hidden="true" className="python-editor-preview pointer-events-none absolute inset-0 m-0 overflow-hidden rounded-lg border border-transparent py-4 pr-4 pl-14 font-mono text-sm leading-6 whitespace-pre text-slate-100">
          {highlighted}
        </pre>
      )}
      <textarea ref={input} {...props} value={value} onScroll={syncScroll} wrap="off"
        className={'relative block h-72 w-full resize-y rounded-lg border border-slate-700 bg-transparent py-4 pr-4 pl-14 font-mono text-sm leading-6 text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500 sm:h-auto' + (highlighted ? ' python-editor-highlighted' : '')} />
    </div>
  )
}