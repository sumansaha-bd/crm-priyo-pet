import { AlertTriangle, X } from 'lucide-react'
import { useEffect, useRef, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from 'react'
import { api, ApiError, useApi, useApp, useDebounced, useLabel, qty, money } from './lib'

const kinds = { primary: 'bg-brand text-white hover:bg-brand-dark', plain: 'bg-white border border-[#a9b7b2] hover:bg-tint', danger: 'bg-white border border-danger text-danger hover:bg-danger-tint', ghost: 'text-brand hover:bg-tint' }
export function Btn({ kind = 'plain', small, className = '', ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { kind?: keyof typeof kinds; small?: boolean }) {
  return <button type="button" {...p} className={`inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg font-semibold whitespace-nowrap disabled:opacity-50 ${small ? 'min-h-8 px-2.5 text-sm' : 'min-h-10 px-4'} ${kinds[kind]} ${className}`} />
}
export function Field({ label, children, hint, bad, className = '' }: { label: string; children: ReactNode; hint?: ReactNode; bad?: boolean; className?: string }) {
  return <div className={className}><label className="block"><span className="mb-0.5 block text-sm font-semibold">{label}</span>{children}</label>{hint && <div className={`text-sm ${bad ? 'text-danger' : 'text-mute'}`}>{hint}</div>}</div>
}
export const Input = ({ className = '', ...p }: InputHTMLAttributes<HTMLInputElement>) => <input {...p} className={`input ${className}`} />
export const Area = (p: any) => <textarea rows={2} {...p} className="input" />
export function Select({ opts, className = '', ...p }: SelectHTMLAttributes<HTMLSelectElement> & { opts: (string | [string | number, string])[] }) {
  const l = useLabel()
  return <select {...p} className={`input ${className}`}>{opts.map(o => Array.isArray(o) ? <option key={o[0]} value={o[0]}>{o[1]}</option> : <option key={o} value={o}>{l(o)}</option>)}</select>
}
export const Check = ({ label, ...p }: InputHTMLAttributes<HTMLInputElement> & { label: ReactNode }) => <label className="flex min-h-10 items-center gap-2"><input type="checkbox" {...p} className="size-5 shrink-0 accent-brand" /><span>{label}</span></label>

export function Card({ title, actions, children, className = '', pad = true }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; pad?: boolean }) {
  return <section className={`min-w-0 rounded-xl border border-line bg-white ${className}`}>
    {(title || actions) && <header className="flex flex-wrap items-center justify-between gap-2 px-4 pt-3 pb-1"><h2 className="text-base font-bold">{title}</h2><div className="flex flex-wrap gap-2">{actions}</div></header>}
    <div className={pad ? 'px-4 pt-2 pb-4' : 'overflow-x-auto pb-1'}>{children}</div></section>
}
export function Page({ title, sub, actions, children }: { title: ReactNode; sub?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  return <><div className="mb-4 flex flex-wrap items-end justify-between gap-3"><div><h1 className="text-2xl leading-snug font-bold">{title}</h1>{sub && <div className="text-mute">{sub}</div>}</div><div className="flex flex-wrap gap-2">{actions}</div></div><div className="space-y-4">{children}</div></>
}
const tones: Record<string, string> = { ok: 'bg-ok-tint text-ok', warn: 'bg-warn-tint text-warn', bad: 'bg-danger-tint text-danger', info: 'bg-tint text-brand', mute: 'bg-paper text-mute' }
const tone: Record<string, string> = { completed: 'ok', paid: 'ok', sent: 'ok', delivered: 'ok', read: 'ok', arrived: 'warn', partial: 'warn', in_progress: 'info', unpaid: 'bad', review: 'bad', declined: 'bad', pending: 'warn', confirmed: 'ok', checked_in: 'info', reserved: 'warn', failed: 'bad', blocked: 'bad', scheduled: 'mute' }
export function Badge({ v, tone: tn, children }: { v?: string; tone?: string; children?: ReactNode }) {
  const l = useLabel()
  return <span className={`inline-block rounded-md px-2 py-0.5 text-[13px] font-semibold whitespace-nowrap ${tones[tn || tone[v || ''] || 'mute']}`}>{children ?? l(v || '')}</span>
}
export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  const { t } = useApp()
  useEffect(() => { ref.current?.showModal() }, [])
  return <dialog ref={ref} onCancel={e => { e.preventDefault(); onClose() }} className={`m-auto max-h-[92dvh] w-[min(96vw,var(--w))] overflow-y-auto rounded-xl bg-white p-0 text-ink backdrop:bg-ink/50`} style={{ '--w': wide ? '860px' : '520px' } as any}>
    <header className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-white px-5 py-3"><h2 className="text-lg font-bold">{title}</h2><button onClick={onClose} aria-label={t('Close', 'বন্ধ')} className="rounded-lg p-2 hover:bg-tint"><X size={20} /></button></header>
    <div className="p-5">{children}</div></dialog>
}
export const Empty = ({ children }: { children: ReactNode }) => <p className="px-4 py-6 text-center text-mute">{children}</p>
export function Loading({ error, retry }: { error?: ApiError | null; retry?: () => void }) {
  const { t, lang } = useApp()
  return error ? <div role="alert" className="rounded-xl border border-danger bg-danger-tint p-5 text-danger"><p className="mb-2 font-semibold">{error.detail?.[lang] || error.message}</p>{retry && <Btn small onClick={retry}>{t('Try again', 'আবার চেষ্টা')}</Btn>}</div> : <p className="p-6 text-mute">{t('Loading…', 'লোড হচ্ছে…')}</p>
}
export function PetAlert({ pet }: { pet: any }) {
  const { t } = useApp()
  if (!pet.allergies && !pet.is_aggressive && !pet.behavior_alert) return null
  return <div role="alert" className="flex gap-3 rounded-xl bg-danger px-4 py-3 text-white"><AlertTriangle className="mt-0.5 shrink-0" /><div className="font-semibold">
    {pet.allergies && <p>{t('Allergy', 'অ্যালার্জি')}: {pet.allergies}</p>}
    {(pet.is_aggressive || pet.behavior_alert) && <p>{pet.is_aggressive ? t('Aggressive animal. ', 'আক্রমণাত্মক প্রাণী। ') : ''}{pet.behavior_alert}</p>}</div></div>
}
export function Avatar({ url, name, size = 44 }: { url?: string | null; name: string; size?: number }) {
  return url ? <img src={url} alt={name} style={{ width: size, height: size }} className="shrink-0 rounded-lg object-cover" /> : <span aria-hidden style={{ width: size, height: size, fontSize: size * .42 }} className="grid shrink-0 place-items-center rounded-lg bg-tint font-bold text-brand">{[...name][0]}</span>
}
/** Type-ahead list used for clients and products. */
export function Lookup({ path, onPick, render, placeholder, autoFocus, id, min = 2 }: { path: (q: string) => string; onPick: (x: any) => void; render: (x: any) => ReactNode; placeholder: string; autoFocus?: boolean; id?: string; min?: number }) {
  const { t } = useApp()
  const [q, setQ] = useState(''), [open, setOpen] = useState(false), [i, setI] = useState(0)
  const d = useDebounced(q.trim(), 180)
  const { data } = useApi<any[]>(d.length >= min ? path(encodeURIComponent(d)) : null)
  useEffect(() => setI(0), [data])
  const pick = (x: any) => { onPick(x); setQ(''); setOpen(false) }
  return <div className="relative" onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false) }}>
    <input id={id} role="combobox" aria-expanded={open} aria-label={placeholder} autoFocus={autoFocus} className="input" value={q} placeholder={placeholder} onFocus={() => setOpen(true)} onChange={e => { setQ(e.target.value); setOpen(true) }}
      onKeyDown={e => {
        if (e.key === 'Escape') setOpen(false)
        if (!data?.length) return
        if (e.key === 'ArrowDown') { e.preventDefault(); setI(Math.min(i + 1, data.length - 1)) }
        if (e.key === 'ArrowUp') { e.preventDefault(); setI(Math.max(i - 1, 0)) }
        if (e.key === 'Enter' && d === q.trim()) { e.preventDefault(); pick(data[i]) }
      }} />
    {open && d.length >= min && data && <ul role="listbox" className="absolute z-30 mt-1 max-h-80 w-full min-w-64 overflow-y-auto rounded-lg border border-line bg-white py-1 shadow-lg">
      {data.map((x, n) => <li key={x.id} role="option" aria-selected={n === i} tabIndex={-1} onMouseEnter={() => setI(n)} onClick={() => pick(x)} className={`cursor-pointer px-3 py-2 ${n === i ? 'bg-tint' : ''}`}>{render(x)}</li>)}
      {!data.length && <li className="px-3 py-2 text-mute">{t('Nothing found', 'কিছু পাওয়া যায়নি')}</li>}</ul>}
  </div>
}
export function ClientLookup({ onPick, ...p }: { onPick: (c: any) => void; autoFocus?: boolean; id?: string }) {
  const { t } = useApp()
  return <Lookup {...p} path={q => `/search?q=${q}`} onPick={onPick} placeholder={t('Name, phone or pet name', 'নাম, ফোন বা পেটের নাম')} render={c => <><b>{c.name}</b> <span className="text-mute">{c.phone}</span><div className="text-sm text-mute">{c.pets.map((p: any) => p.name).join(', ')}</div></>} />
}
export function ProductLookup({ onPick, type = '', placeholder }: { onPick: (p: any) => void; type?: string; placeholder?: string }) {
  const { t } = useApp()
  return <Lookup path={q => `/products?q=${q}&type=${type}`} onPick={onPick} placeholder={placeholder || t('Brand, generic or barcode', 'ব্র্যান্ড, জেনেরিক বা বারকোড')} render={p => <div className="flex justify-between gap-3"><div><b>{p.name}</b><div className="text-sm text-mute">{p.generic_name}</div></div><div className="text-right text-sm">{money(p.sale_price)}{p.type !== 'service' && <div className={p.stock > 0 ? 'text-mute' : 'font-semibold text-danger'}>{t('Stock', 'স্টক')} {qty(p.stock)}</div>}</div></div>} />
}
/** Small form helper: state object plus bound props per field. */
export function useForm<T extends Record<string, any>>(init: T) {
  const [v, set] = useState<T>(init)
  return { v, set, up: (d: Partial<T>) => set(o => ({ ...o, ...d })), bind: (k: keyof T & string) => ({ name: k, value: v[k] ?? '', onChange: (e: any) => { const x = e.target.value; set(o => ({ ...o, [k]: x })) } }), check: (k: keyof T & string) => ({ name: k, checked: !!v[k], onChange: (e: any) => { const x = e.target.checked; set(o => ({ ...o, [k]: x })) } }) }
}
const send = (path: string, file: Blob, name: string, extra: Record<string, string>) => { const f = new FormData(); f.append('file', file, name); Object.entries(extra).forEach(([k, x]) => f.append(k, x)); return api(path, 'POST', f) }
/** Hosts limit the request size (Vercel: 4.5 MB), so a photo that is refused as too large is made smaller and sent again. */
export const upload = async (path: string, file: File, extra: Record<string, string> = {}) => {
  try { return await send(path, file, file.name, extra) } catch (e: any) {
    if (e.status !== 413 || !file.type.startsWith('image/')) throw e
    const img = await createImageBitmap(file), k = Math.min(1, 2400 / Math.max(img.width, img.height)), c = document.createElement('canvas')
    c.width = Math.round(img.width * k); c.height = Math.round(img.height * k); c.getContext('2d')!.drawImage(img, 0, 0, c.width, c.height)
    const small = await new Promise<Blob | null>(r => c.toBlob(r, 'image/jpeg', .85))
    if (!small) throw e
    return send(path, small, file.name.replace(/\.\w+$/, '') + '.jpg', extra)
  }
}
export const openPdf = (path: string) => window.open('/api' + path, '_blank', 'noopener')
export function Tabs({ tabs, value, onChange }: { tabs: [string, string][]; value: string; onChange: (v: string) => void }) {
  return <div role="tablist" className="flex gap-1 overflow-x-auto border-b border-line">{tabs.map(([k, l]) => <button key={k} role="tab" aria-selected={k === value} onClick={() => onChange(k)} className={`-mb-px border-b-[3px] px-3 py-2 font-semibold whitespace-nowrap ${k === value ? 'border-brand text-brand' : 'border-transparent text-mute hover:text-ink'}`}>{l}</button>)}</div>
}
