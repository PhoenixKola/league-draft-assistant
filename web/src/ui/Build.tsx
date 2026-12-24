import { Check, ChevronRight, Send } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api } from '../api'
import * as D from '../draft'
import { fail, go, sendRunes, useApp } from '../store'
import { ROLE_NAME, type Build, type Gear, type Role, type RunePage } from '../types'
import { Button, Empty, Icon, RoleIcon, useName } from './bits'

const Pic = ({ kind, id, size, tip, className = '' }: { kind: 'item' | 'rune' | 'spell'; id: number; size: number; tip: string; className?: string }) => (
  <img className={`pic ${kind} ${className}`} src={`/img/${kind}/${id}`} width={size} height={size} alt={tip.split('. ')[0]} data-tip={tip} draggable={false} loading="lazy" />
)
const itemTip = (g: Gear, id: number) => { const i = g.items[id]; return i ? `${i.name}${i.gold ? `, ${i.gold} gold` : ''}. ${i.text}` : '' }

function Tree({ page, gear }: { page: RunePage; gear: Gear }) {
  const primary = gear.trees.find((t) => t.id === page.primary)!
  const sub = gear.trees.find((t) => t.id === page.sub)!
  const row = (runes: { id: number; name: string; text: string }[], on: (id: number) => boolean, size: number, key: string) => (
    <div key={key} className="rune-row">{runes.map((r) => <Pic key={r.id} kind="rune" id={r.id} size={size} tip={`${r.name}. ${r.text}`} className={on(r.id) ? 'on' : ''} />)}</div>
  )
  return (
    <div className="tree">
      <div className="tree-col"><h4>{primary.name}</h4>{primary.rows.map((r, i) => row(r, (id) => id === page.perks[i], i ? 32 : 46, `p${i}`))}</div>
      <div className="tree-col"><h4>{sub.name}</h4>{sub.rows.slice(1).map((r, i) => row(r, (id) => page.perks.slice(4, 6).includes(id), 28, `s${i}`))}
        <div className="shards">{gear.shards.map((r, i) => row(r, (id) => id === page.perks[6 + i], 20, `x${i}`))}</div></div>
    </div>
  )
}

function Skills({ build }: { build: Build }) {
  const champ = useApp((s) => s.champs.get(build.champion)!)
  const k = build.skills
  if (!k) return null
  const icon = (slot: string) => { const s = champ.spells.find((x) => x.slot === slot); return s ? <img src={`/img/ability/${s.slot}/${s.icon}`} width={34} height={34} alt={s.name} data-tip={`${s.name}. ${s.text}`} /> : null }
  return (
    <section><h4>Skills</h4>
      <div className="skill-max">{k.max.split('').map((s, i) => <span key={s}>{i > 0 && <ChevronRight size={14} aria-hidden />}<i>{icon(s)}<kbd>{s}</kbd></i></span>)}<small>Start {k.start.split('').join(', ')}</small></div>
      {k.levels && <ol className="levels" aria-label="Skill for each level">{k.levels.split('').map((s, i) => <li key={i} className={s} data-tip={`Level ${i + 1}: ${s}`}>{s}</li>)}</ol>}
    </section>
  )
}

function Items({ build, gear }: { build: Build; gear: Gear }) {
  const label = (id: number) => gear.items[id]?.name ?? ''
  return (
    <>
      <section><h4>Core items</h4>
        <ol className="core">{build.core!.map((c, i) => (
          <li key={c.item}>{i > 0 && <ChevronRight size={16} aria-hidden />}<Pic kind="item" id={c.item} size={52} tip={itemTip(gear, c.item)} /><span><b>{label(c.item)}</b><small>{c.minute ? `around ${c.minute} min` : `${c.share}% buy it`}</small></span></li>))}</ol>
      </section>
      <div className="item-pair">
        <section><h4>Start</h4><div className="item-line">{build.start!.map((s) => <span key={s.item}><Pic kind="item" id={s.item} size={36} tip={itemTip(gear, s.item)} />{s.count > 1 && <b>{s.count}</b>}</span>)}</div></section>
        <section><h4>Boots</h4><div className="item-line">{build.boots!.map((s) => <span key={s.item}><Pic kind="item" id={s.item} size={36} tip={itemTip(gear, s.item)} /><small>{s.share}%</small></span>)}</div></section>
        {!!build.supportItem && <section><h4>Support item</h4><div className="item-line"><span><Pic kind="item" id={build.supportItem} size={36} tip={itemTip(gear, build.supportItem)} /></span></div></section>}
        <section><h4>Spells</h4><div className="item-line">{build.spells!.map((s) => <span key={s.ids.join()} className="spell-pair">{s.ids.map((id) => <Pic key={id} kind="spell" id={id} size={36} tip={`${gear.spells[id]?.name}. ${gear.spells[id]?.text}`} />)}<small>{s.share}%</small></span>)}</div></section>
      </div>
      {!!build.situational!.length && <section><h4>Then, depending on the game</h4>
        <ul className="flex-items">{build.situational!.map((s) => <li key={s.item} className={s.reason ? 'why-now' : ''}><Pic kind="item" id={s.item} size={36} tip={itemTip(gear, s.item)} /><span><b>{label(s.item)}</b><small>{s.reason || `${s.share}% buy it`}</small></span></li>)}</ul></section>}
      <Skills build={build} />
    </>
  )
}

function Matchup({ build }: { build: Build }) {
  const name = useName()
  const { lane, threats } = build
  if (!lane && !threats.length) return <aside className="matchup"><h4>Matchup</h4><p className="dim">Your lane opponent and the enemy team's threats appear here once they pick.</p></aside>
  return (
    <aside className="matchup">
      {lane && <section><h4>Lane</h4>
        <div className="versus"><Icon champion={lane.champion} size={42} /><span><b>{name(lane.champion)}</b><small>{lane.games ? `${name(build.champion)} won ${lane.games < 20 ? `${Math.round(lane.games * lane.winRate! / 100)} of ${lane.games} games` : `${lane.winRate}% of ${lane.games} games`}` : 'No recorded games of this lane yet'}</small></span></div>
        {lane.notes.map((n) => <p key={n}>{n}</p>)}
        {!!lane.against.length && <ul className="why">{lane.against.map((t) => <li key={t}>{t}</li>)}</ul>}</section>}
      {!!threats.length && <section><h4>Enemy team</h4><dl className="threats">{threats.map((t) => <div key={t.label}><dt>{t.label}</dt><dd>{t.text}</dd></div>)}</dl></section>}
    </aside>
  )
}

export function BuildView({ champion, role, inDraft = false }: { champion: number; role?: Role; inDraft?: boolean }) {
  const { gear, draft, data, live } = useApp()
  const name = useName()
  const [build, setBuild] = useState<Build | null>(null)
  const [at, setAt] = useState(0)
  const [sent, setSent] = useState('')
  const [busy, setBusy] = useState(false)
  const body = JSON.stringify({ ...(inDraft ? D.payload(draft) : {}), champion, championRole: role ?? null })
  useEffect(() => {
    const call = new AbortController()
    api.build(JSON.parse(body), call.signal).then(setBuild, fail)
    return () => call.abort()
  }, [body, data.version])
  useEffect(() => { setAt(0) }, [champion, role])
  if (!gear || !build || build.champion !== champion) return <div className="skeletons build-wait"><i className="tall" /><i /></div>
  const page = build.runes?.[at] ?? build.runes?.[0]
  const id = page ? `${champion}:${page.perks.join()}` : ''
  const send = async () => { setBusy(true); if (await sendRunes(champion, page!)) setSent(id); setBusy(false) }
  return (
    <div className="build">
      <header className="build-head">
        <Icon champion={champion} size={50} />
        <div><h3>{name(champion)}</h3><small><RoleIcon role={build.role} size={12} /> {ROLE_NAME[build.role]}{build.ready && `, ${build.games.toLocaleString()} games, ${build.winRate}% won`}</small></div>
        {build.ready && build.dataRole !== build.role && <span className="notice">Few {ROLE_NAME[build.role].toLowerCase()} games, so this shows how it is played {ROLE_NAME[build.dataRole].toLowerCase()}.</span>}
        {build.ready && build.games < 30 && build.dataRole === build.role && <span className="notice">Small sample. Treat it as a starting point.</span>}
        <span className="grow" />
        {page && <Button variant={sent === id ? 'quiet' : 'solid'} disabled={busy || live.state === 'offline'} onClick={send} data-tip={live.state === 'offline' ? 'Open the League client first' : 'Creates a page called Draft Assistant. Your own pages are never changed.'}>
          {sent === id ? <><Check size={15} />Runes are in your client</> : <><Send size={14} />{busy ? 'Sending' : 'Send runes to client'}</>}</Button>}
      </header>
      <div className={`build-body ${build.ready ? '' : 'thin'} ${inDraft ? '' : 'solo'}`}>
        {build.ready && page ? <>
          <section className="runes">
            <div className="rune-tabs" role="radiogroup" aria-label="Rune page">{build.runes!.map((r, i) => {
              const key = gear.trees.flatMap((t) => t.rows[0]).find((x) => x.id === r.perks[0])!
              return <button key={r.perks.join()} type="button" role="radio" aria-checked={r === page} className={r === page ? 'on' : ''} onClick={() => setAt(i)}>
                <img src={`/img/rune/${key.id}`} width={30} height={30} alt="" /><span><b>{key.name}<em> with {gear.trees.find((t) => t.id === r.sub)!.name}</em></b><small>{r.share}% use it, {r.winRate}% won</small></span></button>
            })}</div>
            <Tree page={page} gear={gear} />
            {page.foeGames >= 3 && build.lane && <p className="dim">Against {name(build.lane.champion)}: won {page.foeWins} of {page.foeGames} games with these.</p>}
          </section>
          <div className="items"><Items build={build} gear={gear} /></div>
        </> : <Empty title={`Not enough ${name(champion)} games yet`} text={`${build.games} recorded so far. Collect more matches to see runes and items.`}><Button onClick={() => go('data')}>Open match data</Button></Empty>}
        {inDraft && <Matchup build={build} />}
      </div>
    </div>
  )
}
