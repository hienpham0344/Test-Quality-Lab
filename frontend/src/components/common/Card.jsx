export default function Card({ children, className = '', compact = false, flush = false, variant, ...props }) {
  const padding = flush || variant === 'flush' ? 'p-0' : compact || variant === 'compact' ? 'p-4' : 'p-5'
  return (
    <div className={`rounded-lg border border-carbon-700 bg-carbon-850 ${padding} ${className}`} {...props}>
      {children}
    </div>
  )
}
