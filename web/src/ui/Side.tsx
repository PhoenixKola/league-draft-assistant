import { ChevronDown, RotateCcw, Sparkles, Square } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useRef, useState } from 'react'
import { img, streamCoach } from '../api'
import * as D from '../draft'
import { analyze, fail, lockSuggestion, openChampion, plan, useApp } from '../store'
import { ROLE_NAME, type Factor, type Side as TeamSide, type Suggestion, type Trait } from '../types'
import { Button, Empty, Icon, Rich, RoleIcon, Segmented, signed, useName } from './bits'
import { Select } from './Select'

const KIND: Record<string, string> = { counter: 'Wins lane', lane: 'Good into them', synergy: 'Synergy', comp: 'Fits team', meta: 'Strong now', comfort: 'Your comfort', safe: 'Steady' }
const CONF = { high: 'Well supported by match data', medium: 'Some match data', low: 'Mostly kit analysis' }

function Factors({ rows }: { rows: Factor[] }) {
  const max = Math.max(10, ...rows.map((r) => Math.abs(r.points)))
  if (!rows.length) return <p className="dim">Nothing separates this pick from average yet. Add more of the draft.</p>
  return (
    <ul className="factors">
      {rows.map((f) => (
        <li key={f.key}>
          <span>{f.label}<small>{f.detail}</small></span>
          <i className="axis"><motion.i className={f.points > 0 ? 'pos' : 'neg'} initial={{ width: 0 }} animate={{ width: `${(Math.abs(f.points) / max) * 50}%` }} /></i>
          <b>{signed(f.points)}</b>
        </li>
      ))}
    </ul>
  )
}

const Confidence = ({ level }: { level: Suggestion['confidence'] }) => (
  <span className={`conf ${level}`} data-tip={CONF[level]} aria-label={CONF[level]}><i /><i /><i /></span>
)

function Best({ s, action }: { s: Suggestion; action: string | null }) {
  const name = useName()
  const [open, setOpen] = useState(false)
  return (
    <motion.article key={s.champion} className="best" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.3 }}>
      <motion.img key={`a${s.champion}`} className="best-art" src={img('splash', s.champion)} alt="" initial={{ scale: 1.08 }} animate={{ scale: 1 }} transition={{ duration: 1.2, ease: [0.16, 1, 0.3, 1] }} />
      <div className="best-body">
        <div className="best-top"><span className="chip"><RoleIcon role={s.role} size={13} />{ROLE_NAME[s.role]}</span><span className="chip">{KIND[s.kind]}</span><Confidence level={s.confidence} /></div>
        <div className="best-line"><button type="button" className="best-name" onClick={() => openChampion(s.champion)}>{name(s.champion)}</button><b className="best-score">{s.score}</b></div>
        <ul className="why">{s.reasons.map((r) => <li key={r}>{r}</li>)}{s.risks.map((r) => <li key={r} className="risk">{r}</li>)}</ul>
        <div className="row">
          {action && <Button variant="solid" onClick={() => lockSuggestion(s.champion, 'pick')}>{action} {name(s.champion)}</Button>}
          <Button variant={action ? 'quiet' : 'solid'} onClick={() => plan(s.champion)}>See build</Button>
          <Button variant={action ? 'ghost' : 'quiet'} onClick={() => setOpen(!open)} aria-expanded={open}>{open ? 'Hide the math' : 'Why this score'}</Button>
        </div>
        <AnimatePresence initial={false}>{open && <motion.div className="fold" initial={{ height: 0, opacity: 0 }} animate={{ height: 'auto', opacity: 1 }} exit={{ height: 0, opacity: 0 }}><Factors rows={s.factors} /></motion.div>}</AnimatePresence>
      </div>
    </motion.article>
  )
}

function Row({ s, action }: { s: Suggestion; action: string | null }) {
  const name = useName()
  const [open, setOpen] = useState(false)
  return (
    <motion.li layout="position" className={`rec ${open ? 'open' : ''}`} initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
      <div className="rec-line" onMouseEnter={() => useApp.setState({ preview: s.champion })} onMouseLeave={() => useApp.setState({ preview: null })}>
        <button type="button" className="rec-main" onClick={() => setOpen(!open)} aria-expanded={open} aria-label={`${name(s.champion)}, score ${s.score}. Show details`}>
          <Icon champion={s.champion} size={42} />
          <span className="rec-text"><b>{name(s.champion)}</b><small className={s.reasons.length ? '' : 'dim'}>{s.reasons[0]}</small></span>
          <span className="rec-meta"><RoleIcon role={s.role} size={13} /><Confidence level={s.confidence} /></span>
          <b className="rec-score">{s.score}</b><ChevronDown size={15} className="chev" aria-hidden />
        </button>
        {action ? <Button variant="quiet" onClick={() => lockSuggestion(s.champion, 'pick')} aria-label={`${action} ${name(s.champion)}`}>{action.split(' ')[0]}</Button>
          : <Button onClick={() => plan(s.champion)} aria-label={`See the build for ${name(s.champion)}`}>Build</Button>}
      </div>
      <AnimatePresence initial={false}>{open && (
        <motion.div className="fold" initial={{ height: 0, opacity: 0 }} animate={{ height: 'auto', opacity: 1 }} exit={{ height: 0, opacity: 0 }}>
          <ul className="why">{s.reasons.slice(1).map((r) => <li key={r}>{r}</li>)}{s.risks.map((r) => <li key={r} className="risk">{r}</li>)}</ul>
          <Factors rows={s.factors} /><div className="row"><Button onClick={() => plan(s.champion)}>See build</Button><Button variant="ghost" onClick={() => openChampion(s.champion)}>Open champion page</Button></div>
        </motion.div>)}
      </AnimatePresence>
    </motion.li>
  )
}

function Picks() {
  const { analysis, draft, boot, synced } = useApp()
  if (!analysis) return <div className="skeletons"><i className="tall" /><i /><i /><i /></div>
  const acting = draft.mode === 'tournament' ? D.stepTarget(D.step(draft)) : null
  const over = draft.mode === 'tournament' && !acting
  const enemyTurn = !!acting && acting.side !== draft.side
  const own = draft.mode === 'soloq' ? draft[draft.side].find((_, i) => ['top', 'jungle', 'mid', 'adc', 'support'][i] === draft.role) : null
  const action = synced || over || (acting && acting.kind === 'ban') ? null : draft.mode === 'soloq' && own ? 'Swap to' : 'Lock'
  if (over || !analysis.picks.length) return <Empty title="Draft complete" text="Open Teams to compare both sides, or start the next game." />
  const [best, ...rest] = analysis.picks
  const intent = boot!.intents
  return (
    <>
      <div className="panel-note">
        <span>{enemyTurn ? 'What the enemy may want' : own ? `Alternatives for your ${ROLE_NAME[draft.role].toLowerCase()} pick` : draft.mode === 'soloq' ? `For you, ${ROLE_NAME[draft.role].toLowerCase()}` : 'For your open roles'}</span>
        <span className="select-inline">Plan<Select label="Plan" value={draft.intent} onChange={(id) => { useApp.setState({ draft: { ...draft, intent: id } }); void analyze() }} options={intent} /></span>
      </div>
      <Best key={best.champion} s={best} action={action} />
      <ul className="recs">{rest.map((s) => <Row key={s.champion} s={s} action={action} />)}</ul>
    </>
  )
}

function BanList() {
  const { analysis, draft, synced } = useApp()
  const name = useName()
  if (!analysis) return <div className="skeletons"><i /><i /><i /></div>
  const turn = draft.mode === 'tournament' ? D.stepTarget(D.step(draft)) : null
  const can = !synced && (draft.mode === 'soloq' ? draft.bans[draft.side].includes(null) : turn?.kind === 'ban' && turn.side === draft.side)
  return (
    <>
      <div className="panel-note"><span>Biggest threats still open</span></div>
      <ul className="recs">
        {analysis.bans.map((b) => (
          <li key={b.champion} className="rec"><div className="rec-line">
            <button type="button" className="rec-main" onClick={() => openChampion(b.champion)}>
              <Icon champion={b.champion} size={42} />
              <span className="rec-text"><b>{name(b.champion)}</b><small>{b.reasons.join('. ')}</small></span>
              <span className="rec-meta"><RoleIcon role={b.role} size={13} /></span><b className="rec-score">{b.score}</b>
            </button>
            {can && <Button onClick={() => lockSuggestion(b.champion, 'ban')} aria-label={`Ban ${name(b.champion)}`}>Ban</Button>}
          </div></li>
        ))}
      </ul>
      {!analysis.bans.length && <Empty title="No bans left to suggest" text="Every enemy role is already filled." />}
    </>
  )
}

const TRAITS: [Trait, string][] = [['frontline', 'Frontline'], ['engage', 'Engage'], ['cc', 'Crowd control'], ['peel', 'Peel'], ['dive', 'Dive'], ['poke', 'Poke'], ['pick', 'Picks'], ['early', 'Early game'], ['scaling', 'Scaling']]

function Teams() {
  const { analysis } = useApp()
  const name = useName()
  if (!analysis) return null
  const { comp, lanes } = analysis
  if (!comp.blue.picks && !comp.red.picks) return <Empty title="No teams to compare yet" text="Add picks and this shows how both compositions stack up." />
  const head = (side: TeamSide) => (
    <div className={`comp ${side}`}><h4>{side === 'blue' ? 'Blue' : 'Red'}</h4><p>{comp[side].tags.join(', ') || 'Still taking shape'}</p>
      {comp[side].warnings.map((w) => <small key={w} className="risk">{w}</small>)}
      {comp[side].picks > 0 && <div className="mix" data-tip={`${comp[side].magicShare}% magic damage`}><i style={{ width: `${comp[side].magicShare}%` }} /><small>{comp[side].magicShare}% magic</small><small>{100 - comp[side].magicShare}% physical</small></div>}</div>
  )
  return (
    <>
      <div className="comps">{head('blue')}{head('red')}</div>
      <ul className="mirror">
        {TRAITS.map(([t, label]) => {
          const a = comp.blue.totals[t], b = comp.red.totals[t]
          const max = Math.max(12, a, b)
          return <li key={t}><b>{a.toFixed(1)}</b><i className="bl"><motion.i animate={{ width: `${(a / max) * 100}%` }} /></i><span>{label}</span><i className="rd"><motion.i animate={{ width: `${(b / max) * 100}%` }} /></i><b>{b.toFixed(1)}</b></li>
        })}
      </ul>
      {!!lanes.length && <><div className="panel-note"><span>Lane by lane</span></div><ul className="lanes">
        {lanes.map((l) => (
          <li key={l.role}><Icon champion={l.blue} size={32} /><span><b className={l.edge > 0.3 ? 'blue' : l.edge < -0.3 ? 'red' : ''}>{l.games ? (Math.abs(l.edge) <= 0.3 ? 'Even' : `${name(l.edge > 0 ? l.blue : l.red)} favoured`) : 'No games yet'}</b>
            <small>{l.games ? `${name(l.blue)} won ${l.winRate}% of ${l.games}` : ROLE_NAME[l.role]}</small></span><Icon champion={l.red} size={32} /></li>
        ))}</ul></>}
    </>
  )
}

function Coach() {
  const { draft, settings, boot } = useApp()
  const [text, setText] = useState('')
  const [note, setNote] = useState('')
  const [status, setStatus] = useState('')
  const [busy, setBusy] = useState(false)
  const [source, setSource] = useState('')
  const [about, setAbout] = useState('')
  const call = useRef<AbortController | null>(null)
  const now = JSON.stringify(D.payload(draft))
  useEffect(() => () => call.current?.abort(), [])
  const ask = async () => {
    call.current?.abort()
    const mine = (call.current = new AbortController())
    setText(''); setNote(''); setSource(''); setStatus('Reading the draft'); setBusy(true); setAbout(now)
    try {
      await streamCoach(D.payload(draft), mine.signal, (e) => {
        if (mine.signal.aborted) return
        if (e.type === 'text') { setStatus(''); setText((t) => t + e.text) }
        if (e.type === 'note') setNote(e.text)
        if (e.type === 'status') setStatus(e.text)
        if (e.type === 'done') setSource(e.source)
      })
    } catch (e) { fail(e) } finally { if (call.current === mine) { setBusy(false); setStatus('') } }
  }
  const who = boot!.personalities.find((p) => p.id === settings.coach_personality)
  return (
    <div className="coach">
      {!text && !busy && <Empty title="Talk it through" text={`${who?.label ?? 'The coach'} explains the suggestions in plain words, using only what the engine knows.`}><Button variant="solid" onClick={ask}><Sparkles size={15} />Explain this draft</Button></Empty>}
      {(text || busy) && <>
        {about !== now && !busy && <p className="notice">The draft changed since this was written.</p>}
        {note && <p className="notice">{note}</p>}
        <div className="coach-text" aria-live="polite" aria-busy={busy}><Rich text={text} />{busy && <span className="caret" />}{status && <p className="dim">{status}</p>}</div>
        <div className="row">{busy ? <Button onClick={() => { call.current?.abort(); setBusy(false); setStatus('') }}><Square size={13} />Stop</Button> : <Button onClick={ask}><RotateCcw size={14} />Explain again</Button>}{source && source !== 'engine' && <small className="dim">Written by {source}</small>}</div>
      </>}
    </div>
  )
}

export function SidePanel() {
  const [tab, setTab] = useState<'picks' | 'bans' | 'teams' | 'coach'>('picks')
  const error = useApp((s) => s.analysisError)
  const kind = useApp((s) => (s.draft.mode === 'tournament' ? D.stepTarget(D.step(s.draft))?.kind : s.draft.target.kind))
  const turn = useApp((s) => (s.synced ? s.live.session?.turn : null))
  useEffect(() => { if (kind) setTab((t) => (t === 'picks' || t === 'bans' ? (kind === 'ban' ? 'bans' : 'picks') : t)) }, [kind])
  useEffect(() => { if (turn === 'ban') setTab('bans'); if (turn === 'pick') setTab('picks') }, [turn])
  return (
    <aside className="panel side" aria-label="Suggestions">
      <Segmented label="Panel" value={tab} onChange={setTab} options={[{ id: 'picks', label: 'Picks' }, { id: 'bans', label: 'Bans' }, { id: 'teams', label: 'Teams' }, { id: 'coach', label: 'Coach' }]} />
      <div className="side-scroll">
        {error && <div className="notice error">{error} <Button onClick={() => analyze()}>Try again</Button></div>}
        {tab === 'picks' && <Picks />}{tab === 'bans' && <BanList />}{tab === 'teams' && <Teams />}{tab === 'coach' && <Coach />}
      </div>
    </aside>
  )
}
