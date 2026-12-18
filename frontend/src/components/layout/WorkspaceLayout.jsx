import { Suspense } from 'react'
import { Activity, Braces, ClipboardCheck, Database, FileText, FlaskConical, Folder, LayoutDashboard, ListChecks, LogOut, ScrollText, Settings2, TestTubes, TrendingUp } from 'lucide-react'
import { NavLink, Outlet, useMatch } from 'react-router-dom'
import { LabBrand } from './Header'
import WorkspaceHeader from './WorkspaceHeader'
import { TourProvider } from '../../features/onboarding/TourProvider'
import { navTourId } from '../../features/onboarding/nav-tour-id'

const navStyle = 'flex min-h-10 items-center gap-2.5 rounded-md px-2.5 py-1 text-sm font-medium focus-visible:outline-2 focus-visible:outline-[#e4e4e7]'
const inactiveStyle = 'text-zinc-400 hover:bg-carbon-850 hover:text-zinc-100'

function WorkspaceLink({ to, end, icon: Icon, tour, children }) {
  return (
    <NavLink to={to} end={end} data-tour={tour ?? navTourId(to)} className={({ isActive }) =>
      navStyle + (isActive ? ' bg-carbon-800 text-zinc-100' : ' ' + inactiveStyle)
    }>
      <Icon aria-hidden="true" size={16} className="shrink-0" />
      {children}
    </NavLink>
  )
}

function ProjectGroup({ title, children }) {
  return (
    <section>
      <h3 className="mb-1 px-2.5 text-xs font-medium text-zinc-400">{title}</h3>
      {children}
    </section>
  )
}

export default function WorkspaceLayout({ session, signingOut, onSignOut, onRefresh, onExpire }) {
  const projectMatch = useMatch('/projects/:projectId/*')
  const projectId = projectMatch?.params.projectId
  const projectPath = projectId && projectId !== 'new'
    ? '/projects/' + encodeURIComponent(projectId)
    : null

  return (
    <TourProvider>
      <div className="min-h-dvh bg-carbon-950 text-zinc-100 lg:grid lg:grid-cols-[15rem_minmax(0,1fr)]">
        <aside className="grid grid-cols-[minmax(0,1fr)_auto] border-b border-carbon-700 bg-carbon-900 lg:sticky lg:top-0 lg:flex lg:h-dvh lg:flex-col lg:overflow-y-auto lg:border-r lg:border-b-0">
          <div className="flex min-h-16 items-center px-4 lg:border-b lg:border-carbon-700">
            <LabBrand />
          </div>
          <nav aria-label="Workspace" className="col-span-2 row-start-2 px-3 pb-3 lg:pt-3">
            <div className="flex flex-wrap gap-1 lg:flex-col">
              <WorkspaceLink to="/workspace" end icon={LayoutDashboard}>Overview</WorkspaceLink>
              <WorkspaceLink to="/projects" icon={Folder}>Projects</WorkspaceLink>
              <WorkspaceLink to="/audit" end icon={ScrollText} tour="nav-audit">Audit log</WorkspaceLink>
            </div>
            {projectPath && (
              <div className="mt-3 border-t border-carbon-700 pt-4">
                <h2 className="mb-4 px-2.5 font-mono text-xs tracking-wide text-zinc-300 uppercase">Current project</h2>
                <div className="grid gap-y-4 min-[380px]:grid-cols-2 md:grid-cols-4 lg:grid-cols-1">
                  <ProjectGroup title="Inputs">
                    <WorkspaceLink to={projectPath} end icon={Folder}>Project details</WorkspaceLink>
                    <WorkspaceLink to={projectPath + '/sources/new'} end icon={Braces}>Python source</WorkspaceLink>
                    <WorkspaceLink to={projectPath + '/datasets'} end icon={Database}>Datasets</WorkspaceLink>
                  </ProjectGroup>
                  <ProjectGroup title="Configuration">
                    <WorkspaceLink to={projectPath + '/ai-config'} end icon={Settings2}>AI configuration</WorkspaceLink>
                    <WorkspaceLink to={projectPath + '/prompts'} end icon={FileText}>Prompts</WorkspaceLink>
                    <WorkspaceLink to={projectPath + '/experiments'} end icon={TestTubes}>Experiments</WorkspaceLink>
                    <WorkspaceLink to={projectPath + '/experiments/new'} end icon={FlaskConical}>Set up experiment</WorkspaceLink>
                  </ProjectGroup>
                  <ProjectGroup title="Pipeline">
                    <WorkspaceLink to={projectPath + '/generation'} icon={Activity}>Generation</WorkspaceLink>
                    <WorkspaceLink to={projectPath + '/executions'} end icon={ListChecks}>Executions</WorkspaceLink>
                  </ProjectGroup>
                  <ProjectGroup title="Evaluation & Reports">
                    <WorkspaceLink to={projectPath + '/evaluations'} end icon={ClipboardCheck} tour="nav-evaluations">Evaluations</WorkspaceLink>
                    <WorkspaceLink to={projectPath + '/results'} end icon={TrendingUp}>Results &amp; Reports</WorkspaceLink>
                  </ProjectGroup>
                </div>
              </div>
            )}
          </nav>
          <div className="col-start-2 row-start-1 flex items-center pr-3 lg:mt-auto lg:border-t lg:border-carbon-700 lg:p-3">
            <button type="button" onClick={onSignOut} disabled={signingOut}
              className={navStyle + ' ' + inactiveStyle + ' w-full cursor-pointer disabled:opacity-60'}>
              <LogOut size={16} aria-hidden="true" /> {signingOut ? 'Signing out…' : 'Sign out'}
            </button>
          </div>
        </aside>
        <div className="min-w-0">
          <WorkspaceHeader session={session} signingOut={signingOut} onSignOut={onSignOut} onRefresh={onRefresh} onExpire={onExpire} />
          <main>
            <Suspense fallback={<div role="status" className="p-6 text-sm text-zinc-400">Loading view…</div>}>
              <Outlet context={{ session, onRefresh, onExpire }} />
            </Suspense>
          </main>
        </div>
      </div>
    </TourProvider>
  )
}
