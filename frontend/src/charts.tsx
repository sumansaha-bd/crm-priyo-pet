import { useEffect, useRef, useState } from 'react'
import { day, money, useApp } from './lib'

function useWidth() {
  const ref = useRef<HTMLDivElement>(null), [w, set] = useState(600)
  useEffect(() => { const o = new ResizeObserver(e => set(Math.max(260, e[0].contentRect.width))); o.observe(ref.current!); return () => o.disconnect() }, [])
  return [ref, w] as const
}
function ticks(max: number, n = 4) {
  const raw = (max || 1) / n, p = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map(x => x * p).find(x => x >= raw)!
  return Array.from({ length: Math.ceil((max || 1) / step) + 1 }, (_, i) => i * step)
}
const short = (x: number) => x >= 1e5 ? `${+(x / 1e5).toFixed(1)}L` : x >= 1000 ? `${+(x / 1000).toFixed(1)}k` : String(+x.toFixed(2))
const Tip = ({ x, w, children }: any) => <div className="pointer-events-none absolute top-0 z-10 rounded-lg border border-line bg-white px-3 py-2 text-sm shadow-md" style={x > w / 2 ? { right: w - x + 12 } : { left: x + 12 }}>{children}</div>
const Key = ({ c, children }: any) => <span className="inline-flex items-center gap-1.5"><i className={`inline-block size-2.5 rounded-sm ${c}`} />{children}</span>

/** Income per day, services stacked under products. Net returns can push a day below zero; those draw as zero and the tooltip has the figure. */
export function TrendChart({ rows }: { rows: { day: string; services: number; goods: number }[] }) {
  const { t } = useApp()
  const [ref, w] = useWidth(), [h, setH] = useState<number | null>(null), [table, setTable] = useState(false)
  const H = 220, l = 44, b = 24, tp = 8, tk = ticks(Math.max(...rows.map(r => Math.max(0, r.services) + Math.max(0, r.goods)))), top = tk[tk.length - 1]
  const y = (v: number) => tp + (H - b - tp) * (1 - v / top), step = (w - l) / rows.length, bw = Math.min(16, step - 3)
  const S = t('Services', 'সেবা'), G = t('Products', 'পণ্য')
  const bar = (x: number, y0: number, y1: number, round: boolean, cls: string) => { const r = round ? Math.min(4, y0 - y1, bw / 2) : 0; return y0 - y1 > .5 && <path className={cls} d={`M${x} ${y0}V${y1 + r}q0 ${-r} ${r} ${-r}h${bw - 2 * r}q${r} 0 ${r} ${r}V${y0}z`} /> }
  return <div><div className="mb-2 flex flex-wrap items-center gap-4 text-sm"><Key c="bg-s1">{S}</Key><Key c="bg-s2">{G}</Key><button className="ml-auto font-semibold text-brand underline" onClick={() => setTable(!table)}>{table ? t('Show chart', 'চার্ট দেখুন') : t('Show table', 'টেবিল দেখুন')}</button></div>
    <div ref={ref} className="relative">{table ? <div className="max-h-56 overflow-y-auto"><table className="t"><thead><tr><th>{t('Date', 'তারিখ')}</th><th className="n">{S}</th><th className="n">{G}</th></tr></thead><tbody>{rows.map(r => <tr key={r.day}><td>{day(r.day)}</td><td className="n">{money(r.services)}</td><td className="n">{money(r.goods)}</td></tr>)}</tbody></table></div> : <>
      <svg width={w} height={H} role="img" aria-label={t('Income over the last 30 days', 'গত ৩০ দিনের আয়')} onMouseLeave={() => setH(null)}>
        {tk.map(v => <g key={v}><line x1={l} x2={w} y1={y(v)} y2={y(v)} className={v ? 'stroke-line' : 'stroke-mute'} /><text x={l - 6} y={y(v) + 4} textAnchor="end" className="fill-mute text-[11px]">{short(v)}</text></g>)}
        {rows.map((r, i) => { const x = l + i * step + (step - bw) / 2, s = Math.max(0, r.services), g = Math.max(0, r.goods), gap = s && g ? 2 : 0; return <g key={r.day} opacity={h === null || h === i ? 1 : .45}>{bar(x, y(0), y(s), !g, 'fill-s1')}{bar(x, y(s) - gap, y(s + g), true, 'fill-s2')}
          {(rows.length - 1 - i) % 7 === 0 && <text x={x + bw / 2} y={H - 6} textAnchor={i === rows.length - 1 ? 'end' : 'middle'} className="fill-mute text-[11px]">{day(r.day).slice(0, 6)}</text>}
          <rect x={l + i * step} width={step} y={0} height={H - b} fill="transparent" onMouseEnter={() => setH(i)} onClick={() => setH(i)} /></g> })}
      </svg>
      {h !== null && <Tip x={l + (h + .5) * step} w={w}><b>{day(rows[h].day)}</b><div><Key c="bg-s1">{S} {money(rows[h].services)}</Key></div><div><Key c="bg-s2">{G} {money(rows[h].goods)}</Key></div></Tip>}</>}
    </div></div>
}

export function WeightChart({ rows }: { rows: { visit_at: string; weight_kg: number }[] }) {
  const { t } = useApp()
  const [ref, w] = useWidth(), [h, setH] = useState<number | null>(null)
  const H = 190, l = 40, r = 62, b = 24, tp = 14, n = rows.length
  const tk = ticks(Math.max(...rows.map(x => x.weight_kg)) * 1.05), top = tk[tk.length - 1]
  const T = rows.map(x => +new Date(x.visit_at)), span = T[n - 1] - T[0]
  const x = (i: number) => l + 8 + (w - l - r - 8) * (span ? (T[i] - T[0]) / span : .5), y = (v: number) => tp + (H - b - tp) * (1 - v / top)
  const near = (e: any) => { const px = e.clientX - e.currentTarget.getBoundingClientRect().left; let k = 0; rows.forEach((_, i) => { if (Math.abs(x(i) - px) < Math.abs(x(k) - px)) k = i }); setH(k) }
  return <div ref={ref} className="relative"><svg width={w} height={H} role="img" aria-label={t('Weight history', 'ওজনের ইতিহাস')} onMouseMove={near} onClick={near} onMouseLeave={() => setH(null)}>
    {tk.map(v => <g key={v}><line x1={l} x2={w - r + 8} y1={y(v)} y2={y(v)} className={v ? 'stroke-line' : 'stroke-mute'} /><text x={l - 6} y={y(v) + 4} textAnchor="end" className="fill-mute text-[11px]">{short(v)}</text></g>)}
    {h !== null && <line x1={x(h)} x2={x(h)} y1={tp} y2={H - b} className="stroke-mute" />}
    <polyline fill="none" className="stroke-s1" strokeWidth={2} strokeLinejoin="round" points={rows.map((v, i) => `${x(i)},${y(v.weight_kg)}`).join(' ')} />
    {rows.map((v, i) => <circle key={i} cx={x(i)} cy={y(v.weight_kg)} r={h === i ? 6 : 4} className="fill-s1 stroke-white" strokeWidth={2} />)}
    <text x={x(n - 1) + 9} y={y(rows[n - 1].weight_kg) + 4} className="fill-ink text-[12px] font-semibold">{+rows[n - 1].weight_kg} kg</text>
    <text x={x(0)} y={H - 6} textAnchor={n > 1 ? 'start' : 'middle'} className="fill-mute text-[11px]">{day(rows[0].visit_at)}</text>{n > 1 && <text x={x(n - 1)} y={H - 6} textAnchor="end" className="fill-mute text-[11px]">{day(rows[n - 1].visit_at)}</text>}
  </svg>{h !== null && <Tip x={x(h)} w={w}><b>{+rows[h].weight_kg} kg</b><div className="text-mute">{day(rows[h].visit_at)}</div></Tip>}</div>
}
