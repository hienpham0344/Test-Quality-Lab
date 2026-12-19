import { beforeEach } from 'vitest'

// React's act() needs the DOM test environment to opt in to update checks.
if (globalThis.document) globalThis.IS_REACT_ACT_ENVIRONMENT = true

// jsdom exposes the element but does not implement modal lifecycle methods.
const dialog = globalThis.HTMLDialogElement?.prototype
if (dialog) {
  dialog.showModal ??= function () { this.open = true }
  dialog.close ??= function () { this.open = false }
}

// Onboarding (welcome dialog and first-visit tours) is switched off for page tests so they stay focused.
// tests/onboarding clears these flags to test it.
beforeEach(() => {
  try {
    globalThis.localStorage?.setItem('tql.onboarding.welcome', 'seen')
    globalThis.localStorage?.setItem('tql.onboarding.autostart', 'off')
  } catch {
    // Environments without storage have no onboarding to switch off.
  }
})
