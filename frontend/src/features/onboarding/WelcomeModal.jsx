import { createPortal } from 'react-dom'
import { Compass } from 'lucide-react'
import { Modal } from '../../components/common/Modal'

/** Shown once on the first sign-in in this browser. */
export function WelcomeModal({ onTakeTour, onSkip }) {
  return createPortal(
    <Modal labelledBy="welcome-title" describedBy="welcome-body" onClose={onSkip} className="max-w-md p-5">
      <div className="space-y-4">
        <span aria-hidden="true" className="grid size-11 place-items-center rounded-lg bg-carbon-800 text-zinc-300">
          <Compass size={22} />
        </span>
        <h2 id="welcome-title" className="text-xl font-semibold text-zinc-100">Welcome to LLM Test Quality Lab</h2>
        <div id="welcome-body" className="space-y-2 text-sm leading-6 text-zinc-300">
          <p>Create a project, add Python source and compare generated tests across prompt strategies.</p>
          <p>Explore the controls on each page. Replay the tour any time with the <strong className="text-zinc-100">Guide</strong> button at the top of the page.</p>
        </div>
        <div className="flex flex-wrap justify-end gap-2 pt-2">
          <button type="button" onClick={onSkip}
            className="inline-flex min-h-11 items-center rounded-lg border border-carbon-600 px-4 text-sm font-medium text-zinc-200 hover:bg-carbon-800 focus-visible:outline-2 focus-visible:outline-[#e4e4e7]">
            Skip for now
          </button>
          <button type="button" data-initial-focus="" onClick={onTakeTour}
            className="inline-flex min-h-11 items-center rounded-lg bg-zinc-100 px-4 text-sm font-medium text-zinc-950 hover:bg-white focus-visible:outline-2 focus-visible:outline-[#e4e4e7]">
            Take the tour
          </button>
        </div>
      </div>
    </Modal>,
    document.body,
  )
}
