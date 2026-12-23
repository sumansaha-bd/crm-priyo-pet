import { lazy, StrictMode, Suspense, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { BarChart3, Bed, Boxes, Building2, Globe, Scissors, ShieldCheck, Star, CalendarDays, FileText, History, Home, LogOut, Menu, MessageSquare, Settings as Cog, Syringe, Users as People, UserCog, Wallet } from 'lucide-react'
import './index.css'
import { api, AppProvider, useApp, useLabel } from './lib'
import { ClientLookup, Select } from './ui'
import { Account, Login } from './pages/auth'
import Dashboard from './pages/dashboard'
import { ClientPage, Clients, PetPage } from './pages/clients'
import Calendar from './pages/calendar'
import VisitPage from './pages/visit'
import Trackers from './pages/trackers'
import { Cash, InvoicePage, Invoices, NewInvoice, OnlinePayments } from './pages/billing'
import { Inventory, ProductPage } from './pages/inventory'
import { Boarding, Grooming } from './pages/care'
import { Bookings } from './pages/bookings'
import { Loyalty } from './pages/loyalty'
import SuperPanel from './pages/super'
import { Audit, Branches, Messages, Reports, SettingsPage, Users } from './pages/admin'

const Portal = lazy(() => import('./pages/portal'))

/** The branch cookie is only a preference; the server checks it against the role. */
function BranchPicker() {
  const { t, lang, clinic, user } = useApp(), { pathname } = useLocation()
  if (!clinic || clinic.branches.length < 2) return null
  const name = (b: any) => lang === 'bn' && b.name_bn || b.name, mine = clinic.branches.find((b: any) => b.id === clinic.branch_id)
  if (!['manager', 'admin', 'superadmin'].includes(user!.role)) return <span className="ml-auto hidden font-semibold sm:block">{mine && name(mine)}</span>
  const wide = ['/', '/reports'].includes(pathname), all = wide && document.cookie.includes('priyo_branch=all')
  return <div className="ml-auto"><Select aria-label={t('Branch', 'শাখা')} className="!w-auto max-w-40" value={all ? 'all' : clinic.branch_id} onChange={e => { document.cookie = `priyo_branch=${e.target.value}; path=/; max-age=31536000; samesite=lax`; location.reload() }} opts={[...(wide ? [['all', t('All branches', 'সব শাখা')] as [string, string]] : []), ...clinic.branches.map((b: any) => [b.id, name(b)] as [number, string])]} /></div>
}

function Shell() {
  const { t, lang, setLang, user, setUser, can, clinic } = useApp()
  const l = useLabel(), nav = useNavigate(), loc = useLocation()
  const [open, setOpen] = useState(false)
  useEffect(() => { setOpen(false); window.scrollTo(0, 0) }, [loc.pathname])
  if (!user) return <Login />
  if (user.must_enroll_2fa) return <main className="mx-auto max-w-xl p-5"><Account /></main>
  const items: [string, string, any, boolean][] = [
    ['/super', t('Super admin', 'সুপার অ্যাডমিন'), ShieldCheck, can('super.manage')], ['/', t('Dashboard', 'ড্যাশবোর্ড'), Home, true], ['/calendar', t('Appointments', 'অ্যাপয়েন্টমেন্ট'), CalendarDays, true], ['/clients', t('Clients & pets', 'ক্লায়েন্ট ও পেট'), People, true], ['/trackers', t('Vaccines & deworming', 'টিকা ও কৃমিনাশক'), Syringe, true],
    ['/bookings', t('Online bookings', 'অনলাইন বুকিং'), Globe, true], ['/grooming', t('Grooming', 'গ্রুমিং'), Scissors, true], ['/boarding', t('Boarding', 'বোর্ডিং'), Bed, true], ['/loyalty', t('Points & membership', 'পয়েন্ট ও মেম্বারশিপ'), Star, can('invoice.read')],
    ['/invoices', t('Invoices', 'ইনভয়েস'), FileText, can('invoice.read')], ['/cash', t('Cash closing', 'ক্যাশ ক্লোজিং'), Wallet, can('cash.read')], ['/inventory', t('Inventory', 'ইনভেন্টরি'), Boxes, true], ['/messages', t('Messages', 'মেসেজ'), MessageSquare, can('message.send')],
    ['/reports', t('Reports', 'রিপোর্ট'), BarChart3, can('report.read')], ['/users', t('Users', 'ইউজার'), UserCog, can('user.manage')], ['/branches', t('Branches', 'শাখা'), Building2, can('branch.manage')], ['/audit', t('Audit log', 'অডিট লগ'), History, can('audit.read')], ['/settings', t('Settings', 'সেটিংস'), Cog, can('settings.write')]]
  return <div className="min-h-dvh lg:pl-60">
    {open && <div className="fixed inset-0 z-40 bg-ink/50 lg:hidden" onClick={() => setOpen(false)} />}
    <nav aria-label={t('Main', 'মূল মেনু')} className={`fixed inset-y-0 left-0 z-50 flex w-60 flex-col overflow-y-auto bg-brand-dark text-white lg:visible lg:translate-x-0 ${open ? '' : 'invisible -translate-x-full'}`}>
      <div className="flex items-center gap-2.5 px-4 py-4"><img src="/icon.svg" alt="" className="size-9 rounded-lg ring-1 ring-white/25" /><b className="leading-tight">{clinic?.[lang === 'bn' ? 'clinic_name_bn' : 'clinic_name'] || 'Priyo Pet CRM'}</b></div>
      <ul className="flex-1 px-2">{items.filter(x => x[3]).map(([to, label, Icon]) => <li key={to}><NavLink to={to} end={to === '/'} className={({ isActive }) => `my-0.5 flex min-h-10 items-center gap-3 rounded-lg px-3 font-semibold ${isActive ? 'bg-gold text-ink' : 'text-white/90 hover:bg-white/10'}`}><Icon size={18} aria-hidden />{label}</NavLink></li>)}</ul>
      <div className="border-t border-white/20 p-3"><NavLink to="/account" className="block rounded-lg px-2 py-1 hover:bg-white/10"><b className="block">{user.name}</b><span className="text-sm text-white/80">{l(user.role)}</span></NavLink>
        <button onClick={async () => { await api('/auth/logout', 'POST').catch(() => { }); setUser(null); nav('/') }} className="mt-1 flex min-h-10 w-full items-center gap-2 rounded-lg px-2 hover:bg-white/10"><LogOut size={16} aria-hidden />{t('Sign out', 'লগআউট')}</button></div>
    </nav>
    <header className="sticky top-0 z-20 flex items-center gap-3 border-b border-line bg-white px-4 py-2.5">
      <button className="rounded-lg p-2 hover:bg-tint lg:hidden" aria-label={t('Menu', 'মেনু')} onClick={() => setOpen(true)}><Menu /></button>
      <div className="w-full max-w-md"><ClientLookup onPick={c => nav(`/clients/${c.id}`)} /></div>
      <BranchPicker />
      <button className={`${(clinic?.branches.length ?? 0) > 1 ? '' : 'ml-auto '}min-h-10 rounded-lg border border-[#a9b7b2] px-3 font-semibold hover:bg-tint`} onClick={() => setLang(lang === 'bn' ? 'en' : 'bn')}>{lang === 'bn' ? 'English' : 'বাংলা'}</button>
    </header>
    <main className="mx-auto max-w-[1280px] p-4 lg:p-6"><Routes>
      <Route path="/" element={<Dashboard />} /><Route path="/clients" element={<Clients />} /><Route path="/clients/:id" element={<ClientPage />} /><Route path="/pets/:id" element={<PetPage />} />
      <Route path="/calendar" element={<Calendar />} /><Route path="/visits/:id" element={<VisitPage />} /><Route path="/trackers" element={<Trackers />} />
      <Route path="/invoices" element={<Invoices />} /><Route path="/invoices/new" element={<NewInvoice />} /><Route path="/invoices/:id" element={<InvoicePage />} /><Route path="/cash" element={<Cash />} />
      <Route path="/inventory" element={<Inventory />} /><Route path="/inventory/:id" element={<ProductPage />} /><Route path="/messages" element={<Messages />} /><Route path="/reports" element={<Reports />} />
      <Route path="/bookings" element={<Bookings />} /><Route path="/grooming" element={<Grooming />} /><Route path="/boarding" element={<Boarding />} /><Route path="/loyalty" element={<Loyalty />} /><Route path="/online-payments" element={<OnlinePayments />} /><Route path="/branches" element={<Branches />} />
      {can('super.manage') && <Route path="/super" element={<SuperPanel />} />}<Route path="/users" element={<Users />} /><Route path="/audit" element={<Audit />} /><Route path="/settings" element={<SettingsPage />} /><Route path="/account" element={<Account />} /><Route path="*" element={<Navigate to="/" replace />} />
    </Routes></main></div>
}
const isPortal = /^\/portal(\/|$)/.test(location.pathname)
createRoot(document.getElementById('root')!).render(<StrictMode><BrowserRouter>{isPortal ? <AppProvider portal><Suspense><Portal /></Suspense></AppProvider> : <AppProvider><Shell /></AppProvider>}</BrowserRouter></StrictMode>)
