import { useEffect, useState } from 'react'
import { count, spent } from './api.js'
import { Icon } from './icons.jsx'
import { useTool } from './parts.jsx'

const SHORT = { 'Check servers': 'Check', 'Back up': 'Back up', 'Oracle database': 'Oracle', Install: 'Install', 'Connect agents': 'Connect', 'Import domains': 'Import' }
const busy = (r) => ['queued', 'running'].includes(r.status)

/** One entry for each server, the Oracle user and each domain in a server upgrade: how far it is and what it does now. */
export function lanes(run, servers, domains) {
  const ids = [...new Set(run.progress.map((s) => s.item))]
  // The servers come first, in the order of the server list.
  const rank = (id) => { const n = servers.findIndex((s) => s.id === id); return n >= 0 ? n : id ? 1e4 : 1e3 }
  return ids.sort((a, b) => rank(a) - rank(b)).map((id) => {
    const steps = run.progress.filter((s) => s.item === id)
    const server = servers.find((s) => s.id === id), domain = domains.find((d) => d.id === id)
    const done = steps.filter((s) => s.status === 'done').length
    const failed = steps.find((s) => s.status === 'failed'), now = steps.find((s) => s.status === 'running')
    const state = failed ? 'failed' : now ? 'running' : done === steps.length ? 'done' : 'waiting'
    const next = steps.find((s) => s.status === 'pending')
    return {
      id, server, steps, done, state, at: failed || now, total: steps.length,
      name: server?.name || domain?.name || (id ? 'Removed' : 'Oracle user'), kind: server ? 'server' : id ? 'domain' : 'database',
      text: failed ? plain(failed) : now ? plain(now) : state === 'done' ? 'Finished' : !busy(run) ? `Continues at: ${plain(next)}` : done ? `Waiting. Next stage: ${SHORT[next.phase]}` : 'Waiting to start',
      stages: [...new Set(steps.map((s) => s.phase))].map((p) => {
        const mine = steps.filter((s) => s.phase === p)
        return [p, ['failed', 'running'].find((x) => mine.some((s) => s.status === x)) || (mine.every((s) => s.status === 'done') ? 'done' : 'waiting')]
      }),
    }
  })
}
const plain = (s) => { const t = s.label.split(': ').slice(1).join(': ') || s.label; return t[0].toUpperCase() + t.slice(1) }
const WORD = { done: 'done', running: 'working', failed: 'failed', waiting: 'waiting' }

/** Every server of the environment at the same time, live. */
export default function Board({ run }) {
  const { servers, domains, watch } = useTool()
  const [, tick] = useState(0)
  const on = busy(run)
  useEffect(() => { if (!on) return; const t = setInterval(() => tick((n) => n + 1), 1000); return () => clearInterval(t) }, [on])
  const all = lanes(run, servers, domains), mine = all.filter((x) => x.server)
  const n = (s) => mine.filter((x) => x.state === s).length
  return <section className="board" aria-label="Progress of each server">
    <div className="board-head"><h3 className="grow">{count(mine.length, 'server')}{mine.length > 1 && ', all at the same time'}</h3>
      <span className="quiet" role="status">{[['running', 'working'], ['waiting', 'waiting'], ['failed', 'failed'], ['done', 'finished']].filter(([s]) => n(s)).map(([s, w]) => `${n(s)} ${w}`).join(', ')}</span></div>
    <ul>{all.map((x) => <li key={x.id || 'db'} className={x.state}>
      <span className="lane-name">{x.state === 'running' ? <i className="spin" /> : <Icon name={x.state === 'done' ? 'check' : x.state === 'failed' ? 'alert' : x.kind} size={19} />}
        <span><b>{x.name}</b><small>{x.server?.new_host || (x.kind === 'domain' ? 'Domain' : 'Database')}</small></span></span>
      <span className="lane-stages">{x.stages.map(([p, s]) => <span key={p} className={s} title={`${p}: ${WORD[s]}`}><i />{SHORT[p]}<span className="sr">: {WORD[s]}</span></span>)}</span>
      <span className="lane-now"><b>{x.text}</b><small>{x.state === 'failed' ? x.at.error : x.at?.tail || ''}</small></span>
      <span className="lane-count"><b>{Math.round(100 * x.done / x.total)}%</b><small>{x.at?.started && x.state === 'running' ? `${spent(x.at.started)} on this step` : `${x.done} of ${x.total} steps`}</small></span>
      {x.server ? <button className="ghost" aria-label={`Live output of ${x.name}`} title="Live commands and output" onClick={() => watch(run.env, x.name)}><Icon name="terminal" /></button> : <span />}</li>)}</ul>
    {n('failed') > 0 && <p className="quiet">{on ? 'The other servers finish this stage first. Then the upgrade stops, so that you can fix the problem and resume.' : 'Resume starts with the step that failed. Finished steps are kept on every server.'}</p>}
  </section>
}
