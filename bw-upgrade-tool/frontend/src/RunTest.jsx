import { useState } from 'react'
import { call, person, when } from './api.js'
import { upload } from './Evidence.jsx'
import { Icon } from './icons.jsx'
import { Dialog, useTool } from './parts.jsx'
import { Results, Tag, VersionPick } from './Testing.jsx'

const WORST = ['Failed', 'Blocked', 'Incomplete', 'Passed']
const isLink = (s) => /^https?:\/\//i.test(s)
const Link = ({ to }) => (isLink(to) ? <a href={to} target="_blank" rel="noreferrer">{to}</a> : <>{to}</>)

/** One test run: its steps on top, the new result below, and everything recorded before. */
export default function RunTest({ env, run, test, app, next, bugs, closed, save, go, close }) {
  const { settings, act } = useTool()
  const [steps, setSteps] = useState(test.steps.map(() => ({ result: '', actual: '' })))
  const [picked, setPicked] = useState('')
  const [actual, setActual] = useState('')
  const [link, setLink] = useState('')
  const [files, setFiles] = useState([])
  const [bug, setBug] = useState(null)
  const [fixed, setFixed] = useState([])
  const [busy, setBusy] = useState(false)
  const step = (i, change) => setSteps(steps.map((s, n) => (n === i ? { ...s, ...change } : s)))
  // Until the person chooses, the steps suggest the result: the worst one, once every step has one.
  const done = steps.every((s) => s.result)
  const result = picked || (steps.some((s) => s.result === 'Failed') ? 'Failed' : done ? WORST.find((r) => steps.some((s) => s.result === r)) : '')
  const bad = ['Failed', 'Blocked'].includes(result)
  const [ran, setRan] = useState('')
  const version = app.state === 'moved' ? settings.target_version : settings.source_version
  const send = async (more) => {
    setBusy(true)
    const ok = await save(() => call('POST', `testing/${env}/results`, {
      run_ids: [run.id], result, actual, link, version: ran, file_ids: files.map((f) => f.id), steps, defect: bad && bug ? bug : null, close_defects: result === 'Passed' ? fixed : [],
    }), `${run.number}: ${result} recorded.`)
    setBusy(false)
    if (ok) more ? go(next.id) : close()
  }
  return <Dialog title={`${run.number}: ${test.name}`} icon="play" close={close} wide>
    <p className="quiet">{app.domain} / {app.appspace} / <b>{app.name}</b> {app.version}, {app.team} team</p>
    {!closed && app.state && <p className={app.state === 'moved' ? 'hint' : 'hint wait'}>{app.state === 'moved' ? `This app runs on ${version}.` : `This app still runs on ${version}. The result is recorded against ${version}, not ${settings.target_version}.`}</p>}
    {test.description && <p>{test.description}</p>}
    {test.precondition && <p><b>Before you start:</b> {test.precondition}</p>}
    {test.data && <p><b>Test data:</b> {test.data}</p>}
    {!closed && <form onSubmit={(e) => { e.preventDefault(); send(e.nativeEvent.submitter?.value === 'next') }}>
      {!app.state && <VersionPick value={ran} set={setRan} />}
      <ol className="steps run-steps">{test.steps.map((s, i) => <li key={i}><span className="num">{i + 1}</span>
        <div className="grow"><p><b>{s.do}</b></p>{s.expect && <p className="quiet">Expected: {s.expect}</p>}
          <Results label={`Result of step ${i + 1}`} value={steps[i].result} set={(r) => step(i, { result: r })} />
          {['Failed', 'Blocked', 'Incomplete'].includes(steps[i].result) && <label className="field">What happened at this step<input value={steps[i].actual} onChange={(e) => step(i, { actual: e.target.value })} /></label>}</div></li>)}</ol>
      <h3>Result of the whole test</h3><Results value={result} set={setPicked} />
      <label className="field">What happened{bad ? '' : ' (optional)'}<textarea required={bad} value={actual} onChange={(e) => setActual(e.target.value)} /></label>
      <div className="fields"><label className="field">Link to proof (optional)<input value={link} onChange={(e) => setLink(e.target.value)} /></label>
        <label className="field">Attach evidence (PDF, TXT, screenshots), up to 10 MB each<input type="file" multiple onChange={async (e) => {
          const list = [...e.target.files]
          e.target.value = ''
          for (const f of list) {
            const r = await act(() => upload(env, f))
            if (r) setFiles((x) => [...x, r])
          }
        }} /></label></div>
      {files.length > 0 && <ul className="files">{files.map((f) => <li key={f.id}>{f.name}<button type="button" className="ghost" aria-label={`Remove ${f.name}`} onClick={() => setFiles(files.filter((x) => x.id !== f.id))}>Remove</button></li>)}</ul>}
      {result === 'Passed' && bugs.length > 0 && <fieldset><legend>Open defects of this test</legend>{bugs.map((d) => <label className="check" key={d.id}>
        <input type="checkbox" checked={fixed.includes(d.id)} onChange={(e) => setFixed(e.target.checked ? [...fixed, d.id] : fixed.filter((x) => x !== d.id))} />Close {d.number}, {d.title}. It is fixed.</label>)}</fieldset>}
      {bad && <fieldset><legend>Defect</legend><label className="check"><input type="checkbox" checked={!!bug} onChange={(e) => setBug(e.target.checked ? { title: `${app.name}: ${test.name}`, severity: 'High', link: '' } : null)} />Open a defect for this</label>
        {bug && <div className="fields"><label className="field">Title<input required value={bug.title} onChange={(e) => setBug({ ...bug, title: e.target.value })} /></label>
          <label className="field">Severity<select value={bug.severity} onChange={(e) => setBug({ ...bug, severity: e.target.value })}>{['Critical', 'High', 'Medium', 'Low'].map((s) => <option key={s}>{s}</option>)}</select></label>
          <label className="field">Jira key or link (optional)<input value={bug.link} onChange={(e) => setBug({ ...bug, link: e.target.value })} /></label></div>}</fieldset>}
      <div className="actions"><button className="main" disabled={!result || busy}>Record result</button>
        {next && <button value="next" disabled={!result || busy}>Record and open the next<Icon name="arrow" size={17} /></button>}</div>
      <p className="quiet">Recorded under the name {person.get() || '(enter your name on the left first)'}. A saved result cannot be changed. To correct one, record a new result.</p>
    </form>}
    <h3 className="past">Recorded so far</h3>
    {!run.logs.length && <p className="quiet">Nothing yet.</p>}
    {[...run.logs].reverse().map((l) => <Entry key={l.id} l={l} env={env} />)}
  </Dialog>
}

export function Entry({ l, env, children }) {
  const told = l.steps.filter((s) => s.result)
  return <article className="entry"><div className="entry-head"><Tag of={l.result} /><b>{l.by}</b><span className="quiet">{when(l.at)}, on BusinessWorks {l.version}</span></div>
    {children}
    {l.actual && <p>{l.actual}</p>}
    {l.defect && <p>Defect: <b>{l.defect}</b></p>}
    {l.link && <p>Proof: <Link to={l.link} /></p>}
    {l.files.length > 0 && <p>Files: {l.files.map((f) => <a className="download" key={f.id} href={`/api/testing/${env}/files/${f.id}`} download={f.name}>{f.name}</a>)}</p>}
    {told.length > 0 && <details><summary><span className="grow">Results of {told.length} of {l.steps.length} steps</span></summary>
      <ol>{l.steps.map((s, i) => <li key={i}>{s.do} {s.result ? <Tag of={s.result} /> : <span className="quiet">No result</span>}{s.actual && <p className="quiet">{s.actual}</p>}</li>)}</ol></details>}</article>
}
