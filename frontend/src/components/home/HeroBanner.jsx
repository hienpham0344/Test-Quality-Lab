import { Link } from 'react-router-dom'
import { Activity, ShieldCheck } from 'lucide-react'
import { APP_CONFIG } from '../../config'

export default function HeroBanner({ apiStatus, signedIn }) {
  return (
    <div className="rounded-2xl border border-slate-700 bg-slate-900 p-8 space-y-5">
      <p className="uppercase tracking-widest text-xs text-indigo-300 font-semibold">
        {APP_CONFIG.name} · v{APP_CONFIG.version}
      </p>
      <h1 className="text-3xl md:text-5xl font-bold tracking-tight text-white">
        {APP_CONFIG.description}
      </h1>
      <p className="text-slate-300 max-w-2xl leading-relaxed">
        Import Python or CSV, freeze a run matrix and compare generated tests.
        Use schema-validated USER_CUSTOM prompts while official L1–L5 templates await TBD-04 approval.
      </p>
      <div className="flex flex-wrap gap-4 text-sm pt-2">
        <span role="status" className="flex gap-2 items-center text-slate-200">
          <Activity
            size={18}
            className={
              apiStatus === 'API online'
                ? 'text-emerald-400'
                : apiStatus === 'Checking API…'
                  ? 'text-amber-400'
                  : 'text-rose-400'
            }
          />
          {apiStatus}
        </span>
        <span className="flex gap-2 items-center text-slate-300">
          <ShieldCheck size={18} className="text-emerald-400" />
          Sandbox disabled by default · SANDBOX_DISABLED
        </span>
      </div>
      <div className="flex flex-wrap gap-3">
        {!signedIn && <Link to="/signup" className="inline-flex min-h-11 items-center rounded-lg bg-indigo-500 px-4 font-medium text-white hover:bg-indigo-600">Sign up</Link>}
        <Link to="/workspace" className="inline-flex min-h-11 items-center rounded-lg border border-slate-600 px-4 text-indigo-200 hover:bg-slate-800">Workspace</Link>
      </div>
    </div>
  )
}
