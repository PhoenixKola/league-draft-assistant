import { Redo2, Save, Share, Trash2, Undo2 } from 'lucide-react'
import * as D from '../draft'
import { commit, pauseSync, redo, reset, saveDraft, setMode, setRole, toast, undo, useApp } from '../store'
import { ROLE_NAME, ROLES, type Side } from '../types'
import { Button, RoleIcon, Segmented, useName } from '../ui/bits'
import { Planner } from '../ui/Planner'
import { SidePanel } from '../ui/Side'
import { Stage } from '../ui/Stage'

export function DraftPage() {
  const { draft, past, future, synced, analysis, boot, panel } = useApp()
  const name = useName()
  const copy = async () => {
    const team = (s: Side) => draft[s].filter(Boolean).map((p) => name(p!.champion)).join(', ') || 'none'
    const bans = [...draft.bans.blue, ...draft.bans.red].filter(Boolean).map((b) => name(b!)).join(', ') || 'none'
    const lines = [`Draft, patch ${boot!.patch}`, `Blue: ${team('blue')}`, `Red: ${team('red')}`, `Bans: ${bans}`]
    if (analysis?.edge != null) lines.push(`Draft edge: Blue ${analysis.edge.toFixed(1)}, Red ${(100 - analysis.edge).toFixed(1)}`)
    if (analysis?.picks.length) lines.push(`Suggested: ${analysis.picks.slice(0, 3).map((p) => `${name(p.champion)} (${p.score}, ${p.reasons[0]})`).join('; ')}`)
    try { await navigator.clipboard.writeText(lines.join('\n')); toast('Draft copied as text.') } catch { toast('Copying is blocked here.', undefined, 'error') }
  }
  return (
    <main className={`draft-page ${panel === 'build' ? 'planning' : ''}`}>
      <div className="toolbar">
        <Segmented label="Draft mode" value={draft.mode} onChange={setMode} disabled={synced} options={[{ id: 'soloq', label: 'Solo queue' }, { id: 'tournament', label: 'Tournament' }]} />
        <Segmented label="Your side" value={draft.side} onChange={(s) => commit(D.changeSide(draft, s))} disabled={synced} options={[{ id: 'blue', label: 'Blue' }, { id: 'red', label: 'Red' }]} />
        {draft.mode === 'soloq' && <Segmented label="Your role" value={draft.role} onChange={setRole} disabled={synced} options={ROLES.map((r) => ({ id: r, label: <><RoleIcon role={r} size={15} />{ROLE_NAME[r]}</> }))} />}
        {draft.mode === 'tournament' && !!draft.series.length && <span className="chip">Fearless, game {draft.series.length + 1}: {draft.series.flat().length} champions locked</span>}
        <span className="grow" />
        {synced ? <span className="live"><i />Following your client<Button variant="ghost" onClick={pauseSync}>Pause</Button></span> : <>
          <Button variant="ghost" className="square" onClick={undo} disabled={!past.length} aria-label="Undo" data-tip="Undo (Ctrl+Z)"><Undo2 size={17} /></Button>
          <Button variant="ghost" className="square" onClick={redo} disabled={!future.length} aria-label="Redo" data-tip="Redo (Ctrl+Y)"><Redo2 size={17} /></Button>
          <Button variant="ghost" onClick={reset} disabled={D.isEmpty(draft) && !draft.series.length}><Trash2 size={15} />Clear</Button></>}
        <Button variant="ghost" onClick={copy} disabled={D.isEmpty(draft)}><Share size={15} />Copy</Button>
        <Button onClick={() => saveDraft()} disabled={![...draft.blue, ...draft.red].some(Boolean)}><Save size={15} />Save</Button>
      </div>
      <Stage />
      <div className="work"><Planner /><SidePanel /></div>
    </main>
  )
}
