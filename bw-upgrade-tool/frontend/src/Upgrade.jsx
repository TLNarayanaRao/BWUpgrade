import { useState } from 'react'
import { call, clock, count, when } from './api.js'
import { lastCheck, lastUpgrade, useActions } from './actions.jsx'
import Board from './Board.jsx'
import { Icon } from './icons.jsx'
import { Dialog, Status, useTool } from './parts.jsx'

export const PHASES = [
  ['Check servers', 'search'], ['Back up', 'save'], ['Oracle database', 'database'], ['Install', 'server'],
  ['Connect agents', 'pulse'], ['Import domains', 'domain'],
]

// TIBCO's own order, from "Upgrading ... to Version 6.12.0", and where each step happens here.
const TIBCO = [
  [1, 'Install the software', 'Install'], [3, 'Copy changed configuration and .tra files', 'Connect agents'],
  [4, 'Update the agent settings from the bwagent file', 'Connect agents'], [5, 'Install the Oracle driver', 'Connect agents'],
  [6, 'Install the EMS client libraries', 'Connect agents'], [9, 'Start the agent', 'Connect agents'], [10, 'Restore the domains', 'Import domains'],
]
const PAGE = 'https://docs.tibco.com/pub/activematrix_businessworks/6.13.0/doc/bw-ent-html/installation/upgrading-from-6.11.0-to-6.12.0.htm'

/** The whole server upgrade: one button, six stages, and what is happening right now. */
export function Upgrade({ env }) {
  const { envs, servers, domains, runs, open, live, watch } = useTool()
  const { upgrade, resume, seeSteps, check } = useActions()
  const blocked = envs.find((e) => e.name === env).blocked
  const items = [...servers, ...domains].filter((x) => x.env === env)
  const all = items.length > 0 && items.every((x) => x.status === 'ready')
  const run = lastUpgrade(runs, env)
  const seen = !all && lastCheck(runs, env), looking = seen && ['queued', 'running'].includes(seen.status)
  const active = run && ['queued', 'running'].includes(run.status)
  const failed = run && !all && ['failed', 'interrupted'].includes(run.status)
  const steps = run?.progress && (active || failed || (all && run.status === 'done')) ? run.progress : []
  const left = servers.filter((s) => s.env === env && s.status !== 'ready').length
  const done = steps.filter((s) => s.status === 'done').length
  return <section className={'card upgrade' + (failed ? ' hurt' : '')} aria-label={`${env} server upgrade`}>
    <div className="card-head"><h2 className="grow">{active ? `Upgrading the ${env} servers` : all ? `The ${env} servers are upgraded` : `Upgrade the ${env} servers`}</h2>
      {steps.length > 0 && <Status of={run.status} />}</div>
    {!active && !all && <p>{blocked || (failed ? 'Fix the problem below, then resume. Each server goes on from the step where it stopped, and finished steps are not repeated.'
      : `One button upgrades ${left > 1 ? `all ${left} servers at the same time` : 'the server'}, from the first check to the import of the domains. The old servers keep running.`)}</p>}
    {steps.length > 0 && <div className={'meter ' + (failed ? 'bad' : active ? 'busy' : 'good')}>
      <div><span>{done} of {count(steps.length, 'step')} done</span><span>{clock(run)}</span></div>
      <span className="track" role="progressbar" aria-label="Upgrade progress" aria-valuemin="0" aria-valuemax={steps.length} aria-valuenow={done}>
        <i style={{ width: `${100 * done / steps.length}%` }} /></span></div>}
    <ol className="journey six">{PHASES.map(([name, icon]) => {
      const mine = steps.filter((s) => s.phase === name), n = mine.filter((s) => s.status === 'done').length
      const state = mine.some((s) => s.status === 'failed') ? 'failed' : mine.some((s) => s.status === 'running') ? 'now'
        : mine.length ? (n === mine.length ? 'done' : '') : all ? 'done' : ''
      return <li key={name} className={state} aria-current={state === 'now' ? 'step' : undefined}>
        <span className="stone"><Icon name={state === 'done' ? 'check' : state === 'failed' ? 'alert' : icon} size={22} /></span><b>{name}</b>
        <small>{mine.length ? `${n} of ${mine.length}` : all ? 'Done' : steps.length ? 'Not needed' : 'Waiting'}</small></li>
    })}</ol>
    {steps.length > 0 && <Board run={run} />}
    <details className="tibco"><summary>How this follows TIBCO's steps</summary>
      <p>The domains are backed up first. Then these steps from TIBCO's page run in order:</p>
      <ol>{TIBCO.map(([n, what, where]) => <li key={n} value={n}>{what} <small className="quiet">{where}</small></li>)}</ol>
      <p className="quiet">Steps 2, 7 and 8 are not used here. TIBCO's page also stops the apps, deletes the old domains and stops the old agents first. This tool leaves the old servers running.
        <a href={PAGE} target="_blank" rel="noreferrer"> Open TIBCO's page</a></p></details>
    <div className="card-foot">
      {!active && !all && <button className="main" disabled={!!blocked || !items.length || looking} onClick={() => (failed ? resume(run.id) : upgrade(env))}>
        <Icon name="play" />{failed ? 'Resume the upgrade' : left > 1 ? `Upgrade all ${left} ${env} servers` : left ? `Upgrade the ${env} server` : `Import the ${env} domains`}</button>}
      {!active && !all && items.length > 0 && <button disabled={looking} onClick={() => check(env)}><Icon name="search" />Check first, change nothing</button>}
      {!active && !all && !failed && items.length > 0 && !live && <button className="ghost" onClick={() => seeSteps(env)}>See every step</button>}
      {active && <button className="main" onClick={() => watch(env)}><Icon name="terminal" />Live commands and output</button>}
      {steps.length > 0 && <button className={active ? '' : 'ghost'} onClick={() => open(run.id)}>Commands and results</button>}
    </div>
    {seen && !active && <p className="seen"><Status of={seen.status} words={looking ? 'checking' : seen.status === 'done' ? 'check passed' : 'check found a problem'} /> <span>{seen.error || when(seen.ended || seen.created)}</span>
      <button className="ghost" onClick={() => open(seen.id)}>See the check</button></p>}</section>
}

const FILES = '/opt/tibco/tmp/installs/bw6_13'
const FIELDS = [
  ['host', 'Oracle host'], ['port', 'Port', 'number'], ['service', 'Service name'], ['user', 'Database user, only for this environment'], ['driver_jar', 'Oracle driver jar, or a folder of jars, on each new server'],
]
const BLANK = { host: '', port: 1521, service: '', user: '', driver_jar: FILES + '/dependencies/oraclejar' }

const NO_FILES = { accept_license: false, network: '', plugins: [], ems_dir: FILES + '/dependencies/JMS', jars_dir: FILES + '/Customjars' }
const NEW_PLUGIN = { name: '', folder: FILES + '/', response: '' }

/** What goes on each new server after BusinessWorks: plug-ins, a hotfix, the EMS driver and your own jars. */
export function Files({ env }) {
  const { settings, servers, saved, act } = useTool()
  const kit = settings.installs[env]
  const [edit, setEdit] = useState(null)
  const mine = servers.filter((s) => s.env === env)
  const fixed = mine.some((s) => s.status === 'ready'), busy = mine.some((s) => s.status === 'running')
  const plugin = (i, change) => setEdit({ ...edit, plugins: edit.plugins.map((p, n) => n === i ? { ...p, ...change } : p) })
  const text = (k, label, required) => <label className="field">{label}
    <input required={required} value={edit[k]} onChange={(e) => setEdit({ ...edit, [k]: e.target.value })} /></label>
  return <section className="card server"><div className="card-head"><span className="blob small"><Icon name="server" /></span>
    <h3>Installation files</h3>{kit && <Status of={fixed ? 'ready' : 'not started'} words={fixed ? 'installed' : count(kit.plugins.length, 'package')} />}</div>
    {kit ? <ul className="kit"><li>BusinessWorks</li>{kit.plugins.map((p, i) => <li key={i}>{p.name}</li>)}
      {kit.ems_dir && <li>EMS client libraries</li>}{kit.jars_dir && <li>Your own jars</li>}<li>bwagent file for {kit.network}</li></ul>
      : <p className="quiet">List the plug-ins, drivers and jars that go on each new server.</p>}
    {!fixed && !busy && <div className="card-foot"><button className={kit ? 'ghost' : 'main'} onClick={() => setEdit({ ...NO_FILES, ...kit, activation: '' })}>{kit ? 'Edit' : 'Enter files'}</button></div>}
    {edit && <Dialog title={`Installation files for ${env}`} icon="server" close={() => setEdit(null)}>
      <form onSubmit={async (e) => {
        e.preventDefault()
        if (await act(() => call('PUT', `envs/${env}/install`, edit), 'Installation files saved.')) setEdit(null)
      }}>
        <p>These run in order after BusinessWorks. The files must already be on each new server.</p>
        {edit.plugins.map((p, i) => <fieldset key={i}><legend>Package {i + 1}</legend>
          <label className="field">Name<input required value={p.name} onChange={(e) => plugin(i, { name: e.target.value })} /></label>
          <label className="field">Its folder or zip file<input required value={p.folder} onChange={(e) => plugin(i, { folder: e.target.value })} /></label>
          <label className="field">Your own silent file<input value={p.response} onChange={(e) => plugin(i, { response: e.target.value })} /><small>Leave it empty, and the tool fills in the sample that comes with it.</small></label>
          <button type="button" className="ghost" aria-label={`Remove package ${i + 1}`} onClick={() => setEdit({ ...edit, plugins: edit.plugins.filter((_, n) => n !== i) })}>Remove</button></fieldset>)}
        <button type="button" onClick={() => setEdit({ ...edit, plugins: [...edit.plugins, NEW_PLUGIN] })}><Icon name="plus" />Add a plug-in or hotfix</button>
        <div className="fields">{text('ems_dir', 'EMS client folder', true)}{text('jars_dir', 'Your own jars folder (leave empty to skip)')}
          {text('network', 'New agent network name, different from 6.10', true)}</div>
        <fieldset><legend>For the silent files that the tool fills in</legend>
          <label className="field">Activation for BusinessWorks {settings.target_version}
            <input type="password" autoComplete="new-password" value={edit.activation} onChange={(e) => setEdit({ ...edit, activation: e.target.value })} placeholder={saved.includes(`activation:${env}`) ? 'Saved. Fill in only to change it' : 'https://activationserver:7070?fp=…'} />
            <small>The address of your TIBCO Activation Service, or the folder on the new servers that holds the license file.</small></label>
          <label className="check"><input type="checkbox" checked={edit.accept_license} onChange={(e) => setEdit({ ...edit, accept_license: e.target.checked })} /><span>I have read TIBCO's licence agreement for these packages and accept it. TIBCO's installer needs this answer.</span></label></fieldset>
        <div className="actions"><button className="main">Save</button></div></form></Dialog>}
  </section>
}

export function Database({ env }) {
  const { settings, servers, act } = useTool()
  const db = settings.databases[env]
  const [edit, setEdit] = useState(null)
  const fixed = servers.some((s) => s.env === env && s.status === 'ready')
  const busy = servers.some((s) => s.env === env && s.status === 'running')
  return <section className="card server"><div className="card-head"><span className="blob small"><Icon name="database" /></span>
    <h3>Oracle database</h3>{db && <Status of={fixed ? 'ready' : 'not started'} words={fixed ? 'in use' : 'from your database team'} />}</div>
    <p className="quiet">{db ? `User ${db.user} in ${db.service} on ${db.host}:${db.port}` : 'The new agents need their own Oracle user. Enter its details before you start.'}</p>
    {!fixed && !busy && <div className="card-foot"><button className={db ? 'ghost' : 'main'} onClick={() => setEdit(db || BLANK)}>{db ? 'Edit' : 'Enter details'}</button></div>}
    {edit && <Dialog title={`Oracle database for ${env}`} icon="database" close={() => setEdit(null)}>
      <form onSubmit={async (e) => {
        e.preventDefault()
        if (await act(() => call('PUT', `envs/${env}/database`, edit), 'Oracle details saved.')) setEdit(null)
      }}>
        <p>Old and new versions cannot share a database user, so your database team creates a new one. Enter its password under New agents.</p>
        <div className="fields">{FIELDS.map(([k, label, type]) => <label className="field" key={k}>{label}
          <input required type={type || 'text'} value={edit[k]} onChange={(e) => setEdit({ ...edit, [k]: type ? +e.target.value : e.target.value })} /></label>)}</div>
        <div className="actions"><button className="main">Save</button></div></form></Dialog>}
  </section>
}
