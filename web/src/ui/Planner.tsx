import { useEffect, useMemo } from 'react'
import * as D from '../draft'
import { plan, useApp } from '../store'
import { ROLES } from '../types'
import { Empty, Icon, Segmented, useName } from './bits'
import { BuildView } from './Build'
import { Grid } from './Grid'

/** The user's own champion in this draft, if there is one. */
const ownPick = (d: D.Draft) => (d.mode === 'soloq' ? d[d.side][ROLES.indexOf(d.role)]?.champion ?? null : null)

export function Planner() {
  const { draft, panel, focus, analysis, pool, synced } = useApp()
  const name = useName()
  const own = ownPick(draft)
  useEffect(() => { useApp.setState({ focus: null }) }, [own])
  const options = useMemo(() => {
    const used = D.taken(draft)
    const ideas = [...(analysis?.picks ?? []).slice(0, 5).map((p) => p.champion), ...pool[draft.role]].filter((k) => !used.has(k))
    const team = draft.mode === 'tournament' ? draft[draft.side].flatMap((s) => (s ? [s.champion] : [])) : []
    return [...new Set([...(own ? [own] : []), ...team, ...(focus ? [focus] : []), ...ideas])].slice(0, 11)
  }, [draft, analysis, pool, own, focus])
  const shown = focus ?? own ?? options[0]
  const role = draft.mode === 'soloq' ? draft.role : analysis?.picks.find((p) => p.champion === shown)?.role

  useEffect(() => {
    if (panel !== 'build') return
    const key = (e: KeyboardEvent) => {
      const s = useApp.getState()
      if (s.palette || s.detail || e.ctrlKey || e.metaKey || e.altKey || (e.target as HTMLElement).closest('input,[role=dialog]')) return
      if (/^[a-z0-9]$/i.test(e.key)) { e.preventDefault(); useApp.setState({ panel: 'grid', typed: e.key }) }
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [panel])

  return (
    <section className="panel planner" aria-label="Planner">
      <div className="planner-bar">
        <Segmented label="Planner view" value={panel} onChange={(p) => useApp.setState({ panel: p })} options={[{ id: 'build', label: 'Build' }, { id: 'grid', label: 'Champions' }]} />
        {panel === 'build' && <div className="plan-strip" role="radiogroup" aria-label="Champion to plan">
          {options.map((k) => <button key={k} type="button" role="radio" aria-checked={k === shown} className={`${k === shown ? 'on' : ''} ${k === own ? 'own' : ''}`} aria-label={name(k)} data-tip={k === own ? `${name(k)}, your pick` : name(k)} onClick={() => plan(k)}><Icon champion={k} size={36} /></button>)}
        </div>}
        {panel === 'grid' && synced && <span className="dim">Choose any champion to see its build.</span>}
      </div>
      {panel === 'grid' ? <Grid /> : shown ? <div className="build-scroll"><BuildView champion={shown} role={role} inDraft /></div>
        : <Empty title="Nothing to plan yet" text="Pick a champion to see its runes and items." />}
    </section>
  )
}
