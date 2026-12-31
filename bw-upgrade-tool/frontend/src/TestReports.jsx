import { Fragment, useState } from 'react'
import { count } from './api.js'
import { evidenceOf, showEvidence } from './Evidence.jsx'
import { Icon } from './icons.jsx'
import { Empty, useTool } from './parts.jsx'
import { Entry } from './RunTest.jsx'
import { Bar, byId, CyclePick, resultOf, RESULTS, Tag, useCycle } from './Testing.jsx'

/** Where each app stands in one cycle, by domain and AppSpace. */
export default function Reports({ env, cycles, cases, testruns, defects, requirements, evidence, apps, go }) {
  const { settings } = useTool()
  const [cycle, choose] = useCycle(env, cycles)
  if (!cycle) return <Empty icon="pulse" title="Nothing to report yet"><p>Reports fill in once a test cycle has results.</p><button className="main" onClick={() => go('Test plan')}>Go to Test plan</button></Empty>
  const runs = testruns.filter((r) => r.cycle_id === cycle.id)
  const groups = [...new Set(apps.map((a) => `${a.domain} / ${a.appspace}`))].sort()
  const files = evidenceOf(evidence, testruns)
  const target = settings.target_version, met = cycle.rules.filter((r) => r.ok).length
  const covered = requirements.filter((r) => cases.some((c) => c.requirement_ids.includes(r.id))).length
  const verdict = (mine) => {
    const n = (r) => mine.filter((x) => resultOf(x) === r).length
    if (!mine.length) return ['', 'Not in this cycle']
    if (n('Failed')) return ['bad', 'Failing']
    if (n('Blocked')) return ['mid', 'Blocked']
    if (n('Passed') < mine.length) return ['', 'Not finished']
    return mine.every((x) => x.logs.at(-1).version === target) ? ['good', `Passed on ${target}`] : ['mid', `Passed, but not on ${target}`]
  }
  return <>
    <div className="row filters"><CyclePick {...{ cycles, cycle, choose }} />
      <a className="download" href={`/api/testing/${env}/cycles/${cycle.id}/report`} target="_blank" rel="noreferrer"><Icon name="down" size={18} />Open the report to print or save as PDF</a></div>
    <div className="split"><section className="card"><h2>Results</h2>{runs.length ? <Bar runs={runs} /> : <p>This cycle has no test runs yet.</p>}</section>
      <section className="card"><h2>Coverage</h2><ul className="facts">
        <li><b>{met} of {cycle.rules.length}</b> rules for sign-off are met</li>
        <li><b>{apps.filter((a) => runs.some((r) => r.app_id === a.id)).length} of {apps.length}</b> apps are in this cycle</li>
        <li><b>{covered} of {requirements.length}</b> requirements have a test case</li>
        <li>Open defects in {env}: <b>{defects.filter((d) => d.status !== 'Closed').length}</b></li></ul></section></div>
    <div className="card scroll"><table><thead><tr><th>App</th><th>Tests</th>{RESULTS.map((r) => <th key={r}>{r}</th>)}<th>Not run</th><th>Open defects</th><th>Evidence</th><th>Where it stands</th></tr></thead>
      <tbody>{groups.map((g) => <Fragment key={g}><tr className="group"><th colSpan={10} scope="rowgroup">{g}</th></tr>
        {apps.filter((a) => `${a.domain} / ${a.appspace}` === g).map((a) => {
          const mine = runs.filter((r) => r.app_id === a.id), [tone, words] = verdict(mine)
          return <tr key={a.id}><td><b>{a.name}</b><small className="quiet">{a.team}</small></td><td>{mine.length}</td>
            {[...RESULTS, 'Not run'].map((r) => <td key={r}>{mine.filter((x) => resultOf(x) === r).length}</td>)}
            <td>{defects.filter((d) => d.app_id === a.id && d.status !== 'Closed').length}</td>
            <td><button className="link" aria-label={`Evidence of ${a.name}`} onClick={() => showEvidence(env, a.id, go)}>{files.filter((f) => f.app_id === a.id).length}</button></td><td><span className={'status ' + tone}><i />{words}</span></td></tr>
        })}</Fragment>)}</tbody></table></div>
  </>
}

/** Every result ever recorded, newest first. */
export function Ledger({ env, cycles, cases, testruns, apps }) {
  const [find, setFind] = useState('')
  const [result, setResult] = useState('')
  const [group, setGroup] = useState('')
  const [shown, setShown] = useState(50)
  const app = byId(apps), test = byId(cases), cycle = byId(cycles)
  const all = testruns.flatMap((r) => r.logs.map((l) => ({ l, r, a: app[r.app_id] }))).sort((x, y) => y.l.at.localeCompare(x.l.at))
  const list = all.filter(({ l, r, a }) => (!result || l.result === result) && (!group || `${a.domain} / ${a.appspace}` === group)
    && `${a.name} ${a.team} ${l.by} ${l.case} ${l.actual} ${l.defect || ''} ${r.number}`.toLowerCase().includes(find.toLowerCase()))
  return <>
    <div className="bar-row"><p>Every result, in the order it was recorded. Nothing here can be changed or deleted.</p>
      {all.length > 0 && <a className="download" href={`/api/testing/${env}/ledger.csv`} download><Icon name="down" size={18} />Download as CSV</a>}</div>
    {all.length > 0 && <div className="row filters"><label className="field">Search<input value={find} onChange={(e) => setFind(e.target.value)} /></label>
      <label className="field pick">Domain and AppSpace<select value={group} onChange={(e) => setGroup(e.target.value)}><option value="">All</option>{[...new Set(apps.map((a) => `${a.domain} / ${a.appspace}`))].sort().map((g) => <option key={g}>{g}</option>)}</select></label>
      <label className="field pick">Result<select value={result} onChange={(e) => setResult(e.target.value)}><option value="">All</option>{RESULTS.map((r) => <option key={r}>{r}</option>)}</select></label></div>}
    {!list.length ? <Empty icon="save" title={all.length ? 'No results match' : 'The ledger is empty'}><p>{all.length ? 'Change the search or the filters.' : 'Results appear here as soon as you record them in Test execution.'}</p></Empty>
      : <><p className="quiet">{count(list.length, 'entry').replace('entrys', 'entries')}</p><div className="card ledger">{list.slice(0, shown).map(({ l, r, a }) => <Entry key={l.id} l={l} env={env}>
        <p><b>{a.name}</b> <span className="quiet">{a.domain} / {a.appspace}</span></p>
        <p>{l.case} <span className="quiet">{r.number}, {test[r.case_id].number}, {cycle[r.cycle_id].name}</span></p></Entry>)}</div>
        {list.length > shown && <button onClick={() => setShown(shown + 50)}>Show 50 more</button>}</>}
  </>
}
