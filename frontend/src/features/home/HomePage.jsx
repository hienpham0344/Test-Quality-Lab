import { FileChartColumn, Fingerprint, ShieldCheck, SquareTerminal } from 'lucide-react'
import { Card } from '../../components/common'
import HeroBanner from '../../components/home/HeroBanner'
import { ExperimentWorkflow } from '../../components/login/ExperimentWorkflow'
import { APP_CONFIG } from '../../config'
import { useApiHealth } from '../../hooks'

const specIcons = [Fingerprint, SquareTerminal, ShieldCheck, FileChartColumn]

export function HomePage() {
  const { statusText } = useApiHealth()

  return (
    <div className="mx-auto max-w-6xl space-y-9 px-5 pb-12 sm:px-8">
      <HeroBanner apiStatus={statusText} />
      <section aria-labelledby="pipeline-heading">
        <h2 id="pipeline-heading" className="mb-4 text-lg font-semibold tracking-tight">Verification pipeline</h2>
        <Card>
          <ExperimentWorkflow horizontal />
        </Card>
      </section>
      <section aria-labelledby="workbench-heading">
        <h2 id="workbench-heading" className="mb-4 text-lg font-semibold tracking-tight">Workbench capabilities</h2>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {APP_CONFIG.workbenchSpecs.map(({ title, term, detail }, index) => {
            const Icon = specIcons[index]
            return (
              <Card key={title} compact>
                <Icon className="mb-3 text-zinc-300" size={19} aria-hidden="true" />
                <h3 className="text-sm font-semibold">{title}</h3>
                <p className="mt-1.5 text-sm leading-5 text-zinc-400">
                  {term && <code className="font-mono text-xs text-zinc-300">{term} </code>}{detail}
                </p>
              </Card>
            )
          })}
        </div>
      </section>
    </div>
  )
}

export default HomePage
