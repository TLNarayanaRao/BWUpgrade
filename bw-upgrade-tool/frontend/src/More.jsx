import { useEffect, useState } from 'react'
import { call, when } from './api.js'
import { Empty, Status, useTool } from './parts.jsx'
import { StorageForm } from './Storage.jsx'

const NOTES = 'https://docs.tibco.com/pub/activematrix_businessworks/6.13.0/relnotes/bw-ent-relnotes/new-features.htm'
const FAULTS = [['', 'No failure'], ['db_login', 'Oracle user cannot sign in'], ['install', 'Installer fails'], ['plugin', 'Plug-in installer fails'], ['start_agent', 'New agent does not start'],
  ['restore_structure', 'Domain import fails'], ['copy', 'File copy fails'], ['stop_app', 'App does not stop'], ['start_app', 'App does not start']]

export function Activity({ env }) {
  const { runs, open } = useTool()
  const mine = runs.filter((r) => r.env === env)
  if (!mine.length) return <Empty icon="pulse" title={`Nothing has run in ${env} yet`}><p>Every setup and move appears here with its commands and results.</p></Empty>
  return <div className="card scroll"><table><thead><tr><th>Run</th><th>Started</th><th>By</th><th>Status</th><th>Actions</th></tr></thead>
    <tbody>{mine.map((r) => <tr key={r.id}><td>{r.title}{r.error && <small className="bad-text">{r.error}</small>}</td><td>{when(r.created)}</td>
      <td>{r.by}</td><td><Status of={r.status} /></td><td><button className="ghost" onClick={() => open(r.id)}>Details</button></td></tr>)}</tbody></table></div>
}

export function Log() {
  const { runs } = useTool()
  const [log, setLog] = useState([])
  const mark = runs.map((r) => r.status).join()
  useEffect(() => { call('GET', 'audit').then(setLog, () => {}) }, [mark])
  return <>
    <h1 className="plain">Log</h1>
    <p>Who did what, for the whole project.</p>
    <div className="card scroll"><table><thead><tr><th>Time</th><th>Who</th><th>What</th></tr></thead>
      <tbody>{log.map((l, i) => <tr key={i}><td>{when(l.at)}</td><td>{l.who}</td><td>{l.what}</td></tr>)}</tbody></table></div>
  </>
}

export function Settings() {
  const { settings, storage, servers, live, act } = useTool()
  const [s, setS] = useState({ source_version: settings.source_version, target_version: settings.target_version, prod_clearance: settings.prod_clearance })
  const [fault, setFault] = useState(settings.sim_fault?.kind || '')
  const fixed = servers.some((x) => x.status !== 'not started')
  return <>
    <h1 className="plain">Settings</h1>
    <section className="card form"><h2>Versions</h2>
      <form onSubmit={(e) => { e.preventDefault(); act(() => call('PUT', 'settings', s), 'Settings saved.') }}>
        <label className="field">Current version<input disabled={fixed} value={s.source_version} onChange={(e) => setS({ ...s, source_version: e.target.value })} /></label>
        <label className="field">Target version<select disabled={fixed} value={s.target_version} onChange={(e) => setS({ ...s, target_version: e.target.value })}>
          {[...new Set(['6.12.0', '6.13.0', settings.target_version])].map((v) => <option key={v} value={v}>{v}{v === '6.12.0' ? ' (long-term support)' : v === '6.13.0' ? ' (Tech Preview, not for production)' : ''}</option>)}</select></label>
        {fixed && <p className="quiet">Versions are fixed because the first server has been started.</p>}
        {s.target_version.startsWith('6.13.') && <label className="field">TIBCO's written confirmation for production, such as a case number
          <input value={s.prod_clearance} onChange={(e) => setS({ ...s, prod_clearance: e.target.value })} /></label>}
        <p><a href={NOTES} target="_blank" rel="noreferrer">What TIBCO says about 6.13.0</a></p>
        <div className="actions"><button className="main">Save</button></div></form></section>
    <section className="card form storage"><h2>Test records</h2><p>Everything on the Testing tab, evidence files included. Now kept {storage.kind === 'oracle' ? <b>in Oracle: {storage.user} in {storage.service} on {storage.host}</b> : <b>in files on this computer</b>}.</p>
      <StorageForm /></section>
    {!live && <section className="card form"><h2>Simulation</h2>
      <p>Make the next matching command fail once, to see how the tool recovers.</p>
      <label className="field">Failure<select value={fault} onChange={(e) => {
        setFault(e.target.value)
        act(() => call('POST', 'simulation/fault', { kind: e.target.value || null }), e.target.value ? 'The next matching command will fail.' : 'No failure is set.')
      }}>{FAULTS.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></label>
      <div className="actions"><button onClick={() => act(() => call('POST', 'simulation/reset'), 'The simulation is back at the start.')}>Reset the simulation</button></div>
      <p className="quiet">{storage.kind === 'oracle' ? 'Your test records in Oracle are kept.' : 'This also deletes the test records and the evidence list, because they are kept on this computer.'}</p></section>}
  </>
}
