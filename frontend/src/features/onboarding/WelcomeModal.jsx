import { createPortal } from 'react-dom'
import { Compass } from 'lucide-react'
import { Modal } from '../../components/common/Modal'

/** Shown once on the first sign-in in this browser. */
export function WelcomeModal({ onTakeTour, onSkip }) {
  return createPortal(
    <Modal labelledBy="welcome-title" describedBy="welcome-body" onClose={onSkip} className="max-w-md border-indigo-800/70 p-6">
      <div className="space-y-4">
        <span aria-hidden="true" className="grid size-11 place-items-center rounded-xl bg-indigo-950 text-indigo-300">
          <Compass size={22} />
        </span>
        <h2 id="welcome-title" className="text-xl font-semibold text-white">Welcome to Test Quality Lab</h2>
        <div id="welcome-body" className="space-y-2 text-sm leading-6 text-slate-300">
          <p>This app asks AI models to write pytest tests for your Python code using five prompt strategies (L1–L5), and helps you compare how good those tests are.</p>
          <p>A short guided tour shows the important controls on each page. It takes about a minute, and you can replay it any time with the <strong className="text-white">Guide</strong> button at the top of the page.</p>
        </div>
        <div className="flex flex-wrap justify-end gap-2 pt-2">
          <button type="button" onClick={onSkip}
            className="inline-flex min-h-11 items-center rounded-lg border border-slate-600 px-4 text-sm font-medium text-slate-200 hover:bg-slate-800 focus-visible:outline-2 focus-visible:outline-indigo-300">
            Skip for now
          </button>
          <button type="button" data-initial-focus="" onClick={onTakeTour}
            className="inline-flex min-h-11 items-center rounded-lg bg-indigo-600 px-4 text-sm font-medium text-white hover:bg-indigo-500 focus-visible:outline-2 focus-visible:outline-indigo-300">
            Take the tour
          </button>
        </div>
      </div>
    </Modal>,
    document.body,
  )
}
