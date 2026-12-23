import { useState } from 'react'
import { call } from './api.js'
import { lastUpgrade } from './actions.jsx'
import { Icon } from './icons.jsx'
import { Database, Files, Upgrade } from './Upgrade.jsx'
import { Dialog, Empty, Status, useTool } from './parts.jsx'

const FIELDS = [
  ['name', 'Name'], ['old_host', 'Old host'], ['new_host', 'New host'], ['old_agent', 'Old agent name'],
  ['new_agent', 'New agent name'], ['old_home', 'Old TIBCO home'], ['new_home', 'New TIBCO home'],
  ['backup_dir', 'Backup folder, on both servers'], ['installer_dir', 'Unpacked installer folder, on the new server'],
  ['response_file', 'Installer response file, on the new server'], ['agent_config', 'Agent settings file (JSON), on the new server'],
]
const BLANK = {
  name: '', old_host: '', new_host: '', old_agent: '', new_agent: '', old_home: '/opt/tibco/esb', new_home: '/opt/tibco/esb',
  backup_dir: '/opt/tibco/tmp/BackupDomain', installer_dir: '/opt/tibco/tmp/installs/bw6_13/bw',
  response_file: '/opt/tibco/tmp/installs/bw6_13/bw/SilentFile.silent', agent_config: '/opt/tibco/tmp/installs/bw6_13/bwagentfile/bwagent_db.json',
}

export default function Servers({ env }) {
  const { envs, servers, domains, runs, act } = useTool()
  const [edit, setEdit] = useState(null)
  const [dom, setDom] = useState(null)
  const [undo, setUndo] = useState(null)
  const steps = lastUpgrade(runs, env)?.progress || []
  const e = envs.find((x) => x.name === env)
  const mine = servers.filter((s) => s.env === env)
  const doms = domains.filter((d) => d.env === env)
  const idle = (x) => !['ready', 'running'].includes(x.status)
  return <>
    <Upgrade env={env} />
    <div className="bar-row section"><h2>Servers</h2>
      <button onClick={() => setEdit({ ...BLANK, env })}><Icon name="plus" />Add server</button></div>
    {!mine.length && <Empty icon="server" title={`No ${env} servers yet`}><p>List each old server with the new one that replaces it.</p></Empty>}
    <div className="cards">{mine.map((s) => <article key={s.id} className={'card server ' + s.status.replace(' ', '-')}>
      <div className="card-head"><h3>{s.name}</h3><Status of={s.status} /></div>
      <div className="pair"><span><small>Old</small>{s.old_host}</span><Icon name="arrow" /><span><small>New</small>{s.new_host}</span></div>
      <Progress item={s} steps={steps} />
      {idle(s) && <div className="card-foot"><button className="ghost" onClick={() => setEdit(s)}>Edit</button></div>}
      </article>)}</div>
    {mine.length > 0 && <div className="bar-row section"><h2>Domains, files and database</h2>
      <button onClick={() => setDom({ env, name: '', lead_id: mine[0].id })}><Icon name="plus" />Add domain</button></div>}
    <div className="cards wide">{doms.map((d) => <article key={d.id} className="card server">
      <div className="card-head"><span className="blob small"><Icon name="domain" /></span><h3>{d.name}</h3><Status of={d.status} /></div>
      <p className="quiet">Commands run on {servers.find((s) => s.id === d.lead_id)?.name}</p>
      <Progress item={d} steps={steps} />
      <div className="card-foot">
        <button className="ghost" onClick={() => act(() => call('POST', `domains/${d.id}/scan`), (r) =>
          `${r.added} apps added from ${d.name}. ${r.skipped.length} were already listed or could not be read.`)}>Read apps</button>
        {!e.signed_off && ['ready', 'failed'].includes(d.status) && <button className="ghost" onClick={() => setUndo(d)}>Undo</button>}
      </div></article>)}{mine.length > 0 && <><Files env={env} /><Database env={env} /></>}</div>
    {edit && <Dialog title={edit.id ? `Edit ${edit.name}` : `Add a ${edit.env} server`} close={() => setEdit(null)}>
      <form onSubmit={async (ev) => {
        ev.preventDefault()
        const ok = await act(() => call(edit.id ? 'PUT' : 'POST', edit.id ? 'servers/' + edit.id : 'servers', edit), 'Server saved.')
        if (ok) setEdit(null)
      }}>
        <div className="fields">{FIELDS.map(([k, label]) => <label className="field" key={k}>{label}
          <input required value={edit[k]} onChange={(ev) => setEdit({ ...edit, [k]: ev.target.value })} /></label>)}</div>
        <div className="actions"><button className="main">Save</button>
          {edit.id && <button type="button" onClick={async () => {
            if (await act(() => call('DELETE', 'servers/' + edit.id), 'Server removed from the list.')) setEdit(null)
          }}>Remove from list</button>}</div>
      </form></Dialog>}
    {dom && <Dialog title={`Add a ${dom.env} domain`} close={() => setDom(null)}>
      <form onSubmit={async (ev) => { ev.preventDefault(); if (await act(() => call('POST', 'domains', dom), 'Domain added.')) setDom(null) }}>
        <label className="field">Domain name, as bwadmin shows it
          <input required value={dom.name} onChange={(ev) => setDom({ ...dom, name: ev.target.value })} /></label>
        <label className="field">Lead server, where bwadmin commands run
          <select value={dom.lead_id} onChange={(ev) => setDom({ ...dom, lead_id: ev.target.value })}>
            {servers.filter((s) => s.env === dom.env).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
        <div className="actions"><button className="main">Add domain</button></div></form></Dialog>}
    {undo && <Undo d={undo} close={() => setUndo(null)} />}
  </>
}

/** One server or domain: how far it is, and what it is doing now. */
function Progress({ item, steps }) {
  const mine = steps.filter((x) => x.item === item.id)
  if (!mine.length || !['running', 'failed', 'paused'].includes(item.status)) return null
  const n = mine.filter((x) => x.status === 'done').length
  const at = mine.find((x) => ['running', 'failed'].includes(x.status))
  return <div className={'item-progress ' + item.status}><span className="track"><i style={{ width: `${100 * n / mine.length}%` }} /></span>
    <small>{at ? at.label.split(': ').slice(1).join(': ') : 'waiting for the next stage'}</small><small>{n} of {mine.length}</small></div>
}

function Undo({ d, close }) {
  const { act } = useTool()
  const [typed, setTyped] = useState('')
  return <Dialog title={`Remove ${d.name} from the new servers`} close={close}>
    <p>This deletes the rebuilt domain on the new {d.env} servers. The old servers are not touched. It is refused if any app is already there.</p>
    {d.env === 'Prod' && <label className="field">Type Prod to confirm<input value={typed} onChange={(e) => setTyped(e.target.value)} /></label>}
    <div className="actions"><button className="danger" disabled={d.env === 'Prod' && typed !== 'Prod'} onClick={async () => {
      await act(() => call('POST', `domains/${d.id}/undo?confirm=${typed}`), 'Domain removed from the new servers.'); close()
    }}>Remove domain</button><button onClick={close}>Cancel</button></div></Dialog>
}
