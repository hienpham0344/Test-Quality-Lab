import { lazy } from 'react'
import { Navigate, Routes, Route, matchPath, useLocation, useParams } from 'react-router-dom'
import { MainLayout } from '../components/layout'
import WorkspaceLayout from '../components/layout/WorkspaceLayout'
import { WorkspaceOverviewPage } from '../features/workspace/WorkspaceOverviewPage'
import { LoginLayout } from '../components/login/LoginLayout'
import { HomePage } from '../features/home/HomePage'
import { AuthPage } from '../features/auth/AuthPage'
import { RequireSession } from '../components/auth/RequireSession'
import { ResetPasswordPage } from '../features/auth/ResetPasswordPage'
import { VerifyEmailPage } from '../features/auth/VerifyEmailPage'
import { ProjectsPage } from '../features/projects/ProjectsPage'
import { ProjectEditorPage } from '../features/projects/ProjectEditorPage'
import { ProjectExperimentsTab } from '../features/projects/ProjectExperimentsTab'
import { ProjectPageHeader } from '../components/projects/ProjectPageHeader'
import { PythonSourcePage } from '../features/sources/PythonSourcePage'

const loadDatasetsManager = () => import('../features/datasets')
  .then((module) => ({ default: module.DatasetsManager }))
const loadExecutionsManager = () => import('../features/executions')
  .then((module) => ({ default: module.ExecutionsManager }))
const loadProviderConfigurationPage = () => import('../features/ai-config/ProviderConfigurationPage')
  .then((module) => ({ default: module.ProviderConfigurationPage }))
const loadPromptsManagementPage = () => import('../features/prompts/PromptsManagementPage')
  .then((module) => ({ default: module.PromptsManagementPage }))
const loadExperimentSetupPage = () => import('../features/experiments/ExperimentSetupPage')
  .then((module) => ({ default: module.ExperimentSetupPage }))
const loadGenerationArtifactsPage = () => import('../features/generation/GenerationArtifactsPage')
  .then((module) => ({ default: module.GenerationArtifactsPage }))
const loadGenerationProgressPage = () => import('../features/generation/GenerationProgressPage')
  .then((module) => ({ default: module.GenerationProgressPage }))
const loadResultsDashboardPage = () => import('../features/reports/ResultsDashboardPage')
  .then((module) => ({ default: module.ResultsDashboardPage }))
const loadEvaluationsPage = () => import('../features/evaluations/EvaluationsPage')
  .then((module) => ({ default: module.EvaluationsPage }))
const loadAuditLogPage = () => import('../features/audit/AuditLogPage')
  .then((module) => ({ default: module.AuditLogPage }))

const DatasetsManager = lazy(loadDatasetsManager)
const ExecutionsManager = lazy(loadExecutionsManager)
const ProviderConfigurationPage = lazy(loadProviderConfigurationPage)
const PromptsManagementPage = lazy(loadPromptsManagementPage)
const ExperimentSetupPage = lazy(loadExperimentSetupPage)
const GenerationArtifactsPage = lazy(loadGenerationArtifactsPage)
const GenerationProgressPage = lazy(loadGenerationProgressPage)
const ResultsDashboardPage = lazy(loadResultsDashboardPage)
const EvaluationsPage = lazy(loadEvaluationsPage)
const AuditLogPage = lazy(loadAuditLogPage)

export function preloadWorkspaceRoutes() {
  return Promise.all([
    loadDatasetsManager(), loadExecutionsManager(), loadProviderConfigurationPage(),
    loadPromptsManagementPage(), loadExperimentSetupPage(), loadGenerationArtifactsPage(),
    loadGenerationProgressPage(), loadResultsDashboardPage(), loadEvaluationsPage(), loadAuditLogPage(),
  ])
}

const workspacePaths = [
  '/workspace', '/projects', '/projects/:id', '/projects/:id/sources/new', '/projects/:id/ai-config',
  '/projects/:id/prompts', '/projects/:id/datasets', '/projects/:id/experiments', '/projects/:id/experiments/new',
  '/projects/:id/executions', '/projects/:id/generation', '/projects/:id/generation/runs/:runId',
  '/projects/:id/results', '/projects/:id/reports', '/projects/:id/evaluations', '/audit',
]

const legacyProjectTabs = new Set(['datasets', 'experiments', 'executions', 'results'])

function ProjectDetailsRoute(props) {
  const { projectId } = useParams()
  const { search } = useLocation()
  const params = new URLSearchParams(search)
  const tab = params.get('tab')

  if (legacyProjectTabs.has(tab)) {
    params.delete('tab')
    return <Navigate replace to={{ pathname: `/projects/${encodeURIComponent(projectId)}/${tab}`, search: params.toString() }} />
  }
  return <ProjectEditorPage {...props} />
}

function ProjectSection({ view: View, title, ...props }) {
  const { projectId } = useParams()
  return (
    <section className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-8 lg:py-9">
      {title && <ProjectPageHeader projectId={projectId} title={title} />}
      <View key={projectId} projectId={projectId} {...props} />
    </section>
  )
}

function WorkspaceRedirect() {
  const target = useLocation().state?.returnTo
  const canReturn = typeof target?.pathname === 'string' && workspacePaths.some((path) => matchPath(path, target.pathname))
  const search = typeof target?.search === 'string' && target.search.startsWith('?') ? target.search : ''

  return <Navigate replace to={canReturn ? { pathname: target.pathname, search } : '/workspace'} />
}

export default function AppRoutes({ session, expired, logoutNotice, signingOut, onSignIn, onSignOut, onExpire, onRefresh }) {
  return (
    <Routes>
      <Route element={<MainLayout signedIn={Boolean(session)} signingOut={signingOut} onSignOut={onSignOut} />}>
        <Route path="/" element={session ? <Navigate to="/workspace" replace /> : <HomePage />} />
      </Route>
      <Route element={<RequireSession session={session} expired={expired} logoutNotice={logoutNotice} signingOut={signingOut} />}>
        <Route element={<WorkspaceLayout session={session} signingOut={signingOut} onSignOut={onSignOut} onRefresh={onRefresh} onExpire={onExpire} />}>
          <Route path="/workspace" element={<WorkspaceOverviewPage session={session} onRefresh={onRefresh} onExpire={onExpire} />} />
          <Route path="/projects" element={<ProjectsPage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
          <Route path="/projects/:projectId/sources/new" element={<PythonSourcePage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
          <Route path="/projects/:projectId/ai-config" element={<ProviderConfigurationPage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
          <Route path="/projects/:projectId/prompts" element={<PromptsManagementPage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
          <Route path="/projects/:projectId/datasets" element={<ProjectSection view={DatasetsManager} title="Datasets" session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
          <Route path="/projects/:projectId/experiments" element={<ProjectSection view={ProjectExperimentsTab} session={session} onRefresh={onRefresh} onExpire={onExpire} />} />
          <Route path="/projects/:projectId/executions" element={<ProjectSection view={ExecutionsManager} title="Executions" session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
          <Route path="/projects/:projectId/experiments/new" element={<ExperimentSetupPage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
          <Route path="/projects/:projectId/generation/runs/:runId" element={<GenerationArtifactsPage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
          <Route path="/projects/:projectId/generation" element={<GenerationProgressPage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
          <Route path="/projects/:projectId/results" element={<ResultsDashboardPage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
          <Route path="/projects/:projectId/reports" element={<ResultsDashboardPage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
          <Route path="/projects/:projectId/evaluations" element={<EvaluationsPage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
          <Route path="/audit" element={<AuditLogPage session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
          <Route path="/projects/new" element={<ProjectEditorPage session={session} onExpire={onExpire} onRefresh={onRefresh} mode="create" />} />
          <Route path="/projects/:projectId" element={<ProjectDetailsRoute session={session} onExpire={onExpire} onRefresh={onRefresh} />} />
        </Route>
      </Route>
      <Route element={<LoginLayout />}>
        <Route path="/login" element={session
          ? <WorkspaceRedirect />
          : <AuthPage key="login" mode="login" onSignIn={onSignIn} />} />
        <Route path="/signup" element={<AuthPage key="signup" mode="signup" />} />
        <Route path="/forgot-password" element={<AuthPage key="forgot" mode="forgot" />} />
      </Route>
      <Route path="/resend-verification" element={<AuthPage key="resend" mode="resend" />} />
      <Route path="/verify-email" element={<VerifyEmailPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
    </Routes>
  )
}
