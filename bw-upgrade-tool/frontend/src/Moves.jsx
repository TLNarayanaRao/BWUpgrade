import { useEffect, useState } from 'react'
import { call, forInput, when, zone } from './api.js'
import { useActions, waveInfo } from './actions.jsx'
import { Icon } from './icons.jsx'
import { DateTile } from './Overview.jsx'
import { Dialog, Empty, Status, useTool } from './parts.jsx'

export default function Moves({ env }) {
  const tool = useTool()
  const { envs, waves, apps, runs, open, act } = tool
  const go = useActions()
  const [edit, setEdit] = useState(null)
  const [auto, setAuto] = useState(null)
  const list = waves.filter((w) => w.env === env).sort((a, b) => a.planned_at.localeCompare(b.planned_at))
  const info = envs.find((e) => e.name === env)
  const blank = () => {
    const d = new Date(Date.now() + 7 * 864e5); d.setMinutes(0, 0, 0)
    setEdit({ name: '', team: '', env, app_ids: [], planned_at: d.toISOString() })
  }
  return <>
    <div className="bar-row"><p>{info.ready ? 'Each move takes one team. Every app stops on the old servers before it starts on the new ones.'
      : `You can plan moves now. They can start once every ${env} server and domain is ready.`}</p>
      <button className="main" onClick={blank}><Icon name="plus" />Plan a {env} move</button></div>
    {!list.length && <Empty icon="move" title={`No moves planned in ${env}`}><p>Plan one for each delivery team, with its date.</p></Empty>}
    {list.map((w) => {
      const { mine, left, busy, attention, prepared, onNew } = waveInfo(w, apps)
      const last = runs.find((r) => r.target_id === w.id)
      const later = new Date(w.planned_at) > new Date()
      return <article className={'card move' + (attention ? ' hurt' : '')} key={w.id}>
        <div className="card-head"><DateTile iso={w.planned_at} />
          <div className="grow"><h2>{w.name}</h2><p className="quiet">{when(w.planned_at)}. {w.auto_start ? 'Starts by itself.' : 'You start it.'}</p></div>
          <Status of={w.status} /></div>
        {w.note && <p className="bad-text">{w.note}</p>}
        <Sides list={mine} run={last} />
        <div className="card-foot">
          {!busy && !prepared && !attention && left.length > 0 && <button className="main" disabled={!info.ready} onClick={() => go.prepare(w)}>Prepare {w.team} apps</button>}
          {!busy && prepared && !attention && <button className="main" onClick={() => go.cutover(w, left.length)}>Move {w.team} apps now</button>}
          {!busy && w.status === 'prepared' && prepared && later && (w.auto_start
            ? <button onClick={() => act(() => call('POST', `waves/${w.id}/auto`, { on: false }), 'Automatic start is off.')}>Turn off automatic start</button>
            : <button onClick={() => setAuto(w)}><Icon name="clock" />Start by itself at the planned time</button>)}
          {!busy && onNew && <button className={attention ? 'main' : ''} onClick={() => go.back(w)}><Icon name="back" />Move back</button>}
          {!busy && onNew && !attention && env !== 'Prod' && <button onClick={() => tool.go('Testing/Test execution')}><Icon name="check" />Record its tests</button>}
          {busy && <button className="main" onClick={() => tool.watch(env)}><Icon name="terminal" />Live commands and output</button>}
          {last && <button className="ghost" onClick={() => open(last.id)}>Details</button>}
          {!busy && w.status !== 'moved' && <button className="ghost" onClick={() => setEdit(w)}>Edit</button>}
        </div></article>
    })}
    {edit && <Edit wave={edit} close={() => setEdit(null)} />}
    {auto && <Auto w={auto} close={() => setAuto(null)} />}
  </>
}

/** Where one app stands on each side. During a move, the steps say it more exactly than the app does. */
function sides(a, run) {
  if (a.state === 'attention') return ['attention', 'attention']
  const at = (key) => run?.progress?.find((s) => s.app_id === a.id && s.key.endsWith(key))?.status
  if (['cutover', 'rollback'].includes(run?.kind) && ['queued', 'running'].includes(run.status)) {
    if (at(':back_start') === 'running') return ['starting', 'stopped']
    if (at(':back_stop') === 'running') return ['stopped', 'stopping']
    if (at(':stop') === 'running') return ['stopping', 'waiting']
    if (['stop', 'start'].every((k) => at(':' + k)) && at(':stop') === 'done' && !['done', 'failed'].includes(at(':start'))) return ['stopped', 'starting']
  }
  return a.state === 'moved' ? ['stopped', 'running'] : ['running', a.state === 'prepared' ? 'ready to start' : 'not copied yet']
}

function Sides({ list, run }) {
  const rows = list.map((a) => [a, ...sides(a, run)])
  const side = (n, title, good, k) => {
    const done = rows.filter((r) => r[k] === good).length
    return <section className="side" aria-label={title}><div className="side-head"><span className="num">{n}</span><h3>{title}</h3><b>{done} of {rows.length}</b></div>
      <span className="track" role="progressbar" aria-label={title} aria-valuemin="0" aria-valuemax={rows.length} aria-valuenow={done}><i style={{ width: `${100 * done / rows.length}%` }} /></span>
      <ul>{rows.map((r) => <li key={r[0].id}><span className="grow">{r[0].name} <small>{r[0].version}</small></span>
        <Status of={k === 1 && r[k] === 'running' ? 'still running' : r[k] === 'running' ? 'done' : r[k]} words={{ running: k === 1 ? 'still running' : 'running', attention: 'check now' }[r[k]]} />
        {k === 1 && r[0].note && <small className="why">{r[0].note}</small>}</li>)}</ul></section>
  }
  return <div className="sides">{side(1, 'Stop on the old servers', 'stopped', 1)}{side(2, 'Start on the new servers', 'running', 2)}</div>
}

function Auto({ w, close }) {
  const { act } = useTool()
  const [typed, setTyped] = useState('')
  const [ok, setOk] = useState(false)
  const [warnings, setWarnings] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => { call('GET', `waves/${w.id}/warnings`).then(setWarnings, (e) => setError(e.message)) }, [w.id])
  return <Dialog title={`Start ${w.name} by itself`} close={close}>
    <p>The move starts at {when(w.planned_at)} if this tool is running on this computer then. If it is more than 30 minutes late, nothing starts.</p>
    {error && <p className="bad-text">{error}</p>}
    {warnings?.length > 0 && <label className="check"><input type="checkbox" checked={ok} onChange={(e) => setOk(e.target.checked)} />
      <span>Move anyway. {warnings.join(' ')}</span></label>}
    {w.env === 'Prod' && <label className="field">Type Prod to confirm<input value={typed} onChange={(e) => setTyped(e.target.value)} /></label>}
    <div className="actions"><button className="main" disabled={!warnings || (w.env === 'Prod' && typed !== 'Prod') || (warnings.length > 0 && !ok)} onClick={async () => {
      await act(() => call('POST', `waves/${w.id}/auto`, { on: true, confirm: typed, accept_warnings: ok }), 'Automatic start is on.'); close()
    }}>Turn on</button><button onClick={close}>Cancel</button></div></Dialog>
}

function Edit({ wave, close }) {
  const { apps, waves, act } = useTool()
  const [w, setW] = useState(wave)
  const [error, setError] = useState('')
  const taken = new Set(waves.filter((x) => x.id !== w.id).flatMap((x) => x.app_ids))
  const free = apps.filter((a) => a.env === w.env && !taken.has(a.id))
  const teams = [...new Set(free.map((a) => a.team))]
  const fixed = w.id && wave.status !== 'planned'
  const toggle = (id) => setW({ ...w, app_ids: w.app_ids.includes(id) ? w.app_ids.filter((x) => x !== id) : [...w.app_ids, id] })
  return <Dialog title={w.id ? `Edit ${wave.name}` : `Plan a move in ${w.env}`} close={close}>
    <form onSubmit={async (e) => {
      e.preventDefault()
      if (!w.app_ids.length) return setError('Choose at least one app.')
      const body = { name: w.name, team: w.team, env: w.env, app_ids: w.app_ids, planned_at: w.planned_at }
      if (await act(() => call(w.id ? 'PUT' : 'POST', w.id ? 'waves/' + w.id : 'waves', body), 'Move saved.')) close()
    }}>
      {!fixed && <label className="field">Delivery team
        <select value={w.team} required onChange={(e) => {
          const t = e.target.value
          setW({ ...w, team: t, name: w.name || `${t} apps`, app_ids: free.filter((a) => a.team === t).map((a) => a.id) })
        }}><option value="" disabled>Choose a team</option>{teams.map((t) => <option key={t}>{t}</option>)}</select></label>}
      <label className="field">Name<input required value={w.name} onChange={(e) => setW({ ...w, name: e.target.value })} /></label>
      <label className="field">Planned date and time ({zone})
        <input type="datetime-local" required value={forInput(w.planned_at)}
          onChange={(e) => e.target.value && setW({ ...w, planned_at: new Date(e.target.value).toISOString() })} /></label>
      {!fixed && w.team && <fieldset><legend>Apps, in the order they move</legend>
        {free.filter((a) => a.team === w.team || w.app_ids.includes(a.id)).map((a) => <label className="check" key={a.id}>
          <input type="checkbox" checked={w.app_ids.includes(a.id)} onChange={() => toggle(a.id)} />{a.name} {a.version}</label>)}</fieldset>}
      {!teams.length && !w.id && <p>Every app in {w.env} is already part of a move.</p>}
      {error && <p className="bad-text">{error}</p>}
      <div className="actions"><button className="main">Save</button>
        {w.id && !apps.some((a) => w.app_ids.includes(a.id) && ['moved', 'moving', 'attention'].includes(a.state)) && <button type="button" onClick={async () => { if (await act(() => call('DELETE', 'waves/' + w.id), 'Move removed.')) close() }}>Remove move</button>}</div>
    </form></Dialog>
}
