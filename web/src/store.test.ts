import { beforeEach, expect, it, vi } from 'vitest'
import { api } from './api'
import { savePool, saveSettings, useApp } from './store'
import type { Role, Settings } from './types'

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms))
const none = (): Record<Role, number[]> => ({ top: [], jungle: [], mid: [], adc: [], support: [] })

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(api, 'analyze').mockRejectedValue(Object.assign(new Error(), { name: 'AbortError' }))
  useApp.setState({ pool: none(), settings: { sound: true, motion: 'full' } as Settings, toasts: [] })
})

it('keeps every champion when replies are slower than clicks', async () => {
  let server = none()
  let delay = 40
  vi.spyOn(api, 'pool').mockImplementation(async (role, keys) => { await pause((delay -= 10)); server = { ...server, [role]: keys }; return server })
  const saves = []
  for (const k of [1, 2, 3]) {
    saves.push(savePool('mid', [...useApp.getState().pool.mid, k]))
    await pause(5)
    expect(useApp.getState().pool.mid).toContain(k)
  }
  await Promise.all(saves)
  expect(useApp.getState().pool.mid).toEqual([1, 2, 3])
  expect(server.mid).toEqual([1, 2, 3])
})

it('goes back to the saved value and says so when saving fails', async () => {
  vi.spyOn(api, 'settings').mockRejectedValue(new Error('down'))
  vi.spyOn(api, 'bootstrap').mockResolvedValue({ settings: { sound: true } } as never)
  await saveSettings({ sound: false })
  expect(useApp.getState().settings.sound).toBe(true)
  expect(useApp.getState().toasts).toHaveLength(1)
})
