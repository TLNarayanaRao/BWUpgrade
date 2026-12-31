import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { call, count, spent } from './api.js'
import { Icon } from './icons.jsx'
import { useTool } from './parts.jsx'

const ENVS = ['DEV', 'QA', 'Pre-prod', 'Prod']
const time = (iso) => new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
const busy = (e) => e.state === 'running'

/** Everything that the tool runs, asked for once a second while the page is open. */
export function useConsoleFeed() {
  const [feed, setFeed] = useState({ rev: 0, items: new Map() })
  const rev = useRef(0)
  useEffect(() => {
    let on = true, timer
    const read = async () => {
      let quick = false
      try {
        const d = await call('GET', 'console?after=' + rev.current)
        if (!on) return
        const again = d.rev < rev.current           // the tool was restarted, so its numbers are new
        if (again) { rev.current = 0; setFeed({ rev: 0, items: new Map() }) } else if (d.entries.length || d.rev !== rev.current) {
          rev.current = d.rev
          setFeed((f) => {
            const items = new Map([...f.items].filter(([id]) => id >= d.first))
            for (const e of d.entries) items.set(e.id, e)
            return { rev: d.rev, items }
          })
        }
        quick = again || d.entries.length > 0
      } catch { /* the message at the bottom of the page says that the tool does not answer */ }
      if (on) timer = setTimeout(read, quick ? 500 : 1000)
    }
    read()
    return () => { on = false; clearTimeout(timer) }
  }, [])
  return useMemo(() => [...feed.items.values()].sort((a, b) => a.id - b.id), [feed])
}

/** A live terminal: which step and Python function works, each command on each server, and what it prints. */
export function Console({ entries, at, setAt }) {
  const { servers } = useTool()
  const [show, setShow] = useState('')
  const [follow, setFollow] = useState(true)
  const [size, setSize] = useState(120)
  const [, tick] = useState(0)
  const box = useRef(), top = useRef(0)
  const { env, who } = at
  const here = useMemo(() => entries.filter((e) => !env || e.env === env), [entries, env])
  const nameOf = useMemo(() => {
    const of = {}
    for (const s of servers) for (const side of ['old', 'new']) of[s[side + '_host']] = s.name
    return (host) => of[host] || host
  }, [servers])
  const places = useMemo(() => {
    const out = new Map()
    for (const s of servers) if (s.env === env) out.set(s.name, [])
    for (const e of here) if (e.host && e.kind !== 'note') { const n = nameOf(e.host); out.set(n, [...(out.get(n) || []), e]) }
    return [...out]
  }, [here, servers, env, nameOf])
  const list = useMemo(() => {
    const spot = (e) => e.run_id + '|' + e.step
    const steps = who && new Set(here.filter((e) => e.host && nameOf(e.host) === who).map(spot))
    return here.filter((e) => (!who || (e.host ? nameOf(e.host) === who || (e.to && nameOf(e.to) === who) : e.run_id && (steps.has(spot(e)) || e.step?.startsWith(who + ': '))))
      && (!show || (show === 'running' ? busy(e) : e.state === 'failed')))
  }, [here, who, show, nameOf])
  const running = here.filter((e) => busy(e) && e.kind !== 'step'), any = here.some(busy)
  useEffect(() => { if (!any) return; const t = setInterval(() => tick((n) => n + 1), 1000); return () => clearInterval(t) }, [any])
  useLayoutEffect(() => { if (follow && box.current) box.current.scrollTop = box.current.scrollHeight }, [list, follow])
  const scrolled = () => {
    const b = box.current, end = b.scrollHeight - b.scrollTop - b.clientHeight < 40
    if (end) setFollow(true)
    else if (b.scrollTop < top.current) setFollow(false)          // only a person scrolls up, to read
    top.current = b.scrollTop
  }
  const hosts = servers.filter((s) => s.name === who).flatMap((s) => [s.old_host, s.new_host])
  const file = '/api/console-text?' + new URLSearchParams({ env, hosts: who ? (hosts.length ? hosts : [who]).join() : '' })
  const shown = list.slice(-size)
  return <div className="console">
    <div className="console-bar">
      <select aria-label="Environment" value={env} onChange={(e) => setAt({ env: e.target.value, who: '' })}><option value="">Every environment</option>{ENVS.map((x) => <option key={x}>{x}</option>)}</select>
      <select aria-label="Show" value={show} onChange={(e) => setShow(e.target.value)}><option value="">Everything</option><option value="running">Running now</option><option value="failed">Failed</option></select>
      <span className="grow quiet" role="status">{running.length ? `${count(running.length, 'command')} running` : 'Nothing is running'}</span>
      <a className="download" href={file} download><Icon name="down" size={17} />Download as text</a></div>
    <div className="console-main">
      <nav aria-label="Servers in the console"><button aria-pressed={!who} onClick={() => setAt({ env, who: '' })}><Icon name="apps" size={17} /><span><b>All servers</b><small>{count(here.filter((e) => e.kind === 'command').length, 'command')}</small></span></button>
        {places.map(([name, l]) => { const last = l.at(-1), on = l.findLast(busy); return <button key={name} aria-pressed={who === name} onClick={() => setAt({ env, who: name })}>
          {on ? <i className="spin" /> : <Icon name={!last ? 'server' : last.state === 'failed' ? 'alert' : 'check'} size={17} />}
          <span><b>{name}</b><small>{!last ? 'Nothing yet' : on ? plain(on) : last.state === 'failed' ? 'Last command failed' : count(l.length, 'command')}</small></span></button> })}</nav>
      <div className="terminal" ref={box} onScroll={scrolled} tabIndex={0} role="log" aria-label="Commands and their output" aria-live="off">
        {list.length > size && <button className="older" onClick={() => { setFollow(false); setSize(size + 200) }}>Show older entries</button>}
        {shown.map((e) => <Entry key={e.id} e={e} server={e.host && nameOf(e.host)} />)}
        {!list.length && <p className="nothing">{show ? 'No entry fits this filter.' : 'Nothing has run here yet. Start an upgrade, a check, an app move or a connection test, and every command shows up here as it runs.'}</p>}
        {!follow && <button className="to-live" onClick={() => setFollow(true)}><Icon name="down" size={16} />Follow live</button>}
      </div></div></div>
}
const plain = (e) => (e.step ? e.step.split(': ').slice(1).join(': ') || e.step : e.title) || ''

const LINES = 14
function Entry({ e, server }) {
  const [open, setOpen] = useState(false)
  const [full, setFull] = useState(null)
  const where = e.script && <span className="code-at" title="The Python file and function of this tool that does this step">python {e.script} <b>{e.function}()</b> line {e.line}</span>
  if (e.kind === 'step') return <div className={'t-step ' + e.state}><span><Mark e={e} /><b>{e.text}</b><small>{e.env}{e.phase && `, ${e.phase}`}</small><small className="t-time">{time(e.at)}{e.ended && `, ${spent(e.at, e.ended)}`}</small></span>{where}{e.err && <pre className="t-err">{e.err}</pre>}</div>
  if (e.kind === 'note') return <p className="t-note"># {e.text}</p>
  const src = full || e
  const lines = (src.out || '').replace(/\s+$/, '').split('\n'), long = e.text.length > 420
  const cut = !open && (lines.length > LINES || e.cut)
  const more = async () => {
    if (open) { setOpen(false); setFull(null); return }
    if (e.cut && !busy(e)) setFull(await call('GET', 'console/' + e.id).catch(() => null))
    setOpen(true)
  }
  return <article className={'t-cmd ' + e.state}>
    <header><Mark e={e} /><b>{server || 'This computer'}</b>{e.host && <span>{e.host}</span>}{e.way && <span>{e.way}</span>}{e.writes && <span className="changes">changes this server</span>}<small className="t-time">{time(e.at)}</small></header>
    <p className="t-title">{plain(e)[0]?.toUpperCase() + plain(e).slice(1)}</p>{where}
    <pre className="t-text"><i>{e.kind === 'python' ? '>>>' : '$'}</i> {long && !open ? e.text.slice(0, 400) + ' …' : e.text}</pre>
    {e.input && <p className="t-note"># The tool sent text to this command. It is not shown, because it can hold passwords.</p>}
    {src.out && <pre className="t-out">{(cut ? lines.slice(-LINES) : lines).join('\n')}</pre>}
    {src.err && <pre className="t-err">{src.err}</pre>}
    <footer>{busy(e) ? `Running for ${spent(e.at)}` : `${e.state === 'no' ? 'The answer is no, and the step goes on' : e.state === 'failed' ? 'Failed' : 'Done'}${e.code === null ? '' : `, exit code ${e.code}`}, ${spent(e.at, e.ended)}`}{e.tries > 1 && `, asked ${e.tries} times`}{!busy(e) && !src.out && !src.err && ', no output'}
      {(cut || long || open) && <button onClick={more}>{open ? 'Show less' : lines.length > LINES || e.cut ? 'Show the whole output' : 'Show the whole command'}</button>}</footer></article>
}
const Mark = ({ e }) => (busy(e) ? <i className="spin" /> : <Icon name={e.state === 'failed' ? 'alert' : e.state === 'no' ? 'arrow' : 'check'} size={15} />)

/** The page. */
export default function ConsolePage() {
  const { feed, spot, setSpot } = useTool()
  return <><h1 className="plain">Live console</h1><p>Every step, the Python file behind it, each command on each server, and what it prints. Saved passwords are hidden.</p>
    <Console entries={feed} at={spot} setAt={setSpot} /></>
}

/** The bar at the bottom of every page. It says what runs now, and opens the console above the page. */
export function Dock({ page, open, setOpen }) {
  const { feed, spot, setSpot, visit } = useTool()
  const now = feed.filter((e) => busy(e) && e.kind !== 'step'), last = now.at(-1)
  const env = ENVS.includes(page) ? page : ''
  const show = useCallback(() => { if (!open && spot.env !== env) setSpot({ env, who: '' }); setOpen(!open) }, [open, env, spot, setOpen, setSpot])
  return <section className={'dock' + (open ? ' open' : '')} aria-label="Live console">
    <div className="dock-bar"><button className="dock-main" aria-expanded={open} onClick={show}><Icon name="terminal" size={19} /><b>Live console</b>
      {last ? <><i className="spin" /><span className="dock-now">{now.length > 1 && `${now.length} running. `}{last.host || 'This computer'}: {last.text}</span></> : <span className="dock-now">Nothing is running</span>}
      <Icon name="chevron" size={17} /></button>
      {open && <button className="dock-page" onClick={() => { setOpen(false); visit('Console') }}>Open as a page</button>}</div>
    {open && <Console entries={feed} at={spot} setAt={setSpot} />}</section>
}
