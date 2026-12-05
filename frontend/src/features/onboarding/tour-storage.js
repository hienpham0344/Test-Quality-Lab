// Onboarding state lives in localStorage only. It holds tour ids, version numbers and flags:
// never user data, tokens or secrets.
export const TOURS_KEY = 'tql.onboarding.tours'
export const WELCOME_KEY = 'tql.onboarding.welcome'
export const AUTO_START_KEY = 'tql.onboarding.autostart'

function storage() {
  try {
    return globalThis.localStorage ?? null
  } catch {
    return null
  }
}

function readSeen() {
  try {
    const value = JSON.parse(storage()?.getItem(TOURS_KEY) ?? '{}')
    return value && typeof value === 'object' && !Array.isArray(value) ? value : {}
  } catch {
    return {}
  }
}

function write(key, value) {
  try {
    storage()?.setItem(key, value)
  } catch {
    // Private mode or a full quota: onboarding simply shows again next time.
  }
}

/** True when this tour was finished or dismissed at this version (or a newer one). */
export function isTourSeen(id, version) {
  const seen = readSeen()[id]
  return Number.isInteger(seen) && seen >= version
}

export function markTourSeen(id, version) {
  write(TOURS_KEY, JSON.stringify({ ...readSeen(), [id]: version }))
}

export function isWelcomeSeen() {
  return storage()?.getItem(WELCOME_KEY) === 'seen'
}

export function markWelcomeSeen() {
  write(WELCOME_KEY, 'seen')
}

/** Auto-start is on unless the user chose "Skip for now" in the welcome dialog. */
export function isAutoStartEnabled() {
  return storage()?.getItem(AUTO_START_KEY) !== 'off'
}

export function setAutoStartEnabled(enabled) {
  write(AUTO_START_KEY, enabled ? 'on' : 'off')
}

/** Forget every finished tour and turn auto-start back on. The welcome dialog stays dismissed. */
export function resetTours() {
  try {
    storage()?.removeItem(TOURS_KEY)
  } catch {
    // ignore
  }
  setAutoStartEnabled(true)
}
