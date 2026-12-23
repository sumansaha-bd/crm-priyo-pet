import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Plus } from 'lucide-react'
import { addDays, api, day, isoDay, useAction, useApi, useApp, useLabel } from '../lib'
import { Btn, Card, Empty, Field, Input, Loading, Modal, Page, ProductLookup, Select, Tabs, useForm } from '../ui'

const nextDate = (d: string, p: any) => { if (!p || !d) return ''; if (p.interval_unit === 'day') return addDays(d, p.interval_value); const [y, m, dd] = d.split('-').map(Number), last = new Date(Date.UTC(y, m + p.interval_value, 0)).getUTCDate(); return new Date(Date.UTC(y, m - 1 + p.interval_value, Math.min(dd, last))).toISOString().slice(0, 10) }

export function GiveDose({ pet, visitId, done, onClose }: any) {
  const { t } = useApp(), l = useLabel(), { busy, run } = useAction(), { data } = useApi<any[]>('/protocols')
  const f = useForm({ protocol_id: '', given_on: isoDay(), batch_no: '', next_due: '', note: '' })
  const list = (data || []).filter(p => p.species === 'all' || p.species === pet.species), p = list.find(x => x.id === +f.v.protocol_id)
  return <Modal title={t('Record vaccine or deworming', 'টিকা বা কৃমিনাশক লিখুন')} onClose={onClose}><form className="space-y-3" onSubmit={async e => { e.preventDefault(); if (await run(() => api('/vaccinations', 'POST', { ...f.v, protocol_id: +f.v.protocol_id, pet_id: pet.id, visit_id: visitId }), t('Saved', 'সেভ হয়েছে'))) done() }}>
    <Field label={t('Name', 'নাম')}><Select required {...f.bind('protocol_id')} opts={[['', t('Choose', 'বেছে নিন')], ...list.map(x => [x.id, `${x.name} (${l(x.kind)})`] as [number, string])]} /></Field>
    <div className="grid grid-cols-2 gap-3"><Field label={t('Given on', 'দেওয়ার তারিখ')}><Input type="date" required max={isoDay()} {...f.bind('given_on')} /></Field><Field label={t('Batch no.', 'ব্যাচ নং')}><Input {...f.bind('batch_no')} /></Field></div>
    <Field label={t('Next due (optional change)', 'পরের তারিখ (চাইলে বদলান)')} hint={p && !f.v.next_due && `${t('Automatic', 'স্বয়ংক্রিয়')}: ${day(nextDate(f.v.given_on, p))}`}><Input type="date" {...f.bind('next_due')} /></Field><Btn kind="primary" type="submit" disabled={busy}>{t('Save', 'সেভ করুন')}</Btn></form></Modal>
}
export function AddCheckup({ pet, visitId, done, onClose }: any) {
  const { t } = useApp(), { busy, run } = useAction(), f = useForm({ next_checkup: addDays(isoDay(), 90), note: '' })
  return <Modal title={t('Checkup', 'চেকআপ')} onClose={onClose}><form className="space-y-3" onSubmit={async e => { e.preventDefault(); if (await run(() => api('/checkups', 'POST', { ...f.v, pet_id: pet.id, visit_id: visitId, checkup_on: isoDay() }), t('Saved', 'সেভ হয়েছে'))) done() }}><Field label={t('Next checkup', 'পরের চেকআপ')}><Input type="date" min={isoDay()} {...f.bind('next_checkup')} /></Field><Field label={t('Note', 'নোট')}><Input {...f.bind('note')} /></Field><Btn kind="primary" type="submit" disabled={busy}>{t('Save', 'সেভ করুন')}</Btn></form></Modal>
}
function Protocol({ p, done, onClose }: any) {
  const { t } = useApp(), { busy, run } = useAction()
  const f = useForm({ kind: p?.kind || 'vaccine', name: p?.name || '', species: p?.species || 'all', interval_value: p?.interval_value || 12, interval_unit: p?.interval_unit || 'month' }), [pr, setPr] = useState<any>(p?.product_id ? { id: p.product_id, name: p.product_name } : null)
  return <Modal title={p ? t('Edit schedule', 'শিডিউল সম্পাদনা') : t('New vaccine or dewormer', 'নতুন টিকা বা কৃমিনাশক')} onClose={onClose}><form className="space-y-3" onSubmit={async e => { e.preventDefault(); if (await run(() => api(p ? `/protocols/${p.id}` : '/protocols', p ? 'PUT' : 'POST', { ...f.v, interval_value: +f.v.interval_value, product_id: pr?.id ?? null }), t('Saved', 'সেভ হয়েছে'))) done() }}>
    <div className="grid grid-cols-2 gap-3"><Field label={t('Type', 'ধরন')}><Select {...f.bind('kind')} opts={['vaccine', 'deworming']} /></Field><Field label={t('Species', 'প্রজাতি')}><Select {...f.bind('species')} opts={['all', 'dog', 'cat', 'other']} /></Field></div><Field label={t('Name', 'নাম')}><Input required {...f.bind('name')} /></Field>
    <div className="grid grid-cols-2 gap-3"><Field label={t('Repeat after', 'পরের ডোজ কত পরে')}><Input type="number" min={1} required {...f.bind('interval_value')} /></Field><Field label={t('Unit', 'একক')}><Select {...f.bind('interval_unit')} opts={[['day', t('Days', 'দিন')], ['month', t('Months', 'মাস')]]} /></Field></div>
    <Field label={t('Billed product', 'বিলের পণ্য')}>{pr ? <div className="flex items-center justify-between rounded-lg bg-tint px-3 py-1.5"><b>{pr.name}</b><Btn small onClick={() => setPr(null)}>{t('Change', 'বদলান')}</Btn></div> : <ProductLookup onPick={setPr} />}</Field><Btn kind="primary" type="submit" disabled={busy}>{t('Save', 'সেভ করুন')}</Btn></form></Modal>
}
export default function Trackers() {
  const { t, can } = useApp(), l = useLabel(), { run } = useAction()
  const { data: d, error, reload } = useApi('/dues'), { data: pr, reload: rp } = useApi<any[]>('/protocols')
  const [tab, setTab] = useState('upcoming'), [m, setM] = useState<any>(null)
  if (!d) return <Loading error={error} retry={reload} />
  const rows = d[tab]
  return <Page title={t('Vaccines, deworming & checkups', 'টিকা, কৃমিনাশক ও চেকআপ')} actions={tab === 'list' && can('protocol.write') && <Btn kind="primary" onClick={() => setM({})}><Plus size={18} />{t('Add', 'যোগ করুন')}</Btn>}>
    <Tabs value={tab} onChange={setTab} tabs={[['upcoming', `${t('Due in 7 days', 'আগামী ৭ দিনে ডিউ')} (${d.upcoming.length})`], ['overdue', `${t('Overdue', 'মেয়াদোত্তীর্ণ')} (${d.overdue.length})`], ['list', t('Schedules', 'শিডিউল তালিকা')]]} />
    <Card pad={false}>{tab === 'list' ? <table className="t"><thead><tr><th>{t('Name', 'নাম')}</th><th>{t('Type', 'ধরন')}</th><th>{t('Species', 'প্রজাতি')}</th><th>{t('Repeat after', 'পরের ডোজ')}</th><th /></tr></thead><tbody>{(pr || []).map(p => <tr key={p.id}><td className="font-semibold">{p.name}</td><td>{l(p.kind)}</td><td>{l(p.species)}</td><td>{p.interval_value} {p.interval_unit === 'day' ? t('days', 'দিন') : t('months', 'মাস')}</td><td className="n">{can('protocol.write') && <><Btn small kind="ghost" onClick={() => setM(p)}>{t('Edit', 'সম্পাদনা')}</Btn><Btn small kind="ghost" onClick={async () => { if (confirm(`${p.name}: ${t('remove?', 'সরাবেন?')}`) && await run(() => api(`/protocols/${p.id}`, 'DELETE'))) rp() }}>{t('Remove', 'সরান')}</Btn></>}</td></tr>)}</tbody></table>
      : rows.length ? <table className="t"><thead><tr><th>{t('Pet', 'পেট')}</th><th>{t('Due', 'কী ডিউ')}</th><th>{t('Date', 'তারিখ')}</th><th>{t('Client', 'ক্লায়েন্ট')}</th><th>{t('Reminder', 'রিমাইন্ডার')}</th></tr></thead><tbody>{rows.map((x: any) => <tr key={x.kind + x.ref_id}><td><Link className="font-semibold text-brand hover:underline" to={`/pets/${x.pet_id}`}>{x.pet_name}</Link></td><td>{x.kind === 'checkup' ? l('checkup') : `${x.name} (${l(x.kind)})`}</td><td className="whitespace-nowrap">{day(x.due_on)}<div className={`text-sm ${x.days < 0 ? 'text-danger' : 'text-mute'}`}>{x.days < 0 ? t(`${-x.days} days late`, `${-x.days} দিন পেরিয়েছে`) : x.days === 0 ? t('today', 'আজ') : t(`in ${x.days} days`, `${x.days} দিন বাকি`)}</div></td><td>{x.client_name}<div className="text-sm text-mute">{x.phone}</div></td><td>{x.opt_in ? t('Automatic', 'স্বয়ংক্রিয়') : <span className="text-danger">{t('No consent, phone them', 'সম্মতি নেই, ফোন করুন')}</span>}</td></tr>)}</tbody></table> : <Empty>{t('Nothing here', 'কিছু নেই')}</Empty>}</Card>
    {m && <Protocol p={m.id ? m : null} done={() => { setM(null); rp() }} onClose={() => setM(null)} />}</Page>
}
