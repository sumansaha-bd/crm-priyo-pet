import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { CalendarPlus, Camera, Pencil, Plus, Receipt, Stethoscope } from 'lucide-react'
import { WeightChart } from '../charts'
import { api, day, isoDay, money, useAction, useApi, useApp, useDebounced, useLabel } from '../lib'
import { PortalAccess, Rewards } from './loyalty'
import { Area, Avatar, Badge, Btn, Card, Check, Empty, Field, Input, Loading, Modal, openPdf, Page, PetAlert, Select, Tabs, upload, useForm } from '../ui'

const pet0 = { name: '', species: 'dog', breed: '', sex: 'unknown', dob: '', color: '', microchip: '', allergies: '', behavior_alert: '', is_aggressive: false, is_deceased: false }
const only = (o: any, keys: string[]) => Object.fromEntries(keys.map(k => [k, o[k]]))

function PetFields({ f }: { f: any }) {
  const { t } = useApp()
  return <div className="grid gap-3 sm:grid-cols-2">
    <Field label={t('Pet name', 'পেটের নাম')}><Input required {...f.bind('name')} /></Field><Field label={t('Species', 'প্রজাতি')}><Select opts={['dog', 'cat', 'other']} {...f.bind('species')} /></Field>
    <Field label={t('Breed', 'ব্রিড')}><Input {...f.bind('breed')} /></Field><Field label={t('Sex', 'লিঙ্গ')}><Select opts={['unknown', 'male', 'female']} {...f.bind('sex')} /></Field>
    <Field label={t('Date of birth', 'জন্মতারিখ')}><Input type="date" max={isoDay()} {...f.bind('dob')} /></Field><Field label={t('Colour', 'রঙ')}><Input {...f.bind('color')} /></Field>
    <Field label={t('Microchip no.', 'মাইক্রোচিপ নং')}><Input {...f.bind('microchip')} /></Field><Field label={t('Medicine allergy', 'ওষুধে অ্যালার্জি')}><Input {...f.bind('allergies')} /></Field>
    <Field className="sm:col-span-2" label={t('Behaviour warning', 'আচরণগত সতর্কতা')}><Input {...f.bind('behavior_alert')} /></Field>
    <Check label={t('Aggressive animal', 'আক্রমণাত্মক প্রাণী')} {...f.check('is_aggressive')} /></div>
}
function ClientFields({ f, exclude = 0 }: { f: any; exclude?: number }) {
  const { t } = useApp()
  const ph = useDebounced(f.v.phone, 300)
  const { data } = useApi(ph.length >= 11 ? `/clients/check-phone?phone=${encodeURIComponent(ph)}&exclude=${exclude}` : null)
  return <div className="grid gap-3 sm:grid-cols-2">
    <Field label={t('Client name', 'ক্লায়েন্টের নাম')}><Input required autoFocus {...f.bind('name')} /></Field>
    <Field label={t('Phone', 'ফোন')} bad hint={data?.duplicate ? <>{t('Already registered', 'আগেই নিবন্ধিত')}: <Link className="font-semibold underline" to={`/clients/${data.duplicate.id}`}>{data.duplicate.name}</Link></> : data && !data.valid ? t('Phone number is not valid', 'ফোন নম্বর সঠিক নয়') : undefined}><Input required inputMode="tel" placeholder="01XXXXXXXXX" {...f.bind('phone')} /></Field>
    <Field label={t('WhatsApp', 'হোয়াটসঅ্যাপ')} hint={f.v.phone && f.v.whatsapp !== f.v.phone && <button type="button" className="font-semibold text-brand underline" onClick={() => f.up({ whatsapp: f.v.phone })}>{t('Same as phone', 'ফোন নম্বরটিই')}</button>}><Input inputMode="tel" {...f.bind('whatsapp')} /></Field>
    <Field label={t('Email', 'ইমেইল')}><Input type="email" {...f.bind('email')} /></Field>
    <Field label={t('Address', 'ঠিকানা')}><Input {...f.bind('address')} /></Field><Field label={t('Note', 'নোট')}><Input {...f.bind('note')} /></Field>
    <div className="sm:col-span-2"><Check label={t('Client agrees to receive messages and reminders', 'ক্লায়েন্ট মেসেজ ও রিমাইন্ডার পেতে সম্মত')} {...f.check('opt_in')} /></div></div>
}

function Register({ onClose }: { onClose: () => void }) {
  const { t, toast, fail } = useApp(), nav = useNavigate(), { busy, run } = useAction()
  const c = useForm({ name: '', phone: '', whatsapp: '', email: '', address: '', note: '', opt_in: false }), p = useForm(pet0)
  const [photo, setPhoto] = useState<File | null>(null)
  return <Modal wide title={t('New client and pet', 'নতুন ক্লায়েন্ট ও পেট')} onClose={onClose}><form className="space-y-4" onSubmit={e => { e.preventDefault(); run(async () => {
    const r = await api('/clients', 'POST', { ...c.v, pets: [p.v] })
    if (photo) await upload(`/pets/${r.pets[0].id}/photos`, photo, { profile: 'true' }).catch(fail) // the client is saved either way
    toast(t('Registered', 'নিবন্ধন হয়েছে')); nav(`/clients/${r.id}`)
  }) }}><ClientFields f={c} /><hr className="border-line" /><PetFields f={p} /><Field label={t('Photo', 'ছবি')}><input type="file" accept="image/jpeg,image/png,image/webp" className="input" onChange={e => setPhoto(e.target.files?.[0] || null)} /></Field>
    <Btn kind="primary" type="submit" disabled={busy}>{t('Register', 'নিবন্ধন করুন')}</Btn></form></Modal>
}

export function Clients() {
  const { t, can } = useApp(), l = useLabel()
  const [q, setQ] = useState(''), [page, setPage] = useState(1), [add, setAdd] = useState(false)
  const d = useDebounced(q.trim())
  const { data, error, reload } = useApi<any>(d.length >= 2 ? `/search?q=${encodeURIComponent(d)}` : `/clients?page=${page}`)
  const rows = Array.isArray(data) ? data : data?.rows
  return <Page title={t('Clients & pets', 'ক্লায়েন্ট ও পেট')} actions={can('client.write') && <Btn kind="primary" onClick={() => setAdd(true)}><Plus size={18} />{t('New client', 'নতুন ক্লায়েন্ট')}</Btn>}>
    <Input value={q} onChange={e => { setQ(e.target.value); setPage(1) }} placeholder={t('Search by name, phone or pet', 'নাম, ফোন বা পেটের নাম দিয়ে খুঁজুন')} aria-label={t('Search', 'খুঁজুন')} className="max-w-md" />
    {!rows ? <Loading error={error} retry={reload} /> : <Card pad={false}>{rows.length ? <table className="t"><thead><tr><th>{t('Client', 'ক্লায়েন্ট')}</th><th>{t('Phone', 'ফোন')}</th><th>{t('Pets', 'পেট')}</th></tr></thead><tbody>{rows.map((c: any) => <tr key={c.id}><td><Link className="font-semibold text-brand hover:underline" to={`/clients/${c.id}`}>{c.name}</Link></td><td>{c.phone}</td><td>{c.pets.map((p: any, i: number) => <span key={p.id}>{i > 0 && ', '}<Link className="text-brand hover:underline" to={`/pets/${p.id}`}>{p.name}</Link> <span className="text-mute">({l(p.species)})</span></span>)}</td></tr>)}</tbody></table> : <Empty>{t('No client found', 'কোনো ক্লায়েন্ট পাওয়া যায়নি')}</Empty>}</Card>}
    {data?.total > 30 && <div className="flex items-center gap-3"><Btn small disabled={page < 2} onClick={() => setPage(page - 1)}>{t('Newer', 'আগের')}</Btn><span>{page} / {Math.ceil(data.total / 30)}</span><Btn small disabled={page * 30 >= data.total} onClick={() => setPage(page + 1)}>{t('Older', 'পরের')}</Btn></div>}
    {add && <Register onClose={() => setAdd(false)} />}</Page>
}

function EditClient({ c, done, onClose }: any) {
  const { t } = useApp(), { busy, run } = useAction(), f = useForm(only(c, ['name', 'phone', 'whatsapp', 'email', 'address', 'note', 'opt_in']))
  return <Modal wide title={t('Edit client', 'ক্লায়েন্ট সম্পাদনা')} onClose={onClose}><form className="space-y-4" onSubmit={async e => { e.preventDefault(); if (await run(() => api(`/clients/${c.id}`, 'PUT', f.v), t('Saved', 'সেভ হয়েছে'))) done() }}><ClientFields f={f} exclude={c.id} /><Btn kind="primary" type="submit" disabled={busy}>{t('Save', 'সেভ করুন')}</Btn></form></Modal>
}
function EditPet({ pet, clientId, done, onClose }: any) {
  const { t } = useApp(), { busy, run } = useAction(), f = useForm<any>(pet ? only(pet, Object.keys(pet0)) : pet0)
  return <Modal wide title={pet ? t('Edit pet', 'পেট সম্পাদনা') : t('Add pet', 'পেট যোগ করুন')} onClose={onClose}><form className="space-y-4" onSubmit={async e => { e.preventDefault(); if (await run(() => pet ? api(`/pets/${pet.id}`, 'PUT', f.v) : api(`/clients/${clientId}/pets`, 'POST', f.v), t('Saved', 'সেভ হয়েছে'))) done() }}><PetFields f={f} />{pet && <Check label={t('Deceased (stops reminders)', 'মারা গেছে (রিমাইন্ডার বন্ধ হবে)')} {...f.check('is_deceased')} />}<Btn kind="primary" type="submit" disabled={busy}>{t('Save', 'সেভ করুন')}</Btn></form></Modal>
}
function SendMessage({ c, done, onClose }: any) {
  const { t } = useApp(), { busy, run } = useAction(), [text, setText] = useState('')
  return <Modal title={t('Send message', 'মেসেজ পাঠান')} onClose={onClose}><form className="space-y-3" onSubmit={async e => { e.preventDefault(); if (await run(() => api('/messages', 'POST', { client_id: c.id, text }), t('Message queued', 'মেসেজ পাঠানো হচ্ছে'))) done() }}><Field label={t('Message', 'মেসেজ')}><Area required maxLength={300} rows={4} value={text} onChange={(e: any) => setText(e.target.value)} /></Field><Btn kind="primary" type="submit" disabled={busy}>{t('Send message', 'মেসেজ পাঠান')}</Btn></form></Modal>
}

export function ClientPage() {
  const { id } = useParams(), { t, can } = useApp(), l = useLabel(), nav = useNavigate()
  const { data: c, error, reload } = useApi(`/clients/${id}`)
  const [m, setM] = useState('')
  if (!c || String(c.id) !== id) return <Loading error={error} retry={reload} />
  const done = () => { setM(''); reload() }
  return <Page title={c.name} sub={[c.phone, c.email, c.address].filter(Boolean).join(' · ')} actions={<>
    {can('message.send') && <Btn onClick={() => setM('msg')} disabled={!c.opt_in} title={c.opt_in ? '' : t('No message consent', 'মেসেজের সম্মতি নেই')}>{t('Send message', 'মেসেজ পাঠান')}</Btn>}{can('client.write') && <Btn onClick={() => setM('edit')}><Pencil size={16} />{t('Edit', 'সম্পাদনা')}</Btn>}{can('invoice.write') && <Btn kind="primary" onClick={() => nav(`/invoices/new?client=${id}`)}><Receipt size={16} />{t('New invoice', 'নতুন ইনভয়েস')}</Btn>}</>}>
    <div className="grid gap-3 sm:grid-cols-3">
      <Card><div className="text-sm font-semibold text-mute">{t('Total due', 'মোট বকেয়া')}</div><div className={`text-2xl font-bold ${c.due > 0 ? 'text-danger' : ''}`}>{money(c.due)}</div></Card>
      <Card><div className="text-sm font-semibold text-mute">{t('Last visit', 'শেষ ভিজিট')}</div>{c.last_visit ? <><Link className="font-bold text-brand hover:underline" to={`/visits/${c.last_visit.id}`}>{day(c.last_visit.visit_at)}</Link><div className="text-sm">{c.last_visit.pet_name}{c.last_visit.diagnosis && `: ${c.last_visit.diagnosis}`}</div></> : <div>{t('None yet', 'এখনো নেই')}</div>}</Card>
      <Card><div className="text-sm font-semibold text-mute">{t('Message consent', 'মেসেজ সম্মতি')}</div><div className={`font-bold ${c.opt_in ? 'text-ok' : 'text-danger'}`}>{c.opt_in ? t('Yes', 'আছে') : t('No', 'নেই')}</div>{c.note && <div className="text-sm text-mute">{c.note}</div>}</Card></div>
    <Card title={t('Pets', 'পেট')} actions={can('pet.write') && <Btn small onClick={() => setM('pet')}><Plus size={16} />{t('Add pet', 'পেট যোগ')}</Btn>}><div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{c.pets.map((p: any) => <Link key={p.id} to={`/pets/${p.id}`} className="flex gap-3 rounded-lg border border-line p-3 hover:border-brand"><Avatar url={p.photo_url} name={p.name} size={56} /><div className="min-w-0"><b>{p.name}</b><div className="text-sm text-mute">{l(p.species)}{p.breed && `, ${p.breed}`}</div>{(p.allergies || p.is_aggressive || p.behavior_alert) && <Badge tone="bad">⚠ {p.allergies ? t('Allergy', 'অ্যালার্জি') : t('Caution', 'সতর্কতা')}</Badge>}</div></Link>)}</div>{!c.pets.length && <Empty>{t('No pets yet', 'এখনো পেট নেই')}</Empty>}</Card>
    <Rewards client={c} />{can('client.write') && <PortalAccess id={c.id} />}
    {can('invoice.read') && <Card title={t('Invoices', 'ইনভয়েস')} pad={false}>{c.invoices.length ? <table className="t"><tbody>{c.invoices.map((i: any) => <tr key={i.id}><td><Link className="font-semibold text-brand hover:underline" to={`/invoices/${i.id}`}>{i.invoice_no}</Link></td><td>{day(i.invoice_date)}</td><td className="n">{money(i.total)}</td><td className="n"><Badge v={i.status} /></td></tr>)}</tbody></table> : <Empty>{t('No invoices', 'কোনো ইনভয়েস নেই')}</Empty>}</Card>}
    <Card title={t('Messages', 'মেসেজ')} pad={false}>{c.messages.length ? <table className="t"><tbody>{c.messages.map((x: any) => <tr key={x.id}><td className="whitespace-nowrap">{day(x.created_at)}</td><td>{l(x.channel)}</td><td className="min-w-60">{x.content}</td><td><Badge v={x.status} /></td></tr>)}</tbody></table> : <Empty>{t('No messages', 'কোনো মেসেজ নেই')}</Empty>}</Card>
    {m === 'edit' && <EditClient c={c} done={done} onClose={() => setM('')} />}{m === 'pet' && <EditPet clientId={id} done={done} onClose={() => setM('')} />}{m === 'msg' && <SendMessage c={c} done={done} onClose={() => setM('')} />}</Page>
}

export function PetPage() {
  const { id } = useParams(), { t, can, user } = useApp(), l = useLabel(), nav = useNavigate(), { busy, run } = useAction()
  const { data: p, error, reload } = useApi(`/pets/${id}`)
  const [tab, setTab] = useState('timeline'), [m, setM] = useState('')
  useEffect(() => setTab('timeline'), [id])
  if (!p || String(p.id) !== id) return <Loading error={error} retry={reload} />
  const weights = p.visits.filter((v: any) => v.weight_kg).reverse()
  const line = [
    ...p.visits.map((v: any) => ({ at: v.visit_at, k: t('Visit', 'ভিজিট'), to: `/visits/${v.id}`, text: v.diagnosis || v.symptoms || t('No diagnosis written', 'ডায়াগনোসিস লেখা হয়নি'), sub: [`${t('Dr.', 'ডা.')} ${v.doctor_name}`, v.weight_kg && `${+v.weight_kg} kg`, v.temperature_f && `${+v.temperature_f}°F`, v.treatment_note].filter(Boolean).join(' · ') })),
    ...p.vaccinations.map((v: any) => ({ at: v.given_on, k: l(v.kind), text: v.name, sub: `${v.batch_no ? `${t('Batch', 'ব্যাচ')} ${v.batch_no} · ` : ''}${t('Next', 'পরের তারিখ')} ${day(v.next_due)}` })),
    ...p.checkups.map((v: any) => ({ at: v.checkup_on, k: l('checkup'), text: v.note || l('checkup'), sub: v.next_checkup && `${t('Next', 'পরের তারিখ')} ${day(v.next_checkup)}` })),
    ...p.prescriptions.filter((r: any) => r.status === 'final').map((r: any) => ({ at: r.rx_date, k: t('Prescription', 'প্রেসক্রিপশন'), to: `/visits/${r.visit_id}`, text: r.medicines, sub: `v${r.version_number}` })),
  ].sort((a, b) => isoDay(b.at).localeCompare(isoDay(a.at)))
  return <div className="space-y-4"><PetAlert pet={p} /><Page title={<span className="flex items-center gap-3"><Avatar url={p.photo_url} name={p.name} size={64} /><span>{p.name}{p.is_deceased && <span className="text-base text-mute"> ({t('deceased', 'মৃত')})</span>}</span></span>}
    sub={<><Link className="font-semibold text-brand hover:underline" to={`/clients/${p.client.id}`}>{p.client.name}</Link> · {p.client.phone} · {[l(p.species), p.breed, p.sex !== 'unknown' && l(p.sex), p.color, p.dob && `${t('born', 'জন্ম')} ${day(p.dob)}`, p.microchip && `#${p.microchip}`].filter(Boolean).join(', ')}</>}
    actions={<>{can('pet.write') && <Btn onClick={() => setM('edit')}><Pencil size={16} />{t('Edit', 'সম্পাদনা')}</Btn>}{can('appointment.write') && <Btn onClick={() => nav(`/calendar?pet=${id}`)}><CalendarPlus size={16} />{t('Book', 'বুকিং')}</Btn>}{can('clinical.write') && user!.role === 'doctor' && <Btn kind="primary" disabled={busy} onClick={() => run(async () => nav(`/visits/${(await api('/visits', 'POST', { pet_id: p.id })).id}`))}><Stethoscope size={16} />{t('Start visit', 'ভিজিট শুরু')}</Btn>}</>}>
    {p.dues.length > 0 && <div className="flex flex-wrap gap-2">{p.dues.map((x: any) => <Badge key={x.kind + x.name} tone={x.overdue ? 'bad' : 'info'}>{x.kind === 'checkup' ? l('checkup') : x.name}: {day(x.due_on)}{x.overdue && ` (${t('overdue', 'মেয়াদোত্তীর্ণ')})`}</Badge>)}</div>}
    {weights.length > 0 && <Card title={t('Weight', 'ওজন')}><WeightChart rows={weights} /></Card>}
    <Tabs value={tab} onChange={setTab} tabs={[['timeline', t('Timeline', 'টাইমলাইন')], ['rx', t('Prescriptions', 'প্রেসক্রিপশন')], ['files', t('Lab reports', 'ল্যাব রিপোর্ট')], ['photos', t('Photos', 'ছবি')]]} />
    {tab === 'timeline' && <Card>{line.length ? <ol className="divide-y divide-line">{line.map((x, i) => <li key={i} className="grid gap-x-4 py-2.5 sm:grid-cols-[110px_110px_1fr]"><span className="text-mute">{day(x.at)}</span><span className="font-semibold">{x.k}</span><span>{x.to ? <Link className="font-semibold text-brand hover:underline" to={x.to}>{x.text}</Link> : x.text}{x.sub && <span className="block text-sm text-mute">{x.sub}</span>}</span></li>)}</ol> : <Empty>{t('No history yet', 'এখনো কোনো ইতিহাস নেই')}</Empty>}</Card>}
    {tab === 'rx' && <Card pad={false}>{p.prescriptions.length ? <table className="t"><tbody>{p.prescriptions.map((r: any) => <tr key={r.id}><td>{day(r.rx_date)}</td><td>#{r.id} v{r.version_number}</td><td>{r.medicines}</td><td>{r.status === 'final' ? <Btn small onClick={() => openPdf(`/prescriptions/${r.id}/pdf`)}>PDF</Btn> : <Badge tone="warn">{t('Draft', 'খসড়া')}</Badge>}</td></tr>)}</tbody></table> : <Empty>{t('No prescriptions', 'কোনো প্রেসক্রিপশন নেই')}</Empty>}</Card>}
    {tab === 'files' && <Card pad={false}>{p.attachments.length ? <table className="t"><tbody>{p.attachments.map((a: any) => <tr key={a.id}><td>{day(a.created_at)}</td><td>{l(a.kind)}</td><td><a className="font-semibold text-brand underline" href={a.url} target="_blank" rel="noreferrer">{a.file_name}</a><div className="text-sm text-mute">{a.note}</div></td></tr>)}</tbody></table> : <Empty>{t('No reports', 'কোনো রিপোর্ট নেই')}</Empty>}</Card>}
    {tab === 'photos' && <Card>{can('pet.write') && <label className="mb-3 inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-lg border border-[#a9b7b2] px-4 font-semibold focus-within:outline-2 hover:bg-tint"><Camera size={18} />{t('Add photo', 'ছবি যোগ করুন')}<input type="file" accept="image/jpeg,image/png,image/webp" className="sr-only" onChange={async e => { const f = e.target.files?.[0]; e.target.value = ''; if (f && await run(() => upload(`/pets/${id}/photos`, f, { profile: p.profile_photo ? 'false' : 'true' }))) reload() }} /></label>}<div className="grid grid-cols-2 gap-3 md:grid-cols-4">{p.photos.map((f: any) => <figure key={f.id}><img src={f.url} alt={f.caption || p.name} className="aspect-square w-full rounded-lg object-cover" /><figcaption className="flex items-center justify-between text-sm">{day(f.taken_on)}{can('pet.write') && f.file_path !== p.profile_photo && <button className="font-semibold text-brand underline" onClick={async () => { if (await run(() => api(`/pet-photos/${f.id}/profile`, 'POST'))) reload() }}>{t('Use as profile', 'প্রোফাইল করুন')}</button>}</figcaption></figure>)}</div>{!p.photos.length && <Empty>{t('No photos', 'কোনো ছবি নেই')}</Empty>}</Card>}
  </Page>{m === 'edit' && <EditPet pet={p} done={() => { setM(''); reload() }} onClose={() => setM('')} />}</div>
}
