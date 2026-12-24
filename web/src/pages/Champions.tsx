import { ArrowLeft, Check, Plus } from 'lucide-react'
import { motion } from 'motion/react'
import { useEffect, useMemo, useState } from 'react'
import { api, img } from '../api'
import { fail, go, openChampion, savePool, useApp } from '../store'
import { ROLE_NAME, ROLES, type ChampionDetail, type MatchRow, type Role, type TierRow, type Trait } from '../types'
import { Button, Icon, RoleIcon, Segmented, signed, useName } from '../ui/bits'
import { BuildView } from '../ui/Build'
import { searchChampions } from '../ui/Grid'

export function ChampionsPage() {
  const { boot, champs, data, settings } = useApp()
  const [role, setRole] = useState<Role>(settings.role)
  const [query, setQuery] = useState('')
  const [tiers, setTiers] = useState<Partial<Record<Role, TierRow[]>> | null>(null)
  useEffect(() => { api.tiers().then(setTiers, fail) }, [data.version])
  const rows = useMemo(() => {
    const ranked = tiers?.[role] ?? []
    const known = new Set(ranked.map((r) => r.champion))
    const rest = boot!.champions.filter((c) => c.roles.includes(role) && !known.has(c.key)).map((c): TierRow => ({ champion: c.key, games: 0, winRate: 0, pickRate: 0, strength: 0 }))
    const all = [...ranked, ...rest]
    if (!query) return all
    return searchChampions(boot!.champions, query).map((c) => all.find((r) => r.champion === c.key) ?? { champion: c.key, games: 0, winRate: 0, pickRate: 0, strength: 0 })
  }, [tiers, role, query, boot])
  const ranked = !!tiers?.[role]?.length
  return (
    <main className="page">
      <header className="page-head"><div><h1>Champions</h1><p>{ranked ? `Ranked by win rate, adjusted for sample size. ${data.activeMatches.toLocaleString()} matches from patches ${data.activePatches.join(' and ')}.` : 'Add match data to rank champions by how they actually perform.'}</p></div>
        <div className="row"><input className="field" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Find a champion" aria-label="Find a champion" autoComplete="off" spellCheck={false} />
          <Segmented label="Role" value={role} onChange={setRole} options={ROLES.map((r) => ({ id: r, label: <><RoleIcon role={r} size={15} />{ROLE_NAME[r]}</> }))} /></div></header>
      {!ranked && tiers && <div className="notice">No statistics yet. <Button onClick={() => go('data')}>Set up match data</Button></div>}
      <div className="cards">
        {rows.map((r, i) => (
          <button key={r.champion} type="button" className="card" onClick={() => openChampion(r.champion)}>
            <img src={img('loading', r.champion)} alt="" loading="lazy" />
            {ranked && r.games > 0 && !query && i < 3 && <span className="rank">{i + 1}</span>}
            <span className="card-foot"><b>{champs.get(r.champion)?.name}</b>{r.games > 0 && <small>{r.winRate}% win<em>{r.pickRate}% pick</em></small>}</span>
          </button>
        ))}
      </div>
    </main>
  )
}

const CURVE = ['Under 25 min', '25 to 32 min', 'Over 32 min']
function Curve({ rows }: { rows: { games: number; winRate: number }[] }) {
  const y = (v: number) => 60 - Math.max(-1, Math.min(1, (v - 50) / 8)) * 44
  const pts = rows.map((r, i) => [60 + i * 140, y(r.winRate)] as const)
  return (
    <svg className="curve" viewBox="0 0 400 150" role="img" aria-label={rows.map((r, i) => `${CURVE[i]}: ${r.winRate}%`).join(', ')}>
      <line x1="10" x2="390" y1="60" y2="60" className="mid" /><text x="390" y="54" textAnchor="end">50%</text>
      <motion.polyline points={pts.map((p) => p.join(',')).join(' ')} initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.8 }} />
      {pts.map(([x, py], i) => <g key={i}><circle cx={x} cy={py} r="5" /><text x={x} y={py > 60 ? py + 22 : py - 13} textAnchor="middle" className="val">{rows[i].winRate}%</text><text x={x} y="142" textAnchor="middle">{CURVE[i]}</text></g>)}
    </svg>
  )
}

const TRAIT_ROWS: [Trait, string][] = [['frontline', 'Frontline'], ['engage', 'Engage'], ['cc', 'Crowd control'], ['peel', 'Peel'], ['dive', 'Dive'], ['poke', 'Poke'], ['scaling', 'Scaling'], ['early', 'Early game']]

function Matches({ title, rows, empty }: { title: string; rows: MatchRow[]; empty: string }) {
  const name = useName()
  return (
    <section className="block"><h3>{title}</h3>
      {rows.length ? <ul className="matches">{rows.map((r) => (
        <li key={`${r.champion}${r.role ?? ''}`}><button type="button" onClick={() => openChampion(r.champion)}><Icon champion={r.champion} size={38} />
          <span><b>{name(r.champion)}</b><small>{r.winRate}% over {r.games} games{r.role ? `, ${ROLE_NAME[r.role].toLowerCase()}` : ''}</small></span><em className={r.edge > 0 ? 'pos' : 'neg'}>{signed(+r.edge.toFixed(1))}</em></button></li>))}</ul> : <p className="dim">{empty}</p>}
    </section>
  )
}

export function ChampionPage({ champion }: { champion: number }) {
  const { champs, pool, personal, data } = useApp()
  const c = champs.get(champion)!
  const [role, setRole] = useState<Role | undefined>()
  const [d, setD] = useState<ChampionDetail | null>(null)
  useEffect(() => { setRole(undefined); setD(null); document.querySelector('.detail')?.scrollTo(0, 0) }, [champion])
  useEffect(() => {
    const call = new AbortController()
    api.champion(champion, role, call.signal).then(setD, fail)
    return () => call.abort()
  }, [champion, role, data.version])
  const at = d?.role ?? c.roles[0]
  const inPool = pool[at].includes(champion)
  const mine = personal.find((p) => p.champion === champion)
  const none = data.activeMatches < data.minimum ? 'Add match data to see this.' : 'Not enough games yet.'
  const stats: [string, string][] = [['Win rate', d?.winRate != null ? `${d.winRate}%` : '–'], ['Pick rate', d?.pickRate != null ? `${d.pickRate}%` : '–'], ['Ban rate', d?.banRate != null ? `${d.banRate}%` : '–'], ['Games', d ? d.games.toLocaleString() : '–']]
  if (mine) stats.push(['Your record', `${mine.wins}W ${mine.games - mine.wins}L`])
  return (
    <motion.main className="page detail" key={champion} initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
      <div className="hero">
        <motion.img src={img('splash', champion)} alt="" initial={{ scale: 1.06 }} animate={{ scale: 1 }} transition={{ duration: 1.6, ease: [0.16, 1, 0.3, 1] }} />
        <Button className="back" onClick={() => openChampion(null)}><ArrowLeft size={16} />Back</Button>
        <div className="hero-body">
          <p className="hero-title">{c.title}</p><h1>{c.name}</h1>
          <div className="row">
            {d && d.roles.length > 1 ? <Segmented label="Champion role" value={at} onChange={setRole} options={d.roles.map((r) => ({ id: r.role, label: <><RoleIcon role={r.role} size={15} />{ROLE_NAME[r.role]} {Math.round(r.share * 100)}%</> }))} /> : <span className="chip"><RoleIcon role={at} size={14} />{ROLE_NAME[at]}</span>}
            <Button variant={inPool ? 'quiet' : 'solid'} onClick={() => savePool(at, inPool ? pool[at].filter((k) => k !== champion) : [...pool[at], champion])}>{inPool ? <Check size={15} /> : <Plus size={15} />}{inPool ? `In your ${ROLE_NAME[at].toLowerCase()} pool` : `Add to ${ROLE_NAME[at].toLowerCase()} pool`}</Button>
          </div>
          <dl className="stats">{stats.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        </div>
      </div>
      <section className="block detail-build"><BuildView champion={champion} role={at} /></section>
      <div className="detail-grid">
        <Matches title="Wins against" rows={d?.strong ?? []} empty={none} />
        <Matches title="Struggles against" rows={d?.weak ?? []} empty={none} />
        <Matches title="Best teammates" rows={d?.duos ?? []} empty={none} />
        <section className="block"><h3>Win rate by game length</h3>{d?.curve ? <Curve rows={d.curve} /> : <p className="dim">{none}</p>}</section>
        <section className="block"><h3>What the kit brings</h3><ul className="traits">{TRAIT_ROWS.map(([t, l]) => <li key={t}><span>{l}</span><i><motion.i initial={{ width: 0 }} animate={{ width: `${(c.traits[t] / 4) * 100}%` }} transition={{ duration: 0.6 }} /></i></li>)}</ul></section>
        <section className="block"><h3>Tips</h3>{c.tips.length || c.against.length ? <div className="tips">{c.tips.slice(0, 2).map((t) => <p key={t}><b>Playing as</b>{t}</p>)}{c.against.slice(0, 2).map((t) => <p key={t}><b>Playing against</b>{t}</p>)}</div> : <p className="dim">Riot has not published tips for this champion.</p>}</section>
        {!!c.spells.length && <section className="block wide"><h3>Abilities</h3><div className="spells">{c.spells.map((s) => <div key={s.slot}><img src={`/img/ability/${s.slot}/${s.icon}`} alt="" width={48} height={48} loading="lazy" /><span><b><kbd>{s.slot}</kbd>{s.name}</b><small>{s.text}</small></span></div>)}</div></section>}
      </div>
    </motion.main>
  )
}

