import { AnimatePresence, motion } from 'motion/react'
import { useState } from 'react'
import { X } from 'lucide-react'
import { img } from '../api'
import * as D from '../draft'
import { commit, lock, setTarget, useApp } from '../store'
import { ROLE_NAME, ROLES, type Role, type Side } from '../types'
import { RoleIcon, useName } from './bits'

const same = (a: D.Target, side: Side, kind: string, index: number, first: number) =>
  a.side === side && a.kind === kind && (a.index === index || (a.index === null && index === first))

function PickSlot({ side, index, role, inferred, order }: { side: Side; index: number; role: Role | null; inferred: boolean; order: number }) {
  const { draft, preview, synced, live } = useApp()
  const name = useName()
  const [over, setOver] = useState(false)
  const slot = draft[side][index]
  const complete = draft.mode === 'tournament' && D.step(draft) === 20
  const firstOpen = draft.mode === 'soloq'
    ? draft[side].findIndex((s, i) => !s && (side !== draft.side || ROLES[i] !== draft.role)) : draft[side].indexOf(null)
  const liveSlot = synced ? live.session?.[side][index] : null
  const active = synced ? liveSlot?.acting === 'pick' && !liveSlot.locked : !complete && !slot && same(draft.target, side, 'pick', index, firstOpen < 0 ? draft[side].indexOf(null) : firstOpen)
  const mine = draft.mode === 'soloq' && side === draft.side && role === draft.role
  const hovering = !!liveSlot && !liveSlot.locked && !!slot
  const ghost = active && preview && !slot ? preview : null
  const label = slot ? name(slot.champion) : draft.mode === 'soloq' && role ? ROLE_NAME[role] : `${side === 'blue' ? 'B' : 'R'}${index + 1}`

  const drop = (e: React.DragEvent) => {
    e.preventDefault()
    setOver(false)
    const from = e.dataTransfer.getData('text/slot')
    if (from) {
      const [s, i] = from.split(':')
      if (s === side && +i !== index) commit(D.swap(draft, side, +i, index))
    } else {
      const champion = +e.dataTransfer.getData('text/champion')
      if (champion) lock(champion, { side, kind: 'pick', index })
    }
  }
  const nextRole = () => {
    const at = role ? ROLES.indexOf(role) : -1
    commit(D.setSlotRole(draft, side, index, ROLES[(at + 1) % 5]))
  }

  return (
    <div className={`slot ${side} ${slot ? 'filled' : ''} ${active ? 'active' : ''} ${mine ? 'mine' : ''} ${over ? 'over' : ''} ${hovering ? 'hovering' : ''}`} style={{ order }}
      onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)} onDrop={drop}>
      <button type="button" className="slot-hit" draggable={!!slot && !synced} aria-label={slot ? `${label}, ${side} team. Select slot` : `${label}, ${side} team, empty. Select slot`}
        onDragStart={(e) => e.dataTransfer.setData('text/slot', `${side}:${index}`)} onClick={() => setTarget({ side, kind: 'pick', index })} />
      <AnimatePresence mode="popLayout">
        {slot && (
          <motion.div key={slot.champion} className="art" initial={{ clipPath: 'inset(100% 0 0 0)', scale: 1.18, filter: 'brightness(2.2)' }}
            animate={{ clipPath: 'inset(0% 0 0 0)', scale: 1, filter: 'brightness(1)' }} exit={{ opacity: 0, scale: 1.04 }} transition={{ duration: 0.55, ease: [0.16, 1, 0.3, 1] }}>
            <img src={img('loading', slot.champion)} alt="" draggable={false} />
          </motion.div>
        )}
      </AnimatePresence>
      {slot && <motion.i key={`f${slot.champion}`} className="sweep" initial={{ y: '100%', opacity: 1 }} animate={{ y: '-110%', opacity: 0 }} transition={{ duration: 0.7, ease: 'easeOut' }} />}
      {ghost && <motion.div className="art ghost" key={`g${ghost}`} initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.12 }}><img src={img('loading', ghost)} alt="" /></motion.div>}
      {!slot && !ghost && <span className="slot-mark">{draft.mode === 'soloq' && role ? <RoleIcon role={role} size={26} /> : <b>{side === 'blue' ? 'B' : 'R'}{index + 1}</b>}</span>}
      <div className="slot-foot">
        {slot && role && (draft.mode === 'tournament'
          ? <button type="button" className={`role-tag ${inferred ? 'inferred' : ''}`} onClick={nextRole} data-tip={inferred ? 'Likely role. Click to change' : 'Click to change role'} aria-label={`Role: ${ROLE_NAME[role]}. Change role`}><RoleIcon role={role} size={12} />{ROLE_NAME[role]}</button>
          : <span className="role-tag"><RoleIcon role={role} size={12} />{ROLE_NAME[role]}</span>)}
        <span className="slot-name">{ghost ? name(ghost) : label}</span>
        {mine && <span className="you">You</span>}
      </div>
      {slot && !synced && <button type="button" className="slot-x" aria-label={`Remove ${label}`} onClick={() => commit(D.clear(draft, side, 'pick', index))}><X size={14} /></button>}
    </div>
  )
}

function Bans({ side }: { side: Side }) {
  const { draft, synced, preview } = useApp()
  const name = useName()
  return (
    <div className={`bans ${side}`} aria-label={`${side} bans`}>
      {draft.bans[side].map((b, i) => {
        const active = b === null && !synced && same(draft.target, side, 'ban', i, draft.bans[side].indexOf(null)) && !(draft.mode === 'tournament' && D.step(draft) === 20)
        return (
          <button key={i} type="button" className={`ban ${b !== null ? 'filled' : ''} ${active ? 'active' : ''}`}
            onClick={() => (b !== null && !synced ? commit(D.clear(draft, side, 'ban', i)) : setTarget({ side, kind: 'ban', index: i }))}
            onDragOver={(e) => e.preventDefault()} onDrop={(e) => { const c = +e.dataTransfer.getData('text/champion'); if (c) lock(c, { side, kind: 'ban', index: i }) }}
            data-tip={b ? `${name(b)} (click to remove)` : b === D.NO_BAN ? 'No ban' : undefined} aria-label={b ? `Banned ${name(b)}. Remove` : b === D.NO_BAN ? 'No ban. Remove' : `Ban ${i + 1}, ${side} team, empty`}>
            {b ? <motion.img initial={{ scale: 1.5, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={{ duration: 0.3 }} src={img('icon', b)} alt="" /> : active && preview ? <img className="ghost" src={img('icon', preview)} alt="" /> : null}
          </button>
        )
      })}
    </div>
  )
}

function Center() {
  const { draft, analysis, synced, live } = useApp()
  const at = D.step(draft)
  const tournament = draft.mode === 'tournament'
  const target = tournament ? D.stepTarget(at) : draft.target
  const edge = analysis?.edge ?? null
  const session = synced ? live.session : null
  let head = 'Solo queue', sub = ''
  if (session) {
    head = session.turn ? (session.turn === 'ban' ? 'Your ban' : 'Your pick') : 'Champion select'
    sub = session.timeLeft > 0 ? `${session.timeLeft}s` : ''
  } else if (tournament) {
    head = target ? `${target.side === draft.side ? 'Your' : 'Enemy'} ${target.kind}` : 'Draft complete'
    sub = target ? `${D.phaseName(at)}, step ${at + 1} of 20` : `Game ${draft.series.length + 1}`
  } else if (D.isFull(draft)) {
    head = 'Draft complete'
  } else if (target) {
    head = `${target.side === draft.side ? 'Your team' : 'Enemy'} ${target.kind}`
    sub = 'Choose a champion'
  }
  return (
    <div className="center">
      <motion.div key={head} className={`turn ${target?.side ?? ''}`} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}><b>{head}</b><span>{sub}</span></motion.div>
      <div className="edge" data-tip={edge === null ? undefined : 'Estimated from win rates, lane matchups and pairings in collected matches. Picks alone, not player skill.'}>
        {edge === null ? <p className="edge-none">{!analysis?.hasData ? 'Add match data to see the draft edge' : 'Draft edge appears once both teams have a pick'}</p> : (
          <>
            <div className="edge-nums"><b className="blue">{edge.toFixed(1)}</b><b className="red">{(100 - edge).toFixed(1)}</b></div>
            <div className="edge-bar"><motion.i animate={{ width: `${edge}%` }} transition={{ type: 'spring', stiffness: 120, damping: 20 }} /></div>
            <small>Draft edge</small>
          </>
        )}
      </div>
    </div>
  )
}

export function Stage() {
  const draft = useApp((s) => s.draft)
  const analysis = useApp((s) => s.analysis)
  const synced = useApp((s) => s.synced)
  const roleOf = (side: Side, i: number): [Role | null, boolean] => {
    const slot = draft[side][i]
    if (slot?.role) return [slot.role, false]
    if (!slot) return [draft.mode === 'soloq' && !(synced && side !== draft.side) ? ROLES[i] : null, false]
    return [analysis?.roles[side][draft[side].slice(0, i).filter(Boolean).length] ?? null, true]
  }
  const team = (side: Side) => {
    const seats = [0, 1, 2, 3, 4].map((i) => roleOf(side, i))
    // The client lists enemies in pick order. Show them by likely role, so lanes line up with your team.
    if (synced && side !== draft.side) {
      const open = ROLES.filter((r) => !seats.some(([role]) => role === r))
      seats.forEach((seat, i) => { if (!draft[side][i]) seats[i] = [open.shift() ?? null, true]; else if (!seat[0]) seats[i] = [null, true] })
    }
    return (
      <div className={`team ${side}`}>
        {seats.map(([role, inferred], i) => <PickSlot key={i} side={side} index={i} role={role} inferred={inferred} order={draft.mode === 'soloq' && role ? ROLES.indexOf(role) : i} />)}
      </div>
    )
  }
  return (
    <section className="stage" aria-label="Draft board">
      <div className="ban-row"><Bans side="blue" /><span className="side-name blue">Blue{draft.side === 'blue' && <em>Your side</em>}</span><span className="side-name red">{draft.side === 'red' && <em>Your side</em>}Red</span><Bans side="red" /></div>
      <div className="teams">{team('blue')}<Center />{team('red')}</div>
    </section>
  )
}
