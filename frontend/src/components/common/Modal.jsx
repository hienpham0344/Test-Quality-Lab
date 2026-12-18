import { useLayoutEffect, useRef } from 'react'

const focusableSelector = 'button, input:not([type=hidden]), select, textarea, a[href], summary, [tabindex], [contenteditable=true]'

export function Modal({ children, className = '', labelledBy, describedBy, onClose, dismissible = true, initialFocusRef }) {
  const dialogRef = useRef(null)

  useLayoutEffect(() => {
    const dialog = dialogRef.current
    const opener = document.activeElement
    const parentDialog = opener?.closest('dialog')
    dialog.showModal()
    const initialFocus = initialFocusRef?.current ?? dialog.querySelector('[data-initial-focus]')
    initialFocus?.focus()
    return () => {
      if (dialog.open) dialog.close()
      if (opener?.isConnected) opener.focus()
      else if (parentDialog?.open) parentDialog.querySelector('[data-initial-focus]')?.focus()
    }
  }, [initialFocusRef])

  function handleTab(event) {
    if (event.key !== 'Tab' || event.defaultPrevented || !dialogRef.current.open) return
    const dialog = dialogRef.current
    const controls = [...dialog.querySelectorAll(focusableSelector)].filter((control) =>
      control.tabIndex >= 0 && !control.matches(':disabled') && !control.closest('[hidden], [inert]') &&
      (control.getClientRects().length > 0 || dialog.getClientRects().length === 0))
    if (!controls.length) return
    const first = controls[0]
    const last = controls.at(-1)
    const active = document.activeElement
    if (event.shiftKey ? active === first : active === last) {
      event.preventDefault()
      const target = event.shiftKey ? last : first
      target.focus()
    }
  }

  return (
    <dialog ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby={labelledBy} aria-describedby={describedBy}
      onCancel={(event) => { event.preventDefault(); if (dismissible) onClose() }}
      onKeyDown={handleTab}
      className={`fixed inset-0 m-auto max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] overflow-y-auto rounded-lg border border-carbon-700 bg-carbon-850 text-zinc-100 shadow-2xl backdrop:bg-black/75 focus-visible:outline-[#e4e4e7] ${className}`}>
      {children}
    </dialog>
  )
}
