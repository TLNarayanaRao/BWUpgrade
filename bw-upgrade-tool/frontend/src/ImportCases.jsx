import { useState } from 'react'
import { count } from './api.js'
import { Icon } from './icons.jsx'
import { sendFile } from './ImportApps.jsx'
import { Dialog } from './parts.jsx'

const WORDS = { new: ['good', 'New'], same: ['', 'Already there'], skipped: ['bad', 'Skipped'] }

/** Import written test cases with their steps from Excel: choose a file, see what it does, then import it. */
export default function ImportCases({ env, save, close }) {
  const [file, setFile] = useState(null)
  const [seen, setSeen] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const n = seen?.count, path = `testing/${env}/import-cases`
  return <Dialog title={`Import ${env} test cases from Excel`} icon="log" close={close} wide><form onSubmit={async (e) => {
    e.preventDefault()
    setBusy(true)
    const ok = await save(() => sendFile(path, file.data, { save: true }), (r) => `${count(r.count.new, 'test case')} added.`)
    setBusy(false)
    if (ok) close()
  }}>
    <p>Use one row for each step. The sheet needs a heading row with <b>Application Name</b>, <b>Test Case</b> and <b>Step</b>. <b>Expected Result</b>, <b>Type</b>, <b>Priority</b>, <b>Assigned to</b> and a few more are optional.</p>
    <p><a className="download" href="/api/test-cases-template" download="test-cases-template.xlsx"><Icon name="down" size={18} />Download the Excel template</a></p>
    <label className="field">Excel file (.xlsx)<input type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" disabled={busy} onChange={async (e) => {
      const f = e.target.files[0]
      e.target.value = ''
      if (!f) return
      setBusy(true); setSeen(null); setError('')
      const data = await f.arrayBuffer()
      setFile({ name: f.name, data })
      await sendFile(path, data, {}).then(setSeen, (x) => setError(x.message))
      setBusy(false)
    }} /></label>
    {error && <p className="bad-text" role="alert">{error}</p>}
    {seen && <><h3>{file.name}</h3>
      <p>{n.new} new, {n.same} already there, {n.skipped} skipped. Nothing is saved yet.</p>
      <div className="card scroll preview"><table><thead><tr><th>Row</th><th>Test case</th><th>Application</th><th>Steps</th><th>What happens</th></tr></thead>
        <tbody>{seen.rows.map((r) => <tr key={r.line}><td className="no">{r.line}</td><td><b>{r.name}</b></td><td>{r.app}</td><td>{r.steps}</td>
          <td><span className={'status ' + WORDS[r.status][0]}><i />{WORDS[r.status][1]}</span>{r.problem && <small className="quiet">{r.problem}</small>}</td></tr>)}</tbody></table></div>
      <p className="quiet">A test case that the app already has is left as it is.</p>
      <div className="actions"><button className="main" disabled={busy || !n.new}>Import {count(n.new, 'test case')}</button></div></>}
  </form></Dialog>
}
