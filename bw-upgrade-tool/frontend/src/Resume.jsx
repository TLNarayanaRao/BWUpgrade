import { Fragment, useEffect, useState } from 'react'
import { call, count } from './api.js'
import { Icon } from './icons.jsx'
import { Commands, Dialog, useTool } from './parts.jsx'

const short = (label) => { const t = label.split(': ').slice(1).join(': ') || label; return t[0].toUpperCase() + t.slice(1) }

/** Where a run that stopped goes on: what is kept, and the first step of each server, domain or app. */
export default function Resume({ id, close }) {
  const { act, open, visit, live } = useTool()
  const [plan, setPlan] = useState(null)
  const [error, setError] = useState('')
  const [hand, setHand] = useState([])
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { call('GET', `runs/${id}/resume`).then(setPlan, (e) => setError(e.message)) }, [id])
  const upgrade = plan?.kind === 'upgrade'
  const broken = plan?.lanes.filter((x) => x.next?.error) || []
  const rest = plan?.lanes.filter((x) => !x.next?.error) || []
  const go = async () => {
    setBusy(true)
    const r = await act(() => call('POST', 'runs', { kind: plan.kind, target_id: plan.target_id, resume: id, confirm: typed, by_hand: hand }))
    if (!r) return setBusy(false)
    close()
    if (upgrade) visit(plan.env, 'Servers')
    else open(r.id)
  }
  return <Dialog title={plan ? `Resume: ${plan.title}` : 'Resume'} icon="play" close={close} wide>
    {error && <p className="bad-text">{error}</p>}
    {!plan && !error && <p>Loading…</p>}
    {plan && <>
      <p><b>{count(plan.kept, 'finished step')} {plan.kept === 1 ? 'is' : 'are'} kept and {plan.kept === 1 ? 'does' : 'do'} not run again.</b> {count(plan.steps.length, 'step')} {plan.steps.length === 1 ? 'is' : 'are'} left.</p>
      <p className={live ? 'hint live' : 'hint'}>{live ? 'This runs on real servers.' : 'This is a simulation. No real server is contacted.'}</p>
      {plan.changed && <p className="hint">The list of servers, files or apps changed after the upgrade stopped. The new steps are included.</p>}
      {broken.length > 0 && <h3>Where it stopped</h3>}
      {broken.map(({ id: lane, name, next, kept }) => <section className="stopped" key={lane}>
        <p><Icon name="alert" size={19} /> <b>{name}: {short(next.label)}</b> <small className="quiet">{count(kept, 'step')} kept</small></p>
        <p className="bad-text">{next.error}</p>
        <p className="quiet">{next.how}</p>
        {next.by_hand && <label className="check"><input type="checkbox" checked={hand.includes(next.key)}
          onChange={(e) => setHand(e.target.checked ? [...hand, next.key] : hand.filter((k) => k !== next.key))} />
          <span>I finished this installation by hand on the server. Do not run the installer again.</span></label>}
      </section>)}
      {rest.length > 0 && <><h3>{broken.length ? 'The others' : 'Where each one continues'}</h3>
        <ul className="continues">{rest.map((x) => <li key={x.id || 'db'}><Icon name={x.next ? 'play' : 'check'} size={17} /><b>{x.name}</b>
          <span>{x.next ? `Continues at: ${short(x.next.label)}` : 'Finished'}</span><small className="quiet">{count(x.kept, 'step')} kept</small></li>)}</ul></>}
      <details className="tibco"><summary>See the {count(plan.steps.length, 'step')} that will run, with their commands</summary>
        <div className="plan">{plan.steps.map((s, i) => <Fragment key={s.key}>
          {s.phase && s.phase !== plan.steps[i - 1]?.phase && <h3>{s.phase}</h3>}
          <details><summary><span className="num">{i + 1}</span><span className="grow">{s.label}</span><span className="quiet">{count(s.preview.length, 'command')}</span></summary>
            <Commands list={s.preview} /></details></Fragment>)}</div></details>
      {plan.env === 'Prod' && <label className="field">Type Prod to confirm work on production
        <input value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" /></label>}
    </>}
    <div className="actions"><button className="main" disabled={!plan || busy || (plan.env === 'Prod' && typed !== 'Prod')} onClick={go}><Icon name="play" />Resume</button>
      <button onClick={close}>Cancel</button></div>
  </Dialog>
}
