import { Link } from 'react-router-dom'
import { TrendChart } from '../charts'
import { day, money, qty, time, useApi, useApp, useLabel } from '../lib'
import { Badge, Card, Empty, Loading, Page } from '../ui'

export const Stat = ({ label, value, sub }: any) => <div className="rounded-xl border border-line bg-white px-4 py-3"><div className="text-sm font-semibold text-mute">{label}</div><div className="text-2xl font-bold">{value}</div>{sub && <div className="text-sm text-mute">{sub}</div>}</div>

export default function Dashboard() {
  const { t, can } = useApp(), l = useLabel()
  const { data: d, error, reload } = useApi('/dashboard')
  if (!d) return <Loading error={error} retry={reload} />
  const alerts = d.low.length + d.expiring.length
  return <Page title={t('Today', 'আজ')} sub={day(new Date().toISOString())}>
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {d.income && <><Stat label={t("Today's income", 'আজকের আয়')} value={money(d.income.today)} sub={`${t('Collected', 'আদায়')} ${money(d.income.collected_today)}`} /><Stat label={t('This month', 'এই মাসের আয়')} value={money(d.income.month)} /><Stat label={t('Total due', 'মোট বকেয়া')} value={money(d.income.due)} /></>}
      <Stat label={t("Today's appointments", 'আজকের অ্যাপয়েন্টমেন্ট')} value={d.appointments.length} sub={`${t('Waiting', 'অপেক্ষায়')} ${d.appointments.filter((a: any) => a.status === 'arrived').length}`} />
      {!d.income && <><Stat label={t('Due in 7 days', 'আগামী ৭ দিনে ডিউ')} value={d.due_count} /><Stat label={t('Overdue', 'মেয়াদোত্তীর্ণ')} value={d.overdue_count} /></>}
    </div>
    {d.care.review > 0 && can('invoice.read') && <Link to="/online-payments" className="block rounded-lg bg-danger-tint px-4 py-2 font-semibold text-danger underline">{t(`${d.care.review} online payment(s) need attention`, `${d.care.review}টি অনলাইন পেমেন্ট দেখা দরকার`)}</Link>}
    <div className="flex flex-wrap gap-2">{([['/bookings', t('Online requests waiting', 'অনলাইন অনুরোধ অপেক্ষায়'), d.care.bookings], ['/grooming', t('Grooming today', 'আজকের গ্রুমিং'), d.care.grooming], ['/boarding', t('Pets staying', 'বোর্ডিংয়ে আছে'), d.care.boarding]] as [string, string, number][]).map(([to, a, n]) => <Link key={to} to={to} className={`rounded-lg border px-4 py-2 font-semibold hover:border-brand ${to === '/bookings' && n ? 'border-warn bg-warn-tint text-warn' : 'border-line bg-white'}`}>{a}: {n}</Link>)}</div>
    <div className="grid items-start gap-4 lg:grid-cols-[3fr_2fr]">
      <div className="min-w-0 space-y-4">
        <Card title={t('Appointments today', 'আজকের অ্যাপয়েন্টমেন্ট')} pad={false} actions={<Link className="font-semibold text-brand underline" to="/calendar">{t('Open calendar', 'ক্যালেন্ডার')}</Link>}>{d.appointments.length ? <table className="t"><tbody>{d.appointments.map((a: any) => <tr key={a.id}><td className="font-semibold">{time(a.starts_at)}</td><td><Link className="font-semibold text-brand hover:underline" to={`/pets/${a.pet_id}`}>{a.pet_name}</Link><div className="text-sm text-mute">{a.client_name}</div></td><td className="max-sm:hidden">{l(a.type)}<div className="text-sm text-mute">{t('Dr.', 'ডা.')} {a.doctor_name}</div></td><td className="n"><Badge v={a.status} /></td></tr>)}</tbody></table> : <Empty>{t('No appointments today', 'আজ কোনো অ্যাপয়েন্টমেন্ট নেই')}</Empty>}</Card>
        {d.trend && <Card title={t('Income, last 30 days', 'গত ৩০ দিনের আয়')}><TrendChart rows={d.trend} /></Card>}
        {d.top && <Card title={t('Top 10 products, last 30 days', 'শীর্ষ ১০ পণ্য, গত ৩০ দিন')} pad={false}>{d.top.length ? <table className="t"><thead><tr><th>{t('Product', 'পণ্য')}</th><th className="n">{t('Sold', 'বিক্রি')}</th><th className="n">{t('Income', 'আয়')}</th></tr></thead><tbody>{d.top.map((p: any) => <tr key={p.name}><td>{p.name}</td><td className="n">{qty(p.qty)} {p.base_unit}</td><td className="n">{money(p.amount)}</td></tr>)}</tbody></table> : <Empty>{t('No sales yet', 'এখনো বিক্রি নেই')}</Empty>}</Card>}
      </div>
      <div className="min-w-0 space-y-4">
        <section className={`rounded-xl border ${alerts ? 'border-danger bg-danger-tint' : 'border-line bg-white'}`}><h2 className={`px-4 pt-3 font-bold ${alerts ? 'text-danger' : ''}`}>{alerts ? '⚠ ' : ''}{t('Stock warnings', 'স্টক সতর্কতা')}</h2>{alerts ? <ul className="max-h-72 overflow-y-auto px-4 pt-1 pb-3">
          {d.expiring.map((b: any) => <li key={'e' + b.id} className="flex justify-between gap-3 border-b border-danger/20 py-1.5 last:border-0"><span><b>{b.name}</b> <span className="text-sm">[{b.batch_no}] {qty(b.quantity)} {b.base_unit}</span></span><span className="shrink-0 text-sm font-semibold text-danger">{b.expired ? t('Expired', 'মেয়াদ শেষ') : t('Expires', 'মেয়াদ')} {day(b.expiry)}</span></li>)}
          {d.low.map((p: any) => <li key={'l' + p.id} className="flex justify-between gap-3 border-b border-danger/20 py-1.5 last:border-0"><b>{p.name}</b><span className="shrink-0 text-sm font-semibold text-danger">{t('Low stock', 'কম স্টক')}: {qty(p.stock)} {p.base_unit}</span></li>)}</ul> : <Empty>{t('Stock is fine', 'স্টক ঠিক আছে')}</Empty>}</section>
        <Card title={t('Due in the next 7 days', 'আগামী ৭ দিনে ডিউ')} pad={false} actions={<Link to="/trackers" className="font-semibold text-brand underline">{t('Overdue', 'মেয়াদোত্তীর্ণ')} ({d.overdue_count})</Link>}>{d.dues.length ? <table className="t"><tbody>{d.dues.map((x: any) => <tr key={x.kind + x.ref_id}><td><Link className="font-semibold text-brand hover:underline" to={`/pets/${x.pet_id}`}>{x.pet_name}</Link><div className="text-sm text-mute">{x.kind === 'checkup' ? l('checkup') : x.name}</div></td><td className="n">{day(x.due_on)}</td></tr>)}</tbody></table> : <Empty>{t('Nothing due', 'কিছু ডিউ নেই')}</Empty>}</Card>
        {can('invoice.read') && <Card title={t('Money owed', 'বকেয়ার তালিকা')} pad={false}>{d.receivables.length ? <table className="t"><tbody>{d.receivables.map((c: any) => <tr key={c.client_id ?? 0}><td>{c.client_id ? <Link className="font-semibold text-brand hover:underline" to={`/clients/${c.client_id}`}>{c.name}</Link> : t('Walk-in', 'খুচরা ক্রেতা')}<div className="text-sm text-mute">{c.phone}</div></td><td className="n font-semibold">{money(c.due)}</td></tr>)}</tbody></table> : <Empty>{t('No dues', 'কোনো বকেয়া নেই')}</Empty>}</Card>}
      </div></div></Page>
}
