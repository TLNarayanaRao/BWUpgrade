import { useState } from 'react'
import { call, count } from './api.js'
import { Icon } from './icons.jsx'
import { Dialog, Status, useTool } from './parts.jsx'

const NEW = { user: '', port: 22, method: 'password', key_file: '', run_as: 'tibco' }
const SAYS = { ok: ['done', 'works'], new: ['prepared', 'not trusted yet'], changed: ['failed', 'host key changed'], failed: ['failed', 'does not work'] }

/** How this computer signs in to the Linux servers of one environment, and a test of each of them. */
export function Connection({ env }) {
  const { settings, servers, runs, act, watch } = useTool()
  const cfg = settings.ssh[env]
  const [edit, setEdit] = useState(null)
  const [rows, setRows] = useState(null)
  const [busy, setBusy] = useState(false)
  const mine = servers.filter((s) => s.env === env)
  const working = runs.some((r) => r.env === env && ['queued', 'running'].includes(r.status))
  const test = async () => {
    setBusy(true)
    const r = await act(() => call('POST', `envs/${env}/ssh/test`))
    if (r) setRows(r)
    setBusy(false)
  }
  const trust = async (list, replace) => {
    for (const r of list) if (!await act(() => call('POST', `envs/${env}/ssh/trust`, { host: r.host, fingerprint: r.fingerprint, replace }), 'Host key accepted.')) return
    await test()
  }
  const fresh = rows?.filter((r) => r.status === 'new') || []
  const good = rows?.filter((r) => r.status === 'ok').length
  const set = (k) => (e) => setEdit({ ...edit, [k]: e.target.value })
  return <section className="card connect" aria-label={`SSH connection for ${env}`}>
    <div className="card-head"><span className="blob small"><Icon name="link" /></span><h3>SSH connection</h3>
      {rows ? <Status of={good === rows.length ? 'done' : 'attention'} words={`${good} of ${count(rows.length, 'server')} work${good === 1 ? 's' : ''}`} /> : cfg && <Status of="not started" words="saved" />}</div>
    {cfg ? <p>This computer signs in as <b>{cfg.user}</b> with {cfg.method === 'key' ? 'a key' : 'a password'}{cfg.run_as ? <>, then runs <code>sudo su - {cfg.run_as}</code></> : ''}. Every command, the TIBCO installer included, runs on the servers as <b>{cfg.run_as || cfg.user}</b>.</p>
      : <p>Enter the account that signs in to the {env} servers. The tool then runs the whole upgrade from this computer.</p>}
    {rows && <ul className="hosts">{rows.map((r) => <li key={r.host}>
      <span className="grow"><b>{r.host}</b><small>{r.server}, {r.side} server{r.user ? `, runs as ${r.user}` : ''}</small>
        {r.detail && <small className={r.status === 'ok' ? 'warn' : 'bad-text'}>{r.detail}</small>}
        {r.fingerprint && <small>Host key <code>{r.fingerprint}</code></small>}
        {r.status === 'changed' && <small className="bad-text">This server showed another host key before. That is normal only if it was rebuilt. Ask your Linux team first.</small>}</span>
      <Status of={SAYS[r.status][0]} words={SAYS[r.status][1]} />
      {r.status === 'changed' && <button className="danger" onClick={() => trust([r], true)}>It was rebuilt, trust it</button>}</li>)}</ul>}
    {fresh.length > 0 && <div className="hint wait"><p>The tool sees {fresh.length === 1 ? 'this server' : 'these servers'} for the first time. If you can, compare the host {fresh.length === 1 ? 'key' : 'keys'} with your Linux team. Then trust {fresh.length === 1 ? 'it' : 'them'} once.</p>
      <button className="main" disabled={busy} onClick={() => trust(fresh)}><Icon name="check" />Trust {count(fresh.length, 'server')}</button></div>}
    <div className="card-foot">{cfg && mine.length > 0 && <button className={rows && good === rows.length ? 'ghost' : 'main'} disabled={busy || working} onClick={test}><Icon name="pulse" />{busy ? 'Testing…' : 'Test the connections'}</button>}
      {(busy || rows) && <button className="ghost" onClick={() => watch(env)}><Icon name="terminal" />Commands and output</button>}
      {!working && <button className={cfg ? 'ghost' : 'main'} onClick={() => setEdit({ ...NEW, ...cfg, secret: '', everywhere: false })}>{cfg ? 'Edit' : 'Enter the account'}</button>}</div>
    {edit && <Dialog title={`SSH connection for ${env}`} icon="link" close={() => setEdit(null)}>
      <form onSubmit={async (e) => {
        e.preventDefault()
        if (await act(() => call('PUT', `envs/${env}/ssh`, { ...edit, port: +edit.port }), 'SSH connection saved.')) { setEdit(null); setRows(null) }
      }}>
        <div className="fields"><label className="field">Service or user account<input required value={edit.user} onChange={set('user')} autoComplete="off" /></label>
          <label className="field">Port<input required type="number" min="1" max="65535" value={edit.port} onChange={set('port')} /></label></div>
        <fieldset><legend>How it signs in</legend>
          <label className="check"><input type="radio" name="method" checked={edit.method === 'password'} onChange={() => setEdit({ ...edit, method: 'password', secret: '' })} />With a password</label>
          <label className="check"><input type="radio" name="method" checked={edit.method === 'key'} onChange={() => setEdit({ ...edit, method: 'key', secret: '' })} />With an SSH key</label>
          {edit.method === 'key' && <label className="field">Key file on this computer<input value={edit.key_file} onChange={set('key_file')} placeholder="C:\Users\you\.ssh\id_ed25519" /><small>Leave it empty to use the keys in your .ssh folder.</small></label>}
          <label className="field">{edit.method === 'key' ? 'Passphrase of the key, if it has one' : 'Password'}
            <input type="password" autoComplete="new-password" value={edit.secret} onChange={set('secret')} required={edit.method === 'password' && cfg?.method !== 'password'}
              placeholder={cfg?.method === edit.method ? 'Saved. Fill in only to change it' : ''} /></label></fieldset>
        <label className="field">Then switch to this user<input value={edit.run_as} onChange={set('run_as')} />
          <small>{edit.run_as ? <>The tool runs <code>sudo su - {edit.run_as}</code> after it signs in. It must not ask for a password.</> : 'Empty: the account itself runs everything.'}</small></label>
        <label className="check"><input type="checkbox" checked={edit.everywhere} onChange={(e) => setEdit({ ...edit, everywhere: e.target.checked })} />Use this for all four environments</label>
        <p className="quiet">You enter the password once. It is saved encrypted for your Windows account and never shown again.</p>
        <div className="actions"><button className="main">Save</button></div></form></Dialog>}
  </section>
}

/** What the tool writes in each new server's bwagent file. */
export function Agents({ env }) {
  const { settings, servers, saved, act } = useTool()
  const a = settings.agents[env], kit = settings.installs[env], db = settings.databases[env]
  const [edit, setEdit] = useState(null)
  const mine = servers.filter((s) => s.env === env)
  const fixed = mine.some((s) => s.status === 'ready'), busy = mine.some((s) => s.status === 'running')
  const own = mine.length > 0 && mine.every((s) => s.agent_config)
  const has = saved.includes(`oracle:${env}`)
  const set = (k) => (e) => setEdit({ ...edit, [k]: e.target.value })
  return <section className="card server"><div className="card-head"><span className="blob small"><Icon name="pulse" /></span>
    <h3>New agents</h3>{a && has && !own && <Status of={fixed ? 'ready' : 'not started'} words={fixed ? 'in use' : 'saved'} />}</div>
    <p className="quiet">{own ? 'Each server has its own agent settings file, so nothing is needed here.' : a ? `The tool writes the bwagent file on each new server${kit ? ` for network ${kit.network}` : ''}, with EMS at ${a.ems_url}${db ? ` and Oracle user ${db.user}` : ''}.`
      : 'Enter the EMS server and the passwords. The tool then writes the bwagent file on each new server.'}</p>
    {!fixed && !busy && !own && <div className="card-foot"><button className={a ? 'ghost' : 'main'} onClick={() => setEdit({ ems_url: '', ems_user: '', ...a, ems_password: '', oracle_password: '' })}>{a ? 'Edit' : 'Enter settings'}</button></div>}
    {edit && <Dialog title={`New agents for ${env}`} icon="pulse" close={() => setEdit(null)}>
      <form onSubmit={async (e) => {
        e.preventDefault()
        if (await act(() => call('PUT', `envs/${env}/agent`, edit), 'Agent settings saved.')) setEdit(null)
      }}>
        <p>The tool takes TIBCO's own bwagent_db.json from the new installation and fills in these values, the network name and each server's agent name.</p>
        <div className="fields"><label className="field">EMS server<input required value={edit.ems_url} onChange={set('ems_url')} placeholder="tcp://emshost:7222" /></label>
          <label className="field">EMS user<input value={edit.ems_user} onChange={set('ems_user')} autoComplete="off" /></label>
          <label className="field">EMS password<input type="password" autoComplete="new-password" value={edit.ems_password} onChange={set('ems_password')} placeholder={saved.includes(`ems:${env}`) ? 'Saved. Fill in only to change it' : ''} /></label>
          <label className="field">Password of Oracle user {db?.user}<input type="password" autoComplete="new-password" required={!has} value={edit.oracle_password} onChange={set('oracle_password')} placeholder={has ? 'Saved. Fill in only to change it' : ''} /></label></div>
        <p className="quiet">You enter the passwords once. They are saved encrypted for your Windows account, and go to the new servers only through SSH. If your EMS needs ssl, prepare a bwagent file on each server instead and give its path in the server's details.</p>
        <div className="actions"><button className="main">Save</button></div></form></Dialog>}
  </section>
}
