import { AuthPanel, LoginLayout } from '../login/LoginLayout'

export const authLink = 'font-medium text-zinc-100 underline decoration-zinc-400 underline-offset-4 hover:text-white focus-visible:outline-2 focus-visible:outline-[#e4e4e7]'
export const authButton = 'inline-flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-md bg-zinc-100 px-4 py-2.5 text-sm font-medium text-zinc-950 hover:bg-white focus-visible:outline-2 focus-visible:outline-[#e4e4e7] disabled:cursor-not-allowed disabled:opacity-60'

export function AuthLayout({ title, description, children }) {
  return (
    <LoginLayout>
      <AuthPanel title={title} description={description} titleId="auth-title">{children}</AuthPanel>
    </LoginLayout>
  )
}

export function AuthField({ name, label, error, hint, icon: Icon, action, labelAction, ...props }) {
  const description = [hint && name + '-hint', error && name + '-error'].filter(Boolean).join(' ')
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <label className="block text-sm font-medium" htmlFor={name}>{label}</label>
        {labelAction}
      </div>
      <div className="relative">
        {Icon && <Icon size={18} aria-hidden="true" className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-zinc-400" />}
        <input id={name} name={name} aria-invalid={Boolean(error)} aria-describedby={description || undefined}
          className={`min-h-11 w-full rounded-md border border-carbon-600 bg-carbon-950 placeholder:text-zinc-400 px-3 py-2 text-base focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7] aria-invalid:border-rose-400 ${Icon ? 'pl-10' : ''} ${action ? 'pr-12' : ''}`}
          {...props} />
        {action}
      </div>
      {hint && <p id={name + '-hint'} className="text-sm text-zinc-300">{hint}</p>}
      {error && <p id={name + '-error'} className="text-sm text-rose-300">{error}</p>}
    </div>
  )
}
