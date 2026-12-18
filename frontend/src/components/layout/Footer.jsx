import { APP_CONFIG } from '../../config'

export default function Footer() {
  return (
    <footer className="border-t border-carbon-700 bg-carbon-900 text-xs text-zinc-400">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-5 py-5 sm:px-8">
        <span>{APP_CONFIG.name}</span>
        <span className="font-mono tabular-nums">v{APP_CONFIG.version}</span>
      </div>
    </footer>
  )
}
