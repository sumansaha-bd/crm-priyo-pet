/** Works out how much to dispense from dose × times a day × days. Returns null whenever the text is not
 *  clear enough, e.g. a dose in mg for a medicine stocked in tablets: a wrong guess would reach the invoice. */
const alias: Record<string, string> = {
  tab: 'tablet', tabs: 'tablet', tablets: 'tablet', 'ট্যাবলেট': 'tablet', 'ট্যাব': 'tablet', cap: 'capsule', caps: 'capsule', capsules: 'capsule', 'ক্যাপসুল': 'capsule',
  'মিলি': 'ml', 'এমএল': 'ml', pcs: 'pc', piece: 'pc', pieces: 'pc', 'পিস': 'pc', doses: 'dose', vials: 'vial', gm: 'g', gram: 'g', grams: 'g',
}
const norm = (s: any) => String(s ?? '').normalize('NFC').replace(/[০-৯]/g, d => String(d.charCodeAt(0) - 0x9e6)).trim().toLowerCase()
const unit = (s: any) => { const u = norm(s).replace(/\.$/, ''); return alias[u] ?? u }
const divisible = ['ml', 'l', 'g', 'kg', 'mg'] // everything else is handed out whole

function doseIn(dose: any, base: any) {
  const m = norm(dose).replace(/½/g, ' 1/2').replace(/¼/g, ' 1/4').replace(/¾/g, ' 3/4').trim().match(/^(?:(\d+)\s+(?=\d+\s*\/))?(\d+(?:\.\d+)?)(?:\s*\/\s*(\d+))?\s*([^\d\s].*)$/)
  if (!m || !unit(base) || unit(m[4]) !== unit(base)) return null
  return +(m[1] || 0) + +m[2] / (m[3] ? +m[3] : 1)
}

function perDay(times: any) {
  const s = norm(times).replace(/\s/g, '')
  if (/^[01](\+[01])+$/.test(s)) return s.split('+').filter(x => x === '1').length // 2+0+2 could mean two tablets or two doses
  return /^[1-9]$/.test(s) ? +s : null
}

export function rxQty(r: { dose?: any, times_per_day?: any, days?: any }, base: any) {
  const dose = doseIn(r.dose, base), times = perDay(r.times_per_day), days = +norm(r.days)
  if (!dose || !Number.isFinite(dose) || !times || !Number.isInteger(days) || days < 1) return null
  const exact = +(dose * times * days).toFixed(6)
  return { dose, times, days, exact, quantity: divisible.includes(unit(base)) ? Math.ceil(+(exact * 100).toFixed(4)) / 100 : Math.ceil(exact) }
}
