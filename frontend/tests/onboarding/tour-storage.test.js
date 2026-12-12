// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from 'vitest'
import {
  AUTO_START_KEY, TOURS_KEY, isAutoStartEnabled, isTourSeen, isWelcomeSeen, markTourSeen, markWelcomeSeen,
  resetTours, setAutoStartEnabled,
} from '../../src/features/onboarding/tour-storage'

beforeEach(() => localStorage.clear())

describe('tour storage', () => {
  it('remembers a finished tour per id and version', () => {
    expect(isTourSeen('prompts', 1)).toBe(false)
    markTourSeen('prompts', 1)
    expect(isTourSeen('prompts', 1)).toBe(true)
    expect(isTourSeen('datasets', 1)).toBe(false)
    expect(JSON.parse(localStorage.getItem(TOURS_KEY))).toEqual({ prompts: 1 })
  })

  it('shows a tour again after its version is bumped', () => {
    markTourSeen('prompts', 1)
    expect(isTourSeen('prompts', 2)).toBe(false)
    markTourSeen('prompts', 2)
    expect(isTourSeen('prompts', 2)).toBe(true)
    expect(isTourSeen('prompts', 1)).toBe(true)
  })

  it('ignores corrupt stored data', () => {
    localStorage.setItem(TOURS_KEY, '{not json')
    expect(isTourSeen('prompts', 1)).toBe(false)
    localStorage.setItem(TOURS_KEY, '["prompts"]')
    expect(isTourSeen('prompts', 1)).toBe(false)
    localStorage.setItem(TOURS_KEY, '{"prompts":"1"}')
    expect(isTourSeen('prompts', 1)).toBe(false)
  })

  it('tracks the welcome dialog and the auto-start preference', () => {
    expect(isWelcomeSeen()).toBe(false)
    expect(isAutoStartEnabled()).toBe(true)
    markWelcomeSeen()
    setAutoStartEnabled(false)
    expect(isWelcomeSeen()).toBe(true)
    expect(isAutoStartEnabled()).toBe(false)
  })

  it('reset forgets finished tours and turns auto-start back on', () => {
    markTourSeen('prompts', 1)
    markWelcomeSeen()
    setAutoStartEnabled(false)
    resetTours()
    expect(isTourSeen('prompts', 1)).toBe(false)
    expect(localStorage.getItem(AUTO_START_KEY)).toBe('on')
    expect(isWelcomeSeen()).toBe(true)
  })

  it('stores only ids, versions and flags', () => {
    markTourSeen('ai-config', 3)
    markWelcomeSeen()
    expect(Object.keys(localStorage).sort()).toEqual(['tql.onboarding.tours', 'tql.onboarding.welcome'])
    expect(localStorage.getItem(TOURS_KEY)).toBe('{"ai-config":3}')
  })
})
