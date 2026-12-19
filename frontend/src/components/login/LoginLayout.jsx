import { Braces, FlaskConical, ListChecks, LockKeyhole, ScrollText } from 'lucide-react'
import { Link, Outlet } from 'react-router-dom'
import { LoginBackground } from './LoginBackground'
import { ExperimentWorkflow } from './ExperimentWorkflow'
import './login-motion.css'

const capabilities = [
  { title: 'Python & CSV', detail: 'Validate Python ASTs and CSV rows.', icon: Braces },
  { title: 'Prompt L1–L5', detail: 'Freeze a matrix with USER_CUSTOM prompts.', icon: ListChecks },
  { title: 'Results & logs', detail: 'Review Appendix D metrics and AI logs.', icon: ScrollText },
]

export function LoginLayout() {
  return (
    <main className="login-scene relative isolate min-h-screen overflow-hidden bg-[#0f131d] text-[#dfe2f1]">
      <div className="login-scene-glow pointer-events-none absolute inset-0 -z-10" aria-hidden="true" />
      <LoginBackground />
      <div className="relative mx-auto grid min-h-screen max-w-[1440px] content-center items-center gap-6 px-5 py-8 sm:gap-8 sm:px-8 sm:py-12 md:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)] lg:gap-14">
        <aside className="space-y-4 md:space-y-6">
          <Link to="/" className="inline-flex min-h-11 items-center gap-3 font-mono text-sm uppercase tracking-widest text-indigo-200 hover:text-white focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-indigo-300">
            <FlaskConical size={22} aria-hidden="true" /> LLM Test Quality Lab
          </Link>
          <div className="space-y-2 md:space-y-4">
            <p className="max-w-xl text-3xl font-semibold leading-tight tracking-tight sm:text-5xl">Evaluate AI-generated Python tests</p>
            <p className="leading-7 text-[#c7c4d7]">Compare tests from controlled generation. Official L1–L5 templates await TBD-04 approval. Untrusted execution remains disabled (SANDBOX_DISABLED).</p>
          </div>
          <section aria-label="Experiment capabilities" className="hidden space-y-3 md:block">
            <p className="font-mono text-xs uppercase tracking-widest text-sky-300">Experiment capabilities</p>
            <ul className="grid grid-cols-3 gap-3">
              {capabilities.map(({ title, detail, icon: Icon }) => (
                <li key={title} className="login-motion-card group min-w-0 rounded-lg border border-[#353944] bg-[#171b26] p-3 lg:p-4">
                  <Icon size={18} aria-hidden="true" className="mb-3 text-sky-300 motion-safe:transition-transform motion-safe:group-hover:scale-110" />
                  <h2 className="font-semibold">{title}</h2>
                  <p className="mt-1 text-sm leading-5 text-[#c7c4d7]">{detail}</p>
                </li>
              ))}
            </ul>
            <ExperimentWorkflow />
          </section>
        </aside>
        <Outlet />
      </div>
    </main>
  )
}

export function AuthPanel({ title, description, badge, centered = false, children }) {
  return (
    <section aria-labelledby="login-title"
      className={`login-motion-card login-form-card relative mx-auto w-full max-w-lg overflow-hidden rounded-2xl border p-5 shadow-xl sm:p-8 ${badge ? 'border-slate-700/60 bg-[#111625]' : 'border-[#353944] bg-[#1c1f2a]'}`}>
      {(!badge || centered) && <div aria-hidden="true" className="login-card-accent absolute inset-x-0 top-0 h-1 bg-linear-to-r from-indigo-300 via-sky-300 to-indigo-400" />}
      <header className={`mb-6 space-y-2 ${centered ? 'text-center' : ''}`}>
        {badge && <p className={`mb-2 inline-flex items-center gap-2 border px-2.5 py-1 font-mono text-xs uppercase tracking-wide ${centered ? 'rounded-full border-sky-400/20 bg-sky-400/10 text-sky-200' : 'rounded-md border-indigo-400/20 bg-indigo-400/10 text-indigo-200'}`}>
          {centered ? <span aria-hidden="true" className="size-1.5 rounded-full bg-sky-300" /> : <LockKeyhole size={13} aria-hidden="true" />}
          {badge}
        </p>}
        <h1 id="login-title" className="text-3xl font-semibold tracking-tight">{title}</h1>
        <p className="text-sm leading-6 text-[#c7c4d7]">{description}</p>
      </header>
      <div className="space-y-4">{children}</div>
    </section>
  )
}
