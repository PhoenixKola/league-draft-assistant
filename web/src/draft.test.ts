import { describe, expect, it } from 'vitest'
import { arrange, changeSide, clear, emptyDraft, fromLive, isFull, nextGame, NO_BAN, payload, phaseName, place, revive, setSlotRole, step, swap, taken, TOURNAMENT, type Champs, type Draft } from './draft'
import { ROLES, type Champion, type Role } from './types'

const make = (key: number, ...roles: Role[]) => [key, { key, name: `C${key}`, roles } as Champion] as const
const champs: Champs = new Map([make(1, 'top'), make(2, 'jungle'), make(3, 'mid'), make(4, 'adc'), make(5, 'support'), make(6, 'mid', 'top'),
  ...Array.from({ length: 40 }, (_, i) => make(100 + i, ROLES[i % 5]))])
const put = (d: Draft, ...keys: number[]) => keys.reduce((s, k) => place(s, k, champs)!, d)

describe('solo queue', () => {
  it('drops champions into their natural role', () => {
    const d = put(emptyDraft(), 4, 1)
    expect(d.red[3]?.champion).toBe(4)
    expect(d.red[0]?.champion).toBe(1)
  })
  it('moves a flex pick when a specialist needs its role', () => {
    let d = put(emptyDraft(), 6)
    expect(d.red[2]?.champion).toBe(6)
    d = put(d, 3)
    expect(d.red[2]?.champion).toBe(3)
    expect(d.red[0]?.champion).toBe(6)
  })
  it('keeps your own slot free for you', () => {
    const d = place(emptyDraft(), 6, champs, { side: 'blue', kind: 'pick', index: null })!
    expect(d.blue[2]).toBeNull()
    expect(d.blue[0]?.champion).toBe(6)
  })
  it('honours a slot chosen by hand', () => {
    const d = place(emptyDraft(), 1, champs, { side: 'blue', kind: 'pick', index: 4 })!
    expect(d.blue[4]).toMatchObject({ champion: 1, role: 'support', pinned: true })
    expect(arrange(d.blue, champs)[4]?.champion).toBe(1)
  })
  it('records bans for both teams separately', () => {
    let d = place(emptyDraft(), 1, champs, { side: 'blue', kind: 'ban', index: null })!
    d = place(d, 2, champs, { side: 'red', kind: 'ban', index: null })!
    expect(d.bans.blue[0]).toBe(1)
    expect(d.bans.red[0]).toBe(2)
  })
  it('refuses a champion that is already used', () => {
    expect(place(put(emptyDraft(), 1), 1, champs)).toBeNull()
  })
  it('refuses a sixth pick', () => {
    const d = put(emptyDraft(), 1, 2, 3, 4, 5)
    expect(place(d, 100, champs, { side: 'red', kind: 'pick', index: null })).toBeNull()
  })
  it('swaps two roles and updates them', () => {
    const d = swap(put(emptyDraft(), 1, 3), 'red', 0, 2)
    expect(d.red[0]).toMatchObject({ champion: 3, role: 'top' })
    expect(d.red[2]).toMatchObject({ champion: 1, role: 'mid' })
  })
  it('mirrors the board when you change side', () => {
    const d = changeSide(put(emptyDraft(), 1), 'red')
    expect(d.blue[0]?.champion).toBe(1)
    expect(d.red.every((s) => s === null)).toBe(true)
  })
})

describe('tournament', () => {
  const full = () => put(emptyDraft('tournament'), ...Array.from({ length: 20 }, (_, i) => 100 + i))
  it('follows the full 20-step order and finishes', () => {
    let d = emptyDraft('tournament')
    TOURNAMENT.forEach(([side, kind], i) => {
      expect(step(d)).toBe(i)
      expect(d.target).toMatchObject({ side, kind })
      d = place(d, 100 + i, champs)!
    })
    expect(step(d)).toBe(20)
    expect(isFull(d)).toBe(true)
    expect(place(d, 1, champs)).toBeNull()
  })
  it('names every phase', () => {
    expect([0, 5, 6, 11, 12, 15, 16, 19, 20].map(phaseName)).toEqual(
      ['First bans', 'First bans', 'First picks', 'First picks', 'Second bans', 'Second bans', 'Final picks', 'Final picks', 'Draft complete'])
  })
  it('ignores a manual target and uses the team on the clock', () => {
    const d = place(emptyDraft('tournament'), 1, champs, { side: 'red', kind: 'pick', index: 3 })!
    expect(d.bans.blue[0]).toBe(1)
  })
  it('allows skipping a ban but not a pick', () => {
    let d = place(emptyDraft('tournament'), NO_BAN, champs)!
    expect(step(d)).toBe(1)
    d = put(d, 1, 2, 3, 4, 5)
    expect(place(d, NO_BAN, champs)).toBeNull()
  })
  it('returns to the gap after clearing a slot', () => {
    expect(step(clear(full(), 'blue', 'pick', 0))).toBe(6)
  })
  it('locks used champions for the rest of a Fearless series and swaps sides', () => {
    const d = nextGame(full())
    expect(d.side).toBe('red')
    expect(taken(d).size).toBe(10)
    expect(place(d, 106, champs)).toBeNull()
    expect(place(d, 100, champs)).not.toBeNull()
  })
  it('asks for suggestions for whoever is on the clock', () => {
    expect(payload(put(emptyDraft('tournament'), 1)).acting).toBe('red')
  })
  it('gives a role to only one pick', () => {
    let d = setSlotRole(full(), 'blue', 0, 'mid')
    d = setSlotRole(d, 'blue', 1, 'mid')
    expect(d.blue.filter((s) => s?.role === 'mid')).toHaveLength(1)
  })
})

describe('saved and live drafts', () => {
  it('survives a round trip and rejects junk', () => {
    const d = put(emptyDraft('tournament'), 1, 2, 3)
    expect(revive(JSON.parse(JSON.stringify(d)))).toEqual(d)
    for (const junk of [null, 5, {}, { blue: [1] }, { ...d, bans: null }]) expect(revive(junk)).toBeNull()
  })
  it('maps a live session, including hovers', () => {
    const slot = (champion: number | null, hover: number | null, role: Role | null, me = false) => ({ champion, hover, role, me, locked: !!champion, acting: null })
    const d = fromLive(emptyDraft(), {
      side: 'red', role: 'mid', turn: 'pick', phase: 'BAN_PICK', timeLeft: 20,
      blue: [slot(1, null, null), null, null, null, null], red: [null, null, slot(null, 3, 'mid', true), null, null],
      bans: { blue: [4, null, null, null, null], red: [null, null, null, null, null] },
    })
    expect(d.side).toBe('red')
    expect(d.red[2]).toMatchObject({ champion: 3, role: 'mid' })
    expect(d.blue[0]).toMatchObject({ champion: 1, role: null })
    expect(taken(d)).toEqual(new Set([1, 3, 4]))
  })
})
