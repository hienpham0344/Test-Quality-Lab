import { ArrowUpRight, FlaskConical } from 'lucide-react'
import { Link } from 'react-router-dom'
import { APP_CONFIG } from '../../config'

export function LabBrand() {
  return (
    <Link to="/" className="inline-flex min-h-11 items-center gap-2.5 rounded text-sm font-semibold tracking-tight text-zinc-100 hover:text-white sm:text-base">
      <span className="grid size-8 shrink-0 place-items-center rounded-md border border-carbon-600 bg-carbon-800">
        <FlaskConical size={19} aria-hidden="true" className="text-emerald-300" />
      </span>
      {APP_CONFIG.name}
    </Link>
  )
}

export default function Header({ signedIn, signingOut, onSignOut }) {
  return (
    <header className="border-b border-carbon-700 bg-carbon-900">
      <div className="mx-auto flex min-h-16 max-w-6xl flex-wrap items-center justify-between gap-2 px-5 py-2 sm:px-8">
        <LabBrand />
        <nav aria-label="Account" className="flex items-center gap-4 text-sm font-medium">
          {signedIn ? (
            <>
              <Link to="/workspace" className="hover:underline">Open workspace</Link>
              <button type="button" onClick={onSignOut} disabled={signingOut}
                className="min-h-10 cursor-pointer rounded-md border border-carbon-600 px-3 hover:bg-carbon-800 disabled:opacity-60">
                {signingOut ? 'Signing out…' : 'Sign out'}
              </button>
            </>
          ) : (
            <Link to="/login" className="inline-flex min-h-10 items-center gap-1.5 rounded text-zinc-300 hover:text-white">
              Sign in <ArrowUpRight size={16} aria-hidden="true" />
            </Link>
          )}
        </nav>
      </div>
    </header>
  )
}
