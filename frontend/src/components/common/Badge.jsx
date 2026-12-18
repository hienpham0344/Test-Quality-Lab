const variants = {
  neutral: 'border-carbon-600 bg-carbon-800 text-zinc-300',
  info: 'border-sky-800 bg-sky-950 text-sky-200',
  success: 'border-emerald-800 bg-emerald-950 text-emerald-200',
  warning: 'border-amber-800 bg-amber-950 text-amber-200',
  danger: 'border-red-800 bg-red-950 text-red-200',
}

export default function Badge({ children, variant = 'neutral', className = '', ...props }) {
  const colors = Object.hasOwn(variants, variant) ? variants[variant] : variants.neutral
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 text-xs font-medium tabular-nums ${colors} ${className}`}
      {...props}
    >
      {children}
    </span>
  )
}
