import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, useAction, useApp } from '../lib'
import { Btn, Card, Field, Input, Page, useForm } from '../ui'

export function Login() {
  const { t, lang, setLang, setUser } = useApp()
  const { busy, run } = useAction(), f = useForm({ email: '', password: '', code: '' }), nav = useNavigate()
  const [need, setNeed] = useState(false)
  return <main className="grid min-h-dvh place-items-center bg-brand-dark p-4"><form className="w-full max-w-sm space-y-4 rounded-2xl bg-white p-7" onSubmit={e => { e.preventDefault(); run(async () => { const r = await api('/auth/login', 'POST', f.v); if (r.need_code) setNeed(true); else { setUser(r); if (r.role === 'superadmin') nav('/super') } }) }}>
    <div className="flex items-center gap-3"><img src="/icon.svg" alt="" className="size-12" /><h1 className="text-lg leading-snug font-bold">{t('Priyo Pet & Vet Care', 'প্রিয় পেট অ্যান্ড ভেট কেয়ার')}</h1></div>
    {!need ? <><Field label={t('Email', 'ইমেইল')}><Input type="email" autoComplete="username" required autoFocus {...f.bind('email')} /></Field><Field label={t('Password', 'পাসওয়ার্ড')}><Input type="password" autoComplete="current-password" required {...f.bind('password')} /></Field></>
      : <Field label={t('6-digit code', '৬ সংখ্যার কোড')} hint={t('From your authenticator app', 'আপনার অথেনটিকেটর অ্যাপ থেকে')}><Input inputMode="numeric" autoComplete="one-time-code" required autoFocus {...f.bind('code')} /></Field>}
    <Btn kind="primary" type="submit" disabled={busy} className="w-full">{t('Sign in', 'লগইন করুন')}</Btn>
    <button type="button" className="w-full text-sm font-semibold text-brand underline" onClick={() => setLang(lang === 'bn' ? 'en' : 'bn')}>{lang === 'bn' ? 'English' : 'বাংলা'}</button>
  </form></main>
}

export function Account() {
  const { t, user, setUser } = useApp()
  const { busy, run } = useAction(), f = useForm({ current: '', new: '' })
  const [s, setS] = useState<any>(null), [code, setCode] = useState('')
  return <Page title={t('My account', 'আমার অ্যাকাউন্ট')} sub={`${user!.name}, ${user!.email}`}>
    <Card title={t('Two-step verification', '২-ধাপ যাচাই')}>
      {user!.totp_enabled ? <p className="font-semibold text-ok">✓ {t('On', 'চালু আছে')}</p> : !s ? <><p className="mb-3">{user!.must_enroll_2fa ? t('Admin accounts must turn this on before using the system.', 'অ্যাডমিন অ্যাকাউন্টে এটি চালু না করলে সিস্টেম ব্যবহার করা যাবে না।') : t('Adds a code from your phone at sign-in.', 'লগইনের সময় ফোনের কোডও লাগবে।')}</p><Btn kind="primary" disabled={busy} onClick={() => run(async () => setS(await api('/auth/2fa/setup', 'POST')))}>{t('Turn on', 'চালু করুন')}</Btn></>
        : <form className="space-y-3" onSubmit={e => { e.preventDefault(); run(async () => setUser(await api('/auth/2fa/enable', 'POST', { code })), t('Two-step verification is on', '২-ধাপ যাচাই চালু হয়েছে')) }}><p>{t('Scan with Google Authenticator or a similar app, then enter the code.', 'Google Authenticator বা এমন অ্যাপ দিয়ে স্ক্যান করে কোডটি লিখুন।')}</p><img src={s.qr} alt="QR" /><p className="text-sm break-all text-mute">{s.secret}</p><Field label={t('6-digit code', '৬ সংখ্যার কোড')}><Input inputMode="numeric" required value={code} onChange={e => setCode(e.target.value)} /></Field><Btn kind="primary" type="submit" disabled={busy}>{t('Confirm', 'নিশ্চিত করুন')}</Btn></form>}
    </Card>
    <Card title={t('Change password', 'পাসওয়ার্ড পরিবর্তন')}><form className="max-w-sm space-y-3" onSubmit={e => { e.preventDefault(); run(async () => { await api('/auth/password', 'POST', f.v); f.set({ current: '', new: '' }) }, t('Password changed', 'পাসওয়ার্ড বদলেছে')) }}><Field label={t('Current password', 'বর্তমান পাসওয়ার্ড')}><Input type="password" required autoComplete="current-password" {...f.bind('current')} /></Field><Field label={t('New password', 'নতুন পাসওয়ার্ড')} hint={t('At least 10 characters', 'কমপক্ষে ১০ অক্ষর')}><Input type="password" required minLength={10} autoComplete="new-password" {...f.bind('new')} /></Field><Btn kind="primary" type="submit" disabled={busy}>{t('Change password', 'পাসওয়ার্ড বদলান')}</Btn></form></Card>
  </Page>
}
