import { useCallback, useEffect, useState } from 'react'
import { call, person } from './api.js'
import { useNextStep } from './actions.jsx'
import { Confirm, Ctx, RunPanel, useTool } from './parts.jsx'
import { Icon, Ring } from './icons.jsx'
import Overview, { Scene } from './Overview.jsx'
import Home from './Home.jsx'
import Servers from './Servers.jsx'
import Moves from './Moves.jsx'
import Apps from './Apps.jsx'
import { Activity, Log, Settings } from './More.jsx'

// Each environment has its own page. These are the parts inside it.
const ENVS = ['DEV', 'QA', 'Pre-prod', 'Prod']
const PARTS = { Overview, Servers, 'App moves': Moves, Apps, Activity }
const PART_ICONS = { Overview: 'home', Servers: 'server', 'App moves': 'move', Apps: 'apps', Activity: 'pulse' }
const SHARED = { Home, Log, Settings }

function fromAddress() {
  const [page, part] = decodeURIComponent(location.hash.slice(1)).split('/')
  return { page: ENVS.includes(page) || SHARED[page] ? page : 'Home', part: PARTS[part] ? part : 'Overview' }
}

export default function App() {
  const [state, setState] = useState(null)
  const [down, setDown] = useState('')
  const [{ page, part }, setPlace] = useState(fromAddress)
  const [run, setRun] = useState(null)
  const [ask, setAsk] = useState(null)
  const [message, setMessage] = useState(null)
  const [name, setName] = useState(person.get())

  const refresh = useCallback(async () => {
    try { setState(await call('GET', 'state')); setDown('') } catch (e) { setDown(e.message) }
  }, [])
  const active = state?.runs.some((r) => ['queued', 'running'].includes(r.status))
  useEffect(() => {
    refresh()
    const t = setInterval(refresh, active ? 600 : 5000)
    return () => clearInterval(t)
  }, [refresh, active])
  useEffect(() => {
    const follow = () => { setPlace(fromAddress()); setMessage(null) }
    addEventListener('hashchange', follow)
    return () => removeEventListener('hashchange', follow)
  }, [])
  useEffect(() => {
    if (!message || message.bad) return
    const t = setTimeout(() => setMessage(null), 7000)
    return () => clearTimeout(t)
  }, [message])
  const visit = (p, q = 'Overview') => { location.hash = SHARED[p] ? p : `${p}/${encodeURIComponent(q)}` }

  // Runs one change and reports the outcome in the message at the bottom.
  const act = async (fn, done) => {
    try {
      const r = await fn()
      setMessage(done ? { text: typeof done === 'function' ? done(r) : done } : null)
      await refresh()
      return r
    } catch (e) {
      setMessage({ bad: true, text: e.message })
      if (e.message.startsWith('Enter your name')) document.getElementById('person')?.focus()
      return null
    }
  }

  if (!state) return <main className="page"><p>{down || 'Loading…'}</p></main>
  if (!state.settings.databases) return <main className="page"><h1 className="plain">Restart the tool</h1>
    <p>The tool's files were updated while it was running. Close its window, start run.py again, then refresh this page. Your progress is kept.</p></main>
  const isEnv = ENVS.includes(page)
  const Page = isEnv ? PARTS[part] : SHARED[page]
  const live = state.settings.mode === 'live'
  const counts = isEnv && {
    Servers: state.servers.filter((s) => s.env === page).length, Apps: state.apps.filter((a) => a.env === page).length,
    'App moves': state.waves.filter((w) => w.env === page).length,
  }
  const shared = (p, icon) => <button className="nav" aria-current={p === page ? 'page' : undefined} onClick={() => visit(p)}>
    <Icon name={icon} /><b>{p}</b></button>
  return (
    <Ctx.Provider value={{ ...state, refresh, act, open: setRun, ask: setAsk, go: (q) => visit(page, q), visit, live }}>
      <div className={'shell ' + (isEnv ? page.toLowerCase() : 'shared')}>
        <aside>
          <div className="brand"><span className="logo"><Icon name="move" size={22} /></span>
            <div><b>TIBCO AMX BusinessWorks</b><span>{state.settings.source_version} to {state.settings.target_version}</span></div></div>
          <span className={live ? 'mode live' : 'mode'}>{live ? 'Live: real servers' : 'Simulation'}</span>
          <nav aria-label="Pages">
            {shared('Home', 'home')}
            {state.envs.map((e) => <EnvLink key={e.name} e={e} state={state} on={e.name === page} visit={visit} />)}
            <hr />
            {shared('Log', 'log')}{shared('Settings', 'gear')}
          </nav>
          <label className={name.trim() ? 'who' : 'who missing'}>Your name
            <input id="person" value={name} placeholder="Needed to make changes"
              onChange={(e) => { setName(e.target.value); person.set(e.target.value) }} /></label>
        </aside>
        <main>
          {isEnv && <Hero env={page} small={part !== 'Overview'} />}
          {isEnv && <div className="tabs" role="group" aria-label={`${page} sections`}>{Object.keys(PARTS).map((q) => (
            <button key={q} aria-pressed={q === part} onClick={() => visit(page, q)}><Icon name={PART_ICONS[q]} size={18} />{q}
              {counts[q] > 0 && <small aria-hidden="true">{counts[q]}</small>}</button>))}</div>}
          <div className="page" key={page + part}><Page env={page} /></div>
        </main>
      </div>
      {(down || message) && <div className={'toast ' + (down || message.bad ? 'bad' : '')} role={down || message.bad ? 'alert' : 'status'}>
        <Icon name={down || message.bad ? 'alert' : 'check'} /><span>{down || message.text}</span>
        {!down && <button className="ghost" onClick={() => setMessage(null)}>Dismiss</button>}</div>}
      {ask && <Confirm {...ask} close={() => setAsk(null)} />}
      {run && <RunPanel id={run} close={() => setRun(null)} />}
    </Ctx.Provider>
  )
}

function EnvLink({ e, state, on, visit }) {
  const mine = (l) => l.filter((x) => x.env === e.name)
  const servers = mine(state.servers), apps = mine(state.apps)
  const all = servers.length + apps.length
  const done = servers.filter((s) => s.status === 'ready').length + apps.filter((a) => a.state === 'moved').length
  const moved = apps.filter((a) => a.state === 'moved').length
  return <button className={'nav env ' + e.name.toLowerCase()} aria-label={e.name} aria-current={on ? 'page' : undefined} onClick={() => visit(e.name)}>
    <Ring value={all ? done / all : 0}>{e.blocked ? <Icon name="lock" size={14} /> : all && done === all ? <Icon name="check" size={16} /> : null}</Ring>
    <span><b>{e.name}</b><small>{e.blocked ? 'Locked' : e.signed_off ? `${moved} of ${apps.length} apps moved`
      : `${servers.filter((s) => s.status === 'ready').length} of ${servers.length} servers ready`}</small></span></button>
}

function Hero({ env, small }) {
  const { runs } = useTool()
  const next = useNextStep(env)
  const busy = next.busy && runs.find((r) => r.id === next.busy.id)
  return <header className={small ? 'hero small' : 'hero'}>
    <div className="hero-text"><h1>{env}</h1>
      <div className={next.bad ? 'next bad' : 'next'}>
        <p className="next-label">{next.done ? 'All done' : next.locked ? 'Not open yet' : next.busy ? 'Working now' : 'Next step'}</p>
        <h2>{next.title}</h2><p>{next.text}</p>
        {busy && <span className="track"><i style={{ width: `${100 * busy.done / busy.total}%` }} /></span>}
        {next.run && <button className="cta" onClick={next.run}><Icon name={next.icon} />{next.button}</button>}
      </div></div>
    {!small && <Scene env={env} />}
  </header>
}
