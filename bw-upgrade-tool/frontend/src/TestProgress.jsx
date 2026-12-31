import { useState } from 'react'
import { count } from './api.js'
import { Icon } from './icons.jsx'
import { Empty, useTool } from './parts.jsx'
import { Bar, byId, CyclePick, day, inScope, resultOf, RESULTS, Tag, Tree, useCycle } from './Testing.jsx'

const iso = (d) => new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
const add = (d, n) => { const x = new Date(d + 'T12:00'); x.setDate(x.getDate() + n); return iso(x) }
const between = (a, b) => Math.round((new Date(b + 'T12:00') - new Date(a + 'T12:00')) / 864e5)

/** Is this round of testing on time, and where is the work left? */
export default function TestProgress({ env, cycles, testruns, defects, apps, go }) {
  const [cycle, choose] = useCycle(env, cycles)
  if (!cycle) return <Empty icon="pulse" title="No test cycle yet"><p>Progress is shown for a test cycle with dates.</p><button className="main" onClick={() => go('Test plan')}>Go to Test plan</button></Empty>
  const app = byId(apps), runs = testruns.filter((r) => r.cycle_id === cycle.id)
  const left = runs.filter((r) => ['Not run', 'Incomplete'].includes(resultOf(r))).length, today = iso(new Date())
  const days = Math.max(0, between(today < cycle.start ? cycle.start : today, cycle.end) + 1)
  const late = left > 0 && !cycle.closed && today > cycle.end
  const pace = !runs.length ? 'This cycle has no test runs yet.' : !left ? 'Every test has a result.' : cycle.closed ? `The cycle is closed with ${count(left, 'test')} without a result.`
    : late ? `The end date has passed and ${count(left, 'test')} still ${left === 1 ? 'needs' : 'need'} a result.` : `${count(left, 'test')} left and ${count(days, 'day')} to go. That is ${Math.ceil(left / days)} a day.`
  const retest = defects.filter((d) => d.status === 'Ready to retest')
  const group = (key) => [...new Set(runs.map(key))].sort((a, b) => a.localeCompare(b)).map((k) => [k, runs.filter((r) => key(r) === k)])
  const rows = (list) => <table><thead><tr><th>Name</th><th>Tests with a result</th><th>Passed</th><th>Failed</th><th>Blocked</th></tr></thead><tbody>{list.map(([k, l]) => {
    const n = (r) => l.filter((x) => resultOf(x) === r).length, done = l.length - n('Not run') - n('Incomplete')
    return <tr key={k}><td><b>{k}</b></td><td className="wide-bar">{done} of {l.length}<span className="track"><i style={{ width: `${100 * done / l.length}%` }} /></span></td><td>{n('Passed')}</td><td>{n('Failed')}</td><td>{n('Blocked')}</td></tr>
  })}</tbody></table>
  return <>
    <div className="row filters"><CyclePick {...{ cycles, cycle, choose }} /><p className="quiet">{day(cycle.start)} to {day(cycle.end)}</p></div>
    <div className="split"><section className="card"><h2>Where it stands</h2><p className={late ? 'bad-text pace' : 'pace'}><b>{pace}</b></p>{runs.length > 0 && <Bar runs={runs} />}</section>
      <section className="card"><h2>Ready to retest</h2>{!retest.length ? <p>No defect is waiting for a retest.</p> : <ul className="facts">{retest.map((d) => <li key={d.id}><b>{d.number}</b> {d.title}<small className="quiet">{app[d.app_id]?.name}{d.assigned && `, with ${d.assigned}`}</small></li>)}</ul>}
        {retest.length > 0 && <button className="ghost" onClick={() => go('Defects')}>Go to Defects</button>}</section></div>
    {runs.length > 0 && <><Days {...{ cycle, runs, today }} />
      <div className="split"><section className="card scroll"><h2>By delivery team</h2>{rows(group((r) => app[r.app_id].team))}</section>
        <section className="card scroll"><h2>By tester</h2>{rows(group((r) => r.assigned || 'Not assigned'))}</section></div></>}
  </>
}

/** Results recorded on each day of the cycle, as stacked columns. */
function Days({ cycle, runs, today }) {
  const [at, setAt] = useState(null)
  const logs = runs.flatMap((r) => r.logs.map((l) => ({ ...l, day: iso(new Date(l.at)) })))
  const seen = logs.map((l) => l.day).sort()
  const first = [cycle.start, seen[0] || cycle.start].sort()[0], end = [cycle.end, seen.at(-1) || cycle.end].sort().at(-1)
  const n = Math.min(31, between(first, end) + 1), from = add(end, 1 - n)       // the newest 31 days at most
  const list = Array.from({ length: n }, (_, i) => {
    const d = add(from, i), mine = logs.filter((l) => l.day === d)
    return { d, all: mine.length, by: RESULTS.map((r) => [r, mine.filter((l) => l.result === r).length]) }
  })
  const top = Math.max(4, ...list.map((x) => x.all)), step = Math.ceil(top / 4), max = step * 4
  const words = (x) => (x.all ? x.by.filter(([, v]) => v).map(([r, v]) => `${v} ${r.toLowerCase()}`).join(', ') : 'No results')
  const every = Math.ceil(n / 8), short = (d) => new Date(d + 'T12:00').toLocaleDateString([], { month: 'short', day: 'numeric' })
  const shown = list[at]
  return <section className="card"><h2>Results recorded each day</h2>
    <p className="quiet" aria-live="polite">{shown ? <><b>{day(shown.d)}</b>: {words(shown)}</> : 'Point at a day to see its numbers. A test that was repeated counts each time.'}</p>
    <div className="days" onMouseLeave={() => setAt(null)}><div className="scale" aria-hidden="true">{[4, 3, 2, 1, 0].map((k) => <span key={k}>{k * step}</span>)}</div>
      <div className="plot">{list.map((x, i) => <button type="button" key={x.d} className={(x.d === today ? 'today ' : '') + (i % every ? '' : 'marked')} aria-label={`${day(x.d)}: ${words(x)}`} onMouseEnter={() => setAt(i)} onFocus={() => setAt(i)} onBlur={() => setAt(null)}>
        <span className="stack">{x.by.filter(([, v]) => v).map(([r, v]) => <i key={r} className={'r-' + r} style={{ height: `${100 * v / max}%` }} />)}</span><small>{i % every ? '' : short(x.d)}</small></button>)}</div></div>
    <span className="keys">{RESULTS.map((r) => <span key={r}><i className={'chip r-' + r} />{r} <b>{logs.filter((l) => l.result === r).length}</b></span>)}</span>
    <details><summary>Show as a table</summary><div className="scroll"><table><thead><tr><th>Day</th>{RESULTS.map((r) => <th key={r}>{r}</th>)}</tr></thead>
      <tbody>{list.filter((x) => x.all).map((x) => <tr key={x.d}><td>{day(x.d)}</td>{x.by.map(([r, v]) => <td key={r}>{v}</td>)}</tr>)}</tbody></table></div></details></section>
}

const KINDS = [
  ['Worse', 'bad', 'alert', 'Passed on the old version, but not on the new one'], ['Same problem', 'mid', 'alert', 'Does not pass on either version'],
  ['Better', 'good', 'check', 'Passes on the new version, and did not on the old one'], ['Same', 'good', 'check', 'Passes on both versions'],
  ['New version only', '', null, 'No finished test on the old version to compare with'], ['Old version only', '', null, 'Not tested on the new version yet'], ['Not tested', '', null, 'No finished test on either version'],
]

/** The newest result of every test on the old version beside the one on the new version. */
export function Compare({ env, cases, testruns, apps }) {
  const { settings } = useTool()
  const from = settings.source_version, to = settings.target_version
  const [at, setAt] = useState('')
  const [only, setOnly] = useState('')
  const app = byId(apps)
  if (!cases.length) return <Empty icon="swap" title="Nothing to compare yet"><p>Write test cases first. Then record each one on {from} and on {to}.</p></Empty>
  const rows = cases.map((c) => {
    const logs = testruns.filter((r) => r.case_id === c.id).flatMap((r) => r.logs).filter((l) => l.result !== 'Incomplete').sort((a, b) => a.at.localeCompare(b.at))
    const [a, b] = [from, to].map((v) => logs.findLast((l) => l.version === v)), ok = (x) => x.result === 'Passed'
    return { c, a, b, kind: a && b ? (ok(b) ? (ok(a) ? 'Same' : 'Better') : ok(a) ? 'Worse' : 'Same problem') : b ? 'New version only' : a ? 'Old version only' : 'Not tested' }
  })
  const here = rows.filter((r) => inScope(at, app[r.c.app_id]))
  const order = (r) => KINDS.findIndex(([k]) => k === r.kind)
  const list = here.filter((r) => !only || r.kind === only).sort((a, b) => order(a) - order(b))
  const n = (k) => here.filter((r) => r.kind === k).length
  const cell = (l) => (l ? <><Tag of={l.result} /><small className="quiet">{l.by}, {day(iso(new Date(l.at)))}</small></> : <span className="quiet">No result</span>)
  const Kind = ({ k }) => { const [, tone, icon, what] = KINDS.find((x) => x[0] === k); return <span className={'status ' + tone} title={what}>{icon ? <Icon name={icon} size={14} /> : <i />}{k}</span> }
  return <>
    <p>The newest result of each test on {from} and on {to}, side by side. The problems that came with the upgrade are at the top.</p>
    <div className="row picks" role="group" aria-label="Show">{KINDS.map(([k, , , what]) => <button key={k} title={what} aria-pressed={only === k} disabled={!n(k)} onClick={() => setOnly(only === k ? '' : k)}><b>{n(k)}</b>{k}</button>)}</div>
    <div className="panes"><Tree {...{ env, apps, at }} choose={setAt} note={(l) => { const w = rows.filter((r) => r.kind === 'Worse' && l.some((a) => a.id === r.c.app_id)).length; return w ? `${w} worse` : '' }} />
      <section>{!list.length ? <Empty icon="swap" title="No tests here"><p>Choose another app or another filter.</p></Empty>
        : <div className="card scroll"><table><thead><tr><th>Test case</th><th>{from}</th><th>{to}</th><th>Compared</th></tr></thead>
          <tbody>{list.map((r) => <tr key={r.c.id}><td><b>{r.c.name}</b><small className="quiet">{r.c.number}, {app[r.c.app_id].name}</small></td><td>{cell(r.a)}</td><td>{cell(r.b)}</td><td><Kind k={r.kind} /></td></tr>)}</tbody></table></div>}</section></div>
  </>
}
