import { count } from './api.js'
import { Icon } from './icons.jsx'
import { useTool } from './parts.jsx'
import { Meter, percent, whole } from './Progress.jsx'

const NOTES = {
  DEV: 'Prove every step here first.', QA: 'Test the moved apps with each team.',
  'Pre-prod': 'Rehearse the Prod move.', Prod: 'Move each team on its planned date.',
}
const STEPS = [
  ['Upgrade the servers', 'server', 'One button checks, backs up, installs, connects the agents and imports the domains.'],
  ['Sign off', 'flag', 'You confirm that the new servers are good. This opens the next environment.'],
  ['Prepare a team\'s apps', 'apps', 'The apps are copied to the new servers but not started.'],
  ['Move them on the date', 'move', 'Each app stops on the old servers, then starts on the new ones.'],
]
const SAFE = [
  ['The old servers stay on', 'The tool never shuts them down or deletes their domains.'],
  ['An app never runs on both sides', 'It must be stopped on one side before it starts on the other.'],
  ['You can go back', 'A team\'s apps can return to the old servers.'],
  ['A lost connection does no harm', 'Installers run on the server itself. The tool connects again and follows them.'],
  ['Everything is recorded', 'Every command and its result is kept, and the Log shows who did what. The Testing tab in DEV, QA and Pre-prod keeps the test results of every app.'],
]
const READY = [
  'New Linux servers, and an account that signs in to them over SSH and may run "sudo su - tibco" without a password',
  'The BusinessWorks and plug-in installers on each new server, unpacked or as zip files',
  'The address of the EMS server for the new agents, with its user and password',
  'One new Oracle user per environment, from your database team',
  'One more Oracle user for the test records, if you keep them in Oracle',
  'The list of apps with their delivery teams, read from a domain or from a CSV file',
]

export default function Home() {
  const t = useTool()
  const { envs, servers, apps, settings, live, visit } = t
  const { share } = whole(t), busy = t.runs.filter((r) => ['queued', 'running'].includes(r.status))
  const [from, to] = [settings.source_version, settings.target_version].map((v) => v.split('.').slice(0, 2).join('.'))
  return <div className="home">
    <header className="banner"><h1>TIBCO AMX BusinessWorks Interactive Automated Upgrade tool</h1>
      <p className="route" aria-label={`From version ${from} to ${to}`}><span>{from}</span><Icon name="arrow" size={26} /><span>{to}</span></p></header>
    <p className="lead">This tool upgrades your servers one environment at a time. Then it moves the apps to them, one delivery team at a time. Choose an environment to begin.</p>
    <div className="doors">{envs.map((e) => {
      const s = servers.filter((x) => x.env === e.name), a = apps.filter((x) => x.env === e.name)
      const ready = s.filter((x) => x.status === 'ready').length, moved = a.filter((x) => x.state === 'moved').length
      const state = e.blocked ? ['lock', 'Locked'] : a.length && moved === a.length && e.signed_off ? ['check', 'Finished']
        : e.signed_off ? ['move', 'Moving apps'] : ready && ready === s.length ? ['flag', 'Ready to sign off'] : ready ? ['server', 'Upgrading'] : ['play', 'Ready to start']
      return <button key={e.name} className={'door ' + e.name.toLowerCase()} aria-label={`Open ${e.name}`} onClick={() => visit(e.name)}>
        <span className="door-state"><Icon name={state[0]} size={17} />{state[1]}</span>
        <b>{e.name}</b><span className="door-note">{NOTES[e.name]}</span>
        <span className="door-facts"><span>{ready} of {count(s.length, 'server')} upgraded</span><span>{moved} of {count(a.length, 'app')} moved</span></span>
        <span className="door-go">Open {e.name}<Icon name="arrow" /></span></button>
    })}</div>
    <section className="card so-far"><b className="big">{percent(share)}%</b><div className="grow"><h2>{busy.length ? `Working now in ${[...new Set(busy.map((r) => r.env))].join(' and ')}` : 'The complete upgrade so far'}</h2><Meter value={share} label="Complete upgrade" /></div>
      <button className="soft" onClick={() => visit('Progress')}><Icon name="chart" />See all progress</button></section>
    <div className="advice mode-note"><Icon name={live ? 'alert' : 'check'} size={24} /><p>{live
      ? <><b>This copy works on real servers.</b> It shows every command and asks before it changes anything.</>
      : <><b>You are in simulation.</b> The servers and apps are examples and no real server is contacted, so you can try every button.</>}</p></div>
    <h2>What happens in each environment</h2>
    <ol className="journey told">{STEPS.map(([name, icon, text]) => <li key={name}>
      <span className="stone"><Icon name={icon} size={22} /></span><b>{name}</b><small>{text}</small></li>)}</ol>
    <div className="split">
      <section><h2>What keeps your apps safe</h2><dl>{SAFE.map(([t, d]) => <div key={t}><dt>{t}</dt><dd>{d}</dd></div>)}</dl></section>
      <section><h2>Have these ready for real servers</h2><ul>{READY.map((r) => <li key={r}>{r}</li>)}</ul></section>
    </div>
  </div>
}
