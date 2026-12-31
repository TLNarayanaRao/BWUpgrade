import { useRef, useState } from 'react'
import { count, person } from './api.js'
import { Icon } from './icons.jsx'
import { Dialog, useTool } from './parts.jsx'

const WORDS = { new: ['good', 'New'], changed: ['busy', 'Updates it'], same: ['', 'Already there'], skipped: ['bad', 'Skipped'] }

/** Import apps from Excel: choose a file, see what it does, then import it. */
export default function ImportApps({ env, apps, save, close }) {
  const t = useTool()
  const domains = [...new Set([...t.domains.filter((d) => d.env === env).map((d) => d.name), ...apps.map((a) => a.domain)])].sort()
  const [domain, setDomain] = useState(domains.length === 1 ? domains[0] : '')
  const turn = useRef(0)
  const [file, setFile] = useState(null)
  const [seen, setSeen] = useState(null)
  const [error, setError] = useState('')
  const [standard, setStandard] = useState(true)
  const [busy, setBusy] = useState(false)
  // Keep the bytes, so that what is imported is what was shown, even if the file changes.
  const look = async (data, to) => {
    const mine = ++turn.current            // only the newest answer counts
    setBusy(true); setError('')
    const r = await send(env, data, { domain: to }).catch((e) => { if (mine === turn.current) setError(e.message) })
    if (mine === turn.current) { setSeen(r || null); setBusy(false) }
  }
  const change = (e) => { setDomain(e.target.value); if (file) look(file.data, e.target.value) }
  const n = seen?.count, usable = n ? n.new + n.changed + n.same : 0
  return <Dialog title={`Import ${env} apps from Excel`} icon="apps" close={close} wide><form onSubmit={async (e) => {
    e.preventDefault()
    setBusy(true)
    const ok = await save(() => send(env, file.data, { domain, save: true, standard }), (r) =>
      `${count(r.count.new, 'app')} added, ${r.count.changed} updated, ${count(r.tests, 'test case')} added.${r.count.skipped ? ` ${count(r.count.skipped, 'row')} skipped.` : ''}`)
    setBusy(false)
    if (ok) close()
  }}>
    <p>Your sheet needs a heading row with <b>S.No</b>, <b>Application Name</b>, <b>AppNode Name</b>, <b>AppSpace Name</b> and <b>DeliveryTeam</b>. Each AppSpace belongs to one delivery team.</p>
    <p><a className="download" href="/api/test-apps-template" download="test-apps-template.xlsx"><Icon name="down" size={18} />Download the Excel template</a></p>
    <div className="fields"><label className="field">Domain of these apps{domains.length
      ? <select required value={domain} onChange={change}><option value="" disabled>Choose a domain</option>{domains.map((d) => <option key={d}>{d}</option>)}</select>
      : <input required value={domain} onChange={change} />}</label>
    <label className="field">Excel file (.xlsx)<input type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" disabled={busy}
      onChange={async (e) => {
        const f = e.target.files[0]
        e.target.value = ''
        if (!f) return
        const data = await f.arrayBuffer()
        setSeen(null); setFile({ name: f.name, data }); look(data, domain)
      }} /></label></div>
    {error && <p className="bad-text" role="alert">{error}</p>}
    {seen && <>
      <h3>{file?.name}</h3>
      <p>{n.new} new, {n.changed} to update, {n.same} already there, {n.skipped} skipped. Nothing is saved yet.</p>
      <div className="card scroll preview"><table><thead><tr><th>Row</th><th>Application</th><th>AppNode</th><th>AppSpace</th><th>Delivery team</th><th>Domain</th><th>What happens</th></tr></thead>
        <tbody>{seen.rows.map((r) => <tr key={r.line}><td className="no">{r.line}</td><td><b>{r.name}</b></td><td>{r.appnodes.join(', ')}</td><td>{r.appspace}</td><td>{r.team}</td><td>{r.domain}</td>
          <td><span className={'status ' + WORDS[r.status][0]}><i />{WORDS[r.status][1]}</span>{r.problem && <small className="quiet">{r.problem}</small>}</td></tr>)}</tbody></table></div>
      <label className="check"><input type="checkbox" checked={standard} onChange={(e) => setStandard(e.target.checked)} />Add the four core tests to each app that does not have them</label>
      <p className="quiet">These apps are for testing only. The server upgrade and App moves do not change. An app that is already on the Apps tab keeps its details.</p>
      <div className="actions"><button className="main" disabled={busy || !usable}>Import {count(usable, 'app')}</button></div></>}
  </form></Dialog>
}

const send = (env, data, query) => sendFile(`testing/${env}/import`, data, query)

export async function sendFile(path, data, query) {
  const res = await fetch(`/api/${path}?${new URLSearchParams(query)}`, {
    method: 'POST', body: data, headers: { 'x-bw-upgrade': '1', 'x-person': person.get().replace(/[^\x20-\x7e]/g, '?'), 'content-type': 'application/octet-stream' },
  }).catch(() => { throw new Error('The file could not be sent. Check that run.py is still running.') })
  const out = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(out.error || 'The file could not be read.')
  return out
}
