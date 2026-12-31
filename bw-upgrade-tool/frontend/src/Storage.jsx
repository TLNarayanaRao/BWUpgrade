import { useState } from 'react'
import { call, count, person } from './api.js'
import { Icon } from './icons.jsx'
import { useTool } from './parts.jsx'

const PLACES = [
  ['oracle', 'database', 'Oracle database', 'Best for your real test records', ['Your database team backs it up', 'The records survive if this computer is lost', 'Needs an Oracle user from your database team']],
  ['local', 'save', 'Files on this computer', 'Best for trying the tool', ['Nothing to set up', 'You make the backups yourself', 'The records are lost if this computer is lost']],
]

/** Choose where the test records are kept. Shown once before anything else, and later in Settings. */
export function StorageForm({ first, done }) {
  const { storage, act } = useTool()
  const [kind, setKind] = useState(storage.kind || '')
  const [v, setV] = useState({ host: storage.host || '', port: storage.port || 1521, service: storage.service || '', user: storage.user || '', password: '' })
  const [seen, setSeen] = useState(null)
  const [sure, setSure] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const set = (k) => (e) => { setV({ ...v, [k]: e.target.value }); setSeen(null); setSure(false) }
  const same = storage.kind === kind && (kind === 'local' || ['host', 'service', 'user'].every((k) => v[k].trim() === storage[k]) && +v.port === storage.port)
  const body = { kind, ...v, port: +v.port || 1521 }
  const go = async (fn) => {
    setBusy(true); setError('')
    try { return await fn() } catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  const check = () => go(async () => { const r = await call('POST', 'storage/check', body); setSeen(r); return r })
  const save = async (e) => {
    e.preventDefault()
    // Always look first, so that a place with records in it is never taken by surprise.
    const r = seen || await check()
    if (!r || (r.there > 0 && r.here > 0 && !same && !sure)) return
    const out = await go(() => call('PUT', 'storage', { ...body, use_existing: sure }))
    if (!out) return
    setV({ ...v, password: '' }); setSeen(null); setSure(false)
    await act(async () => out, out.copied ? `${count(out.copied, 'record')} copied. Test records are now kept ${kind === 'oracle' ? 'in Oracle' : 'on this computer'}.` : `Test records are kept ${kind === 'oracle' ? 'in Oracle' : 'on this computer'}.`)
    done?.()
  }
  const clash = seen && seen.there > 0 && seen.here > 0 && !same
  return <form onSubmit={save}>
    <div className="places" role="radiogroup" aria-label="Where to keep the test records">{PLACES.map(([k, icon, name, best, facts]) => <label key={k} className={kind === k ? 'place on' : 'place'}>
      <input type="radio" name="place" checked={kind === k} onChange={() => { setKind(k); setSeen(null); setSure(false); setError('') }} />
      <span className="blob small"><Icon name={icon} /></span><b>{name}</b><span className="best">{best}</span>
      <ul>{facts.map((f) => <li key={f}>{f}</li>)}</ul></label>)}</div>
    {kind === 'oracle' && <>
      <div className="fields"><label className="field">Oracle host<input required value={v.host} onChange={set('host')} /></label>
        <label className="field">Port<input required type="number" min="1" max="65535" value={v.port} onChange={set('port')} /></label>
        <label className="field">Service name<input required value={v.service} onChange={set('service')} /></label>
        <label className="field">User<input required value={v.user} onChange={set('user')} autoComplete="off" /></label>
        <label className="field">Password<input type="password" autoComplete="new-password" required={!same} placeholder={same ? 'Saved. Fill in only to change it' : ''} value={v.password} onChange={set('password')} /></label></div>
      <p className="quiet">You enter the password once. It is saved encrypted for your Windows account and never shown again. Use a separate Oracle user, not the one of the BusinessWorks agents.</p></>}
    {error && <p className="bad-text" role="alert">{error}</p>}
    {seen && !error && <div className={clash ? 'hint wait' : 'hint'} role="status">{kind === 'oracle' && <><b>Connected to Oracle {seen.version}.</b> </>}
      {same ? `${count(seen.there, 'record')} there.` : !seen.there && seen.here ? `It is empty. Your ${count(seen.here, 'test record')} will be copied to it, and the old ones stay where they are.`
        : seen.there && !clash ? `It already holds ${count(seen.there, 'test record')}. The tool will use them.` : !seen.there ? 'It is empty and ready.' : null}
      {clash && <><p>That place already holds {count(seen.there, 'test record')}. The tool will show those. The {count(seen.here, 'record')} that you see now will not be copied, and stay where they are.</p>
        <label className="check"><input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} />Yes, use the records that are already there</label></>}</div>}
    <div className="actions"><button className="main" disabled={!kind || busy || (clash && !sure)}>{busy ? 'Working…' : first ? 'Save and continue' : 'Save'}</button>
      {kind === 'oracle' && <button type="button" disabled={busy || !v.host || !v.service || !v.user || (!v.password && !same)} onClick={check}>Test the connection</button>}</div>
  </form>
}

/** The first page a person sees, until the choice is made. */
export function StorageFirst({ name, setName }) {
  const { settings } = useTool()
  return <main className="first shared"><div className="brand"><span className="logo"><Icon name="move" size={22} /></span>
    <div><b>TIBCO AMX BusinessWorks Interactive Automated Upgrade tool</b><span>{settings.source_version} to {settings.target_version}</span></div></div>
    <h1 className="plain">Where should your test records be kept?</h1>
    <p>This covers everything on the Testing tab: test cases, cycles, results, defects and evidence files. Choose this before you set up your apps. You can change it later in Settings.</p>
    <label className="field">Your name<input id="person" required value={name} onChange={(e) => { setName(e.target.value); person.set(e.target.value) }} /></label>
    <div className="card"><StorageForm first /></div>
    <p className="quiet">The progress of server upgrades and app moves always stays on this computer, so that a database problem can never stop an upgrade halfway. {settings.mode === 'live' ? 'Real servers' : 'The simulation'} and {settings.mode === 'live' ? 'the simulation' : 'real servers'} keep separate records.</p></main>
}
