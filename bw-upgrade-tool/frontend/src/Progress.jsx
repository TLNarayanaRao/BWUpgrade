import { useEffect, useState } from 'react'
import { call, clock, count, when } from './api.js'
import { lanes } from './Board.jsx'
import { Icon } from './icons.jsx'
import { Status, useTool } from './parts.jsx'

const isBusy = (r) => ['queued', 'running'].includes(r.status)
const NAMES = { upgrade: 'Server upgrade', check: 'Server check', prepare: 'Preparing apps', cutover: 'Moving apps', rollback: 'Moving apps back' }

/** How much of the upgrade is done, for one environment. A server that is being upgraded counts for the part that is done. */
export function work(t, env) {
  const here = (l) => l.filter((x) => x.env === env)
  const servers = here(t.servers), domains = here(t.domains), apps = here(t.apps), e = t.envs.find((x) => x.name === env)
  const run = t.runs.find((r) => r.kind === 'upgrade' && r.env === env && r.progress)
  const part = (x, ready) => {
    if (ready) return 1
    const steps = run && run.status !== 'done' ? run.progress.filter((s) => s.item === x.id) : []
    return steps.length ? .99 * steps.filter((s) => s.status === 'done').length / steps.length : 0
  }
  const sum = (l, f) => l.reduce((n, x) => n + f(x), 0)
  const ready = (x) => x.status === 'ready', moved = (a) => a.state === 'moved'
  const parts = [['Servers', servers, ready], ['Domains', domains, ready], ['Sign-off', [e], () => !!e.signed_off], ['Apps', apps, moved]]
    .map(([name, l, ok]) => ({ name, done: l.filter(ok).length, all: l.length, share: l.length ? sum(l, (x) => (name === 'Apps' || name === 'Sign-off' ? +ok(x) : part(x, ok(x)))) / l.length : 0 }))
  return { env, e, parts, share: sum(parts, (p) => p.share) / parts.length }
}
export const whole = (t) => { const envs = t.envs.map((e) => work(t, e.name)); return { envs, share: envs.reduce((n, x) => n + x.share, 0) / envs.length } }
export const percent = (x) => (x > 0 && x < .01 ? 1 : Math.floor(100 * x + 1e-9))
export const Meter = ({ value, label }) => <span className="track" role="progressbar" aria-label={label} aria-valuemin="0" aria-valuemax="100" aria-valuenow={percent(value)}><i style={{ width: `${100 * value}%` }} /></span>

/** The complete upgrade on one page: every environment, what runs now, the teams and the next moves. */
export default function Progress() {
  const t = useTool()
  const { envs, share } = whole(t)
  const [tests, setTests] = useState(null)
  const [lost, setLost] = useState('')
  useEffect(() => {
    const read = () => call('GET', 'testing-summary').then((d) => { setTests(d); setLost('') }, (e) => setLost(e.message))
    read()
    const timer = setInterval(read, 15000)
    return () => clearInterval(timer)
  }, [])
  const total = (name) => envs.reduce(([d, a], x) => { const p = x.parts.find((q) => q.name === name); return [d + p.done, a + p.all] }, [0, 0])
  const now = t.runs.filter(isBusy)
  const stopped = t.envs.map((e) => t.runs.find((r) => r.env === e.name && r.kind !== 'check')).filter((r) => r && ['failed', 'interrupted'].includes(r.status))
  const teams = [...new Set(t.apps.map((a) => a.team))]
  const next = t.waves.filter((w) => w.status !== 'moved').sort((a, b) => a.planned_at.localeCompare(b.planned_at)).slice(0, 5)
  const tile = (name, word, icon) => { const [d, a] = total(name); return <div className="tile" key={name}><Icon name={icon} /><b>{d}<small> of {a}</small></b><span>{word}</span></div> }
  return <div className="whole">
    <div className="card total"><div className="grow"><h1 className="plain">Complete upgrade</h1>
      <p className="quiet">BusinessWorks {t.settings.source_version} to {t.settings.target_version}, all four environments</p></div>
      <b className="big">{percent(share)}%</b><Meter value={share} label="Complete upgrade" />
      <p className="quiet">Each environment counts for a quarter. In it, the servers, the domains, the sign-off and the app moves count the same.</p></div>
    <div className="tiles">{tile('Servers', 'servers upgraded', 'server')}{tile('Domains', 'domains imported', 'domain')}{tile('Sign-off', 'environments signed off', 'flag')}{tile('Apps', 'apps on the new servers', 'move')}</div>

    <h2>Working now</h2>
    {!now.length && !stopped.length && <p className="card quiet">Nothing is running. This fills in by itself when an upgrade or an app move starts.</p>}
    {[...now, ...stopped].map((r) => <section className={'card working ' + (isBusy(r) ? '' : 'hurt')} key={r.id}>
      <div className="card-head"><h3 className="grow">{r.env}: {NAMES[r.kind]}</h3><Status of={r.status} /><span className="quiet">{clock(r)}</span></div>
      <Meter value={r.done / r.total} label={`${r.env} progress`} />
      <p className="quiet">{r.done} of {count(r.total, 'step')} done{!isBusy(r) && `. ${r.error || 'It stopped.'}`}</p>
      {r.kind === 'upgrade' && r.progress && <ul className="mini">{lanes(r, t.servers, t.domains).filter((x) => x.server).map((x) => <li key={x.id} className={x.state}>
        <b>{x.name}</b><Meter value={x.done / x.total} label={x.name} /><small>{x.text}</small></li>)}</ul>}
      {r.kind !== 'upgrade' && r.now && <p><b>{r.now}</b></p>}
      <div className="card-foot"><button onClick={() => (r.kind === 'check' ? t.open(r.id) : t.visit(r.env, r.kind === 'upgrade' ? 'Servers' : 'App moves'))}>{isBusy(r) ? 'Watch' : 'See what happened'}</button>{!isBusy(r) && ['upgrade', 'prepare'].includes(r.kind) && <button className="main" onClick={() => t.ask({ kind: 'resume', id: r.id })}><Icon name="play" />Resume</button>}<button className="ghost" onClick={() => t.watch(r.env)}><Icon name="terminal" />Commands and output</button></div></section>)}

    <h2>By environment</h2>
    <div className="card scroll"><table><thead><tr><th>Environment</th><th>Done</th><th>Servers</th><th>Domains</th><th>Signed off</th><th>Apps moved</th><th>Tests passed on {t.settings.target_version}</th></tr></thead>
      <tbody>{envs.map(({ env, e, parts, share: s }) => {
        const [sv, dm, , ap] = parts, x = tests?.[env]
        return <tr key={env}><td><button className="link" onClick={() => t.visit(env)}>{env}</button>{e.blocked && <small className="quiet">Locked</small>}</td>
          <td className="wide-bar"><b>{percent(s)}%</b><Meter value={s} label={`${env} done`} /></td>
          {[sv, dm].map((p) => <td key={p.name}>{p.done} of {p.all}</td>)}
          <td>{e.signed_off ? <><Status of="done" words="Yes" /><small className="quiet">{e.signed_off.by}</small></> : <span className="quiet">Not yet</span>}</td>
          <td>{ap.done} of {ap.all}</td>
          <td>{env === 'Prod' ? <span className="quiet">Not recorded in Prod</span> : x ? <>{x.passed} of {x.tests}<small className="quiet">{[x.failed && `${x.failed} failed or blocked`, x.defects && count(x.defects, 'open defect'), x.decision && `Decision: ${x.decision}`].filter(Boolean).join('. ')}</small></> : <span className="quiet">{lost ? 'Not available' : 'Loading…'}</span>}</td></tr>
      })}</tbody></table></div>
    {lost && <p className="bad-text">The test records could not be read: {lost}</p>}

    <div className="split"><section className="card"><h2>Apps moved by delivery team</h2>{!teams.length ? <p>No apps are listed yet.</p> : <div className="scroll"><table className="teams"><thead><tr><th>Team</th>{envs.map((x) => <th key={x.env}>{x.env}</th>)}</tr></thead>
      <tbody>{teams.map((team) => <tr key={team}><td><b>{team}</b></td>{envs.map(({ env }) => {
        const a = t.apps.filter((x) => x.env === env && x.team === team), n = a.filter((x) => x.state === 'moved').length
        return <td key={env}>{!a.length ? <span className="quiet">None</span> : <>{n === a.length && <Icon name="check" size={15} />} {n} of {a.length}</>}</td>
      })}</tr>)}</tbody></table></div>}</section>
      <section className="card"><h2>Next planned moves</h2>{!next.length ? <p>No moves are planned.</p> : <ul className="facts">{next.map((w) => <li key={w.id}><button className="link" onClick={() => t.visit(w.env, 'App moves')}>{w.name}, {w.env}</button><small className="quiet">{when(w.planned_at)}</small></li>)}</ul>}</section></div>
  </div>
}
