import { call, count } from './api.js'
import { useTool } from './parts.jsx'

/** Everything a person can start. Each one opens the preview first. */
export function useActions() {
  const { ask, act, live, go } = useTool()
  const plan = (env, resume) => ({
    kind: 'upgrade', targets: [{ id: env, env, name: env }], icon: 'server', resume,
    title: `${resume ? 'Continue the' : 'Upgrade the'} ${env} server${resume ? ' upgrade' : 's'}`, button: resume ? 'Continue' : 'Start the upgrade',
    text: 'Runs every step below in order. The old servers keep running, and no apps move yet.',
  })
  return {
    // One click in simulation. On real servers, the steps are shown first.
    upgrade: async (env, resume) => {
      if (live || env === 'Prod') return ask(plan(env, resume))
      if (await act(() => call('POST', 'runs', { kind: 'upgrade', target_id: env, resume }))) go('Servers')
    },
    seeSteps: (env) => ask({ ...plan(env), title: `Steps to upgrade the ${env} servers` }),
    prepare: (w) => ask({
      kind: 'prepare', targets: [w], icon: 'apps', title: `Prepare ${w.name}`, button: 'Prepare apps',
      text: 'Copies each app and its profile to the new servers and deploys it without starting it. The apps keep running on the old servers.',
    }),
    cutover: (w, n) => ask({
      kind: 'cutover', targets: [w], icon: 'move', title: `Move ${w.name}`, button: `Move ${count(n, 'app')}`,
      text: 'Stops each app on the old servers, then starts it on the new ones, one app at a time. If an app does not start, it goes back to the old servers and the move stops.',
    }),
    back: (w) => ask({
      kind: 'rollback', targets: [w], icon: 'back', title: `Move back ${w.name}`, button: 'Move back',
      text: 'Stops each moved app on the new servers, then starts it on the old ones.',
    }),
    signOff: (env) => act(() => call('POST', `envs/${env}/sign-off`), `${env} is signed off. The next environment is open.`),
  }
}

export function waveInfo(w, apps) {
  const mine = w.app_ids.map((id) => apps.find((a) => a.id === id)).filter(Boolean)
  const left = mine.filter((a) => a.state !== 'moved')
  return {
    mine, left, busy: ['preparing', 'moving', 'moving back'].includes(w.status),
    attention: mine.some((a) => a.state === 'attention'),
    prepared: left.length > 0 && left.every((a) => a.state === 'prepared'),
    onNew: mine.some((a) => ['moved', 'attention'].includes(a.state)),
  }
}

export const lastUpgrade = (runs, env) => runs.find((r) => r.kind === 'upgrade' && r.target_id === env)

/** The one thing to do next in an environment, in plain words. */
export function useNextStep(env) {
  const t = useTool()
  const go = useActions()
  const here = (l) => l.filter((x) => x.env === env)
  const e = t.envs.find((x) => x.name === env)
  const servers = here(t.servers), domains = here(t.domains), apps = here(t.apps)
  const waves = here(t.waves).sort((a, b) => a.planned_at.localeCompare(b.planned_at)).map((w) => ({ w, ...waveInfo(w, apps) }))
  const busy = here(t.runs).find((r) => ['queued', 'running'].includes(r.status))
  if (busy) return { title: busy.now || 'Starting', text: busy.title, button: 'Watch progress', icon: 'pulse', run: () => (busy.kind === 'upgrade' ? t.go('Servers') : busy.kind === 'prepare' ? t.open(busy.id) : t.go('App moves')), busy }
  const hurt = waves.find((x) => x.attention)
  if (hurt) return { bad: true, title: 'An app needs you now', text: `An app in ${hurt.w.name} may not be running on either side.`, button: 'Move it back', icon: 'back', run: () => go.back(hurt.w) }
  if (e.blocked) return { locked: true, title: `${env} is locked`, text: e.blocked }
  if (!servers.length) return { title: `Add your first ${env} server`, text: 'List each old server with the new one that replaces it.', button: 'Go to Servers', icon: 'plus', run: () => t.go('Servers') }
  if (!domains.length) return { title: `Add the ${env} domain`, text: 'The upgrade copies its AppSpaces and AppNodes to the new servers.', button: 'Go to Servers', icon: 'plus', run: () => t.go('Servers') }
  if (!t.settings.databases[env]) return { title: 'Enter the Oracle details', text: 'The new agents need their own database user.', button: 'Go to Servers', icon: 'database', run: () => t.go('Servers') }
  const left = servers.filter((s) => s.status !== 'ready')
  if (left.length || domains.some((d) => d.status !== 'ready')) {
    const last = lastUpgrade(t.runs, env)
    const failed = last && ['failed', 'interrupted'].includes(last.status)
    if (failed) return { bad: true, title: 'The server upgrade stopped', text: last.error || 'See which step failed and continue from there.', button: 'See what happened', icon: 'alert', run: () => t.go('Servers') }
    return { title: `Upgrade the ${env} servers`, text: 'One button: backup, Oracle database, installation and domain import. The old servers keep running.', button: `Upgrade ${left.length ? count(left.length, 'server') : 'the domain'}`, icon: 'play', run: () => go.upgrade(env) }
  }
  if (!e.signed_off) return { title: `Sign off ${env}`, text: 'Everything here is ready. Signing off opens the next environment.', button: `Sign off ${env}`, icon: 'flag', run: () => go.signOff(env) }
  const next = waves.find((x) => x.left.length)
  if (next) return next.prepared
    ? { title: `Move ${next.w.name}`, text: 'The apps are ready on the new servers, waiting to start.', button: 'Review the move', icon: 'move', run: () => go.cutover(next.w, next.left.length) }
    : { title: `Prepare ${next.w.name}`, text: 'Copies the apps across. They keep running on the old servers.', button: 'Prepare apps', icon: 'apps', run: () => go.prepare(next.w) }
  if (apps.some((a) => a.state !== 'moved')) return { title: 'Plan the next move', text: 'Some apps are not part of a move yet.', button: 'Go to App moves', icon: 'plus', run: () => t.go('App moves') }
  return { done: true, title: apps.length ? `Every ${env} app has moved` : `${env} is ready for apps`, text: apps.length ? 'All of them now run on the new servers.' : 'Read apps from the domain on the Servers tab.' }
}
