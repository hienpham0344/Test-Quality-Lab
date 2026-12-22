import { FlaskConical } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Badge } from '../common'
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
    <header className="border-b border-slate-800 bg-slate-950/80 backdrop-blur sticky top-0 z-50">
      <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-2 px-6 py-4">
        <Link to="/" className="flex items-center gap-3 hover:opacity-90 transition">
          <FlaskConical className="text-indigo-400" size={28} />
          <span className="text-xl font-semibold tracking-tight text-white">
            {APP_CONFIG.name}
          </span>
        </Link>
        <div className="flex flex-wrap items-center gap-3">
          {signedIn ? (
            <>
              <Badge variant="success">Signed in</Badge>
              <Link to="/workspace" className="inline-flex min-h-11 items-center text-sm text-indigo-300 hover:underline">Workspace</Link>
              <Link to="/workspace#workspace-account" className="inline-flex min-h-11 items-center text-sm text-indigo-300 hover:underline">Account</Link>
              <Link to="/projects" className="inline-flex min-h-11 items-center text-sm font-medium text-indigo-300 hover:underline focus-visible:outline-2 focus-visible:outline-indigo-300">Projects</Link>
              <button type="button" onClick={onSignOut} disabled={signingOut}
                className="min-h-11 cursor-pointer rounded-lg border border-slate-600 px-3 text-sm hover:bg-slate-800 focus-visible:outline-2 focus-visible:outline-indigo-300 disabled:opacity-60">
                {signingOut ? 'Signing out…' : 'Sign out'}
              </button>
            </>
          ) : (
            <Link to="/login" className="inline-flex min-h-11 items-center whitespace-nowrap font-medium text-indigo-300 hover:underline focus-visible:outline-2 focus-visible:outline-indigo-300">Sign in</Link>
          )}
        </div>
      </div>
    </header>
  )
}
