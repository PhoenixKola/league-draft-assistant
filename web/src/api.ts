import type { Analysis, Backtest, Bootstrap, Build, ChampionDetail, DataStatus, Gear, Live, PersonalStat, Role, RunePage, Settings, TierRow } from './types'
import type { Draft } from './draft'

export interface SavedDraft extends Omit<Draft, 'target' | 'series'> {
  id: number; timestamp: string; patch: string; edge: number | null; result: 'win' | 'loss' | null; note: string
}
export type CoachEvent = { type: 'status' | 'note' | 'text'; text: string } | { type: 'done'; source: string }

export class ApiError extends Error {}

async function call<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, { method, signal, headers: body === undefined ? undefined : { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) })
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e
    throw new ApiError('The app engine is not responding. Restart the app if this continues.')
  }
  if (!res.ok) {
    const detail = await res.json().then((j) => j.detail, () => null)
    throw new ApiError(typeof detail === 'string' ? detail : 'That did not work. Try again.')
  }
  return res.json()
}

export const api = {
  bootstrap: () => call<Bootstrap>('GET', '/api/bootstrap'),
  analyze: (d: unknown, signal: AbortSignal) => call<Analysis>('POST', '/api/analyze', d, signal),
  session: (d: unknown) => call('PUT', '/api/session', d),
  settings: (s: Partial<Settings>) => call<Settings>('PATCH', '/api/settings', s),
  pool: (role: Role, champions: number[]) => call<Record<Role, number[]>>('PUT', `/api/pool/${role}`, { champions }),
  champion: (key: number, role?: Role, signal?: AbortSignal) => call<ChampionDetail>('GET', `/api/champion/${key}${role ? `?role=${role}` : ''}`, undefined, signal),
  tiers: () => call<Partial<Record<Role, TierRow[]>>>('GET', '/api/tiers'),
  gear: () => call<Gear>('GET', '/api/gear'),
  build: (d: unknown, signal?: AbortSignal) => call<Build>('POST', '/api/build', d, signal),
  sendRunes: (champion: number, p: RunePage) => call('POST', '/api/client/runes', { champion, primary: p.primary, sub: p.sub, perks: p.perks }),
  live: () => call<Live>('GET', '/api/live'),
  coachStatus: () => call<{ online: boolean; models: string[] }>('GET', '/api/coach'),
  drafts: () => call<SavedDraft[]>('GET', '/api/drafts'),
  saveDraft: (d: unknown) => call<SavedDraft>('POST', '/api/drafts', d),
  annotate: (id: number, c: { result?: 'win' | 'loss' | null; note?: string }) => call<SavedDraft>('PATCH', `/api/drafts/${id}`, c),
  deleteDraft: (id: number) => call('DELETE', `/api/drafts/${id}`),
  data: () => call<DataStatus>('GET', '/api/data'),
  setKey: (key: string) => call<DataStatus>('PUT', '/api/riot/key', { key }),
  checkKey: () => call<DataStatus>('POST', '/api/riot/check'),
  importMe: (riotId: string, region: string) => call<{ riotId: string; matches: number; personal: PersonalStat[] }>('POST', '/api/riot/import', { riotId, region }),
  collect: (regions: string[], tier: string) => call<DataStatus>('POST', '/api/collect', { regions, tier }),
  stopCollect: () => call<DataStatus>('DELETE', '/api/collect'),
  backtest: () => call<Backtest>('POST', '/api/data/backtest'),
}

export async function streamCoach(draft: unknown, signal: AbortSignal, onEvent: (e: CoachEvent) => void) {
  const res = await fetch('/api/coach', { method: 'POST', signal, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(draft) })
  if (!res.ok || !res.body) throw new ApiError('The coach is not available right now.')
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += value
    const lines = buffer.split('\n')
    buffer = lines.pop()!
    for (const line of lines) if (line) onEvent(JSON.parse(line))
  }
}

export const img = (kind: 'icon' | 'loading' | 'splash', key: number) => `/img/${kind}/${key}`
