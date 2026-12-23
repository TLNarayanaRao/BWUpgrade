const P = {
  server: 'M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01M12 7h4M12 17h4',
  apps: 'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
  move: 'M4 8h13M13 4l4 4-4 4M20 16H7M11 12l-4 4 4 4',
  pulse: 'M3 12h4l3-8 4 16 3-8h4',
  home: 'M4 11l8-7 8 7v9h-5v-6H9v6H4z',
  log: 'M6 3h9l4 4v14H6zM9 11h7M9 15h7M14 3v5h5',
  gear: 'M4 7h10M18 7h2M4 17h2M10 17h10M14 4v6M6 14v6',
  lock: 'M6 11h12v9H6zM9 11V8a3 3 0 016 0v3',
  check: 'M5 12.5l4.5 4.5L19 7',
  alert: 'M12 4l9 16H3zM12 10v4M12 17h.01',
  play: 'M8 5l11 7-11 7z',
  back: 'M9 7L4 12l5 5M4 12h10a5 5 0 015 5v1',
  plus: 'M12 5v14M5 12h14',
  arrow: 'M5 12h14M13 6l6 6-6 6',
  clock: 'M12 3a9 9 0 100 18 9 9 0 000-18zM12 7v5l3 2',
  domain: 'M12 3l8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9',
  search: 'M11 4a7 7 0 100 14 7 7 0 000-14zM16 16l5 5',
  save: 'M5 4h11l3 3v13H5zM8 4v5h7V4M8 20v-6h8v6',
  database: 'M12 3c4.4 0 7 1.3 7 3s-2.6 3-7 3-7-1.3-7-3 2.6-3 7-3zM5 6v12c0 1.7 2.6 3 7 3s7-1.3 7-3V6M5 12c0 1.7 2.6 3 7 3s7-1.3 7-3',
  down: 'M12 4v11M7 11l5 5 5-5M5 20h14',
  flag: 'M6 21V4h12l-3 4 3 4H6',
}
export const Icon = ({ name, size = 20 }) => (
  <svg className="icon" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={P[name]} /></svg>)

export function Ring({ value, size = 34, children }) {
  const r = 15, c = 2 * Math.PI * r
  return <span className="ring" style={{ width: size, height: size }}>
    <svg viewBox="0 0 36 36" aria-hidden="true"><circle cx="18" cy="18" r={r} />
      {value > 0 && <circle className="on" cx="18" cy="18" r={r} strokeDasharray={`${c * value} ${c}`} transform="rotate(-90 18 18)" />}</svg>
    <span>{children}</span></span>
}
