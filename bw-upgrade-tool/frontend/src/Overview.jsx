import { when } from './api.js'
import { useActions, useNextStep } from './actions.jsx'
import { Icon } from './icons.jsx'
import { Status, useTool } from './parts.jsx'

const HUES = ['#ffd166', '#7ee0c3', '#ff9f80', '#b9c6ff', '#f5a9d0', '#d7e86f', '#9fd8ff', '#ffc09f']
export const teamHue = (apps, team) => HUES[[...new Set(apps.map((a) => a.team))].indexOf(team) % HUES.length]

/** Old servers on the left, new on the right. Each block is one app, where it runs now. */
export function Scene({ env }) {
  const t = useTool()
  const servers = t.servers.filter((s) => s.env === env), apps = t.apps.filter((a) => a.env === env)
  const [from, to] = [t.settings.source_version, t.settings.target_version]
  const side = { new: apps.filter((a) => a.state === 'moved') }
  side.old = apps.filter((a) => a.state !== 'moved')
  const cols = 5, max = 20
  const rack = (x, list, lit, label, note) => <g transform={`translate(${x} 0)`}>
    <ellipse cx="98" cy="292" rx="104" ry="9" fill="#000" opacity=".22" />
    <rect x="4" y="50" width="188" height="238" rx="16" fill="#fff" opacity=".16" />
    <rect x="4" y="50" width="188" height="238" rx="16" fill="none" stroke="#fff" strokeOpacity=".5" strokeWidth="1.5" />
    <text x="98" y="18" className="scene-title">{label}</text><text x="98" y="38" className="scene-note">{note}</text>
    <g>{servers.slice(0, 10).map((s, i) => {
      const w = 164 / Math.min(servers.length, 10), on = lit(s)
      return <g key={s.id}><title>{`${s.name}: ${label === 'Old' ? 'running' : s.status}`}</title>
        <rect x={16 + i * w} y="64" width={w - 5} height="50" rx="5" fill="#000" opacity=".3" />
        <circle className={s.status === 'running' && label === 'New' ? 'blink' : ''} cx={16 + i * w + (w - 5) / 2} cy="78" r="3.6" fill={on ? '#8dffb8' : s.status === 'running' ? '#fff' : '#ffffff55'} />
        <rect x={16 + i * w + (w - 5) * .25} y="92" width={(w - 5) / 2} height="3" rx="1.5" fill="#fff" opacity={on ? .75 : .25} />
        <rect x={16 + i * w + (w - 5) * .25} y="100" width={(w - 5) / 2} height="3" rx="1.5" fill="#fff" opacity={on ? .75 : .25} /></g>
    })}</g>
    {Array.from({ length: 15 }, (_, i) => <rect key={i} x={17 + (i % cols) * 33.5} y={130 + Math.floor(i / cols) * 38} width="28" height="28" rx="7" fill="#000" opacity=".13" />)}
    {list.slice(0, max).map((a, i) => <g key={a.id} className="block"><title>{`${a.name}, ${a.team}`}</title>
      <rect x={17 + (i % cols) * 33.5} y={130 + Math.floor(i / cols) * 38} width="28" height="28" rx="7" fill={teamHue(apps, a.team)} />
      <rect x={17 + (i % cols) * 33.5} y={130 + Math.floor(i / cols) * 38 + 20} width="28" height="8" rx="4" fill="#000" opacity=".14" /></g>)}
    <text x="98" y="264" className="scene-note">{list.length > max ? `and ${list.length - max} more` : ''}</text>
  </g>
  return <figure className="scene"><svg viewBox="0 0 540 304" role="img"
    aria-label={`${side.old.length} apps on the old servers, ${side.new.length} on the new servers`}>
    <path d="M206 176 C246 128 294 128 334 176" fill="none" stroke="#fff" strokeOpacity=".28" strokeWidth="12" strokeLinecap="round" />
    <path className="flow" d="M206 176 C246 128 294 128 334 176" fill="none" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeDasharray="2 13" />
    <path d="M322 170l13 7 3-15" fill="none" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
    {rack(0, side.old, () => true, 'Old', `BusinessWorks ${from.slice(0, 4)}`)}
    {rack(344, side.new, (s) => s.status === 'ready', 'New', `BusinessWorks ${to.slice(0, 4)}`)}
  </svg></figure>
}

export default function Overview({ env }) {
  const { envs, go, settings, ...all } = useTool()
  const next = useNextStep(env)
  const { reopen } = useActions()
  const here = (list) => list.filter((x) => x.env === env)
  const e = envs.find((x) => x.name === env)
  const servers = here(all.servers), domains = here(all.domains), apps = here(all.apps)
  const ready = servers.filter((s) => s.status === 'ready').length
  const rebuilt = domains.filter((d) => d.status === 'ready').length
  const moved = apps.filter((a) => a.state === 'moved').length
  const waiting = here(all.waves).filter((w) => w.status !== 'moved').sort((a, b) => a.planned_at.localeCompare(b.planned_at)).slice(0, 4)
  const teams = [...new Set(apps.map((a) => a.team))]
  const target = settings.target_version
  const steps = [
    ['Upgrade servers', 'server', servers.length > 0 && ready === servers.length, `${ready} of ${servers.length} upgraded`],
    ['Import domains', 'domain', domains.length > 0 && rebuilt === domains.length, `${rebuilt} of ${domains.length} imported`],
    [`Sign off ${env}`, 'flag', !!e.signed_off, e.signed_off ? `By ${e.signed_off.by}, ${when(e.signed_off.at)}` : 'Opens the next environment'],
    ['Move apps by team', 'move', apps.length > 0 && moved === apps.length, `${moved} of ${apps.length} moved`],
  ]
  const now = next.locked ? -1 : steps.findIndex((s) => !s[2])
  return <>
    <ol className="journey" aria-label={`Steps for ${env}`}>{steps.map(([t, icon, done, note], i) =>
      <li key={t} className={done ? 'done' : i === now ? 'now' : ''} aria-current={i === now ? 'step' : undefined}>
        <span className="stone"><Icon name={done ? 'check' : icon} size={22} /></span><b>{t}</b><small>{note}</small></li>)}</ol>
    {e.signed_off && !(all.servers.some((s) => s.env === envs[envs.indexOf(e) + 1]?.name && s.status !== 'not started') || envs[envs.indexOf(e) + 1]?.signed_off) && <p className="seen"><span>Need to add a server or change something in {env}?</span><button className="ghost" onClick={() => reopen(env)}>Take back the sign-off</button></p>}
    <div className="split">
      <section className="card"><h2>Apps upgraded</h2>{apps.length > 0 && <Donut apps={apps} />}
        {!teams.length && <p>No apps are listed yet. Read them from the domain on the Servers tab.</p>}
        {teams.map((t) => {
          const a = apps.filter((x) => x.team === t), n = a.filter((x) => x.state === 'moved').length
          return <div className="team" key={t}><i className="chip" style={{ background: teamHue(apps, t) }} /><b>{t}</b>
            <span>{n} of {a.length} upgraded</span><span className="track"><i style={{ width: `${100 * n / a.length}%` }} /></span></div>
        })}</section>
      <section className="card"><h2>Coming up</h2>
        {waiting.map((w) => <button className="upcoming" key={w.id} onClick={() => go('App moves')}><DateTile iso={w.planned_at} />
          <span className="grow"><b>{w.name}</b><small>{when(w.planned_at)}</small></span><Status of={w.status} /></button>)}
        {!waiting.length && <><p>No moves are waiting in {env}.</p><button onClick={() => go('App moves')}><Icon name="plus" />Plan a move</button></>}
      </section>
    </div>
    {target.startsWith('6.13.') && <div className="advice"><Icon name="alert" size={24} /><div>
      <p><b>TIBCO has not published steps for upgrading to {target}.</b> This tool follows its 6.12.0 steps. Prove them on DEV first.</p>
      {env === 'Prod' && <p>TIBCO licenses {target} for non-production use only. {settings.prod_clearance
        ? `Confirmation recorded: ${settings.prod_clearance}` : "Prod stays closed until Settings holds TIBCO's written confirmation. An activation key alone does not show this."}</p>}</div></div>}
  </>
}

const PARTS = [['moved', 'Upgraded', 'good'], ['prepared', 'Ready to move', 'mid'], ['attention', 'Needs attention', 'bad'], ['old', 'Not upgraded yet', 'rest']]

/** How many apps already run on the new version. */
function Donut({ apps }) {
  const kind = (a) => (['moved', 'attention'].includes(a.state) ? a.state : ['prepared', 'moving'].includes(a.state) ? 'prepared' : 'old')
  const parts = PARTS.map(([k, name, tone]) => ({ name, tone, n: apps.filter((a) => kind(a) === k).length })).filter((p) => p.n || p.tone !== 'bad')
  const pct = (n) => Math.round(100 * n / apps.length)
  const r = 54, c = 2 * Math.PI * r, shown = parts.filter((p) => p.n), gap = shown.length > 1 ? 3 : 0
  let at = 0
  return <div className="donut"><svg viewBox="0 0 140 140" role="img" aria-label={parts.map((p) => `${p.name}: ${p.n}`).join(', ')}>
    {shown.map((p) => {
      const len = c * p.n / apps.length, from = at
      at += len
      return <circle key={p.name} className={p.tone} cx="70" cy="70" r={r} strokeDasharray={`${Math.max(len - gap, 1)} ${c}`}
        strokeDashoffset={-from} transform="rotate(-90 70 70)"><title>{`${p.name}: ${p.n} of ${apps.length} apps (${pct(p.n)}%)`}</title></circle>
    })}
    <text x="70" y="74" className="big">{pct(parts[0].n)}%</text><text x="70" y="93">upgraded</text></svg>
    <ul>{parts.map((p) => <li key={p.name}><i className={'chip ' + p.tone} /><span className="grow">{p.name}</span><b>{p.n}</b></li>)}
      <li><span className="grow">All apps</span><b>{apps.length}</b></li></ul></div>
}

export function DateTile({ iso }) {
  const d = new Date(iso)
  return <span className="date" aria-hidden="true"><small>{d.toLocaleString([], { month: 'short' })}</small><b>{d.getDate()}</b></span>
}
