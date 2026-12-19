import { Braces, ChevronRight, ClipboardCheck, Cpu, Layers } from 'lucide-react'
import { APP_CONFIG } from '../../config'

const icons = [Braces, Layers, Cpu, ClipboardCheck]

export function ExperimentWorkflow({ horizontal = false }) {
  return (
    <ol aria-label="Verification pipeline"
      className={'login-workflow grid ' + (horizontal ? 'gap-x-6 lg:grid-cols-4' : '')}>
      {APP_CONFIG.pipelineStages.map(({ title, detail }, index) => {
        const Icon = icons[index]
        const last = index === APP_CONFIG.pipelineStages.length - 1
        return (
          <li key={title} className={'relative flex gap-4 ' + (horizontal ? 'lg:flex-col lg:gap-3' : '')}>
            <div className={'flex shrink-0 flex-col items-center ' + (horizontal ? 'lg:items-start' : '')}>
              <span className="grid size-10 place-items-center rounded-md border border-carbon-600 bg-carbon-800 text-emerald-300">
                <Icon size={20} aria-hidden="true" />
              </span>
              {!last && (
                <>
                  <span aria-hidden="true" className={'my-1 grow border-l border-dashed border-carbon-600 ' + (horizontal ? 'lg:hidden' : '')} />
                  {horizontal && (
                    <span aria-hidden="true" className="absolute top-5 -right-3 left-14 hidden border-t border-dashed border-carbon-600 lg:block">
                      <ChevronRight size={14} className="absolute -top-[7.5px] -right-1 text-zinc-400" />
                    </span>
                  )}
                </>
              )}
            </div>
            <div className={last ? '' : horizontal ? 'pb-5 lg:pb-0' : 'pb-5'}>
              <h3 className="text-sm font-semibold leading-5 text-zinc-100">
                <span className="font-mono text-xs font-normal text-zinc-400 tabular-nums">{index + 1}.</span>{' '}
                {title}
              </h3>
              <p className="mt-1 text-sm leading-5 text-zinc-400">{detail}</p>
            </div>
          </li>
        )
      })}
    </ol>
  )
}
