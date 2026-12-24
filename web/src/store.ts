import { create } from 'zustand'
import { api, ApiError, type SavedDraft } from './api'
import * as D from './draft'
import { play } from './sound'
import type { Analysis, Bootstrap, Champion, DataStatus, Gear, Live, PersonalStat, Role, RunePage, Settings } from './types'

export type Page = 'draft' | 'champions' | 'pool' | 'history' | 'data' | 'settings'
export interface Toast { id: number; text: string; tone: 'info' | 'error'; action?: { label: string; run: () => void } }

interface State {
  boot: Bootstrap | null; bootError: string
  champs: Map<number, Champion>; settings: Settings; pool: Record<Role, number[]>; personal: PersonalStat[]; data: DataStatus
  page: Page; detail: number | null; palette: boolean
  draft: D.Draft; past: D.Draft[]; future: D.Draft[]
  analysis: Analysis | null; analysisError: string; preview: number | null
  gear: Gear | null; panel: 'build' | 'grid'; focus: number | null; typed: string
  live: Live; synced: boolean; paused: boolean
  saved: SavedDraft[] | null; toasts: Toast[]
}
const empty = { boot: null, bootError: '', champs: new Map(), page: 'draft', detail: null, palette: false, draft: D.emptyDraft(), past: [], future: [],
  gear: null, panel: 'grid', focus: null, typed: '',
  analysis: null, analysisError: '', preview: null, live: { state: 'offline' }, synced: false, paused: false, saved: null, toasts: [], personal: [] }

export const useApp = create<State>(() => empty as unknown as State)
const get = useApp.getState
const set = useApp.setState

let toastId = 0
export function toast(text: string, action?: Toast['action'], tone: Toast['tone'] = 'info') {
  const id = ++toastId
  set((s) => ({ toasts: [...s.toasts.slice(-2), { id, text, action, tone }] }))
  setTimeout(() => dismiss(id), action ? 7000 : 4000)
}
export const dismiss = (id: number) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }))
export const fail = (e: unknown) => {
  if ((e as Error)?.name !== 'AbortError') toast(e instanceof ApiError ? e.message : 'Something went wrong. Try again.', undefined, 'error')
}

export async function boot() {
  set({ bootError: '' })
  try {
    api.gear().then((gear) => set({ gear }), fail)
    const b = await api.bootstrap()
    const draft = D.revive(b.session) ?? D.emptyDraft('soloq', 'blue', b.settings.role)
    set({ boot: b, champs: new Map(b.champions.map((c) => [c.key, c])), settings: b.settings, pool: b.pool, personal: b.personal, data: b.data, draft })
    analyze()
  } catch (e) {
    set({ bootError: (e as Error).message })
  }
}

let analysisCall: AbortController | null = null
export async function analyze() {
  analysisCall?.abort()
  const mine = (analysisCall = new AbortController())
  try {
    const analysis = await api.analyze(D.payload(get().draft), mine.signal)
    if (!mine.signal.aborted) set({ analysis, analysisError: '' })
  } catch (e) {
    if ((e as Error).name !== 'AbortError') set({ analysisError: (e as Error).message })
  }
}

let sessionTimer = 0
function apply(draft: D.Draft) {
  set({ draft, preview: null })
  void analyze()
  clearTimeout(sessionTimer)
  sessionTimer = window.setTimeout(() => { api.session(draft).catch(() => {}) }, 400)
}

/** Every change to the board goes through here, which is what makes undo complete. */
export function commit(next: D.Draft) {
  const s = get()
  if (s.synced) return toast('Your League client is controlling this draft.', { label: 'Take over', run: pauseSync })
  set({ past: [...s.past.slice(-99), s.draft], future: [] })
  apply(next)
}
export function undo() {
  const { past, draft, future, synced } = get()
  if (synced || !past.length) return
  set({ past: past.slice(0, -1), future: [draft, ...future] })
  apply(past[past.length - 1])
}
export function redo() {
  const { past, draft, future, synced } = get()
  if (synced || !future.length) return
  set({ past: [...past, draft], future: future.slice(1) })
  apply(future[0])
}
const sound = (kind: Parameters<typeof play>[0]) => { if (get().settings.sound) requestAnimationFrame(() => setTimeout(() => play(kind))) }

export function lock(champion: number, target?: D.Target): boolean {
  const { draft, champs } = get()
  const next = D.place(draft, champion, champs, target)
  if (!next) {
    const used = D.taken(draft).has(champion)
    toast(used ? `${champs.get(champion)?.name} is already used in this draft.` : 'That part of the draft is full.')
    return false
  }
  const kind = draft.mode === 'tournament' ? D.stepTarget(D.step(draft))!.kind : (target ?? draft.target).kind
  if (!get().synced) sound(D.isFull(next) && !D.isFull(draft) ? 'done' : kind)
  commit(next)
  return true
}
/** Lock a suggestion into the user's own slot (solo queue) or the current turn. */
export function lockSuggestion(champion: number, kind: 'pick' | 'ban') {
  const { draft } = get()
  if (draft.mode === 'tournament') return lock(champion)
  const index = ['top', 'jungle', 'mid', 'adc', 'support'].indexOf(draft.role)
  const next = lock(champion, kind === 'pick' ? { side: draft.side, kind, index } : { side: draft.side, kind, index: null })
  return next
}
export const setTarget = (target: D.Target) => { const { draft } = get(); if (draft.mode === 'soloq') set({ draft: { ...draft, target } }) }
export const setRole = (role: Role) => {
  const { draft, synced } = get()
  if (synced) return
  commit({ ...draft, role })
  void saveSettings({ role })
}
export function reset() {
  const { draft } = get()
  if (D.isEmpty(draft) && !draft.series.length) return
  commit(D.emptyDraft(draft.mode, draft.side, draft.role, draft.intent))
  if (!get().synced) toast('Draft cleared.', { label: 'Undo', run: undo })
}
export function setMode(mode: D.Draft['mode']) {
  const { draft } = get()
  if (mode === draft.mode) return
  const had = !D.isEmpty(draft)
  commit(D.emptyDraft(mode, draft.side, draft.role, draft.intent))
  if (had && !get().synced) toast(`Started a new ${mode === 'soloq' ? 'solo queue' : 'tournament'} draft.`, { label: 'Undo', run: undo })
}

/** Runs saves one at a time and applies only the newest reply, so quick clicks never undo each other. */
function saver<T>(apply: (value: T) => void, reload: () => Promise<T>) {
  let queue: Promise<unknown> = Promise.resolve()
  let latest = 0
  return (send: () => Promise<T>) => {
    const mine = ++latest
    const done = queue.then(async () => {
      try {
        const value = await send()
        if (mine === latest) apply(value)
      } catch (e) {
        fail(e)
        if (mine === latest) await reload().then(apply, () => {})
      }
    })
    queue = done
    return done
  }
}
const queueSettings = saver<Settings>((settings) => set({ settings }), async () => (await api.bootstrap()).settings)
const queuePool = saver<Record<Role, number[]>>((pool) => set({ pool }), async () => (await api.bootstrap()).pool)

export async function saveSettings(changes: Partial<Settings>) {
  set({ settings: { ...get().settings, ...changes } })
  await queueSettings(() => api.settings(changes))
  if ('comfort_weight' in changes) void analyze()
}
export async function savePool(role: Role, champions: number[]) {
  set({ pool: { ...get().pool, [role]: champions } })
  await queuePool(() => api.pool(role, champions))
  void analyze()
}
export const setPersonal = (personal: PersonalStat[]) => { set({ personal }); void analyze() }

export async function loadSaved() {
  try { set({ saved: await api.drafts() }) } catch (e) { fail(e) }
}
export async function saveDraft(quiet = false) {
  const { draft, analysis } = get()
  try {
    const { target: _t, series: _s, ...rest } = draft
    const row = await api.saveDraft({ ...rest, edge: analysis?.edge ?? null })
    set((s) => ({ saved: s.saved ? [row, ...s.saved] : null }))
    toast(quiet ? 'Champion select saved to History.' : 'Draft saved.', { label: 'View', run: () => go('history') })
  } catch (e) { fail(e) }
}
export async function removeSaved(row: SavedDraft) {
  set((s) => ({ saved: s.saved?.filter((r) => r.id !== row.id) ?? null }))
  try {
    await api.deleteDraft(row.id)
    toast('Draft deleted.', { label: 'Undo', run: async () => {
      try {
        const again = await api.saveDraft(row)
        if (row.result || row.note) await api.annotate(again.id, { result: row.result, note: row.note })
        await loadSaved()
      } catch (e) { fail(e) }
    } })
  } catch (e) { fail(e); void loadSaved() }
}
export async function setResult(row: SavedDraft, result: SavedDraft['result']) {
  const update = (r: SavedDraft['result']) => set((s) => ({ saved: s.saved?.map((x) => (x.id === row.id ? { ...x, result: r } : x)) ?? null }))
  update(result)
  try { await api.annotate(row.id, { result }) } catch (e) { update(row.result); fail(e) }
}
export function openSaved(row: SavedDraft) {
  const draft = D.revive({ ...row, series: [] })
  if (!draft) return toast('This draft could not be opened.', undefined, 'error')
  commit(draft)
  if (!get().synced) go('draft')
}

export const go = (page: Page) => set({ page, detail: null, palette: false })
/** Show the build for a champion without changing the draft. */
export const plan = (focus: number) => set({ focus, panel: 'build', preview: null })
export async function sendRunes(champion: number, page: RunePage) {
  try {
    await api.sendRunes(champion, page)
    toast(`${get().champs.get(champion)?.name} runes are selected in your client.`)
    return true
  } catch (e) { fail(e); return false }
}
export const openChampion = (detail: number | null) => set({ detail, palette: false })

// -- League client sync ------------------------------------------------------ //
export function pauseSync() { set({ paused: true, synced: false }); toast('Sync paused for this champion select.', { label: 'Resume', run: () => set({ paused: false }) }) }

let livePhase = ''
let liveTurn: string | null = null
let settled = 0
let runesFor = 0
function react(live: Live) {
  const { champs, settings, saved } = get()
  const session = live.session
  if (session?.turn && session.turn !== liveTurn) sound('turn')
  liveTurn = session?.turn ?? null
  const mine = session?.[session.side].find((x) => x?.me)
  if (!session) runesFor = 0
  if (settings.auto_runes && mine?.locked && mine.champion && mine.champion !== runesFor) {
    const champion = (runesFor = mine.champion)
    api.build({ ...D.payload(D.fromLive(get().draft, session!)), champion, championRole: session!.role }).then((b) => { if (b.runes?.[0]) void sendRunes(champion, b.runes[0]) }, fail)
  }
  const done = live.settled
  if (done && done.count > settled) {
    toast(`${done.result === 'win' ? 'Win' : 'Loss'} with ${champs.get(done.champion!)?.name} saved to History.`)
    if (saved) void loadSaved()
  }
  settled = done?.count ?? settled
}
let liveJson = ''
let liveBusy = false
export async function pollLive() {
  const s = get()
  if (liveBusy || !s.boot || !s.settings.live_sync) {
    if (s.synced && !s.settings?.live_sync) set({ synced: false, live: { state: 'offline' } })
    return
  }
  liveBusy = true
  try {
    const live = await api.live()
    const now = get()
    react(live)
    if (live.state === 'drafting' && live.session) {
      set({ live })
      livePhase = live.session.phase
      if (now.paused) return
      const next = D.fromLive(now.draft, live.session)
      const json = JSON.stringify(D.payload(next))
      if (!now.synced) {
        set({ synced: true, past: D.isEmpty(now.draft) ? now.past : [...now.past, now.draft], future: [], page: 'draft', detail: null, panel: 'build', focus: null })
        toast('Champion select found. Following along.')
        liveJson = ''
      }
      if (json !== liveJson) {
        liveJson = json
        apply(next)
      }
    } else {
      const finished = now.synced && ['FINALIZATION', 'GAME_STARTING'].includes(livePhase)
      set({ live, synced: false, paused: false })
      if (finished) {
        const { draft, champs } = get(), foe = D.other(draft.side)
        apply({ ...draft, [foe]: D.arrange(draft[foe], champs) })
      }
      livePhase = ''
      if (finished) await saveDraft(true)
    }
  } catch { set({ live: { state: 'offline' }, synced: false }) } finally { liveBusy = false }
}

export async function refreshData() {
  try {
    const data = await api.data()
    const changed = data.version !== get().data?.version
    set({ data })
    if (changed) {
      void analyze()
      api.gear().then((gear) => set({ gear }), () => {})
    }
    const known = get().boot
    if (known && data.patch !== known.patch) {
      const fresh = await api.bootstrap()
      set({ boot: { ...known, patch: fresh.patch, champions: fresh.champions }, champs: new Map(fresh.champions.map((c) => [c.key, c])) })
    }
    return data
  } catch { return null }
}
/** Opens the match data page and starts collecting there if a key is saved. */
export async function updateMatches() {
  const { data, boot } = get()
  go('data')
  if (data.keyState === 'none' || data.collector.running) return
  try { setData(await api.collect(boot!.regions, data.collector.tier || 'MASTER+')) } catch (e) { fail(e); void refreshData() }
}
export const setData = (data: DataStatus) => set({ data })
