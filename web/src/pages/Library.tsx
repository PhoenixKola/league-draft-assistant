import { Plus, Trash2, X } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useState } from 'react'
import { api, img, type SavedDraft } from '../api'
import { fail, go, loadSaved, openChampion, openSaved, removeSaved, savePool, setPersonal, setResult, toast, useApp } from '../store'
import { ROLE_NAME, ROLES, type Role, type TierRow } from '../types'
import { Button, CloseButton, Empty, Icon, Modal, RoleIcon, Segmented, useName } from '../ui/bits'
import { searchChampions } from '../ui/Grid'
import { Select } from '../ui/Select'

function Picker({ role, onClose }: { role: Role; onClose: () => void }) {
  const { boot, pool } = useApp()
  const [query, setQuery] = useState('')
  const list = searchChampions(query ? boot!.champions : boot!.champions.filter((c) => c.roles.includes(role)), query)
  const toggle = (k: number) => savePool(role, pool[role].includes(k) ? pool[role].filter((x) => x !== k) : [...pool[role], k])
  return (
    <Modal onClose={onClose} label={`Choose ${ROLE_NAME[role]} champions`} className="picker">
      <header><h2>{ROLE_NAME[role]} pool</h2><input className="field" autoFocus value={query} onChange={(e) => setQuery(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && query && list[0]) { void toggle(list[0].key); setQuery('') } }} placeholder="Search all champions" autoComplete="off" aria-label="Search all champions" /><CloseButton onClick={onClose} /></header>
      <div className="tiles">{list.map((c) => { const on = pool[role].includes(c.key); return <button key={c.key} type="button" aria-pressed={on} className={`tile ${on ? 'chosen' : ''}`} onClick={() => toggle(c.key)}><span className="tile-art"><Icon champion={c.key} size={64} /></span><span className="tile-name">{c.name}</span></button> })}</div>
      <footer><span className="dim">{pool[role].length} selected</span><Button variant="solid" onClick={onClose}>Done</Button></footer>
    </Modal>
  )
}

export function ImportRecord({ compact = false }: { compact?: boolean }) {
  const { settings, boot, data, personal, pool } = useApp()
  const [id, setId] = useState(settings.riot_id)
  const [region, setRegion] = useState(settings.riot_region)
  const [busy, setBusy] = useState(false)
  const run = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!/.+#.+/.test(id)) return toast('Enter your full Riot ID, like Name#EUW.', undefined, 'error')
    setBusy(true)
    try {
      const r = await api.importMe(id, region)
      setPersonal(r.personal)
      useApp.setState((s) => ({ settings: { ...s.settings, riot_id: r.riotId, riot_region: region } }))
      toast(`Imported ${r.matches} ranked games.`)
    } catch (err) { fail(err) } finally { setBusy(false) }
  }
  const fill = async () => {
    for (const role of ROLES) {
      const add = personal.filter((p) => p.role === role && p.games >= 3 && !pool[role].includes(p.champion)).slice(0, 5).map((p) => p.champion)
      if (add.length) await savePool(role, [...useApp.getState().pool[role], ...add])
    }
    toast('Added your most played champions.')
  }
  if (data.keyState === 'none') return <div className="notice">Add a Riot API key to import your ranked record. {!compact && <Button onClick={() => go('data')}>Add key</Button>}</div>
  return (
    <form className="row import" onSubmit={run} noValidate>
      <input className="field" value={id} onChange={(e) => setId(e.target.value)} placeholder="Riot ID, like Name#EUW" aria-label="Riot ID" autoComplete="off" spellCheck={false} />
      <Select label="Region" value={region} onChange={setRegion} options={boot!.platforms.map((p) => ({ id: p, label: p.toUpperCase() }))} />
      <Button type="submit" variant="solid" disabled={busy}>{busy ? 'Reading your games' : personal.length ? 'Update record' : 'Import record'}</Button>
      {!!personal.length && !busy && <Button onClick={fill}>Add most played to pool</Button>}
    </form>
  )
}

export function PoolPage() {
  const { pool, personal, boot, data } = useApp()
  const name = useName()
  const [tiers, setTiers] = useState<Partial<Record<Role, TierRow[]>>>({})
  useEffect(() => { api.tiers().then(setTiers, fail) }, [data.version])
  const ideas = (role: Role) => (tiers[role]?.length ? tiers[role]!.map((t) => t.champion) : boot!.champions.filter((c) => c.roles[0] === role).map((c) => c.key)).filter((k) => !pool[role].includes(k)).slice(0, 8)
  const [picking, setPicking] = useState<Role | null>(null)
  const remove = (role: Role, k: number) => {
    const before = pool[role]
    void savePool(role, before.filter((x) => x !== k))
    toast(`${name(k)} removed.`, { label: 'Undo', run: () => savePool(role, before) })
  }
  return (
    <main className="page">
      <header className="page-head"><div><h1>Your pool</h1><p>These champions get a nudge in suggestions, and bans are chosen to protect them.</p></div></header>
      <section className="block"><h3>Ranked record</h3><ImportRecord />
        {!!personal.length && <ul className="record">{personal.slice(0, 12).map((p) => <li key={p.champion}><button type="button" onClick={() => openChampion(p.champion)}><Icon champion={p.champion} size={40} /><span><b>{name(p.champion)}</b><small>{p.games} games, {Math.round((p.wins / p.games) * 100)}%</small></span></button></li>)}</ul>}
      </section>
      <div className="pool">
        {ROLES.map((role) => (
          <section key={role} className="pool-col"><h2><RoleIcon role={role} size={20} />{ROLE_NAME[role]}</h2>
            <AnimatePresence mode="popLayout">
              {pool[role].map((k) => { const rec = personal.find((p) => p.champion === k); return (
                <motion.div layout key={k} className="pool-card" initial={{ opacity: 0, scale: 0.96 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.96 }}>
                  <button type="button" className="pool-open" onClick={() => openChampion(k)}><img src={img('splash', k)} alt="" loading="lazy" /><b>{name(k)}</b>{rec && <small>{rec.wins}W {rec.games - rec.wins}L</small>}</button>
                  <button type="button" className="slot-x" aria-label={`Remove ${name(k)}`} onClick={() => remove(role, k)}><X size={14} /></button>
                </motion.div>) })}
            </AnimatePresence>
            <button type="button" className="pool-add" onClick={() => setPicking(role)}><Plus size={18} />Add {ROLE_NAME[role].toLowerCase()} champions</button>
            <div className="ideas"><small>{tiers[role]?.length ? 'Winning right now' : 'Common here'}</small><div>{ideas(role).map((k) => <button key={k} type="button" data-tip={`Add ${name(k)}`} aria-label={`Add ${name(k)} to ${ROLE_NAME[role]}`} onClick={() => savePool(role, [...pool[role], k])}><Icon champion={k} size={56} /></button>)}</div></div>
          </section>
        ))}
      </div>
      <AnimatePresence>{picking && <Picker role={picking} onClose={() => setPicking(null)} />}</AnimatePresence>
    </main>
  )
}

function Row({ d }: { d: SavedDraft }) {
  const name = useName()
  const when = new Date(d.timestamp)
  const team = (side: 'blue' | 'red') => <div className={`mini ${side}`}>{d[side].map((s, i) => (s ? <img key={i} src={img('loading', s.champion)} alt={name(s.champion)} data-tip={name(s.champion)} loading="lazy" /> : <i key={i} />))}</div>
  return (
    <motion.li layout className={`saved ${d.result ?? ''}`} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
      <div className="saved-meta"><b>{Number.isNaN(+when) ? 'Saved draft' : when.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })}</b>
        <small>{d.mode === 'tournament' ? 'Tournament' : `Solo queue, ${ROLE_NAME[d.role].toLowerCase()}`}</small><small>{d.side === 'blue' ? 'Blue' : 'Red'} side, patch {d.patch.split('.').slice(0, 2).join('.')}</small>
        {d.edge != null && <small>Your draft edge {(d.side === 'blue' ? d.edge : 100 - d.edge).toFixed(1)}</small>}</div>
      <div className="saved-teams">{team('blue')}<span>vs</span>{team('red')}</div>
      <div className="saved-act"><Segmented label={`Result ${d.id}`} value={d.result ?? 'none'} onChange={(r) => setResult(d, r === 'none' ? null : (r as 'win' | 'loss'))} options={[{ id: 'win', label: 'Won' }, { id: 'loss', label: 'Lost' }, { id: 'none', label: 'Not set' }]} />
        <div className="row"><Button onClick={() => openSaved(d)}>Open</Button><Button variant="ghost" className="square" aria-label="Delete draft" onClick={() => removeSaved(d)}><Trash2 size={16} /></Button></div></div>
    </motion.li>
  )
}

export function HistoryPage() {
  const saved = useApp((s) => s.saved)
  useEffect(() => { void loadSaved() }, [])
  const played = saved?.filter((d) => d.result) ?? []
  const wins = played.filter((d) => d.result === 'win').length
  const ahead = played.filter((d) => d.edge != null && (d.side === 'blue' ? d.edge : 100 - d.edge) > 50)
  return (
    <main className="page">
      <header className="page-head"><div><h1>History</h1><p>{played.length ? `${wins} won, ${played.length - wins} lost.${ahead.length ? ` You won ${ahead.filter((d) => d.result === 'win').length} of ${ahead.length} when ahead in draft.` : ''}` : 'Mark results to see how your drafts turn out.'}</p></div></header>
      {!saved ? <div className="skeletons"><i className="tall" /><i className="tall" /></div>
        : saved.length ? <ul className="saveds"><AnimatePresence initial={false}>{saved.map((d) => <Row key={d.id} d={d} />)}</AnimatePresence></ul>
          : <Empty title="No saved drafts" text="Save a draft from the board. Drafts followed from your League client are saved for you."><Button variant="solid" onClick={() => go('draft')}>Start drafting</Button></Empty>}
    </main>
  )
}
