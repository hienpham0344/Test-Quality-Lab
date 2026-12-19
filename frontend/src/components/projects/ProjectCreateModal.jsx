import { ArrowLeft, Plus, X } from 'lucide-react'
import { useRef, useState } from 'react'
import { Modal } from '../common/Modal'

export function ProjectCreateModal({ duplicate, onClose, onCreate, isCreating, error }) {
  const [name, setName] = useState(() => duplicate
    ? Array.from(duplicate.name).slice(0, 113).join('').trimEnd() + ' (copy)' : '')
  const [description, setDescription] = useState(duplicate?.description ?? '')
  const [touched, setTouched] = useState(false)
  const [editedFields, setEditedFields] = useState({})
  const nameInputRef = useRef(null)

  const trimmedName = name.trim()
  const trimmedDescription = description.trim()
  const nameLength = Array.from(trimmedName).length
  const descriptionLength = Array.from(trimmedDescription).length
  const clientNameError = !trimmedName
    ? 'Project name is required (1 to 120 characters).'
    : nameLength > 120
      ? 'Project name cannot exceed 120 characters.'
      : null
  const clientDescriptionError = descriptionLength > 2000
    ? 'Description cannot exceed 2000 characters.'
    : null
  const nameError = (!editedFields.name && error?.fields?.name) || (touched && clientNameError)
  const descriptionError = (!editedFields.description && error?.fields?.description) || clientDescriptionError
  const isValid = !clientNameError && !clientDescriptionError

  function handleSubmit(event) {
    event.preventDefault()
    setTouched(true)
    if (!isValid || isCreating) return
    setEditedFields({})
    void onCreate({ name: trimmedName, description: trimmedDescription })
  }

  return (
    <Modal labelledBy="modal-title" onClose={onClose} dismissible={!isCreating}
      initialFocusRef={nameInputRef} className="max-w-lg border-carbon-700 bg-carbon-850">
      <div className="space-y-5 p-5">
        <div className="flex items-center justify-between border-b border-carbon-700 pb-3">
          <h2 id="modal-title" className="text-lg font-semibold tracking-tight text-zinc-100">
            {duplicate ? 'Duplicate project' : 'Create new project'}
          </h2>
          <button
            type="button"
            onClick={onClose}
            disabled={isCreating}
            className="inline-flex min-h-8 min-w-8 items-center justify-center rounded-md text-zinc-400 hover:bg-carbon-800 hover:text-zinc-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7]"
            aria-label="Close dialog"
          >
            <X size={16} aria-hidden="true" className="shrink-0" />
          </button>
        </div>

        {duplicate && <p className="text-sm text-zinc-300">Copy the project name and description into a new project.</p>}
        {error?.message && (
          <p role="alert" className="rounded-lg border border-red-800 bg-red-950/60 p-3 text-sm text-red-200">
            {error.message}
          </p>
        )}

        <form noValidate onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <label htmlFor="project-create-name" className="text-sm font-medium text-zinc-200">
                Project name <span className="text-red-400">*</span>
              </label>
              <span id="project-name-count" className="font-mono text-xs tabular-nums text-zinc-400">
                {nameLength} / 120
              </span>
            </div>
            <input
              ref={nameInputRef}
              id="project-create-name"
              name="name"
              type="text"
              required
              readOnly={isCreating}
              aria-invalid={Boolean(nameError)}
              aria-describedby={nameError ? 'project-name-count project-name-error' : 'project-name-count'}
              placeholder="e.g. LLM Python Test Evaluator"
              value={name}
              onChange={(e) => {
                setName(e.target.value)
                setTouched(true)
                setEditedFields((fields) => ({ ...fields, name: true }))
              }}
              className="w-full rounded-lg border border-carbon-600 bg-carbon-900 px-3 py-2 text-sm text-zinc-100 placeholder-zinc-500 focus:border-zinc-300 focus:outline-none"
            />
            {nameError && (
              <p id="project-name-error" role="alert" className="text-xs text-red-300">{nameError}</p>
            )}
          </div>

          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <label htmlFor="project-create-description" className="text-sm font-medium text-zinc-200">
                Description <span className="text-xs text-zinc-400">(optional)</span>
              </label>
              <span className="font-mono text-xs tabular-nums text-zinc-400">
                {descriptionLength} / 2000
              </span>
            </div>
            <textarea
              id="project-create-description"
              name="description"
              rows={3}
              readOnly={isCreating}
              aria-invalid={Boolean(descriptionError)}
              aria-describedby={descriptionError ? 'project-description-error' : undefined}
              placeholder="Scope, target modules, or evaluation criteria..."
              value={description}
              onChange={(e) => {
                setDescription(e.target.value)
                setEditedFields((fields) => ({ ...fields, description: true }))
              }}
              className="w-full rounded-lg border border-carbon-600 bg-carbon-900 px-3 py-2 text-sm text-zinc-100 placeholder-zinc-500 focus:border-zinc-300 focus:outline-none"
            />
            {descriptionError && (
              <p id="project-description-error" role="alert" className="text-xs text-red-300">{descriptionError}</p>
            )}
          </div>

          <div className="flex items-center justify-end gap-2.5 border-t border-carbon-700 pt-4">
            <button
              type="button"
              onClick={onClose}
              disabled={isCreating}
              className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-carbon-600 bg-carbon-900 px-4 text-sm font-medium text-zinc-200 hover:bg-carbon-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7] disabled:opacity-50"
            >
              <ArrowLeft size={16} aria-hidden="true" className="shrink-0" />
              Cancel
            </button>
            <button
              type="submit"
              disabled={!isValid || isCreating}
              className="inline-flex min-h-10 items-center gap-2 rounded-lg bg-zinc-100 px-4 text-sm font-medium text-zinc-950 hover:bg-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#e4e4e7] disabled:opacity-50"
            >
              <Plus size={16} aria-hidden="true" className="shrink-0" />
              {isCreating ? 'Creating…' : duplicate ? 'Create copy' : 'Create project'}
            </button>
          </div>
        </form>
      </div>
    </Modal>
  )
}

export default ProjectCreateModal
