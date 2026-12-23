import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Calculator, FileUp, Plus, Printer, Trash2 } from 'lucide-react'
import { api, day, qty, useAction, useApi, useApp, useLabel } from '../lib'
import { Area, Avatar, Badge, Btn, Card, Empty, Field, Input, Loading, Modal, openPdf, Page, PetAlert, ProductLookup, Select, upload, useForm } from '../ui'
import { rxQty } from '../rxqty'
import { GiveDose, AddCheckup } from './trackers'

const row0 = { product_id: null as number | null, medicine_name: '', dose: '', times_per_day: '1+0+1', days: '' as any, quantity: '' as any, instructions: '' }
const clean = (r: any) => Object.fromEntries(Object.keys(row0).map(k => [k, r[k] === '' ? null : r[k]]))

function Item({ r, set: put, del, weight, allergies }: any) {
  const { t, fail } = useApp()
  const [p, setP] = useState<any>(null), [alts, setAlts] = useState<any[] | null>(null), [calc, setCalc] = useState<any>(null)
  // a new dose, frequency, length or medicine makes the old quantity wrong, so it is worked out again when the text is clear
  const set = (d: any, unit = p?.base_unit) => {
    if (r.product_id || d.product_id) { const was = rxQty(r, p?.base_unit), now = rxQty({ ...r, ...d }, unit); if (now) d = { quantity: now.quantity, ...d }; else if (was && +r.quantity === was.quantity) d = { quantity: '', ...d } }
    put(d)
  }
  const sum = r.product_id && p?.id === r.product_id ? rxQty(r, p.base_unit) : null
  const pick = async (x: any) => { setP(x); setCalc(null); setAlts(null); set({ product_id: x.id, medicine_name: x.name }, x.base_unit); if (!(x.stock > 0) && x.generic_name) setAlts(await api(`/products/${x.id}/alternatives`).catch(() => null)) }
  // items from a template, draft or earlier version also need generic name and stock
  useEffect(() => { if (r.product_id && p?.id !== r.product_id) api(`/products/${r.product_id}`).then(setP).catch(() => { }) }, [r.product_id])
  const words = (allergies || '').toLowerCase().split(/[^\p{L}\p{M}\p{N}]+/u).filter((w: string) => w.length > 3)
  if (words.some((w: string) => w.includes('cillin'))) words.push('cillin', 'clav') // penicillins cross-react; same rule as the server
  const name = `${r.medicine_name} ${p?.generic_name || ''}`.toLowerCase(), hit = words.some((w: string) => name.includes(w))
  return <li className="rounded-lg border border-line p-3">
    <div className="mb-2 flex items-start gap-2"><div className="min-w-0 flex-1">{r.medicine_name ? <div className="flex min-h-10 flex-wrap items-center gap-2"><b>{r.medicine_name}</b>{p?.generic_name && <span className="text-mute">{p.generic_name}</span>}{p && (p.stock > 0 ? <Badge tone="ok">{t('Stock', 'স্টক')} {qty(p.stock)}</Badge> : <Badge tone="bad">{t('Out of stock', 'স্টকে নেই')}</Badge>)}<button className="text-sm font-semibold text-brand underline" onClick={() => { setP(null); set({ product_id: null, medicine_name: '' }) }}>{t('Change', 'বদলান')}</button></div>
      : <ProductLookup type="medicine" onPick={pick} />}</div><Btn small kind="ghost" aria-label={t('Remove', 'সরান')} onClick={del}><Trash2 size={18} /></Btn></div>
    {!r.medicine_name && <Btn small kind="ghost" className="mb-2" onClick={() => { const n = prompt(t('Medicine name (not in our stock list)', 'ওষুধের নাম (স্টক তালিকার বাইরে)')); if (n?.trim()) set({ medicine_name: n.trim() }) }}>{t('Write a medicine we do not stock', 'তালিকার বাইরের ওষুধ লিখুন')}</Btn>}
    {hit && <p role="alert" className="mb-2 rounded-lg bg-danger px-3 py-2 font-semibold text-white">⚠ {t('This pet is allergic to', 'এই পেটের অ্যালার্জি আছে')}: {allergies}</p>}
    {alts && <p className="mb-2 rounded-lg bg-warn-tint px-3 py-2">{alts.length ? <>{t('Same generic, in stock', 'একই জেনেরিক, স্টকে আছে')}: {alts.map(a => <Btn key={a.id} small className="m-0.5" onClick={() => pick(a)}>{a.name} ({qty(a.stock)})</Btn>)}</> : t('No other brand of this generic is in stock.', 'এই জেনেরিকের অন্য ব্র্যান্ডও স্টকে নেই।')}</p>}
    <div className="grid grid-cols-2 gap-2 md:grid-cols-[1.4fr_1fr_.7fr_.7fr_1.6fr]">
      <Field label={t('Dose', 'ডোজ')}><div className="flex gap-1"><Input value={r.dose} onChange={e => set({ dose: e.target.value })} />{r.product_id && <Btn aria-label={t('Dose calculator', 'ডোজ ক্যালকুলেটর')} title={t('Dose calculator', 'ডোজ ক্যালকুলেটর')} className="!px-2.5" onClick={async () => { if (!weight) return fail(new Error(t('Enter the weight first', 'আগে ওজন লিখুন'))); try { setCalc(await api(`/dose?product_id=${r.product_id}&weight=${weight}`)) } catch (e) { fail(e) } }}><Calculator size={18} /></Btn>}</div></Field>
      <Field label={t('Per day', 'দিনে')}><Input value={r.times_per_day} onChange={e => set({ times_per_day: e.target.value })} /></Field><Field label={t('Days', 'দিন')}><Input type="number" min={1} value={r.days ?? ''} onChange={e => set({ days: e.target.value })} /></Field><Field label={t('Quantity', 'পরিমাণ')}><Input type="number" min={0} step="any" value={r.quantity ?? ''} onChange={e => set({ quantity: e.target.value })} /></Field>
      <Field label={t('Instructions', 'নির্দেশনা')} className="col-span-2 md:col-span-1"><Input value={r.instructions ?? ''} onChange={e => set({ instructions: e.target.value })} /></Field></div>
    {sum && <p className="mt-2 flex flex-wrap items-center gap-2 text-sm text-mute"><span>{t('Quantity', 'পরিমাণ')}: {qty(sum.dose)} × {t(`${sum.times} a day`, `দিনে ${sum.times} বার`)} × {t(`${sum.days} days`, `${sum.days} দিন`)} = {qty(sum.exact)}{sum.exact !== sum.quantity && ` → ${qty(sum.quantity)}`} {p.base_unit}</span>{+r.quantity !== sum.quantity && <Btn small onClick={() => put({ quantity: sum.quantity })}>{t(`Set ${qty(sum.quantity)}`, `${qty(sum.quantity)} বসান`)}</Btn>}</p>}
    {calc && <p className="mt-2 flex flex-wrap items-center gap-2 rounded-lg bg-tint px-3 py-2">{+weight} kg × {calc.mg_per_kg} mg/kg = <b>{calc.mg} mg</b>{calc.units !== null && <> ≈ <b>{qty(calc.units)} {calc.unit}</b></>}{(calc.units === null || calc.units > 0) && <Btn small onClick={() => { set({ dose: calc.units !== null ? `${calc.units} ${calc.unit}` : `${calc.mg} mg` }); setCalc(null) }}>{t('Use this', 'এটি বসান')}</Btn>}<span className="text-sm text-mute">{t('A suggestion; check before use.', 'এটি শুধু পরামর্শ; যাচাই করে নিন।')}</span></p>}
  </li>
}

function RxEditor({ rx, visitId, weight, allergies, done, onClose }: any) {
  const { t, lang } = useApp(), { busy, run } = useAction()
  const { data: tpls, reload } = useApi<any[]>('/rx-templates')
  const [id, setId] = useState(rx?.id), [ins, setIns] = useState(rx?.instructions || ''), [n, setN] = useState(1)
  const [items, setItems] = useState<any[]>(() => (rx?.items || []).map((x: any, i: number) => ({ ...clean(x), k: -1 - i })))
  const body = () => ({ instructions: ins, items: items.map(clean) })
  const save = async () => { const r = await api(id ? `/prescriptions/${id}` : `/visits/${visitId}/prescriptions`, id ? 'PUT' : 'POST', body()); setId(r.id); return r.id }
  const add = (xs: any[]) => { setItems(o => [...o, ...xs.map((x, i) => ({ ...row0, ...x, k: n + i }))]); setN(n + xs.length) }
  return <Card title={rx?.version_number > 1 ? `${t('Prescription, version', 'প্রেসক্রিপশন, ভার্সন')} ${rx.version_number}` : t('Prescription', 'প্রেসক্রিপশন')} actions={tpls && tpls.length > 0 && <Select aria-label={t('Template', 'টেমপ্লেট')} className="!w-auto" value="" onChange={e => { const x = tpls.find(y => y.id === +e.target.value); if (x) { add(x.items); setIns((o: string) => [o, x.instructions].filter(Boolean).join('\n')) } }} opts={[['', t('Use a template', 'টেমপ্লেট ব্যবহার')], ...tpls.map(x => [x.id, x.name] as [number, string])]} />}>
    <ul className="space-y-3">{items.map(r => <Item key={r.k} r={r} weight={weight} allergies={allergies} set={(d: any) => setItems(o => o.map(x => x.k === r.k ? { ...x, ...d } : x))} del={() => setItems(o => o.filter(x => x.k !== r.k))} />)}</ul>
    <Btn className="my-3" onClick={() => add([row0])}><Plus size={18} />{t('Add medicine', 'ওষুধ যোগ')}</Btn>
    <Field label={t('Advice', 'পরামর্শ')}><Area rows={3} value={ins} onChange={(e: any) => setIns(e.target.value)} /></Field>
    <div className="mt-3 flex flex-wrap gap-2"><Btn kind="primary" disabled={busy || !items.length} onClick={() => { if (confirm(t('Finalize? It cannot be edited afterwards.', 'চূড়ান্ত করবেন? এরপর আর বদলানো যাবে না।'))) run(async () => { const i = await save(); try { await api(`/prescriptions/${i}/finalize`, 'POST') } catch (e: any) { if (e.detail?.code !== 'allergy' || !confirm(`⚠ ${e.detail[lang]}\n${t('Prescribe anyway?', 'তবুও দেবেন?')}`)) throw e; await api(`/prescriptions/${i}/finalize?allergy_ok=true`, 'POST') } done(); openPdf(`/prescriptions/${i}/pdf`) }, t('Prescription finalized', 'প্রেসক্রিপশন চূড়ান্ত হয়েছে')) }}>{t('Finalize and print', 'চূড়ান্ত ও প্রিন্ট')}</Btn>
      <Btn disabled={busy} onClick={() => run(async () => { await save(); done() }, t('Draft saved', 'খসড়া সেভ হয়েছে'))}>{t('Save draft', 'খসড়া সেভ')}</Btn>
      <Btn disabled={busy || !items.length} onClick={() => { const name = prompt(t('Template name', 'টেমপ্লেটের নাম')); if (name?.trim()) run(async () => { await api('/rx-templates', 'POST', { ...body(), name }); reload() }, t('Template saved', 'টেমপ্লেট সেভ হয়েছে')) }}>{t('Save as template', 'টেমপ্লেট হিসেবে রাখুন')}</Btn>
      <Btn kind="ghost" disabled={busy} onClick={() => run(async () => { if (id) await api(`/prescriptions/${id}`, 'DELETE'); id ? done() : onClose() })}>{t('Discard', 'বাদ দিন')}</Btn></div></Card>
}

function Vitals({ v, edit, onWeight }: any) {
  const { t } = useApp(), { busy, run } = useAction()
  const f = useForm({ weight_kg: v.weight_kg ?? '', temperature_f: v.temperature_f ?? '', symptoms: v.symptoms ?? '', diagnosis: v.diagnosis ?? '', treatment_note: v.treatment_note ?? '' })
  return <Card title={t('Examination', 'পরীক্ষা')}><form onSubmit={e => { e.preventDefault(); run(async () => { await api(`/visits/${v.id}`, 'PUT', f.v); onWeight(f.v.weight_kg) }, t('Saved', 'সেভ হয়েছে')) }}><fieldset disabled={!edit} className="grid gap-3 sm:grid-cols-2">
    <Field label={t('Weight (kg)', 'ওজন (কেজি)')} hint={v.pet.last_weight && !v.weight_kg && `${t('Last', 'আগের')}: ${+v.pet.last_weight} kg`}><Input type="number" step="0.01" min="0.01" {...f.bind('weight_kg')} onBlur={() => onWeight(f.v.weight_kg)} /></Field><Field label={t('Temperature (°F)', 'তাপমাত্রা (°F)')}><Input type="number" step="0.1" min="1" {...f.bind('temperature_f')} /></Field>
    <Field label={t('Symptoms', 'লক্ষণ')}><Area {...f.bind('symptoms')} /></Field><Field label={t('Diagnosis', 'ডায়াগনোসিস')}><Area {...f.bind('diagnosis')} /></Field><Field className="sm:col-span-2" label={t('Treatment note', 'চিকিৎসার নোট')}><Area rows={3} {...f.bind('treatment_note')} /></Field>
    {edit && <div><Btn kind="primary" type="submit" disabled={busy}>{t('Save examination', 'পরীক্ষা সেভ করুন')}</Btn></div>}</fieldset></form></Card>
}

export default function VisitPage() {
  const { id } = useParams(), { t, can, user } = useApp(), l = useLabel(), nav = useNavigate(), { busy, run } = useAction()
  const { data: v, error, reload } = useApi(`/visits/${id}`)
  const [m, setM] = useState(''), [ed, setEd] = useState<any>(null), [kg, setKg] = useState<any>(null), [kind, setKind] = useState('lab'), [proc, setProc] = useState('')
  if (!v || String(v.id) !== id) return <Loading error={error} retry={reload} />
  const edit = can('clinical.write') && (user!.role !== 'doctor' || v.doctor_id === user!.id), weight = kg ?? v.weight_kg
  const done = () => { setEd(null); setM(''); reload() }
  return <div className="space-y-4"><PetAlert pet={v.pet} /><Page title={<span className="flex items-center gap-3"><Avatar url={v.pet.photo_url} name={v.pet.name} size={56} /><Link to={`/pets/${v.pet.id}`} className="hover:underline">{v.pet.name}</Link></span>}
    sub={<>{l(v.pet.species)}{v.pet.breed && `, ${v.pet.breed}`} · <Link className="font-semibold text-brand hover:underline" to={`/clients/${v.client.id}`}>{v.client.name}</Link> · {t('Dr.', 'ডা.')} {v.doctor_name} · {day(v.visit_at)} {v.appointment && <Badge v={v.appointment.status} />}</>}
    actions={<><Btn onClick={() => setM('consent')}><Printer size={16} />{t('Consent form', 'কনসেন্ট ফর্ম')}</Btn>{can('invoice.write') && <Btn kind="primary" onClick={() => nav(`/invoices/new?visit=${id}`)}>{t('Make invoice', 'ইনভয়েস করুন')}</Btn>}{edit && v.appointment?.status === 'in_progress' && <Btn kind="primary" disabled={busy} onClick={() => run(async () => { await api(`/visits/${id}/complete`, 'POST'); reload() }, t('Visit completed', 'ভিজিট সম্পন্ন হয়েছে'))}>{t('Complete visit', 'ভিজিট সম্পন্ন')}</Btn>}</>}>
    <Vitals key={v.id} v={v} edit={edit} onWeight={(w: any) => setKg(w || null)} />
    {ed ? <RxEditor key={ed.id || 'new'} rx={ed.id ? ed : null} visitId={id} weight={weight} allergies={v.pet.allergies} done={done} onClose={() => setEd(null)} />
      : <Card title={t('Prescriptions', 'প্রেসক্রিপশন')} actions={edit && <Btn small onClick={() => setEd({})}><Plus size={16} />{t('New prescription', 'নতুন প্রেসক্রিপশন')}</Btn>}>{v.prescriptions.length ? <ul className="divide-y divide-line">{v.prescriptions.map((r: any) => <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 py-2"><div><b>#{r.id} v{r.version_number}</b> {r.status === 'draft' ? <Badge tone="warn">{t('Draft', 'খসড়া')}</Badge> : r.next_id ? <Badge>{t('Replaced', 'পুরোনো ভার্সন')}</Badge> : <Badge tone="ok">{t('Final', 'চূড়ান্ত')}</Badge>}<div className="text-mute">{r.items.map((i: any) => i.medicine_name).join(', ')}</div></div>
        <div className="flex gap-2">{r.status === 'final' ? <><Btn small onClick={() => openPdf(`/prescriptions/${r.id}/pdf`)}>PDF</Btn>{edit && !r.next_id && <Btn small disabled={busy} onClick={() => run(async () => { const n = await api(`/prescriptions/${r.id}/revise`, 'POST'); await reload(); setEd({ ...n, items: r.items }) })}>{t('Correct (new version)', 'সংশোধন (নতুন ভার্সন)')}</Btn>}</> : edit && <Btn small onClick={() => setEd(r)}>{t('Continue', 'চালিয়ে যান')}</Btn>}</div></li>)}</ul> : <Empty>{t('No prescription yet', 'এখনো প্রেসক্রিপশন নেই')}</Empty>}</Card>}
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Card title={t('Vaccines, deworming, checkup', 'টিকা, কৃমিনাশক, চেকআপ')} actions={edit && <><Btn small onClick={() => setM('dose')}><Plus size={16} />{t('Dose', 'ডোজ')}</Btn><Btn small onClick={() => setM('checkup')}><Plus size={16} />{t('Next checkup', 'পরের চেকআপ')}</Btn></>}>{v.vaccinations.length ? <ul>{v.vaccinations.map((x: any) => <li key={x.id} className="flex justify-between py-1"><span><b>{x.name}</b> <span className="text-mute">{x.batch_no}</span></span><span>{t('Next', 'পরের')} {day(x.next_due)}</span></li>)}</ul> : <Empty>{t('Nothing given in this visit', 'এই ভিজিটে কিছু দেওয়া হয়নি')}</Empty>}</Card>
      <Card title={t('X-ray and lab reports', 'এক্স-রে ও ল্যাব রিপোর্ট')} actions={edit && <><Select aria-label={t('Type', 'ধরন')} className="!w-auto" value={kind} onChange={e => setKind(e.target.value)} opts={['lab', 'xray', 'other']} /><label className="inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded-lg border border-[#a9b7b2] px-3 font-semibold hover:bg-tint"><FileUp size={16} />{t('Upload', 'আপলোড')}<input type="file" className="sr-only" accept="image/jpeg,image/png,image/webp,application/pdf" onChange={async e => { const f = e.target.files?.[0]; e.target.value = ''; if (f && await run(() => upload(`/visits/${id}/attachments`, f, { kind }), t('Uploaded', 'আপলোড হয়েছে'))) reload() }} /></label></>}>{v.attachments.length ? <ul>{v.attachments.map((a: any) => <li key={a.id} className="py-1"><a className="font-semibold text-brand underline" href={a.url} target="_blank" rel="noreferrer">{a.file_name}</a> <span className="text-mute">{l(a.kind)}</span></li>)}</ul> : <Empty>{t('No files', 'কোনো ফাইল নেই')}</Empty>}</Card></div>
    {m === 'dose' && <GiveDose pet={v.pet} visitId={v.id} done={done} onClose={() => setM('')} />}{m === 'checkup' && <AddCheckup pet={v.pet} visitId={v.id} done={done} onClose={() => setM('')} />}
    {m === 'consent' && <Modal title={t('Surgery consent form', 'সার্জারি কনসেন্ট ফর্ম')} onClose={() => setM('')}><form className="space-y-3" onSubmit={e => { e.preventDefault(); openPdf(`/visits/${id}/consent.pdf?procedure=${encodeURIComponent(proc)}`); setM('') }}><Field label={t('Procedure', 'অপারেশনের নাম')} hint={t('Leave empty to write it by hand', 'হাতে লিখতে চাইলে খালি রাখুন')}><Input value={proc} onChange={e => setProc(e.target.value)} autoFocus /></Field><Btn kind="primary" type="submit">{t('Print', 'প্রিন্ট')}</Btn></form></Modal>}
  </Page></div>
}
