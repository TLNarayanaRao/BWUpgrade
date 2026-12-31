import { createContext, Fragment, useContext, useEffect, useRef, useState } from 'react'
import { call, count, when } from './api.js'
import { Icon } from './icons.jsx'

export const Ctx = createContext(null)
export const useTool = () => useContext(Ctx)

const TONE = {
  ready: 'good', done: 'good', moved: 'good', running: 'busy', queued: 'busy', moving: 'busy', preparing: 'busy',
  'moving back': 'busy', failed: 'bad', interrupted: 'bad', attention: 'bad', prepared: 'mid', paused: 'mid', stopping: 'busy', starting: 'busy', stopped: 'good',
}
const WORDS = { attention: 'needs attention', 'on old': 'on old servers', prepared: 'prepared', moved: 'on new servers' }
const MARK = { good: 'check', bad: 'alert' }

export const Status = ({ of, words }) => {
  const tone = TONE[of] || ''
  return <span className={'status ' + tone}>{MARK[tone] ? <Icon name={MARK[tone]} size={14} /> : <i />}{words || of}</span>
}
export const AppStatus = ({ app }) => <Status of={app.state} words={WORDS[app.state]} />

/** Where an app runs in its AppSpace: on the AppNodes it is limited to, or on all of them. */
export function AppNodes({ app }) {
  const all = useTool().domains.find((d) => d.env === app.env && d.name === app.domain)?.appnodes?.[app.appspace] || []
  const only = app.appnodes?.length > 0, list = only ? app.appnodes : all
  if (!list.length) return <span className="quiet">{app.imported ? 'Not given' : <>All in {app.appspace}<small>Choose "Read apps" on the Servers tab to see their names</small></>}</span>
  const names = list.length > 3 ? <details className="nodes"><summary>{list.length} AppNodes</summary>{list.map((n) => <div key={n}>{n}</div>)}</details> : list.map((n) => <div key={n}>{n}</div>)
  return <>{names}{only && !app.imported && <small className="quiet">Only {list.length === 1 ? 'this one' : 'these'}</small>}</>
}

export function Empty({ icon, title, children }) {
  return <div className="empty"><span className="blob"><Icon name={icon} size={30} /></span><h2>{title}</h2>{children}</div>
}

export function Dialog({ title, icon, close, wide, children }) {
  const ref = useRef()
  useEffect(() => { ref.current.showModal() }, [])
  return (
    <dialog ref={ref} className={wide ? 'wide' : ''} onClose={close} aria-label={title}>
      <div className="dialog-head">{icon && <span className="blob small"><Icon name={icon} /></span>}<h2>{title}</h2>
        <button className="ghost" onClick={() => ref.current.close()}>Close</button></div>
      <div className="dialog-body">{children}</div>
    </dialog>
  )
}

export function Commands({ list }) {
  return <ol className="commands">{list.map((c, i) => c.note
    ? <li key={i} className="note">{c.note}</li>
    : <li key={i}>
        <div className="where"><b>{c.host}</b> <span className={c.writes ? 'tag writes' : 'tag'}>{c.writes ? 'changes this server' : 'reads only'}</span>
          {c.source && <a href={c.source} target="_blank" rel="noreferrer">TIBCO page</a>}
          {c.code === null && <Status of="running" />}{c.code !== undefined && c.code !== null && c.code !== 0 && <span className="bad-text">ended with code {c.code}</span>}</div>
        <pre>{c.command}</pre>
        {c.out && <pre className="out">{c.out}</pre>}
        {c.err && <pre className="out bad-text">{c.err}</pre>}
      </li>)}</ol>
}

/** Shows every step and command before anything runs. */
export function Confirm({ kind, targets, title, text, button, icon, close }) {
  const { act, open, go: visit, live } = useTool()
  const [plans, setPlans] = useState(null)
  const [error, setError] = useState('')
  const [typed, setTyped] = useState('')
  const [early, setEarly] = useState(false)
  const [ok, setOk] = useState(false)
  const [busy, setBusy] = useState(false)
  const ids = targets.map((t) => t.id).join()
  useEffect(() => {
    Promise.all(ids.split(',').map((id) => call('GET', `preview/${kind}/${id}`))).then(setPlans, (e) => setError(e.message))
  }, [kind, ids])
  const target = targets[0]
  const isEarly = kind === 'cutover' && new Date(target.planned_at) > new Date()
  const [warnings, setWarnings] = useState(kind === 'cutover' ? null : [])
  useEffect(() => { if (kind === 'cutover') call('GET', `waves/${ids}/warnings`).then(setWarnings, (e) => setError(e.message)) }, [kind, ids])
  const can = plans?.every((p) => p.length) && warnings && !busy && (target.env !== 'Prod' || typed === 'Prod') && (!isEarly || early) && (!warnings.length || ok)
  const go = async () => {
    setBusy(true)
    let last = null
    for (const t of targets) {
      const r = await act(() => call('POST', 'runs', {
        kind, target_id: t.id, confirm: typed, early, accept_warnings: ok,
      }))
      if (!r) { last = null; break }
      last = r
    }
    close()
    if (!last) return
    if (['prepare', 'check'].includes(kind)) open(last.id)
    else visit(kind === 'upgrade' ? 'Servers' : 'App moves')
  }
  return (
    <Dialog title={title} icon={icon} close={close} wide>
      <p>{text}</p>
      <p className={live ? 'hint live' : 'hint'}>{live ? 'This runs on real servers.' : 'This is a simulation. No real server is contacted.'}</p>
      {error && <p className="bad-text">{error}</p>}
      {plans?.map((steps, n) => <div className="plan" key={targets[n].id}>
        {targets.length > 1 && <h3>{targets[n].name}</h3>}
        {!steps.length && <p>There is nothing left to do here.</p>}
        {steps.map((s, i) => (<Fragment key={i}>
          {s.phase && s.phase !== steps[i - 1]?.phase && <h3>{s.phase}</h3>}
          <details><summary><span className="num">{i + 1}</span><span className="grow">{s.label}</span>
            <span className="quiet">{count(s.preview.length, 'command')}</span></summary>
            <Commands list={s.preview} /></details></Fragment>))}</div>)}
      {isEarly && <label className="check"><input type="checkbox" checked={early} onChange={(e) => setEarly(e.target.checked)} />
        Start now, before the planned time of {when(target.planned_at)}</label>}
      {warnings?.length > 0 && <label className="check"><input type="checkbox" checked={ok} onChange={(e) => setOk(e.target.checked)} />
        <span>Move anyway. {warnings.join(' ')}</span></label>}
      {target.env === 'Prod' && <label className="field">Type Prod to confirm work on production
        <input value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" /></label>}
      <div className="actions"><button className="main" disabled={!can} onClick={go}>{button}</button>
        <button onClick={close}>Cancel</button></div>
    </Dialog>
  )
}

export function RunPanel({ id, close }) {
  const { runs, waves, ask } = useTool()
  const [run, setRun] = useState(null)
  const [error, setError] = useState('')
  const brief = runs.find((r) => r.id === id)
  useEffect(() => {
    let on = true
    const read = () => call('GET', 'runs/' + id).then((r) => on && setRun(r), (e) => on && setError(e.message))
    read()
    const timer = brief?.status === 'running' && setInterval(read, 3000)       // shows what an installer prints as it runs
    return () => { on = false; clearInterval(timer) }
  }, [id, brief?.status, brief?.done, brief?.now])
  if (!run) return error ? <Dialog title="Run" close={close}><p>{error}</p></Dialog> : null
  const target = ['upgrade', 'check'].includes(run.kind) ? { id: run.env, env: run.env, name: run.env } : waves.find((x) => x.id === run.target_id)
  const latest = runs.find((r) => r.target_id === run.target_id && r.kind !== 'check')?.id === id
  const canResume = target && latest && ['failed', 'interrupted'].includes(run.status) && ['upgrade', 'prepare'].includes(run.kind)
  const done = run.steps.filter((s) => s.status === 'done').length
  return (
    <Dialog title={run.title} icon="pulse" close={close} wide>
      <div className={'meter ' + (TONE[run.status] || '')}><div><Status of={run.status} /><span>{done} of {count(run.steps.length, 'step')} done</span></div>
        <span className="track"><i style={{ width: `${100 * done / run.steps.length}%` }} /></span></div>
      <p className="quiet">Started by {run.by}, {when(run.created)}. <a className="download" href={`/api/runs/${id}/report`} download><Icon name="down" size={17} />Download as text</a></p>
      {run.error && <p className="bad-text">{run.error}</p>}
      {run.stops?.length > 0 && <details className="tibco"><summary>Stopped {count(run.stops.length, 'time')} before and resumed</summary>
        <ul>{run.stops.map((x, i) => <li key={i}>{when(x.resumed)}, resumed by {x.by}. {x.steps.map((s) => `${s.label}: ${s.error}`).join(' ') || x.error || 'The tool was stopped.'}</li>)}</ul></details>}
      <ol className="run">{run.steps.map((s, i) => (<Fragment key={s.key}>
        {s.phase && s.phase !== run.steps[i - 1]?.phase && <li className="phase"><h3>{s.phase}</h3></li>}
        <li className={s.status}><span className="dot">{s.status === 'done' ? <Icon name="check" size={15} /> : s.status === 'failed' ? <Icon name="alert" size={15} /> : null}</span>
          <details open={['failed', 'running'].includes(s.status) || undefined}>
            <summary><span className="grow">{s.label}</span><span className="quiet">{s.status === 'pending' ? 'waiting' : s.status}</span></summary>
            {s.error && <p className="bad-text">{s.error}</p>}
            <Commands list={s.log.length ? s.log : s.preview} />
          </details>
        </li></Fragment>))}</ol>
      {canResume && <div className="actions"><button className="main" onClick={() => {
        close()
        ask({ kind: 'resume', id })
      }}><Icon name="play" />Resume from the failed step</button></div>}
    </Dialog>
  )
}
