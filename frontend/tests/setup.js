// jsdom exposes the element but does not implement modal lifecycle methods.
const dialog = globalThis.HTMLDialogElement?.prototype
if (dialog) {
  dialog.showModal ??= function () { this.open = true }
  dialog.close ??= function () { this.open = false }
}
