import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Check as Tick, Plus } from 'lucide-react'
import { api, day, money, qty, time, useAction, useApi, useApp, useLabel } from '../lib'
import { Badge, Btn, Card, Check, Empty, Loading, Page, Select, Tabs } from '../ui'
import { UserForm } from './admin'
import { Stat } from './dashboard'

const ACCESS: Record<string, [string, string]> = {
  'client.read': ['See clients and pets', 'ক্লায়েন্ট ও পেট দেখা'], 'client.write': ['Add and edit clients', 'ক্লায়েন্ট যোগ ও সম্পাদনা'], 'pet.write': ['Add and edit pets', 'পেট যোগ ও সম্পাদনা'],
  'appointment.write': ['Book appointments', 'অ্যাপয়েন্টমেন্ট নেওয়া'], 'appointment.status': ['Update appointment status', 'অ্যাপয়েন্টমেন্টের অবস্থা বদল'], 'clinical.read': ['See medical records', 'চিকিৎসার রেকর্ড দেখা'],
  'clinical.write': ['Write visits and prescriptions', 'ভিজিট ও প্রেসক্রিপশন লেখা'], 'protocol.write': ['Vaccine schedules', 'টিকার সূচি ঠিক করা'], 'product.read': ['See products and stock', 'পণ্য ও স্টক দেখা'],
  'cost.read': ['See purchase cost and profit', 'ক্রয়মূল্য ও লাভ দেখা'], 'inventory.write': ['Change products and stock', 'পণ্য ও স্টক বদল'], 'care.read': ['See grooming and boarding', 'গ্রুমিং ও বোর্ডিং দেখা'],
  'care.write': ['Manage grooming and boarding', 'গ্রুমিং ও বোর্ডিং পরিচালনা'], 'plan.write': ['Membership packages', 'মেম্বারশিপ প্যাকেজ'], 'branch.manage': ['Manage branches', 'শাখা পরিচালনা'],
  'invoice.read': ['See invoices', 'ইনভয়েস দেখা'], 'invoice.write': ['Create invoices and take payment', 'ইনভয়েস তৈরি ও টাকা নেওয়া'], 'cash.close': ['Close cash', 'ক্যাশ ক্লোজ করা'], 'cash.read': ['See cash', 'ক্যাশ দেখা'],
  'message.send': ['Send messages', 'মেসেজ পাঠানো'], 'report.read': ['See reports', 'রিপোর্ট দেখা'], 'user.manage': ['Manage staff accounts', 'স্টাফ অ্যাকাউন্ট পরিচালনা'], 'settings.write': ['Change settings', 'সেটিংস বদল'],
  'audit.read': ['See the audit log', 'অডিট লগ দেখা'], 'super.manage': ['Super admin panel and admin accounts', 'সুপার অ্যাডমিন প্যানেল ও অ্যাডমিন অ্যাকাউন্ট'],
}
const when = (s?: string | null) => s ? `${day(s)}, ${time(s)}` : '-'

function Accounts({ d, reload }: any) {
  const { t, user } = useApp(), l = useLabel(), { busy, run } = useAction(), [m, setM] = useState<any>(null)
  const act = async (path: string, ask: string, done: string) => { if ((!ask || confirm(ask)) && await run(() => api(`/super${path}`, 'POST'), done)) reload() }
  return <><Card pad={false} title={t('All accounts', 'সব অ্যাকাউন্ট')} actions={<>
    <Btn small disabled={busy} onClick={() => act('/sign-out-all', t('Sign out everyone except you?', 'আপনি ছাড়া সবাইকে লগআউট করবেন?'), t('Everyone else is signed out', 'বাকি সবাই লগআউট হয়েছে'))}>{t('Sign out everyone', 'সবাইকে লগআউট')}</Btn>
    <Btn small kind="primary" onClick={() => setM({})}><Plus size={16} />{t('New account', 'নতুন অ্যাকাউন্ট')}</Btn></>}>
    <table className="t"><thead><tr><th>{t('Name', 'নাম')}</th><th>{t('Role', 'রোল')}</th><th>{t('Two-step', '২-ধাপ')}</th><th>{t('Last sign-in', 'শেষ লগইন')}</th><th>{t('Status', 'স্ট্যাটাস')}</th><th /></tr></thead><tbody>{d.users.map((u: any) => <tr key={u.id}>
      <td><b>{u.name}</b><div className="text-sm text-mute">{u.email}</div></td><td>{l(u.role)}</td><td>{u.totp_enabled ? t('On', 'চালু') : t('Off', 'বন্ধ')}</td><td className="whitespace-nowrap">{when(u.last_sign_in)}</td>
      <td>{u.locked ? <Badge tone="danger">{t('Locked', 'লক')}</Badge> : <Badge tone={u.is_active ? 'ok' : 'mute'}>{u.is_active ? t('Active', 'সক্রিয়') : t('Disabled', 'নিষ্ক্রিয়')}</Badge>}</td>
      <td className="n whitespace-nowrap">{u.locked && <Btn small disabled={busy} onClick={() => act(`/users/${u.id}/unlock`, '', t('Unlocked', 'লক খোলা হয়েছে'))}>{t('Unlock', 'লক খুলুন')}</Btn>}
        {u.id !== user!.id && u.is_active && <Btn small kind="ghost" disabled={busy} onClick={() => act(`/users/${u.id}/sign-out`, t(`Sign out ${u.name}?`, `${u.name}-কে লগআউট করবেন?`), t('Signed out', 'লগআউট হয়েছে'))}>{t('Sign out', 'লগআউট')}</Btn>}
        <Btn small kind="ghost" onClick={() => setM(u)}>{t('Edit', 'সম্পাদনা')}</Btn></td></tr>)}</tbody></table></Card>
    {m && <UserForm u={m.id ? m : null} done={() => { setM(null); reload() }} onClose={() => setM(null)} />}</>
}

function SignIns({ users }: any) {
  const { t } = useApp(), { busy, run } = useAction(), [u, setU] = useState(''), [failed, setFailed] = useState(false), [more, setMore] = useState<any[]>([])
  const qs = `${u && `user_id=${u}&`}failed=${failed}`, { data, error, reload } = useApi<any[]>(`/super/sign-ins?${qs}`)
  useEffect(() => setMore([]), [qs])
  if (!data) return <Loading error={error} retry={reload} />
  const rows = [...data, ...more]
  return <><div className="flex flex-wrap items-center gap-3"><Select aria-label={t('User', 'ইউজার')} className="!w-auto" value={u} onChange={e => setU(e.target.value)} opts={[['', t('All users', 'সব ইউজার')], ...users.map((x: any) => [x.id, x.name] as [number, string])]} /><Check label={t('Failed only', 'শুধু ব্যর্থ')} checked={failed} onChange={e => setFailed(e.target.checked)} /></div>
    <Card pad={false}>{rows.length ? <table className="t"><thead><tr><th>{t('Time', 'সময়')}</th><th>{t('Name', 'নাম')}</th><th>{t('Result', 'ফল')}</th><th>IP</th><th>{t('Device', 'ডিভাইস')}</th></tr></thead><tbody>{rows.map(r => <tr key={r.id}><td className="whitespace-nowrap">{when(r.created_at)}</td><td><b>{r.name}</b></td><td><Badge tone={r.ok ? 'ok' : 'danger'}>{r.ok ? t('Signed in', 'সফল') : t('Failed', 'ব্যর্থ')}</Badge></td><td>{r.ip}</td><td className="max-w-80 text-sm break-words text-mute">{r.device}</td></tr>)}</tbody></table> : <Empty>{t('No sign-ins', 'কোনো লগইন নেই')}</Empty>}</Card>
    {rows.length > 0 && rows.length % 50 === 0 && <Btn disabled={busy} onClick={() => run(async () => { const d = await api(`/super/sign-ins?${qs}&before=${rows[rows.length - 1].id}`); setMore(x => [...x, ...d]) })}>{t('Load older', 'আরও পুরোনো')}</Btn>}</>
}

export default function SuperPanel() {
  const { t, lang } = useApp(), l = useLabel(), { data: d, error, reload } = useApi('/super/overview'), [tab, setTab] = useState('overview')
  if (!d) return <Loading error={error} retry={reload} />
  const sum = (k: string) => d.branches.reduce((a: number, b: any) => a + Number(b[k]), 0), x = d.totals
  const svc: any = { whatsapp: 'WhatsApp', sms: 'SMS', email: t('Email', 'ইমেইল'), payment: t('Online payment', 'অনলাইন পেমেন্ট'), backup: t('Daily backup', 'দৈনিক ব্যাকআপ') }
  const roles = ['superadmin', 'admin', 'manager', 'doctor', 'reception']
  return <Page title={t('Super admin', 'সুপার অ্যাডমিন')} sub={t('Every branch and every account', 'সব শাখা ও সব অ্যাকাউন্ট')}>
    <Tabs value={tab} onChange={setTab} tabs={[['overview', t('Overview', 'সারসংক্ষেপ')], ['accounts', t('Accounts', 'অ্যাকাউন্ট')], ['signins', t('Sign-in history', 'লগইনের ইতিহাস')], ['access', t('Who can do what', 'কে কী করতে পারে')]]} />
    {tab === 'overview' && <>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4"><Stat label={t("Today's income, all branches", 'আজকের আয়, সব শাখা')} value={money(sum('today'))} /><Stat label={t('This month', 'এই মাসের আয়')} value={money(sum('month'))} /><Stat label={t('Owed by clients', 'মোট বকেয়া')} value={money(sum('due'))} /><Stat label={t('Failed sign-ins, 24 hours', 'ব্যর্থ লগইন, ২৪ ঘণ্টা')} value={x.failed_sign_ins} /></div>
      <Card title={t('Branches', 'শাখা')} pad={false} actions={<Link className="font-semibold text-brand underline" to="/branches">{t('Manage', 'পরিচালনা')}</Link>}><table className="t"><thead><tr><th>{t('Branch', 'শাখা')}</th><th className="n">{t('Appointments today', 'আজকের অ্যাপয়েন্টমেন্ট')}</th><th className="n">{t('Today', 'আজ')}</th><th className="n">{t('This month', 'এই মাস')}</th><th className="n">{t('Owed', 'বকেয়া')}</th></tr></thead><tbody>{d.branches.map((b: any) => <tr key={b.id}><td><b>{lang === 'bn' && b.name_bn || b.name}</b>{!b.is_active && <> <Badge tone="mute">{t('Closed', 'বন্ধ')}</Badge></>}</td><td className="n">{b.appointments}</td><td className="n">{money(b.today)}</td><td className="n">{money(b.month)}</td><td className="n">{money(b.due)}</td></tr>)}</tbody></table></Card>
      <div className="grid items-start gap-4 lg:grid-cols-2"><Card title={t('Services', 'সংযোগ')} actions={<Link className="font-semibold text-brand underline" to="/settings">{t('Settings', 'সেটিংস')}</Link>}><ul className="space-y-2">{Object.entries(d.services).map(([k, on]) => <li key={k} className="flex justify-between gap-3">{svc[k]}<Badge tone={on ? 'ok' : 'mute'}>{on ? t('Set up', 'চালু') : t('Not set up', 'চালু হয়নি')}</Badge></li>)}</ul></Card>
        <Card title={t('Data', 'তথ্য')}><ul className="space-y-2">{([[t('Clients', 'ক্লায়েন্ট'), qty(x.clients)], [t('Pets', 'পেট'), qty(x.pets)], [t('Invoices', 'ইনভয়েস'), qty(x.invoices)], [t('Accounts', 'অ্যাকাউন্ট'), qty(d.users.length)], [t('Database size', 'ডেটাবেসের আকার'), `${(x.db_bytes / 1048576).toFixed(1)} MB`]]).map(([k, v]) => <li key={k} className="flex justify-between gap-3">{k}<b>{v}</b></li>)}</ul></Card></div></>}
    {tab === 'accounts' && <Accounts d={d} reload={reload} />}
    {tab === 'signins' && <SignIns users={d.users} />}
    {tab === 'access' && <Card pad={false}><table className="t"><thead><tr><th>{t('Work', 'কাজ')}</th>{roles.map(r => <th key={r} className="!text-center">{l(r)}</th>)}</tr></thead><tbody>{Object.entries(d.access as Record<string, string[]>).map(([p, who]) => <tr key={p}><td>{ACCESS[p]?.[lang === 'bn' ? 1 : 0] ?? p}</td>{roles.map(r => <td key={r} className="text-center">{who.includes(r) ? <Tick size={18} className="mx-auto text-ok" aria-label={t('Yes', 'হ্যাঁ')} /> : <span className="text-mute">–</span>}</td>)}</tr>)}</tbody></table></Card>}
  </Page>
}
