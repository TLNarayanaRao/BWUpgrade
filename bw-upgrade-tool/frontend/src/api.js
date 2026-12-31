export const person = {
  get: () => localStorage.getItem('person') || '',
  set: (v) => localStorage.setItem('person', v),
}

export async function call(method, path, body) {
  const text = typeof body === 'string'
  const res = await fetch('/api/' + path, {
    method,
    headers: {
      'x-bw-upgrade': '1',
      'x-person': person.get().replace(/[^\x20-\x7e]/g, '?'),
      ...(body !== undefined && { 'content-type': text ? 'text/csv' : 'application/json' }),
    },
    body: body === undefined ? undefined : text ? body : JSON.stringify(body),
  }).catch(() => { throw new Error('The tool is not answering. Check that run.py is still running.') })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    const d = data.detail
    throw new Error(data.error || (Array.isArray(d) && `${d[0].loc.at(-1)}: ${d[0].msg}`) || 'Something went wrong.')
  }
  return data
}

export const when = (iso) => iso && new Date(iso).toLocaleString([], {
  weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
})

export const zone = Intl.DateTimeFormat().resolvedOptions().timeZone

export const forInput = (iso) => {
  const d = new Date(iso)
  return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}

/** How long a run took, or has taken so far. */
export const clock = (run) => spent(run.created, run.ended)
export const spent = (from, to) => {
  const s = Math.max(0, Math.round(((to ? new Date(to) : new Date()) - new Date(from)) / 1000))
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60
  return h ? `${h} h ${m} min` : m ? `${m} min ${s % 60} s` : `${s} s`
}

export const count = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`
