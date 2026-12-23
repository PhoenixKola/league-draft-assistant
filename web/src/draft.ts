import { ROLES, type Champion, type Kind, type LiveSession, type Mode, type Role, type Side } from './types'

export interface Slot { champion: number; role: Role | null; pinned?: boolean }
export interface Target { side: Side; kind: Kind; index: number | null }
export interface Draft {
  mode: Mode; side: Side; role: Role; intent: string
  blue: (Slot | null)[]; red: (Slot | null)[]
  bans: Record<Side, (number | null)[]>
  target: Target
  series: number[][]
}
export type Champs = Map<number, Champion>

/** A ban turn that was deliberately skipped. */
export const NO_BAN = 0

export const TOURNAMENT: [Side, Kind][] = [
  ['blue', 'ban'], ['red', 'ban'], ['blue', 'ban'], ['red', 'ban'], ['blue', 'ban'], ['red', 'ban'],
  ['blue', 'pick'], ['red', 'pick'], ['red', 'pick'], ['blue', 'pick'], ['blue', 'pick'], ['red', 'pick'],
  ['red', 'ban'], ['blue', 'ban'], ['red', 'ban'], ['blue', 'ban'],
  ['red', 'pick'], ['blue', 'pick'], ['blue', 'pick'], ['red', 'pick'],
]

export const other = (s: Side): Side => (s === 'blue' ? 'red' : 'blue')
const five = <T,>(): (T | null)[] => [null, null, null, null, null]

export function emptyDraft(mode: Mode = 'soloq', side: Side = 'blue', role: Role = 'mid', intent = 'balanced', series: number[][] = []): Draft {
  return {
    mode, side, role, intent, blue: five(), red: five(), bans: { blue: five(), red: five() }, series,
    target: mode === 'tournament' ? { side: 'blue', kind: 'ban', index: 0 } : { side: other(side), kind: 'pick', index: null },
  }
}

/** Position in the tournament order: the first step not filled yet. */
export function step(d: Draft): number {
  const seen = { blue: { pick: 0, ban: 0 }, red: { pick: 0, ban: 0 } }
  for (let i = 0; i < TOURNAMENT.length; i++) {
    const [side, kind] = TOURNAMENT[i]
    const n = seen[side][kind]++
    if ((kind === 'pick' ? d[side][n] : d.bans[side][n]) === null) return i
  }
  return TOURNAMENT.length
}

export function stepTarget(index: number): Target | null {
  const current = TOURNAMENT[index]
  if (!current) return null
  const [side, kind] = current
  return { side, kind, index: TOURNAMENT.slice(0, index).filter(([s, k]) => s === side && k === kind).length }
}

export const phaseName = (i: number) => (i < 6 ? 'First bans' : i < 12 ? 'First picks' : i < 16 ? 'Second bans' : i < 20 ? 'Final picks' : 'Draft complete')

export function taken(d: Draft): Set<number> {
  const all = [...d.blue, ...d.red].flatMap((s) => (s ? [s.champion] : []))
  return new Set([...all, ...d.bans.blue, ...d.bans.red, ...(d.mode === 'tournament' ? d.series.flat() : [])].filter((c): c is number => !!c))
}

export const isFull = (d: Draft) => d.blue.every(Boolean) && d.red.every(Boolean)
export const isEmpty = (d: Draft) => ![...d.blue, ...d.red, ...d.bans.blue, ...d.bans.red].some((x) => x !== null)

const fit = (c: Champion | undefined, role: Role) => {
  const i = c ? c.roles.indexOf(role) : -1
  return i < 0 ? 8 : i * i + i * 0.5
}

/** Best arrangement of unpinned champions across the open role slots. */
export function arrange(team: (Slot | null)[], champs: Champs, reserved: Role | null = null): (Slot | null)[] {
  const out = team.map((s) => (s?.pinned ? s : null))
  const loose = team.filter((s): s is Slot => !!s && !s.pinned)
  const open = out.flatMap((s, i) => (s ? [] : [i]))
  let best: number[] = []
  let bestCost = Infinity
  const walk = (n: number, used: number[], cost: number) => {
    if (cost >= bestCost) return
    if (n === loose.length) { best = used; bestCost = cost; return }
    for (const i of open) {
      if (used.includes(i)) continue
      walk(n + 1, [...used, i], cost + fit(champs.get(loose[n].champion), ROLES[i]) + (ROLES[i] === reserved ? 20 : 0))
    }
  }
  walk(0, [], 0)
  loose.forEach((s, n) => { out[best[n]] = { ...s, role: ROLES[best[n]] } })
  return out
}

function nextTarget(d: Draft, from: Target): Target {
  if (d.mode === 'tournament') return stepTarget(step(d)) ?? from
  const room = (side: Side, kind: Kind) => (kind === 'pick' ? d[side] : d.bans[side]).includes(null)
  if (room(from.side, from.kind)) return { ...from, index: null }
  const flipped = other(from.side)
  if (room(flipped, from.kind)) return { side: flipped, kind: from.kind, index: null }
  return { side: other(d.side), kind: 'pick', index: null }
}

/** Put a champion into the target. Returns null when the move is not allowed. */
export function place(d: Draft, champion: number, champs: Champs, target: Target = d.target): Draft | null {
  if (d.mode === 'tournament') {
    const now = stepTarget(step(d))
    if (!now) return null
    target = now
  }
  if (champion === NO_BAN ? target.kind !== 'ban' || d.mode !== 'tournament' : taken(d).has(champion)) return null
  const { side, kind } = target
  const next: Draft = { ...d, bans: { ...d.bans } }
  if (kind === 'ban') {
    const index = target.index ?? d.bans[side].indexOf(null)
    if (index < 0) return null
    next.bans[side] = d.bans[side].map((b, i) => (i === index ? champion : b))
  } else if (d.mode === 'tournament' || target.index !== null) {
    const index = target.index!
    const role = d.mode === 'soloq' ? ROLES[index] : null
    next[side] = d[side].map((s, i) => (i === index ? { champion, role, pinned: d.mode === 'soloq' } : s))
  } else {
    const index = d[side].indexOf(null)
    if (index < 0) return null
    const team = d[side].map((s, i) => (i === index ? { champion, role: null } : s))
    next[side] = arrange(team, champs, side === d.side ? d.role : null)
  }
  next.target = nextTarget(next, target)
  return next
}

export function clear(d: Draft, side: Side, kind: Kind, index: number): Draft {
  const next: Draft = { ...d, bans: { ...d.bans } }
  if (kind === 'ban') next.bans[side] = d.bans[side].map((b, i) => (i === index ? null : b))
  else next[side] = d[side].map((s, i) => (i === index ? null : s))
  next.target = d.mode === 'tournament' ? stepTarget(step(next))! : { side, kind, index: null }
  return next
}

/** Solo queue: trade two role slots on the same team. Both stay where the user put them. */
export function swap(d: Draft, side: Side, a: number, b: number): Draft {
  const team = [...d[side]]
  const pin = (s: Slot | null, i: number): Slot | null => (s ? { ...s, role: d.mode === 'soloq' ? ROLES[i] : s.role, pinned: true } : null)
  ;[team[a], team[b]] = [pin(team[b], a), pin(team[a], b)]
  return { ...d, [side]: team }
}

export function setSlotRole(d: Draft, side: Side, index: number, role: Role): Draft {
  return { ...d, [side]: d[side].map((s, i) => (s && i === index ? { ...s, role } : s && s.role === role ? { ...s, role: null } : s)) }
}

export function changeSide(d: Draft, side: Side): Draft {
  if (side === d.side) return d
  if (d.mode === 'tournament') return { ...d, side }
  return { ...d, side, blue: d.red, red: d.blue, bans: { blue: d.bans.red, red: d.bans.blue }, target: { ...d.target, side: other(d.target.side) } }
}

export function nextGame(d: Draft): Draft {
  const used = [...d.blue, ...d.red].flatMap((s) => (s ? [s.champion] : []))
  return emptyDraft('tournament', other(d.side), d.role, d.intent, [...d.series, used])
}

export function fromLive(d: Draft, live: LiveSession): Draft {
  const team = (slots: LiveSession['blue']) => slots.map((s, i): Slot | null => {
    const champion = s?.champion ?? s?.hover
    return champion ? { champion, role: s!.role ?? null, pinned: !!s!.role || undefined, ...(s!.role ? { role: ROLES[i] } : {}) } : null
  })
  return {
    ...d, mode: 'soloq', side: live.side, role: live.role ?? d.role, blue: team(live.blue), red: team(live.red),
    bans: live.bans, target: { side: live.side, kind: live.turn === 'ban' ? 'ban' : 'pick', index: null },
  }
}

export function payload(d: Draft) {
  const acting = d.mode === 'tournament' ? (stepTarget(step(d))?.side ?? d.side) : d.side
  const team = (t: (Slot | null)[]) => t.map((s) => s && { champion: s.champion, role: s.role })
  return {
    mode: d.mode, side: d.side, role: d.role, intent: d.intent, blue: team(d.blue), red: team(d.red),
    bans: d.bans, unavailable: d.mode === 'tournament' ? d.series.flat() : [], acting,
  }
}

const isSlots = (x: unknown): x is (Slot | null)[] => Array.isArray(x) && x.length === 5 && x.every((s) => s === null || typeof s?.champion === 'number')
const isBans = (x: unknown) => Array.isArray(x) && x.length === 5 && x.every((b) => b === null || typeof b === 'number')

/** Restore a saved draft, ignoring anything malformed. */
export function revive(raw: unknown): Draft | null {
  const r = raw as Partial<Draft> | null
  if (!r || typeof r !== 'object' || !isSlots(r.blue) || !isSlots(r.red) || !isBans(r.bans?.blue) || !isBans(r.bans?.red)) return null
  const mode: Mode = r.mode === 'tournament' ? 'tournament' : 'soloq'
  const base = emptyDraft(mode, r.side === 'red' ? 'red' : 'blue', ROLES.includes(r.role as Role) ? r.role : 'mid', r.intent ?? 'balanced', Array.isArray(r.series) ? r.series : [])
  const d: Draft = { ...base, blue: r.blue, red: r.red, bans: r.bans! }
  return { ...d, target: mode === 'tournament' ? (stepTarget(step(d)) ?? base.target) : base.target }
}
