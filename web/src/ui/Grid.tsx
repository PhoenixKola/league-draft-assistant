import { Search } from 'lucide-react'
import { memo, useEffect, useMemo, useRef, useState } from 'react'
import * as D from '../draft'
import { commit, lock, openChampion, plan, setTarget, useApp } from '../store'
import { ROLE_NAME, ROLES, type Champion, type Role, type Side } from '../types'
import { Button, Icon, RoleIcon, Segmented } from './bits'

const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, '')
const ALIASES: Record<string, string> = { mf: 'missfortune', tf: 'twistedfate', j4: 'jarvaniv', yi: 'masteryi', tk: 'tahmkench', asol: 'aurelionsol', kog: 'kogmaw', lb: 'leblanc', ww: 'warwick', cass: 'cassiopeia', gp: 'gangplank', mundo: 'drmundo', xin: 'xinzhao', lee: 'leesin' }

export function searchChampions(list: Champion[], query: string): Champion[] {
  const q = norm(query)
  if (!q) return list
  const rank = (c: Champion) => {
    const n = norm(c.name)
    if (n === ALIASES[q] || n === q) return 0
    if (n.startsWith(q)) return 1
    if (c.name.toLowerCase().split(/[\s'.]+/).some((w) => w.startsWith(q))) return 2
    return n.includes(q) ? 3 : 9
  }
  return list.map((c) => [rank(c), c] as const).filter(([r]) => r < 9).sort((a, b) => a[0] - b[0] || a[1].name.localeCompare(b[1].name)).map(([, c]) => c)
}

const choose = (key: number) => (useApp.getState().synced ? (plan(key), true) : lock(key))

const Tile = memo(function Tile({ c, used, first, pooled }: { c: Champion; used: boolean; first: boolean; pooled: boolean }) {
  return (
    <button type="button" className={`tile ${used ? 'used' : ''} ${first ? 'first' : ''}`} data-key={c.key} aria-disabled={used} draggable={!used}
      aria-label={`${c.name}${used ? ', already used' : ''}${pooled ? ', in your pool' : ''}`}
      onClick={() => (!used || useApp.getState().synced) && choose(c.key)} onContextMenu={(e) => { e.preventDefault(); openChampion(c.key) }}
      onDragStart={(e) => e.dataTransfer.setData('text/champion', String(c.key))}
      onMouseEnter={() => !used && useApp.setState({ preview: c.key })} onMouseLeave={() => useApp.setState({ preview: null })}
      onFocus={() => !used && useApp.setState({ preview: c.key })} onBlur={() => useApp.setState({ preview: null })}>
      <span className="tile-art"><Icon champion={c.key} size={64} />{pooled && <i className="pool-dot" />}</span>
      <span className="tile-name">{c.name}</span>
    </button>
  )
})

export function Grid() {
  const { boot, draft, pool, synced } = useApp()
  const [query, setQuery] = useState(() => useApp.getState().typed)
  const [filter, setFilter] = useState<Role | 'all' | 'pool'>('all')
  const input = useRef<HTMLInputElement>(null)
  const box = useRef<HTMLDivElement>(null)
  const used = useMemo(() => D.taken(draft), [draft])
  const pooled = useMemo(() => new Set(pool[draft.role]), [pool, draft.role])
  const list = useMemo(() => {
    const base = boot!.champions.filter((c) => filter === 'all' || (filter === 'pool' ? pooled.has(c.key) : c.roles.includes(filter)))
    return searchChampions(query ? boot!.champions : base, query)
  }, [boot, query, filter, pooled])
  const first = query ? list.find((c) => synced || !used.has(c.key)) : undefined
  const { target } = draft
  const tournament = draft.mode === 'tournament'
  const done = tournament && D.step(draft) === 20

  useEffect(() => { if (useApp.getState().typed) { useApp.setState({ typed: '' }); input.current?.focus() } }, [])
  useEffect(() => { box.current?.scrollTo(0, 0) }, [query, filter])
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement
      if (useApp.getState().palette || useApp.getState().detail || el.closest('[role=dialog]')) return
      const typing = /INPUT|TEXTAREA|SELECT/.test(el.tagName)
      if (!typing && e.key.length === 1 && /[a-z0-9]/i.test(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey) input.current?.focus()
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [])

  const onInput = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && first) { if (choose(first.key)) setQuery('') }
    if (e.key === 'Escape') { if (query) setQuery(''); else input.current?.blur() }
    if (e.key === 'ArrowDown') { e.preventDefault(); box.current?.querySelector<HTMLElement>('.tile:not(.used)')?.focus() }
    if (e.key === 'Tab' && !e.shiftKey && !tournament && !query) { e.preventDefault(); cycle() }
  }
  const cycle = () => {
    const mine = draft.side, foe = D.other(mine)
    const order: [Side, 'pick' | 'ban'][] = [[foe, 'pick'], [mine, 'pick'], [mine, 'ban'], [foe, 'ban']]
    const at = order.findIndex(([s, k]) => s === target.side && k === target.kind)
    const [side, kind] = order[(at + 1) % 4]
    setTarget({ side, kind, index: null })
  }
  const onGrid = (e: React.KeyboardEvent) => {
    const tiles = [...box.current!.querySelectorAll<HTMLElement>('.tile')]
    const at = tiles.indexOf(document.activeElement as HTMLElement)
    if (at < 0) return
    const cols = tiles.findIndex((t) => t.offsetTop > tiles[0].offsetTop)
    const move = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: cols < 0 ? tiles.length : cols, ArrowUp: cols < 0 ? -tiles.length : -cols }[e.key]
    if (!move) return
    e.preventDefault()
    if (at + move < 0) input.current?.focus()
    else tiles[Math.min(tiles.length - 1, at + move)].focus()
  }

  const targets: { id: string; label: string }[] = [
    { id: `${D.other(draft.side)}:pick`, label: 'Enemy pick' }, { id: `${draft.side}:pick`, label: 'Ally pick' },
    { id: `${draft.side}:ban`, label: 'Our ban' }, { id: `${D.other(draft.side)}:ban`, label: 'Their ban' },
  ]
  return (
    <section className="grid-panel" aria-label="Champions">
      <div className="grid-bar">
        <label className="search">
          <Search size={17} aria-hidden />
          <input ref={input} value={query} onChange={(e) => setQuery(e.target.value)} onKeyDown={onInput} placeholder="Type a champion, press Enter" aria-label="Search champions" autoComplete="off" spellCheck={false} />
          {first && <kbd>Enter: {first.name}</kbd>}
        </label>
        {tournament
          ? <div className="row">{!done && target.kind === 'ban' && !synced && <Button onClick={() => { const n = D.place(draft, D.NO_BAN, useApp.getState().champs); if (n) commit(n) }}>Skip ban</Button>}
              {done && <Button variant="solid" onClick={() => commit(D.nextGame(draft))} data-tip="Locks these ten champions for the rest of the series">Next Fearless game</Button>}</div>
          : !synced && <Segmented label="Add to" value={`${target.side}:${target.kind}`} options={targets}
              onChange={(v) => { const [side, kind] = v.split(':') as [Side, 'pick' | 'ban']; setTarget({ side, kind, index: null }) }} />}
        <Segmented label="Filter by role" value={filter} onChange={setFilter}
          options={[{ id: 'all', label: 'All' }, ...ROLES.map((r) => ({ id: r, label: <RoleIcon role={r} />, title: ROLE_NAME[r] })), { id: 'pool', label: 'Pool' }]} />
      </div>
      <div className="tiles" ref={box} onKeyDown={onGrid}>
        {list.map((c) => <Tile key={c.key} c={c} used={used.has(c.key)} first={c === first} pooled={pooled.has(c.key)} />)}
        {!list.length && <div className="empty wide"><h3>No champions here</h3><p>{filter === 'pool' && !query ? `Your ${ROLE_NAME[draft.role]} pool is empty. Add champions on the Pool page.` : 'Check the spelling or clear the search.'}</p></div>}
      </div>
    </section>
  )
}
