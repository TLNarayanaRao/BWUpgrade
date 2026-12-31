import { useCallback, useEffect, useState } from 'react'
import { call, count, person, when } from './api.js'
import { Icon } from './icons.jsx'
import { AppNodes, Dialog, Empty, useTool } from './parts.jsx'
import { CaseForm, DefectForm, RequirementForm } from './TestForms.jsx'
import Evidence, { evidenceOf, showEvidence } from './Evidence.jsx'
import ImportApps from './ImportApps.jsx'
import ImportCases from './ImportCases.jsx'
import RunTest from './RunTest.jsx'
import Plan, { CopyTests, Library } from './TestPlan.jsx'
import TestProgress, { Compare } from './TestProgress.jsx'
import Reports, { Ledger } from './TestReports.jsx'

export const RESULTS = ['Passed', 'Failed', 'Blocked', 'Incomplete']
const TONES = { Passed: 'good', Failed: 'bad', Blocked: 'mid', Incomplete: 'busy', New: 'bad', 'In progress': 'busy', 'Ready to retest': 'mid', Closed: 'good', Critical: 'bad', High: 'mid' }
const MARKS = { Passed: 'check', Failed: 'alert', Blocked: 'lock', Incomplete: 'clock', Closed: 'check' }
export const Tag = ({ of }) => <span className={'status ' + (TONES[of] || '')}>{MARKS[of] ? <Icon name={MARKS[of]} size={14} /> : <i />}{of}</span>
export const resultOf = (run) => run.logs.at(-1)?.result || 'Not run'
export const day = (d) => new Date(d + 'T12:00').toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' })
export const byId = (list) => Object.fromEntries(list.map((x) => [x.id, x]))

const SECTIONS = { 'Test plan': 'flag', Requirements: 'log', 'Test design': 'apps', 'Test execution': 'play', 'Test progress': 'chart', Evidence: 'clip', Defects: 'alert', 'Compare versions': 'swap', Reports: 'pulse', Ledger: 'save' }

/** Records tests by hand, in the sections of qTest. The tool itself tests nothing. */
export default function Testing({ env, section }) {
  const t = useTool()
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const load = useCallback(() => call('GET', 'testing/' + env).then((d) => { setData(d); setError('') }, (e) => setError(e.message)), [env])
  useEffect(() => {
    load()
    addEventListener('focus', load)
    return () => removeEventListener('focus', load)
  }, [load])
  const [bring, setBring] = useState(false)
  const now = SECTIONS[section] ? section : 'Test plan'
  if (error) return <p className="bad-text">{error}</p>
  if (!data) return <p>Loading…</p>
  // Every change goes through here, so that the ledger on screen is always the saved one.
  const save = async (fn, done) => { const r = await t.act(fn, done); if (r) await load(); return r }
  const { apps, ...rest } = data
  const dialog = bring && <ImportApps {...{ env, apps, save }} close={() => setBring(false)} />
  if (!apps.length) return <><Empty icon="apps" title={`No ${env} apps yet`}><p>Import them from an Excel sheet, or read them from a domain on the Servers tab.</p>
    <button className="main" onClick={() => setBring(true)}>Import from Excel</button></Empty>{dialog}</>
  const go = (s) => t.go('Testing/' + s)
  const Part = { 'Test plan': Plan, Requirements, 'Test design': Design, 'Test execution': Execution, 'Test progress': TestProgress, Evidence, Defects, 'Compare versions': Compare, Reports, Ledger }[now]
  const n = { Requirements: data.requirements.length, 'Test design': data.cases.length, Evidence: evidenceOf(data.evidence, data.testruns).length, Defects: data.defects.filter((d) => d.status !== 'Closed').length }
  return <div className="testing">
    <div className="sections" role="group" aria-label="Testing sections">{Object.entries(SECTIONS).map(([s, icon]) => <button key={s} aria-pressed={s === now} onClick={() => go(s)}>
      <Icon name={icon} size={17} />{s}{n[s] > 0 && <small aria-hidden="true">{n[s]}</small>}</button>)}</div>
    <Part {...{ env, apps, save, load, go }} {...rest} bring={() => setBring(true)} />{dialog}
  </div>
}

/** Domain, then AppSpace with its delivery team, then app. Choosing one shows only what belongs to it.
    What is closed is remembered for each environment. */
export function Tree({ env, apps, at, choose, note }) {
  const [shut, setShut] = useState(() => { try { return JSON.parse(localStorage.getItem('tree-' + env)) || [] } catch { return [] } })
  const keep = (list) => { localStorage.setItem('tree-' + env, JSON.stringify(list)); setShut(list) }
  const domains = [...new Set(apps.map((a) => a.domain))].sort()
  const groups = [...domains.map((d) => 'd:' + d), ...new Set(apps.map((a) => `s:${a.domain}/${a.appspace}`))]
  const chosen = at.startsWith('a:') && apps.find((a) => a.id === at.slice(2))
  const inside = (key) => (chosen ? inScope(key, chosen) : at.startsWith('s:') && at.startsWith(key.replace(/^d:/, 's:') + '/'))
  const toggle = (key) => {
    if (shut.includes(key)) return keep(shut.filter((k) => k !== key))
    if (inside(key)) choose(key)           // never leave a choice that cannot be seen
    keep([...shut, key])
  }
  const item = (key, name, list, level, icon, team) => <div className={'leaf-row l' + level}>
    {key && level < 2 ? <button className="fold" aria-expanded={!shut.includes(key)} aria-label={`${shut.includes(key) ? 'Open' : 'Close'} ${name}`} onClick={() => toggle(key)}><Icon name="chevron" size={16} /></button> : null}
    <button className={'leaf l' + level} aria-pressed={at === key} onClick={() => choose(key)}>
      <Icon name={icon} size={17} /><span className="grow">{name}{team && <span className="of-team">{team}</span>}</span><small>{note(list)}</small></button></div>
  if (shut.includes('panel')) return <button className="unhide" aria-expanded="false" onClick={() => keep(shut.filter((k) => k !== 'panel'))}><Icon name="panel" size={18} />Show app list</button>
  const allShut = groups.every((g) => shut.includes(g))
  return <nav className="tree" aria-label="Apps by domain and AppSpace">
    <div className="tree-head"><button className="ghost" onClick={() => { if (allShut) return keep([]); if (at) choose(''); keep(groups) }}>{allShut ? 'Open all' : 'Close all'}</button>
      <button className="ghost" aria-expanded="true" onClick={() => keep([...shut, 'panel'])}><Icon name="panel" size={17} />Hide list</button></div>
    {item('', 'All apps', apps, 0, 'home')}
    {domains.map((d) => {
      const mine = apps.filter((a) => a.domain === d)
      return <div key={d}>{item('d:' + d, d, mine, 0, 'domain')}
        {!shut.includes('d:' + d) && [...new Set(mine.map((a) => a.appspace))].sort().map((s) => {
          const group = mine.filter((a) => a.appspace === s), key = `s:${d}/${s}`
          const teams = [...new Set(group.map((a) => a.team))]
          return <div key={s}>{item(key, s, group, 1, 'server', teams.length > 1 ? `Teams: ${teams.join(', ')}` : teams[0] === 'Unassigned' ? 'No team yet' : `${teams[0]} team`)}
            {!shut.includes(key) && group.map((a) => <div key={a.id}>{item('a:' + a.id, a.name, [a], 2, 'apps')}</div>)}</div>
        })}</div>
    })}</nav>
}
export const inScope = (at, a) => !at || at === 'a:' + a.id || at === 'd:' + a.domain || at === `s:${a.domain}/${a.appspace}`

const tally = (runs) => Object.fromEntries(['Passed', 'Failed', 'Blocked', 'Incomplete', 'Not run'].map((r) => [r, runs.filter((x) => resultOf(x) === r).length]))

export function Bar({ runs }) {
  const n = tally(runs)
  return <><span className="bar" role="img" aria-label={Object.entries(n).map(([k, v]) => `${k}: ${v}`).join(', ')}>
    {Object.entries(n).filter(([, v]) => v).map(([k, v]) => <i key={k} className={'r-' + k.replace(' ', '')} style={{ flex: v }} title={`${k}: ${v} of ${runs.length}`} />)}</span>
    <span className="keys">{Object.entries(n).map(([k, v]) => <span key={k}><i className={'chip r-' + k.replace(' ', '')} />{k} <b>{v}</b></span>)}</span></>
}

function Requirements({ env, requirements, cases, testruns, apps, save }) {
  const target = useTool().settings.target_version
  const [edit, setEdit] = useState(null)
  const app = byId(apps)
  return <>
    <div className="bar-row"><p>What must still work after the upgrade. Link each requirement to the test cases that prove it.</p>
      <button className="main" onClick={() => setEdit({})}><Icon name="plus" />New requirement</button></div>
    {!requirements.length ? <Empty icon="log" title="No requirements yet"><p>Example: every order reaches SAP within one minute.</p></Empty>
      : <div className="card scroll"><table><thead><tr><th>Number</th><th>Requirement</th><th>App</th><th>Priority</th><th>Test cases</th><th>Newest results</th></tr></thead>
        <tbody>{requirements.map((r) => {
          const mine = cases.filter((c) => c.requirement_ids.includes(r.id))
          // The newest entry of each linked test case, whichever cycle it is in.
          const last = mine.map((c) => testruns.filter((x) => x.case_id === c.id).flatMap((x) => x.logs).sort((a, b) => a.at.localeCompare(b.at)).at(-1))
          // A pass on the old version says nothing about the new one.
          const passed = last.filter((x) => x?.result === 'Passed' && x.version === target).length
          return <tr key={r.id}><td className="no">{r.number}</td><td><button className="link" onClick={() => setEdit(r)}>{r.title}</button></td><td>{app[r.app_id]?.name || 'All apps'}</td>
            <td><Tag of={r.priority} /></td><td>{mine.length ? mine.map((c) => c.number).join(', ') : <span className="quiet">None linked</span>}</td>
            <td>{last.some((x) => x?.result === 'Failed') ? <Tag of="Failed" /> : mine.length && passed === mine.length ? <Tag of="Passed" /> : `${passed} of ${mine.length} passed on ${target}`}</td></tr>
        })}</tbody></table></div>}
    {edit && <RequirementForm {...{ env, apps, cases, save }} item={edit} close={() => setEdit(null)} />}
  </>
}

function Design({ env, cases, requirements, testruns, evidence, apps, save, bring, go }) {
  const [at, setAt] = useState('')
  const [edit, setEdit] = useState(null)
  const [lib, setLib] = useState(false)
  const [sheet, setSheet] = useState(false)
  const app = byId(apps), here = apps.filter((a) => inScope(at, a)), one = at.startsWith('a:') && app[at.slice(2)]
  const list = cases.filter((c) => inScope(at, app[c.app_id]))
  return <div className="panes"><Tree {...{ env, apps, at }} choose={setAt} note={(l) => cases.filter((c) => l.some((a) => a.id === c.app_id)).length} />
    <section><div className="bar-row"><h2>{count(list.length, 'test case')}</h2>
      <button onClick={() => setLib(true)}><Icon name="check" />Ready-made tests</button><CopyTests {...{ env, save }} />
      <button onClick={() => setSheet(true)}><Icon name="log" />Import test cases</button><button onClick={bring}><Icon name="apps" />Import apps</button>
      <button className="main" onClick={() => setEdit({ app_id: one ? one.id : '' })}><Icon name="plus" />New test case</button></div>
      {one && <div className="row about"><div className="grow"><b>{one.name}</b> {one.version}<small className="quiet">{one.team} team{one.imported && '. Imported from Excel'}</small></div>
        <div className="grow"><small className="quiet">AppNode</small><AppNodes app={one} /></div>
        <button onClick={() => showEvidence(env, one.id, go)}><Icon name="clip" size={18} />Evidence ({evidenceOf(evidence, testruns).filter((f) => f.app_id === one.id).length})</button>
        {one.imported && !testruns.some((r) => r.app_id === one.id && r.logs.length) && <button className="ghost" onClick={async () => { if (await save(() => call('DELETE', `testing/${env}/apps/${one.id}`), `${one.name} and its test cases removed.`)) setAt('') }}>Remove this app</button>}</div>}
      {!list.length ? <Empty icon="apps" title="No test cases here yet"><p>Write one with its steps and expected results, or choose from the ready-made ones.</p></Empty>
        : <div className="card scroll"><table><thead><tr><th>Number</th><th>Test case</th><th>Type</th><th>Priority</th><th>Steps</th><th>Assigned to</th></tr></thead>
          <tbody>{list.map((c) => <tr key={c.id}><td className="no">{c.number}</td><td><button className="link" onClick={() => setEdit(c)}>{c.name}</button><small className="quiet">{app[c.app_id].name}</small></td>
            <td>{c.type}</td><td><Tag of={c.priority} /></td><td>{c.steps.length}</td><td>{c.assigned || <span className="quiet">Nobody</span>}</td></tr>)}</tbody></table></div>}
    </section>
    {sheet && <ImportCases {...{ env, save }} close={() => setSheet(false)} />}
    {lib && <Library {...{ env, save, cases }} apps={here} close={() => setLib(false)} />}
    {edit && <CaseForm {...{ env, apps, requirements, testruns, save }} item={edit} close={() => setEdit(null)} />}</div>
}

/** The cycle that is chosen, remembered while the tab is open. */
export function useCycle(env, cycles) {
  const [id, setId] = useState(sessionStorage.getItem('cycle-' + env))
  const cycle = cycles.find((c) => c.id === id) || cycles.findLast((c) => !c.closed) || cycles.at(-1)
  return [cycle, (v) => { sessionStorage.setItem('cycle-' + env, v); setId(v) }]
}
export const CyclePick = ({ cycles, cycle, choose }) => <label className="field pick">Test cycle<select value={cycle.id} onChange={(e) => choose(e.target.value)}>
  {cycles.map((c) => <option key={c.id} value={c.id}>{c.name}{c.closed ? ' (closed)' : ''}</option>)}</select></label>

function Execution({ env, cycles, cases, testruns, defects, apps, save, go }) {
  const [cycle, choose] = useCycle(env, cycles)
  const [at, setAt] = useState('')
  const [only, setOnly] = useState('')
  const [who, setWho] = useState('')
  const [give, setGive] = useState('')
  const [picked, setPicked] = useState([])
  const [run, setRun] = useState(null)
  const [quick, setQuick] = useState(false)
  if (!cycle) return <Empty icon="play" title="Create a test cycle first"><p>Test runs belong to a cycle.</p><button className="main" onClick={() => go('Test plan')}>Go to Test plan</button></Empty>
  const app = byId(apps), test = byId(cases)
  const all = testruns.filter((r) => r.cycle_id === cycle.id)
  const list = all.filter((r) => inScope(at, app[r.app_id]) && (!only || resultOf(r) === only) && (!who || r.assigned === who))
  const people = [...new Set(all.map((r) => r.assigned).filter(Boolean))].sort()
  const missing = cases.filter((c) => inScope(at, app[c.app_id]) && (!cycle.teams.length || cycle.teams.includes(app[c.app_id].team)) && !all.some((r) => r.case_id === c.id))
  const on = picked.filter((id) => list.some((r) => r.id === id))
  const open = testruns.find((r) => r.id === run)
  const next = open && list[list.findIndex((r) => r.id === run) + 1]
  return <>
    <div className="row filters"><CyclePick {...{ cycles, cycle, choose }} />
      <label className="field pick">Show<select value={only} onChange={(e) => setOnly(e.target.value)}><option value="">Every result</option>{['Not run', ...RESULTS].map((r) => <option key={r}>{r}</option>)}</select></label>
      {people.length > 0 && <label className="field pick">Assigned to<select value={who} onChange={(e) => setWho(e.target.value)}><option value="">Everyone</option>{people.map((x) => <option key={x}>{x}</option>)}</select></label>}</div>
    <div className="panes"><Tree {...{ env, apps, at }} choose={setAt} note={(l) => {
      const mine = all.filter((r) => l.some((a) => a.id === r.app_id))
      return `${mine.filter((r) => resultOf(r) === 'Passed').length}/${mine.length}`
    }} />
      <section><div className="bar-row"><h2>{count(list.length, 'test run')}</h2>
        {!cycle.closed && missing.length > 0 && <button onClick={() => save(() => call('POST', `testing/${env}/runs`, { cycle_id: cycle.id, case_ids: missing.map((c) => c.id) }), (r) => `${count(r.added, 'test run')} added.`)}><Icon name="plus" />Add {count(missing.length, 'missing test')}</button>}</div>
        {on.length > 0 && !cycle.closed && <div className="row picked"><b className="grow">{count(on.length, 'test run')} chosen</b><form className="give" onSubmit={async (e) => {
          e.preventDefault()
          if (await save(() => call('POST', `testing/${env}/assign`, { run_ids: on, assigned: give }), (r) => `${count(r.assigned, 'test run')} given to ${give}.`)) { setPicked([]); setGive('') }
        }}><input required aria-label="Tester" placeholder="Tester" value={give} onChange={(e) => setGive(e.target.value)} /><button>Assign</button></form><button className="main" onClick={() => setQuick(true)}>Record one result for all</button></div>}
        {!list.length ? <Empty icon="play" title="No test runs here"><p>{cases.length ? 'Add the missing tests to this cycle, or change the filter.' : 'Write test cases in Test design first.'}</p></Empty>
          : <div className="card scroll"><table><thead><tr>{!cycle.closed && <th><input type="checkbox" aria-label="Choose all shown" checked={on.length === list.length} onChange={(e) => setPicked(e.target.checked ? list.map((r) => r.id) : [])} /></th>}
            <th>Run</th><th>Test</th><th>Result</th><th>Last tested</th><th></th></tr></thead>
            <tbody>{list.map((r) => {
              const last = r.logs.at(-1), bugs = defects.filter((d) => d.run_id === r.id && d.status !== 'Closed').length
              return <tr key={r.id}>{!cycle.closed && <td><input type="checkbox" aria-label={`Choose ${r.number}`} checked={picked.includes(r.id)} onChange={() => setPicked(picked.includes(r.id) ? picked.filter((x) => x !== r.id) : [...picked, r.id])} /></td>}
                <td className="no">{r.number}</td><td><b>{test[r.case_id].name}</b><small className="quiet">{app[r.app_id].name}</small>{r.assigned && <small className="quiet">For {r.assigned}</small>}</td>
                <td><Tag of={resultOf(r)} />{bugs > 0 && <small className="quiet">{count(bugs, 'open defect')}</small>}</td>
                <td className={last && 'last'}>{last ? <>{when(last.at)}<small className="quiet">{last.by}, on {last.version}</small></> : <span className="quiet">Never</span>}</td>
                <td><button aria-label={`${cycle.closed ? 'View' : 'Run'} ${r.number}`} onClick={() => setRun(r.id)}>{cycle.closed ? 'View' : 'Run'}</button></td></tr>
            })}</tbody></table></div>}
      </section></div>
    {open && <RunTest key={open.id} {...{ env, save, next }} bugs={defects.filter((d) => d.run_id === open.id && d.status !== 'Closed')} run={open} test={test[open.case_id]} app={app[open.app_id]} closed={cycle.closed} go={setRun} close={() => setRun(null)} />}
    {quick && <Quick {...{ env, save }} ids={on} ask={testruns.some((r) => on.includes(r.id) && !app[r.app_id].state)} close={() => setQuick(false)} done={() => setPicked([])} />}
  </>
}

/** qTest's Quick Run: one result for several tests that people have already done. */
function Quick({ env, ids, ask, save, close, done }) {
  const [version, setVersion] = useState('')
  const [result, setResult] = useState('')
  const [actual, setActual] = useState('')
  const note = ['Failed', 'Blocked'].includes(result)
  return <Dialog title={`Record a result for ${count(ids.length, 'test')}`} icon="save" close={close}><form onSubmit={async (e) => {
    e.preventDefault()
    if (await save(() => call('POST', `testing/${env}/results`, { run_ids: ids, result, actual, version }), (r) => `${count(r.recorded, 'result')} recorded.`)) { done(); close() }
  }}><p>Only record tests that somebody has really done. Each one gets its own line in the ledger, under the name {person.get() || '(enter your name first)'}.</p>
    {ask && <VersionPick value={version} set={setVersion} />}
    <Results value={result} set={setResult} />
    <label className="field">What happened{note ? '' : ' (optional)'}<textarea required={note} value={actual} onChange={(e) => setActual(e.target.value)} /></label>
    <div className="actions"><button className="main" disabled={!result}>Record</button></div></form></Dialog>
}

/** For an app that the tool does not move, only the tester knows what it runs on. */
export function VersionPick({ value, set }) {
  const { settings } = useTool()
  return <label className="field pick">BusinessWorks version you tested on<select required value={value} onChange={(e) => set(e.target.value)}><option value="" disabled>Choose a version</option>
    {[settings.target_version, settings.source_version].map((v) => <option key={v}>{v}</option>)}</select></label>
}

export const Results = ({ value, set, label = 'Result' }) => <div className="results" role="group" aria-label={label}>{RESULTS.map((r) =>
  <button type="button" key={r} className={TONES[r]} aria-pressed={value === r} onClick={() => set(value === r ? '' : r)}><Icon name={MARKS[r]} size={16} />{r}</button>)}</div>

function Defects({ env, defects, testruns, apps, save }) {
  const [edit, setEdit] = useState(null)
  const [all, setAll] = useState(false)
  const app = byId(apps), run = byId(testruns)
  const list = defects.filter((d) => all || d.status !== 'Closed')
  return <>
    <div className="bar-row"><p>Problems found while testing. A failed test can open one for you. Add the Jira link if your team tracks it there.</p>
      <label className="check"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />Show closed</label>
      <button className="main" onClick={() => setEdit({})}><Icon name="plus" />New defect</button></div>
    {!list.length ? <Empty icon="check" title={defects.length ? 'No open defects' : 'No defects recorded'}><p>Nothing here needs fixing.</p></Empty>
      : <div className="card scroll"><table><thead><tr><th>Number</th><th>Defect</th><th>Severity</th><th>Status</th><th>Assigned to</th><th>Found in</th></tr></thead>
        <tbody>{list.map((d) => <tr key={d.id}><td className="no">{d.number}</td><td><button className="link" onClick={() => setEdit(d)}>{d.title}</button><small className="quiet">{app[d.app_id].name}</small></td>
          <td><Tag of={d.severity} /></td><td><Tag of={d.status} /></td><td>{d.assigned || <span className="quiet">Nobody</span>}</td><td>{run[d.run_id]?.number || 'Added by hand'}<small className="quiet">{d.by}, {when(d.at)}</small></td></tr>)}</tbody></table></div>}
    {edit && <DefectForm {...{ env, apps, save }} item={edit} close={() => setEdit(null)} />}
  </>
}
