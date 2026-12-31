import { useState } from 'react'
import { call, when } from './api.js'
import { Icon } from './icons.jsx'
import { Dialog } from './parts.jsx'

const LEVELS = ['Critical', 'High', 'Medium', 'Low']
const TYPES = ['Smoke', 'Functional', 'Integration', 'Regression', 'Performance', 'Other']

/** The frame that all four forms share: fields, Save, and Remove for a saved record. */
export function Form({ kind, what, icon, env, item, blank, save, close, wide, removable = true, children }) {
  const [v, setV] = useState({ ...blank, ...item })
  const set = (k) => (e) => setV({ ...v, [k]: e.target ? (e.target.type === 'checkbox' ? e.target.checked : e.target.value) : e })
  const path = `testing/${env}/${kind}${item.id ? '/' + item.id : ''}`
  return <Dialog title={item.id ? `${item.number}: edit ${what}` : `New ${what}`} icon={icon} close={close} wide={wide}><form onSubmit={async (e) => {
    e.preventDefault()
    const body = Object.fromEntries(Object.keys(blank).map((k) => [k, v[k]]))
    if (await save(() => call(item.id ? 'PUT' : 'POST', path, body), 'Saved.')) close()
  }}>{children(v, set, setV)}
    <div className="actions"><button className="main">Save</button>
      {item.id && removable && <button type="button" className="ghost" onClick={async () => { if (await save(() => call('DELETE', path), 'Removed.')) close() }}>Remove</button>}</div></form></Dialog>
}
export const Text = ({ label, ...p }) => <label className="field">{label}<input {...p} /></label>
export const Area = ({ label, ...p }) => <label className="field">{label}<textarea {...p} /></label>
export const Pick = ({ label, options, ...p }) => <label className="field">{label}<select {...p}>{options.map((o) => <option key={o}>{o}</option>)}</select></label>
const AppPick = ({ apps, any, ...p }) => <label className="field">App<select {...p}><option value="" disabled={!any}>{any || 'Choose an app'}</option>
  {[...new Set(apps.map((a) => `${a.domain} / ${a.appspace}`))].sort().map((g) => <optgroup key={g} label={g}>{apps.filter((a) => `${a.domain} / ${a.appspace}` === g).map((a) =>
    <option key={a.id} value={a.id}>{a.name}</option>)}</optgroup>)}</select></label>

export function RequirementForm({ apps, cases, ...p }) {
  const linked = cases.filter((c) => c.requirement_ids.includes(p.item.id))
  return <Form {...p} kind="requirements" what="requirement" icon="log" blank={{ title: '', detail: '', priority: 'Medium', app_id: null }}>{(v, set, setV) => <>
    <Text label="Requirement" required value={v.title} onChange={set('title')} />
    <Area label="Details (optional)" value={v.detail} onChange={set('detail')} />
    <div className="fields"><AppPick apps={apps} any="All apps" value={v.app_id || ''} onChange={(e) => setV({ ...v, app_id: e.target.value || null })} />
      <Pick label="Priority" options={LEVELS} value={v.priority} onChange={set('priority')} /></div>
    <p className="quiet">{linked.length ? `Proved by ${linked.map((c) => c.number).join(', ')}.` : 'To link a test case, open it in Test design and tick this requirement.'}</p></>}</Form>
}

export function CaseForm({ apps, requirements, testruns, ...p }) {
  const runs = testruns.filter((r) => r.case_id === p.item.id)
  return <Form {...p} wide kind="cases" what="test case" icon="apps" removable={!runs.some((r) => r.logs.length)}
    blank={{ app_id: '', name: '', description: '', precondition: '', data: '', type: 'Functional', priority: 'Medium', assigned: '', steps: [{ do: '', expect: '' }], requirement_ids: [] }}>{(v, set, setV) => {
      const step = (i, change) => setV({ ...v, steps: v.steps.map((s, n) => (n === i ? { ...s, ...change } : s)) })
      const links = requirements.filter((r) => !r.app_id || r.app_id === v.app_id || v.requirement_ids.includes(r.id))
      return <>
        <div className="fields"><AppPick apps={apps} required disabled={runs.length > 0} value={v.app_id} onChange={set('app_id')} />
          <Text label="Name" required value={v.name} onChange={set('name')} />
          <Pick label="Type" options={TYPES} value={v.type} onChange={set('type')} /><Pick label="Priority" options={LEVELS} value={v.priority} onChange={set('priority')} /><Text label="Assigned to (optional)" value={v.assigned} onChange={set('assigned')} /></div>
        <div className="fields"><Area label="Description (optional)" value={v.description} onChange={set('description')} />
          <Area label="Precondition (optional)" value={v.precondition} onChange={set('precondition')} />
          <Area label="Test data (optional)" value={v.data} onChange={set('data')} /></div>
        <h3>Steps</h3>
        <ol className="steps">{v.steps.map((s, i) => <li key={i}><span className="num">{i + 1}</span>
          <label className="field">What to do<textarea required value={s.do} onChange={(e) => step(i, { do: e.target.value })} /></label>
          <label className="field">Expected result<textarea value={s.expect} onChange={(e) => step(i, { expect: e.target.value })} /></label>
          {v.steps.length > 1 && <button type="button" className="ghost" aria-label={`Remove step ${i + 1}`} onClick={() => setV({ ...v, steps: v.steps.filter((_, n) => n !== i) })}>Remove</button>}</li>)}</ol>
        <button type="button" onClick={() => setV({ ...v, steps: [...v.steps, { do: '', expect: '' }] })}><Icon name="plus" />Add a step</button>
        {links.length > 0 && <fieldset className="linked"><legend>Requirements that this test proves</legend>{links.map((r) => <label className="check" key={r.id}>
          <input type="checkbox" checked={v.requirement_ids.includes(r.id)} onChange={(e) => setV({ ...v, requirement_ids: e.target.checked ? [...v.requirement_ids, r.id] : v.requirement_ids.filter((x) => x !== r.id) })} />{r.number} {r.title}</label>)}</fieldset>}
      </>
    }}</Form>
}

export function DefectForm({ apps, ...p }) {
  return <Form {...p} kind="defects" what="defect" icon="alert" removable={!p.item.run_id}
    blank={{ app_id: '', title: '', detail: '', severity: 'Medium', status: 'New', assigned: '', link: '', comment: '' }}>{(v, set) => <>
      <Text label="Title" required value={v.title} onChange={set('title')} />
      <Area label="What happened" value={v.detail} onChange={set('detail')} />
      <div className="fields"><AppPick apps={apps} required value={v.app_id} onChange={set('app_id')} />
        <Pick label="Severity" options={LEVELS} value={v.severity} onChange={set('severity')} />
        <Pick label="Status" options={['New', 'In progress', 'Ready to retest', 'Closed']} value={v.status} onChange={set('status')} />
        <Text label="Assigned to (optional)" value={v.assigned} onChange={set('assigned')} />
        <Text label="Jira key or link (optional)" value={v.link} onChange={set('link')} /></div>
      {p.item.id && <Text label="Add a comment (optional)" value={v.comment} onChange={set('comment')} />}
      {p.item.history?.length > 0 && <fieldset className="linked"><legend>History</legend><ul className="rules">{p.item.history.map((h, i) => <li key={i}><span><b>{h.status}</b> {h.note}<small className="quiet">{h.by}, {when(h.at)}</small></span></li>)}</ul></fieldset>}</>}</Form>
}
