import { useEffect, useState } from 'react'
import { call, count, person, when } from './api.js'
import { Icon } from './icons.jsx'
import { Dialog, Empty } from './parts.jsx'
import { Area, Form, Pick, Text } from './TestForms.jsx'
import { Bar, day } from './Testing.jsx'

const ENVS = ['DEV', 'QA', 'Pre-prod']
const points = (...list) => list.map((text) => ({ text, done: false }))
const ENTRY = points('The apps to test are named, with their delivery teams', 'Test data is ready, with the known results from the old version', 'The systems that the apps call are up and can be reached from the new servers',
  'Testers can sign in to the systems they need', 'Everyone who shares this environment knows the dates')
const EXIT = points('Each delivery team agrees with the results', 'Evidence is added for every app', 'Open problems have an owner and a date')
const RISKS = 'Test data is missing or old: ask the owner of each system for it one week before the start.\nAnother team uses the same environment: agree on the dates before the start.\nA connected system is down: record the test as Blocked and plan it again.'

// What each kind of round is for. Choosing one fills in the plan, which people then change.
const KINDS = {
  'Baseline on the old version': { goal: 'Record how each app behaves on the old version, so that there is something to compare with.', entry: ENTRY.slice(1, 4), exit: points('The outputs and answer times are kept as evidence') },
  'After the server upgrade': { goal: 'Show that the new servers, agents and domains work before any app moves.', entry: [...points('The server upgrade finished without a failed step'), ...ENTRY.slice(2)], exit: EXIT },
  'After the app moves': { goal: 'Show that each app does on the new version what it did on the old one.', entry: [...points('The apps have moved to the new servers', 'The old copies are stopped'), ...ENTRY], exit: [...EXIT, ...points('Moving back has been tried for one app')] },
  Regression: { goal: 'Show that nothing else changed after a fix or a new app version.', entry: ENTRY, exit: EXIT },
  Performance: { goal: 'Show that the apps carry the normal and the busiest load on the new servers.', entry: [...points('The load of a normal busy hour is known from the old servers', 'Monitoring of processor and memory is on'), ...ENTRY.slice(1, 5)], exit: [...points('Answer times are no worse than on the old version'), ...EXIT] },
  Other: { goal: '', entry: [], exit: [] },
}
const fresh = (kind) => ({ kind, goal: KINDS[kind].goal, entry: KINDS[kind].entry, exit: KINDS[kind].exit, risks: kind === 'Other' ? '' : RISKS })
const PLAN = ['name', 'kind', 'goal', 'lead', 'testers', 'teams', 'out_of_scope', 'setup', 'risks', 'entry', 'exit', 'pass_rate', 'start', 'end', 'closed']
const today = (n = 0) => { const d = new Date(Date.now() + n * 864e5); return new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10) }

export default function Plan({ env, cycles, testruns, cases, apps, defects, save, go }) {
  const [edit, setEdit] = useState(null)
  const [see, setSee] = useState(null)
  const [pick, setPick] = useState(null)
  const bare = apps.filter((a) => !cases.some((c) => c.app_id === a.id))
  const shown = cycles.find((c) => c.id === see)
  return <>
    <div className="bar-row"><p>A test cycle is one round of testing with its own plan. You test each app, record the result here, and sign the round off when its rules are met.</p>
      <CopyTests {...{ env, cases, save }} /><button className="main" onClick={() => setEdit({})}><Icon name="plus" />New test cycle</button></div>
    {bare.length > 0 && <div className="advice"><Icon name="apps" size={24} /><div className="grow"><p><b>{bare.length} of {count(apps.length, `${env} app`)} {bare.length === 1 ? 'has' : 'have'} no test cases yet.</b> Choose from the ready-made tests for this upgrade, then change them to fit each app.</p>
      <button onClick={() => setPick(bare)}>Choose tests for {count(bare.length, 'app')}</button></div></div>}
    {!cycles.length && <Empty icon="flag" title="No test cycles yet"><p>Start with one on the old version, so that you can compare. Then plan one after the server upgrade and one after each move.</p></Empty>}
    <div className="cards wide section">{cycles.map((c) => {
      const runs = testruns.filter((r) => r.cycle_id === c.id), met = c.rules.filter((r) => r.ok).length, sign = c.signoffs.at(-1)
      const late = !c.closed && c.end < today()
      return <article className="card cycle" key={c.id}><div className="card-head"><h3>{c.name}</h3>
        <span className={'status ' + (c.closed ? ({ Go: 'good', 'No go': 'bad' }[sign?.decision] || (sign ? 'mid' : '')) : late ? 'mid' : 'busy')}><i />{c.closed ? (sign ? sign.decision : 'closed') : late ? 'past its end date' : 'open'}</span></div>
        <p className="quiet">{c.number}. {c.kind === 'Other' ? '' : c.kind + '. '}{day(c.start)} to {day(c.end)}{c.lead && `. Lead: ${c.lead}`}</p>
        <p className="quiet">{c.teams.length ? `Teams: ${c.teams.join(', ')}` : 'All delivery teams'}</p>
        <Bar runs={runs} /><p className={met === c.rules.length ? 'done-line' : 'quiet'}>{met} of {c.rules.length} rules met</p>
        <div className="card-foot"><button className={c.closed ? '' : 'main'} onClick={() => { sessionStorage.setItem('cycle-' + env, c.id); go('Test execution') }}>Open test runs</button>
          <button onClick={() => setSee(c.id)}>{c.closed ? 'Plan and decision' : 'Plan and sign-off'}</button>
          <a className="download" href={`/api/testing/${env}/cycles/${c.id}/report`} target="_blank" rel="noreferrer"><Icon name="down" size={18} />Report</a></div></article>
    })}</div>
    {edit && <CycleForm {...{ env, save, testruns, cases, apps }} item={edit} close={() => setEdit(null)} />}
    {shown && !edit && <PlanView {...{ env, save }} c={shown} edit={() => { setSee(null); setEdit(shown) }} close={() => setSee(null)} />}
    {pick && <Library {...{ env, save, cases }} apps={pick} close={() => setPick(null)} />}
  </>
}

function Points({ label, hint, list, set, ticks }) {
  const change = (i, x) => set(list.map((p, n) => (n === i ? { ...p, ...x } : p)))
  return <fieldset className="points"><legend>{label}</legend><p className="quiet">{hint}</p>
    {list.map((p, i) => <div className="point" key={i}>{ticks && <input type="checkbox" aria-label={`Met: ${p.text}`} checked={p.done} onChange={(e) => change(i, { done: e.target.checked })} />}
      <input required aria-label={`${label}, line ${i + 1}`} value={p.text} onChange={(e) => change(i, { text: e.target.value })} />
      <button type="button" className="ghost" aria-label={`Remove: ${p.text}`} onClick={() => set(list.filter((_, n) => n !== i))}>Remove</button></div>)}
    <button type="button" onClick={() => set([...list, { text: '', done: false }])}><Icon name="plus" />Add a line</button></fieldset>
}

function CycleForm({ cases, testruns, apps, ...p }) {
  const saved = !!p.item.id
  const teams = [...new Set([...apps.map((a) => a.team), ...(p.item.teams || [])])].sort()
  const item = saved ? { ...Object.fromEntries(PLAN.map((k) => [k, p.item[k]])), id: p.item.id, number: p.item.number } : {}
  return <Form {...p} item={item} wide kind="cycles" what="test cycle" icon="flag" removable={!p.item.signoffs?.length && !testruns.some((r) => r.cycle_id === p.item.id && r.logs.length)}
    blank={{ name: '', lead: '', testers: '', teams: [], out_of_scope: '', setup: '', pass_rate: 100, start: today(), end: today(7), closed: false, fill: true, ...fresh('After the app moves') }}>{(v, set, setV) => {
      const n = cases.filter((c) => !v.teams.length || v.teams.includes(apps.find((a) => a.id === c.app_id)?.team)).length
      return <>
        <div className="fields"><Pick label="Kind of testing" options={Object.keys(KINDS)} value={v.kind} onChange={(e) => setV(saved ? { ...v, kind: e.target.value } : { ...v, ...fresh(e.target.value) })} />
          <Text label="Name" required value={v.name} onChange={set('name')} placeholder={`${p.env}: ${v.kind.toLowerCase()}`} /></div>
        <Area label="Goal" value={v.goal} onChange={set('goal')} />
        <div className="fields"><Text label="Start" type="date" required value={v.start} onChange={set('start')} /><Text label="End" type="date" required value={v.end} onChange={set('end')} />
          <Text label="Test lead" value={v.lead} onChange={set('lead')} /><Text label="Testers" value={v.testers} onChange={set('testers')} /></div>
        <fieldset><legend>Delivery teams in this round</legend><p className="quiet">{v.teams.length ? 'Only apps of the ticked teams count.' : 'Nothing is ticked, so every team is included.'}</p>
          <div className="ticks">{teams.map((t) => <label className="check" key={t}><input type="checkbox" checked={v.teams.includes(t)} onChange={(e) => setV({ ...v, teams: e.target.checked ? [...v.teams, t] : v.teams.filter((x) => x !== t) })} />{t}</label>)}</div></fieldset>
        <div className="fields"><Area label="Environment, access and test data" value={v.setup} onChange={set('setup')} placeholder="Servers, connected systems, test accounts, where the test data is" />
          <Area label="Not part of this round" value={v.out_of_scope} onChange={set('out_of_scope')} /></div>
        <Area rows="4" label="Risks and what you do about them" value={v.risks} onChange={set('risks')} />
        <Points label="Before testing starts" hint="Tick each one when it is true." ticks={saved} list={v.entry} set={(entry) => setV({ ...v, entry })} />
        <Points label="Before you sign off" hint="The tool already checks that every app is tested, that every test has a result, and that no serious defect is open. Add what only people can judge." ticks={saved} list={v.exit} set={(exit) => setV({ ...v, exit })} />
        <Text label="Share of tests that must pass, in percent" type="number" min="0" max="100" required value={v.pass_rate} onChange={(e) => setV({ ...v, pass_rate: e.target.value === '' ? '' : +e.target.value })} />
        {saved ? <label className="check"><input type="checkbox" checked={v.closed} onChange={set('closed')} />Closed. A closed cycle takes no more results, but you can open it again.</label>
          : <label className="check"><input type="checkbox" checked={v.fill} onChange={set('fill')} />Add {n === cases.length ? `all ${n}` : `the ${n}`} test cases of {v.teams.length ? 'these teams' : p.env} to it</label>}</>
    }}</Form>
}

const Mark = ({ ok }) => <span className={'mark ' + (ok ? 'good' : 'bad')}><Icon name={ok ? 'check' : 'clock'} size={15} /></span>

/** The whole plan on one page, with what is still missing and the decision. */
function PlanView({ env, c, save, edit, close }) {
  const [decision, setDecision] = useState('')
  const [note, setNote] = useState('')
  const missed = c.rules.filter((r) => !r.ok).length
  const facts = [['Goal', c.goal], ['Test lead', c.lead], ['Testers', c.testers], ['Teams', c.teams.join(', ') || 'All delivery teams'], ['Environment, access and test data', c.setup], ['Not part of this round', c.out_of_scope], ['Risks', c.risks]].filter((f) => f[1])
  return <Dialog title={c.name} icon="flag" wide close={close}>
    <p className="quiet">{c.number}. {c.kind}, {day(c.start)} to {day(c.end)}</p>
    <dl className="facts-list">{facts.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
    {c.entry.length > 0 && <><h3>Before testing starts</h3><ul className="rules">{c.entry.map((r, i) => <li key={i}><Mark ok={r.done} /><span>{r.text}</span></li>)}</ul></>}
    <h3>Before you sign off</h3><ul className="rules">{c.rules.map((r, i) => <li key={i}><Mark ok={r.ok} /><span>{r.text}<small className="quiet">{r.note}</small></span></li>)}</ul>
    <div className="actions"><button onClick={edit}>Edit the plan</button></div>
    {c.signoffs.length > 0 && <><h3 className="past">Decisions so far</h3>{[...c.signoffs].reverse().map((s, i) => <article className="entry" key={i}><div className="entry-head">
      <span className={'status ' + (s.decision === 'Go' ? 'good' : s.decision === 'No go' ? 'bad' : 'mid')}><i />{s.decision}</span><b>{s.by}</b><span className="quiet">{when(s.at)}</span></div>
      {s.note && <p>{s.note}</p>}{s.missed.length > 0 && <p className="quiet">Not met then: {s.missed.join('; ')}</p>}</article>)}</>}
    {!c.closed && <form onSubmit={async (e) => {
      e.preventDefault()
      if (await save(() => call('POST', `testing/${env}/cycles/${c.id}/sign-off`, { decision, note }), 'Decision recorded. The cycle is closed.')) close()
    }}><h3 className="past">Sign off this round</h3>
      <p>{missed ? `${count(missed, 'rule')} ${missed === 1 ? 'is' : 'are'} not met yet. You can still decide, with a reason.` : 'Every rule is met.'} The decision is recorded under the name {person.get() || '(enter your name first)'} and closes the cycle.</p>
      <div className="results" role="group" aria-label="Decision">{[['Go', 'good'], ['Go with known problems', 'mid'], ['No go', 'bad']].map(([d, tone]) => <button type="button" key={d} className={tone} aria-pressed={decision === d} onClick={() => setDecision(d)}>{d}</button>)}</div>
      <label className="field">Reason{decision === 'Go' && !missed ? ' (optional)' : ''}<textarea required={decision !== 'Go' || missed > 0} value={note} onChange={(e) => setNote(e.target.value)} /></label>
      <div className="actions"><button className="main" disabled={!decision}>Record the decision</button></div></form>}
  </Dialog>
}

/** Ready-made tests for this upgrade. The core ones are ticked. */
export function Library({ env, apps, cases, save, close }) {
  const [list, setList] = useState(null)
  const [on, setOn] = useState([])
  const [error, setError] = useState('')
  useEffect(() => { call('GET', 'test-library').then((l) => { setList(l); setOn(l.filter((t) => t.core).map((t) => t.name)) }, (e) => setError(e.message)) }, [])
  const have = new Set(cases.map((c) => c.app_id + c.name))
  const add = apps.reduce((n, a) => n + on.filter((t) => !have.has(a.id + t)).length, 0)
  return <Dialog title={`Ready-made tests for ${apps.length === 1 ? apps[0].name : count(apps.length, 'app')}`} icon="apps" wide close={close}>
    <p>Tick the tests that fit. Skip a test for something the apps do not use. A test that an app already has is not added again.</p>
    {error && <p className="bad-text">{error}</p>}
    {list && [...new Set(list.map((t) => t.group))].map((g) => <section className="lib" key={g}><h3>{g === 'Core' ? 'Core, for every app' : g}</h3>{list.filter((t) => t.group === g).map((t) => <div className="lib-row" key={t.name}>
      <input type="checkbox" aria-label={t.name} checked={on.includes(t.name)} onChange={(e) => setOn(e.target.checked ? [...on, t.name] : on.filter((x) => x !== t.name))} />
      <details><summary><span className="grow"><b>{t.name}</b><small className="quiet">{t.description}</small></span><small className="quiet">{t.priority}</small></summary>
        <p><b>Before you start:</b> {t.precondition}</p>{t.data && <p><b>Test data:</b> {t.data}</p>}
        <ol>{t.steps.map((s, i) => <li key={i}>{s.do} <span className="quiet">{s.expect}</span></li>)}</ol></details></div>)}</section>)}
    <div className="actions sticky"><button className="main" disabled={!add} onClick={async () => {
      if (await save(() => call('POST', `testing/${env}/standard`, { app_ids: apps.map((a) => a.id), tests: on }), (r) => `${count(r.added, 'test case')} added.`)) close()
    }}>Add {count(add, 'test case')}</button><button onClick={close}>Cancel</button></div>
  </Dialog>
}

/** Tests are written once and used in the next environment too. */
export function CopyTests({ env, save }) {
  const [open, setOpen] = useState(false)
  const from = ENVS.filter((e) => e !== env)
  const [source, setSource] = useState(from[Math.max(0, ENVS.indexOf(env) - 1)])
  return <><button onClick={() => setOpen(true)}><Icon name="apps" />Copy tests from {ENVS.indexOf(env) ? ENVS[ENVS.indexOf(env) - 1] : 'another environment'}</button>
    {open && <Dialog title={`Copy tests to ${env}`} icon="apps" close={() => setOpen(false)}>
      <p>Copies the test cases and requirements of apps that are in both environments, by AppSpace and name. Results, defects and evidence are not copied. A test that {env} already has is left as it is.</p>
      <label className="field pick">From<select value={source} onChange={(e) => setSource(e.target.value)}>{from.map((e) => <option key={e}>{e}</option>)}</select></label>
      <div className="actions"><button className="main" onClick={async () => {
        if (await save(() => call('POST', `testing/${env}/copy`, { source }), (r) => (r.cases || r.requirements ? `${count(r.cases, 'test case')} and ${count(r.requirements, 'requirement')} copied from ${source}.` : `${source} has nothing that ${env} does not have.`))) setOpen(false)
      }}>Copy from {source}</button></div></Dialog>}</>
}
