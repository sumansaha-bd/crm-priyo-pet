import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'

/* ---------- API ---------- */
export class ApiError extends Error {
  constructor(public status: number, public detail: any) { super(detail?.en || 'Error') }
}
export async function api(path: string, method = 'GET', body?: any): Promise<any> {
  const form = body instanceof FormData
  let r: Response
  try {
    r = await fetch('/api' + path, { method, body: form ? body : body === undefined ? undefined : JSON.stringify(body), headers: body === undefined || form ? {} : { 'Content-Type': 'application/json' } })
  } catch { throw new ApiError(0, { en: 'No connection to the server', bn: 'সার্ভারের সাথে সংযোগ নেই' }) }
  const data = await r.json().catch(() => null)
  if (!r.ok) {
    if (r.status === 401 && !path.startsWith('/auth/')) window.dispatchEvent(new Event('signed-out'))
    throw new ApiError(r.status, data?.detail ?? (r.status === 413 ? { en: 'The file is too large. Choose one under 4 MB', bn: 'ফাইলটি বেশি বড়। ৪ MB-এর কম আকারের ফাইল দিন' } : null) ?? { en: `Server error (${r.status})`, bn: `সার্ভার সমস্যা (${r.status})` })
  }
  return data
}
/** Load data; ignores answers that arrive after a newer request. */
export function useApi<T = any>(path: string | null) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const seq = useRef(0)
  const reload = useCallback(async () => {
    const n = ++seq.current
    if (!path) { setData(null); return }
    try { const d = await api(path); if (n === seq.current) { setData(d); setError(null) } }
    catch (e) { if (n === seq.current) setError(e as ApiError) }
  }, [path])
  useEffect(() => { reload(); return () => { seq.current++ } }, [reload])
  return { data, error, reload, setData }
}
export function useDebounced<T>(v: T, ms = 250) {
  const [d, set] = useState(v)
  useEffect(() => { const t = setTimeout(() => set(v), ms); return () => clearTimeout(t) }, [v, ms])
  return d
}

/* ---------- app context: language, user, toasts ---------- */
export type User = { id: number; name: string; email: string; role: string; perms: string[]; totp_enabled: boolean; must_enroll_2fa: boolean }
type Ctx = { lang: 'bn' | 'en'; setLang: (l: 'bn' | 'en') => void; t: (en: string, bn: string) => string; user: User | null; setUser: (u: User | null) => void; can: (p: string) => boolean; toast: (m: string, bad?: boolean) => void; fail: (e: any) => void; clinic: any }
const C = createContext<Ctx>(null as any)
export const useApp = () => useContext(C)

export function AppProvider({ children, portal }: { children: ReactNode; portal?: boolean }) {
  const [lang, setL] = useState<'bn' | 'en'>(() => localStorage.getItem('lang') === 'en' ? 'en' : 'bn')
  const [user, setUser] = useState<User | null>(null)
  const [ready, setReady] = useState(false)
  const [clinic, setClinic] = useState<any>(null)
  const [msgs, setMsgs] = useState<{ id: number; m: string; bad?: boolean }[]>([])
  const setLang = (l: 'bn' | 'en') => { localStorage.setItem('lang', l); setL(l) }
  const toast = useCallback((m: string, bad?: boolean) => {
    const id = Date.now() + Math.random()
    setMsgs(x => [...x, { id, m, bad }]); setTimeout(() => setMsgs(x => x.filter(y => y.id !== id)), bad ? 7000 : 3500)
  }, [])
  useEffect(() => { document.documentElement.lang = lang }, [lang])
  useEffect(() => {
    if (portal) { setReady(true); return }
    api('/auth/me').then(setUser).catch(() => { }).finally(() => setReady(true))
    const out = () => setUser(null)
    window.addEventListener('signed-out', out); return () => window.removeEventListener('signed-out', out)
  }, [])
  const uid = user && !user.must_enroll_2fa ? user.id : 0
  useEffect(() => { if (uid) api('/settings/public').then(setClinic).catch(() => { }) }, [uid])
  const v: Ctx = { lang, setLang, user, setUser, toast, clinic, t: (en, bn) => lang === 'bn' ? bn : en, can: p => !!user?.perms.includes(p), fail: e => toast(e?.detail?.[lang] || e?.message || 'Error', true) }
  return <C.Provider value={v}>{ready && children}
    <div role="status" className="fixed bottom-4 left-1/2 z-[60] flex w-[min(92vw,440px)] -translate-x-1/2 flex-col gap-2">
      {msgs.map(x => <div key={x.id} className={`rounded-lg px-4 py-2.5 text-white shadow-lg ${x.bad ? 'bg-danger' : 'bg-ink'}`}>{x.m}</div>)}
    </div></C.Provider>
}
/** Run an action once at a time; report errors; true when it worked. */
export function useAction() {
  const { fail, toast } = useApp()
  const [busy, setBusy] = useState(false)
  const run = async (fn: () => Promise<any>, ok?: string) => {
    if (busy) return false
    setBusy(true)
    try { await fn(); if (ok) toast(ok); return true } catch (e) { fail(e); return false } finally { setBusy(false) }
  }
  return { busy, run }
}

/* ---------- formats ---------- */
const Z = 'Asia/Dhaka'
const parse = (s: string) => new Date(s.length === 10 ? s + 'T00:00:00+06:00' : s)
export const money = (x: any) => '৳' + Number(x || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })
export const qty = (x: any) => Number(x || 0).toLocaleString('en-IN', { maximumFractionDigits: 3 })
export const day = (s?: string | null) => s ? parse(s).toLocaleDateString('en-GB', { timeZone: Z, day: '2-digit', month: 'short', year: 'numeric' }) : '-'
export const time = (s: string) => parse(s).toLocaleTimeString('en-GB', { timeZone: Z, hour: '2-digit', minute: '2-digit' })
export const isoDay = (s?: string) => (s ? parse(s) : new Date()).toLocaleDateString('en-CA', { timeZone: Z })
export const addDays = (d: string, n: number) => { const x = new Date(d + 'T12:00:00Z'); x.setUTCDate(x.getUTCDate() + n); return x.toISOString().slice(0, 10) }
export const L: Record<string, [string, string]> = {
  dog: ['Dog', 'কুকুর'], cat: ['Cat', 'বিড়াল'], other: ['Other', 'অন্যান্য'], all: ['All', 'সব'], male: ['Male', 'পুরুষ'], female: ['Female', 'স্ত্রী'], unknown: ['Unknown', 'অজানা'],
  scheduled: ['Scheduled', 'নির্ধারিত'], arrived: ['Arrived', 'এসেছে'], in_progress: ['In progress', 'চলছে'], completed: ['Completed', 'সম্পন্ন'], cancelled: ['Cancelled', 'বাতিল'], no_show: ['No show', 'আসেনি'],
  consultation: ['Consultation', 'পরামর্শ'], vaccination: ['Vaccination', 'টিকা'], deworming: ['Deworming', 'কৃমিনাশক'], checkup: ['Checkup', 'চেকআপ'], surgery: ['Surgery', 'সার্জারি'], followup: ['Follow-up', 'ফলো-আপ'], emergency: ['Emergency', 'জরুরি'], vaccine: ['Vaccine', 'টিকা'],
  medicine: ['Medicine', 'ওষুধ'], food: ['Food', 'খাবার'], accessory: ['Accessory', 'অ্যাক্সেসরিজ'], service: ['Service', 'সার্ভিস'],
  unpaid: ['Unpaid', 'অপরিশোধিত'], partial: ['Part paid', 'আংশিক'], paid: ['Paid', 'পরিশোধিত'], returned: ['Returned', 'ফেরত'],
  cash: ['Cash', 'নগদ'], bkash: ['bKash', 'bKash'], nagad: ['Nagad', 'Nagad'], card: ['Card', 'কার্ড'],
  purchase: ['Purchase', 'ক্রয়'], sale: ['Sale', 'বিক্রি'], return: ['Return', 'ফেরত'], damage: ['Damage', 'নষ্ট'], adjustment: ['Adjustment', 'সমন্বয়'],
  doctor: ['Doctor', 'ডাক্তার'], reception: ['Reception', 'রিসেপশন'], manager: ['Manager', 'ম্যানেজার'], admin: ['Admin', 'অ্যাডমিন'], superadmin: ['Super admin', 'সুপার অ্যাডমিন'],
  queued: ['Queued', 'অপেক্ষায়'], sending: ['Sending', 'যাচ্ছে'], sent: ['Sent', 'পাঠানো'], delivered: ['Delivered', 'পৌঁছেছে'], read: ['Read', 'পড়া হয়েছে'], failed: ['Failed', 'ব্যর্থ'], simulated: ['Test only', 'শুধু পরীক্ষা'], blocked: ['Blocked', 'আটকানো'],
  transfer: ['Branch transfer', 'শাখা বদল'], points: ['Points', 'পয়েন্ট'], online: ['Online', 'অনলাইন'], sslcommerz: ['Card or mobile banking (SSLCommerz)', 'কার্ড বা মোবাইল ব্যাংকিং (SSLCommerz)'],
  grooming: ['Grooming', 'গ্রুমিং'], boarding: ['Boarding', 'বোর্ডিং'], reserved: ['Reserved', 'রিজার্ভ'], checked_in: ['Staying', 'আছে'], checked_out: ['Left', 'চলে গেছে'],
  pending: ['Waiting', 'অপেক্ষায়'], confirmed: ['Confirmed', 'নিশ্চিত'], declined: ['Declined', 'নেওয়া যায়নি'], initiated: ['Not finished', 'অসম্পূর্ণ'], review: ['Needs attention', 'দেখা দরকার'], resolved: ['Settled by hand', 'হাতে মীমাংসা'],
  fed: ['Fed', 'খাওয়ানো হয়েছে'], walk: ['Walked', 'হাঁটানো হয়েছে'], note: ['Note', 'নোট'], small: ['Small', 'ছোট'], medium: ['Medium', 'মাঝারি'], large: ['Large', 'বড়'],
  earn: ['Earned', 'অর্জিত'], redeem: ['Used', 'ব্যবহৃত'], refund: ['Given back', 'ফেরত'], adjust: ['Adjusted', 'সমন্বয়'],
  whatsapp: ['WhatsApp', 'হোয়াটসঅ্যাপ'], email: ['Email', 'ইমেইল'], sms: ['SMS', 'এসএমএস'], xray: ['X-ray', 'এক্স-রে'], lab: ['Lab', 'ল্যাব'],
}
export const useLabel = () => { const { lang } = useApp(); return (k: string) => L[k]?.[lang === 'bn' ? 1 : 0] ?? k }
