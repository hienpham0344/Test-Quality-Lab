import { LockKeyhole } from 'lucide-react'
import { Outlet } from 'react-router-dom'
import { LabBrand } from '../layout/Header'
import { ExperimentWorkflow } from './ExperimentWorkflow'

export function LoginLayout({ children }) {
  return (
    <main className="grid min-h-dvh grid-rows-[auto_1fr] bg-carbon-950 text-zinc-100 md:grid-cols-2 md:grid-rows-1">
      <aside className="flex flex-col items-start border-b border-carbon-700 bg-carbon-900 px-5 py-3 md:border-r md:border-b-0 md:px-8 md:py-6 lg:px-14">
        <LabBrand />
        <section aria-labelledby="architecture-heading" className="mx-auto my-auto hidden w-full max-w-md py-8 md:block">
          <h2 id="architecture-heading" className="text-3xl font-semibold tracking-tight">Workbench architecture</h2>
          <p className="mt-3 mb-8 text-sm leading-6 text-zinc-300">
            Follow a Python test from source validation to its evaluation record.
          </p>
          <ExperimentWorkflow />
        </section>
      </aside>
      <div className="flex items-center px-5 py-8 sm:px-8 md:py-12">
        {children ?? <Outlet />}
      </div>
    </main>
  )
}

export function AuthPanel({ title, description, badge, titleId = 'login-title', children }) {
  return (
    <section aria-labelledby={titleId} className="mx-auto w-full max-w-md rounded-lg border border-carbon-700 bg-carbon-850 p-5 sm:p-6">
      <header className="mb-6 space-y-2">
        {badge && (
          <p className="mb-4 flex items-center gap-2 font-mono text-xs tracking-wide text-zinc-400 uppercase">
            <LockKeyhole size={14} aria-hidden="true" /> {badge}
          </p>
        )}
        <h1 id={titleId} className="text-3xl font-semibold tracking-tight">{title}</h1>
        {description && <p className="text-sm leading-6 text-zinc-300">{description}</p>}
      </header>
      <div className="space-y-4">{children}</div>
    </section>
  )
}
