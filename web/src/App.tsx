import { Command, History, TriangleAlert, X, LayoutGrid, Database, Settings as Cog, Swords, Users } from 'lucide-react'
import { AnimatePresence, motion, MotionConfig } from 'motion/react'
import { useEffect, useMemo, useState } from 'react'
import { img } from './api'
import { ChampionPage, ChampionsPage } from './pages/Champions'
import { DraftPage } from './pages/Draft'
import { HistoryPage, ImportRecord, PoolPage } from './pages/Library'
import { DataPage, SettingsPage } from './pages/System'
import { boot, dismiss, go, openChampion, pollLive, redo, refreshData, reset, saveDraft, savePool, saveSettings, setMode, setRole, undo, updateMatches, useApp, type Page } from './store'
import { ROLE_NAME, ROLES } from './types'
import { Button, Icon, Modal, RoleIcon } from './ui/bits'
import { searchChampions } from './ui/Grid'
import { Tips } from './ui/Tips'

const NAV: { id: Page; label: string; icon: typeof Swords }[] = [
  { id: 'draft', label: 'Draft', icon: Swords }, { id: 'champions', label: 'Champions', icon: LayoutGrid }, { id: 'pool', label: 'Pool', icon: Users },
  { id: 'history', label: 'History', icon: History }, { id: 'data', label: 'Match data', icon: Database }, { id: 'settings', label: 'Settings', icon: Cog },
]
const Mark = () => <svg viewBox="0 0 40 40" width="26" height="26" aria-hidden><path d="M2 2h16v24L2 38z" fill="var(--blue)" /><path d="M38 2H22v24l16 12z" fill="var(--red)" /></svg>

function Top() {
  const { page, data, live, synced } = useApp()
  return (
    <header className="top">
      <button type="button" className="brand" onClick={() => go('draft')} aria-label="League Draft Assistant, go to draft"><Mark /><b>Draft Assistant</b></button>
      <nav aria-label="Main">{NAV.map(({ id, label, icon: I }) => {
        const on = page === id
        return <button key={id} type="button" className={on ? 'on' : ''} aria-current={on ? 'page' : undefined} onClick={() => go(id)}><I size={16} aria-hidden />{label}{on && <motion.i layoutId="nav" className="nav-line" transition={{ type: 'spring', stiffness: 480, damping: 40 }} />}</button>
      })}</nav>
      <span className="grow" />
      {data.collector.running && <button type="button" className="live" onClick={() => go('data')}><i />{data.total.toLocaleString()} matches</button>}
      {live.state !== 'offline' && <span className="live ok"><i />{synced ? 'Live' : 'Client connected'}</span>}
      <span className="patch">Patch {data.patch}</span>
      <Button className="cmd" onClick={() => useApp.setState({ palette: true })}><Command size={14} />Search<kbd>Ctrl K</kbd></Button>
    </header>
  )
}

function Outdated() {
  const { data, page } = useApp()
  const [hidden, setHidden] = useState('')
  const [busy, setBusy] = useState(false)
  const onData = page === 'data'
  if (!data.outdated.length || (hidden === data.patch && !onData)) return null
  const collecting = data.collector.running
  const next = collecting ? 'Newer matches are being collected and take over once there are enough.'
    : !onData ? 'Win rates, builds and runes may be wrong for the current game.'
    : data.keyState === 'ok' ? 'Press Collect matches to update.' : 'Paste a new Riot key below, then press Collect matches.'
  return (
    <div className="outdated" role="status">
      <TriangleAlert size={17} aria-hidden />
      <p><b>Your match data is from {data.outdated.length > 1 ? 'patches' : 'patch'} {[...data.outdated].reverse().join(' and ')}. The game is on {data.patch}.</b> {next}</p>
      {!onData && <><Button disabled={busy} onClick={async () => { setBusy(true); await updateMatches(); setBusy(false) }}>{collecting ? 'See progress' : 'Update match data'}</Button>
        <Button variant="ghost" className="square" onClick={() => setHidden(data.patch)} aria-label="Hide until the next patch or restart" data-tip="Hide until the next patch or restart"><X size={16} /></Button></>}
    </div>
  )
}

function Palette() {
  const { boot: b, draft } = useApp()
  const [q, setQ] = useState('')
  const [at, setAt] = useState(0)
  const close = () => useApp.setState({ palette: false })
  const items = useMemo(() => {
    const actions = [
      ...NAV.map((n) => ({ id: n.id, label: `Go to ${n.label}`, icon: <n.icon size={18} />, run: () => go(n.id) })),
      { id: 'soloq', label: 'Start a solo queue draft', icon: <Swords size={18} />, run: () => { go('draft'); setMode('soloq') } },
      { id: 'tour', label: 'Start a tournament draft', icon: <Swords size={18} />, run: () => { go('draft'); setMode('tournament') } },
      { id: 'clear', label: 'Clear the draft', icon: <Swords size={18} />, run: () => { go('draft'); reset() } },
      { id: 'save', label: 'Save the draft', icon: <History size={18} />, run: () => { close(); void saveDraft() } },
      ...ROLES.map((r) => ({ id: `r${r}`, label: `Play ${ROLE_NAME[r]}`, icon: <RoleIcon role={r} size={18} />, run: () => { go('draft'); setRole(r) } })),
    ]
    const words = q.toLowerCase().trim()
    const found = actions.filter((a) => a.label.toLowerCase().includes(words))
    if (!words) return found
    return [...searchChampions(b!.champions, q).slice(0, 7).map((c) => ({ id: `c${c.key}`, label: c.name, icon: <Icon champion={c.key} size={28} />, run: () => openChampion(c.key) })), ...found]
  }, [q, b, draft.mode])
  useEffect(() => { document.querySelector('.palette [aria-selected=true]')?.scrollIntoView({ block: 'nearest' }) }, [at])
  return (
    <Modal onClose={close} label="Search and commands" className="palette">
      <input autoFocus value={q} onChange={(e) => { setQ(e.target.value); setAt(0) }} placeholder="Champion or command" autoComplete="off" spellCheck={false} aria-label="Champion or command" role="combobox" aria-expanded aria-controls="palette-list" aria-activedescendant={items[at] ? `p-${items[at].id}` : undefined}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') { e.preventDefault(); setAt((i) => Math.min(items.length - 1, i + 1)) }
          if (e.key === 'ArrowUp') { e.preventDefault(); setAt((i) => Math.max(0, i - 1)) }
          if (e.key === 'Enter') { e.preventDefault(); items[at]?.run() }
        }} />
      <ul id="palette-list" role="listbox">{items.map((x, i) => <li key={x.id} id={`p-${x.id}`} role="option" aria-selected={i === at} onMouseMove={() => setAt(i)} onClick={x.run}>{x.icon}<span>{x.label}</span></li>)}{!items.length && <li className="dim">Nothing matches.</li>}</ul>
    </Modal>
  )
}

function Welcome() {
  const { settings, pool, boot: b } = useApp()
  const [stage, setStage] = useState(0)
  const role = settings.role
  const list = b!.champions.filter((c) => c.roles.includes(role))
  const done = () => void saveSettings({ onboarded: true })
  return (
    <Modal onClose={done} label="Welcome" className="welcome">
      {stage === 0 ? <>
        <h2>What do you play?</h2><p className="dim">Suggestions follow your role. You can change it any time.</p>
        <div className="role-pick">{ROLES.map((r) => <button key={r} type="button" aria-pressed={r === role} className={r === role ? 'on' : ''} onClick={() => setRole(r)}><RoleIcon role={r} size={34} /><b>{ROLE_NAME[r]}</b></button>)}</div>
        <footer><Button variant="ghost" onClick={done}>Skip</Button><Button variant="solid" onClick={() => setStage(1)}>Continue</Button></footer>
      </> : <>
        <h2>Your {ROLE_NAME[role].toLowerCase()} champions</h2><p className="dim">Pick the ones you are comfortable on, or import your ranked record.</p><ImportRecord compact />
        <div className="tiles">{list.map((c) => { const on = pool[role].includes(c.key); return <button key={c.key} type="button" aria-pressed={on} className={`tile ${on ? 'chosen' : ''}`} onClick={() => savePool(role, on ? pool[role].filter((k) => k !== c.key) : [...pool[role], c.key])}><span className="tile-art"><Icon champion={c.key} size={64} /></span><span className="tile-name">{c.name}</span></button> })}</div>
        <footer><Button variant="ghost" onClick={() => setStage(0)}>Back</Button><Button variant="solid" onClick={done}>Start drafting</Button></footer>
      </>}
    </Modal>
  )
}

function Backdrop() {
  const { page, draft, analysis, detail } = useApp()
  const own = draft.mode === 'soloq' ? draft[draft.side][ROLES.indexOf(draft.role)]?.champion : undefined
  const key = page === 'draft' && detail === null ? own ?? analysis?.picks[0]?.champion ?? draft[draft.side].filter(Boolean).at(-1)?.champion : undefined
  return <div className="backdrop" aria-hidden><AnimatePresence>{key && <motion.img key={key} src={img('splash', key)} alt="" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.9 }} />}</AnimatePresence></div>
}

export function App() {
  const { boot: b, bootError, page, detail, palette, toasts, settings } = useApp()
  useEffect(() => { void boot() }, [])
  useEffect(() => {
    const live = setInterval(pollLive, 1000)
    const data = setInterval(() => { if (useApp.getState().boot) void refreshData() }, 15000)
    const key = (e: KeyboardEvent) => {
      const s = useApp.getState()
      if (!s.boot) return
      const mod = e.ctrlKey || e.metaKey
      const k = e.key.toLowerCase()
      if (mod && k === 'k') { e.preventDefault(); useApp.setState({ palette: !s.palette }) }
      const field = e.target as HTMLInputElement
      const editing = /INPUT|TEXTAREA/.test(field.tagName) && !!field.value
      if (s.page !== 'draft' || s.detail || s.palette || editing) { if (e.key === 'Escape' && s.detail && !s.palette) openChampion(null); return }
      if (mod && k === 'z' && !e.shiftKey) { e.preventDefault(); undo() }
      if (mod && (k === 'y' || (k === 'z' && e.shiftKey))) { e.preventDefault(); redo() }
    }
    window.addEventListener('keydown', key)
    return () => { clearInterval(live); clearInterval(data); window.removeEventListener('keydown', key) }
  }, [])
  if (bootError) return <div className="splash"><Mark /><h2>The app could not start</h2><p>{bootError}</p><Button variant="solid" onClick={boot}>Try again</Button></div>
  if (!b) return <div className="splash loading"><Mark /></div>
  return (
    <MotionConfig reducedMotion={settings.motion === 'reduced' ? 'always' : 'user'}>
      <div className="app" data-motion={settings.motion}>
        <Backdrop /><Top /><div><Outdated /></div><Tips />
        {detail !== null ? <ChampionPage champion={detail} /> : <motion.div key={page} className="view" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.2 }}>
          {page === 'draft' && <DraftPage />}{page === 'champions' && <ChampionsPage />}{page === 'pool' && <PoolPage />}{page === 'history' && <HistoryPage />}{page === 'data' && <DataPage />}{page === 'settings' && <SettingsPage />}
        </motion.div>}
        <AnimatePresence>{palette && <Palette />}{!settings.onboarded && !palette && <Welcome />}</AnimatePresence>
        <div className="toasts" role="status">{<AnimatePresence>{toasts.map((t) => <motion.div layout key={t.id} className={`toast ${t.tone}`} initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 10 }}><span>{t.text}</span>{t.action && <button type="button" onClick={() => { t.action!.run(); dismiss(t.id) }}>{t.action.label}</button>}</motion.div>)}</AnimatePresence>}</div>
      </div>
    </MotionConfig>
  )
}
