import { useState } from 'react'
import { call, count } from './api.js'
import { Icon } from './icons.jsx'
import { teamHue } from './Overview.jsx'
import { AppNodes, AppStatus, Empty, useTool } from './parts.jsx'

export default function Apps({ env }) {
  const { apps, act } = useTool()
  const [find, setFind] = useState('')
  const [picked, setPicked] = useState([])
  const [team, setTeam] = useState('')
  const list = apps.filter((a) => a.env === env && `${a.name} ${a.team} ${a.appspace} ${(a.appnodes || []).join(' ')}`.toLowerCase().includes(find.toLowerCase()))
  const on = picked.filter((id) => list.some((a) => a.id === id))
  return <>
    <p>Read apps from a {env} domain on the Servers tab, or import a CSV file. Then give each app its delivery team.</p>
    <div className="row filters">
      <label className="field">Search<input value={find} onChange={(e) => setFind(e.target.value)} /></label>
      <label className="field">Import CSV<input type="file" accept=".csv,text/csv" onChange={async (e) => {
        const f = e.target.files[0]
        if (!f) return
        const text = await f.text()
        e.target.value = ''
        act(() => call('POST', 'apps/import', text), (r) => `${count(r.added, 'app')} added. ${r.skipped.length ? 'Skipped: ' + r.skipped.slice(0, 4).join('; ') : ''}`)
      }} /></label>
    </div>
    <p><a className="download" href="/api/apps/example" download="apps-example.csv"><Icon name="down" size={18} />Download an example CSV file</a></p>
    <p className="quiet">CSV columns: environment, domain, appspace, application, version, ear, team, and optionally appnode. Without appnode, the app runs on every AppNode of its AppSpace. With it, the app stops and starts only there; separate several with a semicolon. Each line goes to the environment it names.</p>
    {on.length > 0 && <form className="row picked" onSubmit={async (e) => {
      e.preventDefault()
      if (await act(() => call('POST', 'apps/team', { ids: on, team }), `Team set on ${count(on.length, 'app')}.`)) { setPicked([]); setTeam('') }
    }}><label className="field">Team for {count(on.length, 'app')}<input required list="teams" value={team} onChange={(e) => setTeam(e.target.value)} />
      <datalist id="teams">{[...new Set(apps.map((a) => a.team))].map((t) => <option key={t} value={t} />)}</datalist></label>
      <button className="main">Set team</button>
      <button type="button" className="ghost" onClick={async () => { if (await act(() => call('POST', 'apps/remove', { ids: on }), (r) => `${count(r.removed, 'app')} taken off the list. Nothing changed on the servers.`)) setPicked([]) }}>Take off the list</button></form>}
    {list.length > 0 && <div className="card scroll"><table><thead><tr>
      <th><input type="checkbox" aria-label="Choose all shown" checked={list.length > 0 && on.length === list.length}
        onChange={(e) => setPicked(e.target.checked ? list.map((a) => a.id) : [])} /></th>
      <th>App</th><th>Team</th><th>AppSpace</th><th>AppNode</th><th>Status</th></tr></thead>
      <tbody>{list.map((a) => <tr key={a.id}><td><input type="checkbox" aria-label={`Choose ${a.name} in ${a.env}`} checked={picked.includes(a.id)}
        onChange={() => setPicked(picked.includes(a.id) ? picked.filter((x) => x !== a.id) : [...picked, a.id])} /></td>
        <td><b>{a.name}</b> {a.version}</td><td><i className="chip" style={{ background: teamHue(apps.filter((x) => x.env === env), a.team) }} />{a.team}</td><td>{a.appspace}</td><td><AppNodes app={a} /></td><td><AppStatus app={a} /></td></tr>)}</tbody></table></div>}
    {!list.length && <Empty icon="search" title="No apps match"><p>Change the search, or read apps from a domain.</p></Empty>}
  </>
}
