import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { ChevronLeft, ChevronRight, Megaphone, Plus } from 'lucide-react'
import { addDays, api, day, isoDay, time, useAction, useApi, useApp, useLabel } from '../lib'
import { Badge, Btn, Check, ClientLookup, Field, Input, Loading, Modal, Page, PetAlert, Select, useForm } from '../ui'

const next: Record<string, string[]> = { scheduled: ['arrived', 'no_show', 'cancelled'], arrived: ['in_progress', 'no_show', 'cancelled'], in_progress: ['completed', 'cancelled'], no_show: ['arrived'] }
const box: Record<string, string> = { scheduled: 'bg-tint border-brand', arrived: 'bg-warn-tint border-warn', in_progress: 'bg-[#e4eefb] border-s1', completed: 'bg-ok-tint border-ok' }
const mins = (s: string) => { const [h, m] = s.split(':').map(Number); return h * 60 + m }
const hhmm = (m: number) => `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`

function Book({ init, doctors, onClose, done }: any) {
  const { t, clinic } = useApp(), l = useLabel(), { busy, run } = useAction()
  const [pet, setPet] = useState<any>(init.pet || null), [client, setClient] = useState<any>(null)
  const f = useForm({ doctor_id: String(init.doctor || doctors[0]?.id || ''), date: init.date, time: init.time || clinic.open_time, minutes: String(init.minutes || clinic.slot_minutes), type: init.type || 'consultation', note: init.note || '' })
  return <Modal title={init.id ? t('Reschedule', 'সময় বদলান') : t('Book appointment', 'অ্যাপয়েন্টমেন্ট বুক')} onClose={onClose}><form className="space-y-3" onSubmit={async e => { e.preventDefault(); if (await run(() => api(init.id ? `/appointments/${init.id}` : '/appointments', init.id ? 'PUT' : 'POST', { pet_id: pet.id, doctor_id: +f.v.doctor_id, starts_at: `${f.v.date}T${f.v.time}:00+06:00`, minutes: +f.v.minutes, type: f.v.type, note: f.v.note }), t('Booked', 'বুক হয়েছে'))) done(f.v.date) }}>
    {pet ? <div className="flex items-center justify-between rounded-lg bg-tint px-3 py-2"><b>{pet.name}</b>{!init.id && <Btn small onClick={() => { setPet(null); setClient(null) }}>{t('Change', 'বদলান')}</Btn>}</div>
      : client ? <Field label={client.name}><Select value="" onChange={e => setPet(client.pets.find((p: any) => p.id === +e.target.value))} opts={[['', t('Choose pet', 'পেট বেছে নিন')], ...client.pets.map((p: any) => [p.id, `${p.name} (${l(p.species)})`] as [number, string])]} /></Field>
        : <Field label={t('Client or pet', 'ক্লায়েন্ট বা পেট')}><ClientLookup autoFocus onPick={c => { setClient(c); if (c.pets.length === 1) setPet(c.pets[0]) }} /></Field>}
    <Field label={t('Doctor', 'ডাক্তার')}><Select {...f.bind('doctor_id')} opts={doctors.map((d: any) => [d.id, d.name])} /></Field>
    <div className="grid grid-cols-3 gap-3"><Field label={t('Date', 'তারিখ')}><Input type="date" required {...f.bind('date')} /></Field><Field label={t('Time', 'সময়')}><Input type="time" required {...f.bind('time')} /></Field><Field label={t('Minutes', 'মিনিট')}><Input type="number" min={5} max={480} step={5} required {...f.bind('minutes')} /></Field></div>
    <Field label={t('Type', 'ধরন')}><Select {...f.bind('type')} opts={['consultation', 'vaccination', 'deworming', 'checkup', 'surgery', 'followup', 'emergency']} /></Field><Field label={t('Note', 'নোট')}><Input {...f.bind('note')} /></Field>
    <Btn kind="primary" type="submit" disabled={busy || !pet}>{init.id ? t('Save', 'সেভ করুন') : t('Book', 'বুক করুন')}</Btn></form></Modal>
}
function Detail({ a, onClose, done, edit }: any) {
  const { t, can } = useApp(), l = useLabel(), nav = useNavigate(), { busy, run } = useAction()
  const set = async (s: string) => { if (await run(() => api(`/appointments/${a.id}/status`, 'POST', { status: s }))) done() }
  return <Modal title={`${a.pet_name}, ${time(a.starts_at)}`} onClose={onClose}><div className="space-y-3"><PetAlert pet={a} /><p><Badge v={a.status} /> {l(a.type)} · {t('Dr.', 'ডা.')} {a.doctor_name}</p><p><Link className="font-semibold text-brand underline" to={`/clients/${a.client_id}`}>{a.client_name}</Link> · {a.phone} · <Link className="font-semibold text-brand underline" to={`/pets/${a.pet_id}`}>{a.pet_name}</Link></p>{a.note && <p>{a.note}</p>}
    <div className="flex flex-wrap gap-2">{can('clinical.write') && ['scheduled', 'arrived', 'in_progress'].includes(a.status) && <Btn kind="primary" disabled={busy} onClick={() => run(async () => nav(`/visits/${(await api('/visits', 'POST', { appointment_id: a.id })).id}`))}>{a.visit_id ? t('Open visit', 'ভিজিট খুলুন') : t('Start visit', 'ভিজিট শুরু')}</Btn>}{a.visit_id && !(can('clinical.write') && a.status === 'in_progress') && <Btn onClick={() => nav(`/visits/${a.visit_id}`)}>{t('View visit', 'ভিজিট দেখুন')}</Btn>}
      {can('invoice.write') && a.visit_id && <Btn kind="primary" onClick={() => nav(`/invoices/new?visit=${a.visit_id}`)}>{t('Make invoice', 'ইনভয়েস করুন')}</Btn>}
      {(next[a.status] || []).map(s => <Btn key={s} disabled={busy} kind={s === 'cancelled' || s === 'no_show' ? 'danger' : 'plain'} onClick={() => set(s)}>{l(s)}</Btn>)}{can('appointment.write') && ['scheduled', 'arrived'].includes(a.status) && <Btn onClick={edit}>{t('Reschedule', 'সময় বদলান')}</Btn>}</div></div></Modal>
}
function Broadcast({ date, doctors, onClose, done }: any) {
  const { t } = useApp(), { busy, run } = useAction(), f = useForm({ doctor_id: String(doctors[0]?.id || ''), day: date, cancel: false })
  const [r, setR] = useState<any>(null)
  const why: any = { no_consent: t('no consent', 'সম্মতি নেই'), already_sent: t('already sent', 'আগেই পাঠানো হয়েছে'), no_address: t('no address', 'ঠিকানা নেই') }
  return <Modal title={t('Doctor away: message clients', 'ডাক্তার অনুপস্থিত: ক্লায়েন্টদের জানান')} onClose={onClose}>{r ? <div className="space-y-3"><p className="font-semibold">{t(`${r.queued} of ${r.appointments} clients are being messaged.`, `${r.appointments} জনের মধ্যে ${r.queued} জনকে মেসেজ পাঠানো হচ্ছে।`)}</p>{r.skipped.length > 0 && <><p>{t('Please phone these clients:', 'এদের ফোনে জানান:')}</p><ul className="list-disc pl-5">{r.skipped.map((s: any, i: number) => <li key={i}>{s.client}, {s.phone} ({why[s.reason]})</li>)}</ul></>}<Btn onClick={done}>{t('Done', 'ঠিক আছে')}</Btn></div>
    : <form className="space-y-3" onSubmit={e => { e.preventDefault(); run(async () => setR(await api('/appointments/broadcast', 'POST', { ...f.v, doctor_id: +f.v.doctor_id }))) }}><p>{t('Everyone still waiting for this doctor that day gets a message to choose a new time.', 'ওই দিন এই ডাক্তারের সব অপেক্ষমাণ ক্লায়েন্ট নতুন সময় ঠিক করার মেসেজ পাবেন।')}</p><Field label={t('Doctor', 'ডাক্তার')}><Select {...f.bind('doctor_id')} opts={doctors.map((d: any) => [d.id, d.name])} /></Field><Field label={t('Date', 'তারিখ')}><Input type="date" required {...f.bind('day')} /></Field><Check label={t('Also cancel these appointments', 'অ্যাপয়েন্টমেন্টগুলো বাতিলও করুন')} {...f.check('cancel')} /><Btn kind="primary" type="submit" disabled={busy}>{t('Send to all', 'সবাইকে পাঠান')}</Btn></form>}</Modal>
}

export default function Calendar() {
  const { t, can, clinic, user } = useApp(), [sp, setSp] = useSearchParams()
  const [date, setDate] = useState(isoDay()), [doc, setDoc] = useState(user!.role === 'doctor' ? String(user!.id) : ''), [m, setM] = useState<any>(null)
  const { data: doctors } = useApi<any[]>('/doctors')
  const start = doc ? addDays(date, -((new Date(date + 'T12:00:00Z').getUTCDay() + 1) % 7)) : date // the week starts on Saturday
  const { data, error, reload } = useApi<any[]>(`/appointments?start=${start}&end=${doc ? addDays(start, 6) : start}${doc ? `&doctor_id=${doc}` : ''}`)
  const petId = sp.get('pet')
  useEffect(() => { if (petId && clinic) api(`/pets/${petId}`).then(p => setM({ k: 'book', pet: p })).catch(() => { }).finally(() => setSp({}, { replace: true })) }, [petId, clinic])
  if (!doctors || !clinic) return <Loading />
  const cols = doc ? Array.from({ length: 7 }, (_, i) => ({ key: addDays(start, i), date: addDays(start, i), doctor: +doc, label: new Date(addDays(start, i) + 'T12:00:00Z').toLocaleDateString(t('en-GB', 'bn-BD'), { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' }) })) : doctors.map(d => ({ key: String(d.id), date, doctor: d.id, label: `${t('Dr.', 'ডা.')} ${d.name}` }))
  const live = (data || []).filter(a => !['cancelled', 'no_show'].includes(a.status)), gone = (data || []).filter(a => ['cancelled', 'no_show'].includes(a.status))
  const slot = +clinic.slot_minutes, open = Math.min(mins(clinic.open_time), ...live.map(a => mins(time(a.starts_at)))), close = Math.max(mins(clinic.close_time), ...live.map(a => mins(time(a.starts_at)) + slot))
  const s0 = Math.floor(open / slot) * slot, slots = Array.from({ length: Math.ceil((close - s0) / slot) }, (_, i) => s0 + i * slot), RH = 44
  const done = (d?: string) => { setM(null); if (typeof d === 'string') setDate(d); reload() }
  return <Page title={t('Appointments', 'অ্যাপয়েন্টমেন্ট')} actions={<>{can('message.send') && <Btn onClick={() => setM({ k: 'cast' })}><Megaphone size={16} />{t('Doctor away', 'ডাক্তার অনুপস্থিত')}</Btn>}{can('appointment.write') && <Btn kind="primary" onClick={() => setM({ k: 'book' })}><Plus size={18} />{t('Book', 'বুকিং')}</Btn>}</>}>
    <div className="flex flex-wrap items-center gap-2"><Btn aria-label={t('Previous', 'আগের')} onClick={() => setDate(addDays(date, doc ? -7 : -1))}><ChevronLeft size={18} /></Btn><Input type="date" aria-label={t('Date', 'তারিখ')} className="!w-auto" value={date} onChange={e => e.target.value && setDate(e.target.value)} /><Btn aria-label={t('Next', 'পরের')} onClick={() => setDate(addDays(date, doc ? 7 : 1))}><ChevronRight size={18} /></Btn><Btn onClick={() => setDate(isoDay())}>{t('Today', 'আজ')}</Btn>
      <Select aria-label={t('Doctor', 'ডাক্তার')} className="!w-auto" value={doc} onChange={e => setDoc(e.target.value)} opts={[['', t('All doctors, one day', 'সব ডাক্তার, এক দিন')], ...doctors.map(d => [d.id, `${d.name}: ${t('week', 'সপ্তাহ')}`] as [number, string])]} /></div>
    {error ? <Loading error={error} retry={reload} /> : <div className="overflow-auto rounded-xl border border-line bg-white" style={{ maxHeight: '72dvh' }}><div className="grid" style={{ gridTemplateColumns: `64px repeat(${cols.length}, minmax(${doc ? 120 : 200}px, 1fr))` }}>
      <div className="sticky top-0 left-0 z-10 border-b border-line bg-white" />{cols.map(c => <div key={c.key} className={`sticky top-0 z-[5] border-b border-l border-line bg-white px-2 py-2 text-center font-semibold ${doc && c.date === isoDay() ? 'text-brand underline' : ''}`}>{c.label}</div>)}
      <div className="sticky left-0 z-[4] bg-white">{slots.map(s => <div key={s} style={{ height: RH }} className="pr-2 pt-0.5 text-right text-sm text-mute">{hhmm(s)}</div>)}</div>
      {cols.map(c => <div key={c.key} className="relative border-l border-line">{slots.map(s => <button key={s} disabled={!can('appointment.write')} aria-label={`${c.label} ${hhmm(s)}`} onClick={() => setM({ k: 'book', doctor: c.doctor, time: hhmm(s), date: c.date })} style={{ height: RH }} className="block w-full border-b border-line/60 enabled:hover:bg-tint/60" />)}
        {live.filter(a => a.doctor_id === c.doctor && isoDay(a.starts_at) === c.date).map(a => { const h = (+new Date(a.ends_at) - +new Date(a.starts_at)) / 6e4 / slot * RH; return <button key={a.id} onClick={() => setM({ k: 'view', a })} className={`absolute inset-x-1 overflow-hidden rounded-md border-l-4 px-2 text-left text-sm leading-tight ${box[a.status]}`} style={{ top: (mins(time(a.starts_at)) - s0) / slot * RH + 1, height: h - 3 }}><b>{(a.allergies || a.is_aggressive) && '⚠ '}{a.pet_name}</b> {time(a.starts_at)}<div className="truncate">{a.client_name}</div></button> })}</div>)}
    </div></div>}
    {gone.length > 0 && <p className="text-sm text-mute">{t('Cancelled or no show', 'বাতিল বা আসেনি')}: {gone.map((a, i) => <span key={a.id}>{i > 0 && ', '}<button className="underline" onClick={() => setM({ k: 'view', a })}>{a.pet_name} {doc && day(a.starts_at)} {time(a.starts_at)}</button></span>)}</p>}
    {m?.k === 'book' && <Book init={{ date, doctor: doc, ...m }} doctors={doctors} onClose={() => setM(null)} done={done} />}{m?.k === 'view' && <Detail a={m.a} onClose={() => setM(null)} done={done} edit={() => { const a = m.a; setM({ k: 'book', id: a.id, pet: { id: a.pet_id, name: a.pet_name }, doctor: a.doctor_id, date: isoDay(a.starts_at), time: time(a.starts_at), minutes: (+new Date(a.ends_at) - +new Date(a.starts_at)) / 6e4, type: a.type, note: a.note }) }} />}{m?.k === 'cast' && <Broadcast date={date} doctors={doctors} onClose={() => setM(null)} done={() => done()} />}</Page>
}
