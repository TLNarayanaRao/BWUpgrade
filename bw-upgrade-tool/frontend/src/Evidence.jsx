import { useState } from 'react'
import { call, count, person, when } from './api.js'
import { Icon } from './icons.jsx'
import { Empty, useTool } from './parts.jsx'
import { byId, inScope, Tree } from './Testing.jsx'

const size = (n) => (n < 1000 ? `${n} B` : n < 1e6 ? `${Math.round(n / 1000)} KB` : `${(n / 1e6).toFixed(1)} MB`)
const canShow = (name) => /\.(pdf|png|jpe?g|gif|txt|log|csv|json|xml|md)$/i.test(name)
export const link = (env, f) => `/api/testing/${env}/files/${f.id}`

/** Files added to an app by itself, and the files of its test results, newest first. */
export const evidenceOf = (evidence, testruns) => [
  ...evidence.map((f) => ({ ...f, own: true })),
  ...testruns.flatMap((r) => r.logs.flatMap((l) => l.files.map((f) => ({ ...f, app_id: r.app_id, by: l.by, at: l.at, note: `${r.number}: ${l.case}` })))),
].sort((a, b) => b.at.localeCompare(a.at))

/** Opens the Evidence section with this app chosen. */
export const showEvidence = (env, id, go) => { sessionStorage.setItem('evidence-' + env, 'a:' + id); go('Evidence') }

export default function Evidence({ env, apps, evidence, testruns, save, load }) {
  const { act } = useTool()
  const app = byId(apps)
  const [at, setAt] = useState(() => { const v = sessionStorage.getItem('evidence-' + env) || ''; return v.startsWith('a:') && !app[v.slice(2)] ? '' : v })
  const choose = (v) => { sessionStorage.setItem('evidence-' + env, v); setAt(v) }
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState('')
  const all = evidenceOf(evidence, testruns), list = all.filter((f) => inScope(at, app[f.app_id]))
  const one = at.startsWith('a:') ? app[at.slice(2)] : null
  const add = async (files) => {
    // Stops at the first file that fails, with a message that names it. The files before it are kept.
    const ok = await act(async () => {
      for (const f of files) { setBusy(f.name); await upload(env, f, { app_id: one.id, note }) }
      return true
    }, `${count(files.length, 'file')} added to ${one.name}.`)
    setBusy('')
    if (ok) setNote('')
    load()
  }
  return <div className="panes"><Tree {...{ env, apps, at, choose }} note={(l) => all.filter((f) => l.some((a) => a.id === f.app_id)).length} />
    <section><div className="bar-row"><h2>{one ? one.name : 'Evidence'}: {count(list.length, 'file')}</h2></div>
      {one ? <div className="card upload"><h3>Upload evidence for {one.name}</h3>
        <div className="fields"><label className="field">What it proves (optional)<input value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} placeholder="Order test after the upgrade" /></label>
          <label className="field">Files, up to 10 MB each<input type="file" multiple disabled={!!busy} onChange={(e) => { const l = [...e.target.files]; e.target.value = ''; if (l.length) add(l) }} /></label></div>
        <p className="quiet">{busy ? `Uploading ${busy}…` : 'PDF, TXT, logs, screenshots, Excel, Word or any other file. The upload starts as soon as you choose the files.'}</p></div>
        : <div className="advice"><Icon name="up" size={24} /><div className="grow"><p><b>Choose an app to upload its evidence.</b></p>
          <label className="field pick">App<select value="" onChange={(e) => choose('a:' + e.target.value)}><option value="" disabled>Choose an app</option>
            {apps.filter((a) => inScope(at, a)).map((a) => <option key={a.id} value={a.id}>{a.appspace} / {a.name}</option>)}</select></label></div></div>}
      {!list.length ? <Empty icon="clip" title="No evidence here yet"><p>Files that you upload here, or attach to a test result, are listed in this place.</p></Empty>
        : <div className="card scroll"><table><thead><tr><th>File</th>{!one && <th>App</th>}<th>Added</th><th>Where from</th><th></th></tr></thead>
          <tbody>{list.map((f) => <tr key={f.id}><td className="file"><a href={link(env, f) + (canShow(f.name) ? '?view=true' : '')} {...(canShow(f.name) ? { target: '_blank', rel: 'noreferrer' } : { download: f.name })}>{f.name}</a><small className="quiet">{size(f.size)}</small></td>
            {!one && <td><b>{app[f.app_id].name}</b><small className="quiet">{app[f.app_id].team}</small></td>}
            <td className="last">{when(f.at)}<small className="quiet">{f.by}</small></td><td>{f.own ? 'Uploaded for the app' : 'Test result'}{f.note && <small className="quiet">{f.note}</small>}</td>
            <td><div className="row-end"><a className="download" href={link(env, f)} download={f.name} aria-label={`Download ${f.name}`}><Icon name="down" size={18} /></a>
              {f.own && <button className="ghost" aria-label={`Remove ${f.name}`} onClick={() => confirm(`Remove ${f.name}? It is deleted from this computer's record.`) && save(() => call('DELETE', `testing/${env}/files/${f.id}`), `${f.name} removed.`)}>Remove</button>}</div></td></tr>)}</tbody></table></div>}
    </section></div>
}

export async function upload(env, file, more = {}) {
  if (file.size > 10e6) throw new Error(`${file.name} is larger than 10 MB.`)
  const res = await fetch(`/api/testing/${env}/files?${new URLSearchParams({ name: file.name, ...more })}`, {
    method: 'POST', body: file, headers: { 'x-bw-upgrade': '1', 'x-person': person.get().replace(/[^\x20-\x7e]/g, '?'), 'content-type': 'application/octet-stream' },
  }).catch(() => { throw new Error(`${file.name} could not be saved.`) })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.error || `${file.name} could not be saved.`)
  return data
}
