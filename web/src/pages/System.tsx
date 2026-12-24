import { useEffect, useState } from 'react'
import { motion } from 'motion/react'
import { api } from '../api'
import { fail, refreshData, saveSettings, setData, toast, useApp } from '../store'
import { ROLE_NAME, ROLES, type Backtest, type Settings } from '../types'
import { Button, RoleIcon, Segmented } from '../ui/bits'
import { Select } from '../ui/Select'

const REGION: Record<string, string> = { europe: 'Europe', americas: 'Americas', asia: 'Korea and Japan', sea: 'Southeast Asia' }
const KEY = { none: 'No key added', unchecked: 'Key added, not checked yet', ok: 'Key works', waiting: 'Waiting for Riot to activate this key', rejected: 'This key has expired or is not valid' }

export function KeyForm() {
  const { data } = useApp()
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      const saved = await api.setKey(key)
      setData(saved); setKey('')
      toast(saved.keyState === 'ok' ? 'Riot key saved and working.' : 'Key saved. Riot can take a few minutes to activate a new key, so the app keeps checking.')
    } catch (err) { fail(err); void refreshData() } finally { setBusy(false) }
  }
  return (
    <form className="row" onSubmit={submit}>
      <span className={`state ${data.keyState}`}><i />{KEY[data.keyState]}</span>
      <input className="field wide" type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} placeholder={data.keyState === 'none' ? 'Paste RGAPI key' : 'Paste a new key to replace it'} aria-label="Riot API key" />
      <Button type="submit" variant={key ? 'solid' : 'quiet'} disabled={!key || busy}>{busy ? 'Checking' : 'Save key'}</Button>
      {data.keyState !== 'none' && !key && <Button disabled={busy} onClick={async () => { setBusy(true); try { setData(await api.checkKey()) } catch (e) { fail(e); void refreshData() } finally { setBusy(false) } }}>Check key</Button>}
    </form>
  )
}

export function DataPage() {
  const { data, boot, live, settings } = useApp()
  const [regions, setRegions] = useState<string[]>(boot!.regions)
  const [tier, setTier] = useState(data.collector.tier || 'MASTER+')
  const [busy, setBusy] = useState(false)
  const [test, setTest] = useState<Backtest | null>(null)
  const [testing, setTesting] = useState(false)
  const c = data.collector
  useEffect(() => { void refreshData(); const t = setInterval(refreshData, 2500); return () => clearInterval(t) }, [])
  const act = async (f: () => Promise<typeof data>) => { setBusy(true); try { setData(await f()) } catch (e) { fail(e); void refreshData() } finally { setBusy(false) } }
  const goal = 20000
  return (
    <main className="page narrow">
      <header className="page-head"><div><h1>Match data</h1><p>Real ranked games power win rates, counters and the draft edge. More games means sharper answers.</p></div></header>
      <section className="block big">
        <div className="count"><b>{(data.activeMatches || data.total).toLocaleString()}</b><span>matches in use{data.activePatches.length ? `, patches ${data.activePatches.join(' and ')}` : ''}</span></div>
        <div className="progress" role="progressbar" aria-valuenow={Math.min(100, Math.round((data.total / goal) * 100))} aria-valuemin={0} aria-valuemax={100} aria-label="Match data collected"><motion.i animate={{ width: `${Math.min(100, (data.total / goal) * 100)}%` }} /></div>
        <p className="dim">{data.activeMatches < data.minimum ? `Statistics switch on at ${data.minimum.toLocaleString()} matches.` : `${data.laneMatchups.toLocaleString()} lane matchups seen, ${data.laneMatchups50.toLocaleString()} with 50 games or more. Around ${goal.toLocaleString()} matches gives solid coverage of common lanes.`}{!!data.builds && ` Runes and items come from ${data.builds.toLocaleString()} of them.`}</p>
        {c.running ? <div className="row"><span className="live"><i />{c.stopping ? 'Stopping' : `Collecting: ${c.added.toLocaleString()} new this session`}</span><Button onClick={() => act(api.stopCollect)} disabled={busy || c.stopping}>Stop</Button></div> : <>
          <div className="row checks">{boot!.regions.map((r) => <label key={r} className="check"><input type="checkbox" checked={regions.includes(r)} onChange={() => setRegions(regions.includes(r) ? regions.filter((x) => x !== r) : [...regions, r])} />{REGION[r]}</label>)}</div>
          <div className="row"><span className="select-inline">Rank<Select label="Rank" value={tier} onChange={setTier} options={boot!.tiers.map((t) => ({ id: t, label: t === 'MASTER+' ? 'Master and above' : t[0] + t.slice(1).toLowerCase() }))} /></span>
            <Button variant="solid" disabled={busy || !regions.length || data.keyState === 'none'} onClick={() => act(() => api.collect(regions, tier))}>{busy ? 'Starting' : 'Collect matches'}</Button></div></>}
        {c.error && <p className="notice error">{c.error}</p>}
      </section>
      <section className="block"><h3>Riot API key</h3><p className="dim">Only needed to collect new matches or import your record. Drafting, builds and live sync work without it. It is stored only in this app's .env file. Development keys expire after 24 hours, but matches you already collected stay. Get a key at developer.riotgames.com.</p><KeyForm /></section>
      <section className="block"><h3>How good are the predictions?</h3><p className="dim">Hides a fifth of the matches, learns from the rest, then predicts who won from picks alone.</p>
        <Button disabled={testing || data.total < 200} onClick={async () => { setTesting(true); try { setTest(await api.backtest()) } catch (e) { fail(e) } finally { setTesting(false) } }}>{testing ? 'Testing' : 'Run the test'}</Button>
        {test && (test.ok ? <><dl className="stats"><div><dt>Correct</dt><dd>{test.accuracy}%<small>±{test.margin}</small></dd></div><div><dt>Always guessing one side</dt><dd>{test.baseline}%</dd></div>{test.confidentAccuracy != null && <div><dt>When confident</dt><dd>{test.confidentAccuracy}%<small>{test.confidentCount} games</small></dd></div>}<div><dt>Unseen matches</dt><dd>{test.tested!.toLocaleString()}</dd></div></dl>
          <p className="dim">{test.accuracy! - test.margin! > test.baseline! ? 'Better than guessing, beyond what luck explains.' : 'Not clearly better than guessing yet. Collect more matches.'} Drafts decide only a small part of a game, so numbers in the mid-50s are realistic.</p></> : <p className="notice">{test.message}</p>)}
      </section>
      <section className="block"><h3>League client</h3><p className="dim">Follows champion select automatically. It reads picks and bans, never player names, and it never picks or bans for you. The only thing it can change is its own rune page, when you ask.</p>
        <div className="row"><span className={`state ${!settings.live_sync ? '' : live.state === 'offline' ? 'none' : 'ok'}`}><i />{!settings.live_sync ? 'Turned off' : live.state === 'offline' ? 'Waiting for the client to open' : live.state === 'idle' ? 'Connected, waiting for champion select' : 'In champion select'}</span>
          <Button onClick={() => saveSettings({ live_sync: !settings.live_sync })}>{settings.live_sync ? 'Turn off' : 'Turn on'}</Button></div></section>
    </main>
  )
}

export function SettingsPage() {
  const { settings, boot } = useApp()
  const [ai, setAi] = useState<{ online: boolean; models: string[] } | null>(null)
  const [comfort, setComfort] = useState(settings.comfort_weight)
  useEffect(() => { api.coachStatus().then(setAi, fail) }, [])
  const set = (c: Partial<Settings>) => void saveSettings(c)
  return (
    <main className="page narrow">
      <header className="page-head"><div><h1>Settings</h1><p>Changes save as you make them.</p></div></header>
      <section className="block rows"><h3>Drafting</h3>
        <div><span>Main role<small>Used when you start a new draft</small></span><Segmented label="Main role" value={settings.role} onChange={(role) => set({ role })} options={ROLES.map((r) => ({ id: r, label: <RoleIcon role={r} />, title: ROLE_NAME[r] }))} /></div>
        <div><span>Send runes when I lock in<small>Puts the most used page in your client. Your own pages are never changed.</small></span><Segmented label="Send runes when I lock in" value={settings.auto_runes ? 'on' : 'off'} onChange={(v) => set({ auto_runes: v === 'on' })} options={[{ id: 'on', label: 'On' }, { id: 'off', label: 'Off' }]} /></div>
        <div><label htmlFor="comfort">Comfort<small>How strongly your own champions are favoured</small></label><span className="row"><input id="comfort" type="range" min={0} max={1} step={0.1} value={comfort} style={{ '--fill': `${comfort * 100}%` } as React.CSSProperties} onChange={(e) => setComfort(+e.target.value)} onPointerUp={() => set({ comfort_weight: comfort })} onKeyUp={() => set({ comfort_weight: comfort })} /><b className="num">{Math.round(comfort * 100)}%</b></span></div>
      </section>
      <section className="block rows"><h3>Coach</h3>
        <div><span>Voice<small>{boot!.personalities.find((p) => p.id === settings.coach_personality)?.text}</small></span><Select label="Voice" value={settings.coach_personality} onChange={(coach_personality) => set({ coach_personality })} options={boot!.personalities.map((p) => ({ id: p.id, label: p.label, hint: p.text }))} /></div>
        <div><span>Local AI<small>{!ai ? 'Checking Ollama' : ai.online ? (ai.models.length ? 'Ollama is running' : 'Ollama is running but has no models') : 'Ollama is not running. The coach still writes a summary without it.'}</small></span><Segmented label="Local AI" value={settings.ollama_mode} onChange={(ollama_mode) => set({ ollama_mode })} options={[{ id: 'gpu', label: 'GPU only' }, { id: 'best', label: 'Any hardware' }, { id: 'off', label: 'Off' }]} /></div>
        {!!ai?.models.length && <div><span>Model</span><Select label="Model" value={ai.models.includes(settings.ollama_model) ? settings.ollama_model : ai.models[0]} onChange={(ollama_model) => set({ ollama_model })} options={ai.models.map((m) => ({ id: m, label: m }))} /></div>}
      </section>
      <section className="block rows"><h3>Feel</h3>
        <div><span>Sounds<small>Short cues when a pick or ban locks</small></span><Segmented label="Sounds" value={settings.sound ? 'on' : 'off'} onChange={(v) => set({ sound: v === 'on' })} options={[{ id: 'on', label: 'On' }, { id: 'off', label: 'Off' }]} /></div>
        <div><span>Motion<small>Reduced removes movement and keeps simple fades</small></span><Segmented label="Motion" value={settings.motion} onChange={(motion) => set({ motion })} options={[{ id: 'full', label: 'Full' }, { id: 'reduced', label: 'Reduced' }]} /></div>
      </section>
      <section className="block"><h3>Keyboard</h3><ul className="keys"><li><kbd>Any letter</kbd>Search champions</li><li><kbd>Enter</kbd>Lock the first result</li><li><kbd>Tab</kbd>In the search box, switch between picks and bans</li><li><kbd>Arrows</kbd>Move around the champion grid</li><li><kbd>Ctrl Z</kbd>Undo</li><li><kbd>Ctrl Y</kbd>Redo</li><li><kbd>Ctrl K</kbd>Go anywhere</li><li><kbd>Right click</kbd>Open a champion's page</li></ul></section>
      <p className="legal">League Draft Assistant isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games, and all associated properties are trademarks or registered trademarks of Riot Games, Inc. Role data by Meraki Analytics, ability data by Community Dragon.</p>
    </main>
  )
}
