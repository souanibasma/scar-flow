const n0 = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 0 })
const n1 = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 1 })
const n3 = new Intl.NumberFormat('en-GB', { minimumFractionDigits: 3, maximumFractionDigits: 3 })
// thousands separated by a no-break space, decimals by a point (154.000 DT, as on scartn.shop)
const fm = (f: Intl.NumberFormat, v: number) => f.format(v).replace(/,/g, '\u00a0')
export const num = (v: number) => fm(n0, v)
export const num1 = (v: number) => fm(n1, v)
export const dt = (m: number) => `${fm(n3, m / 1000)} DT`
export const dt0 = (m: number) => `${fm(n0, Math.round(m / 1000) || 0)} DT`
/** Axis ticks */
export const kdt = (m: number) => { const v = m / 1000; return Math.abs(v) >= 1000 ? `${fm(n1, v / 1000)} k` : fm(n0, v) }
export const pct = (v: number, d = 1) => `${(Number.isFinite(v) ? v * 100 : 0).toFixed(d)}%`
const D = (o: Intl.DateTimeFormatOptions) => { const f = new Intl.DateTimeFormat('en-GB', o); return (s: string | Date) => f.format(new Date(s)) }
export const date = D({ day: '2-digit', month: 'short', year: 'numeric' })
export const dateTime = D({ day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })
export const dayShort = D({ day: '2-digit', month: 'short' })
export const monthName = D({ month: 'long', year: 'numeric' })
export const monthShort = D({ month: 'short' })
export const ago = (s: string) => {
  const h = (Date.now() - +new Date(s)) / 36e5
  return h < 1 ? `${Math.max(1, Math.round(h * 60))} min ago` : h < 24 ? `${Math.round(h)} h ago` : `${Math.round(h / 24)} d ago`
}
export const days = (s: string, to = Date.now()) => Math.floor((to - +new Date(s)) / 864e5)
/** '154', '154,5' or '154.500' → millimes */
export const parseDT = (s: string) => Math.round(Number(String(s).replace(/\s/g, '').replace(',', '.')) * 1000)
export const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)
export const isoDay = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

export type Cell = string | number
/** CSV with “;” and a UTF-8 BOM: opens directly in Excel on a Tunisian/French Windows. */
export function toCSV(head: string[], rows: Cell[][]) {
  const esc = (x: Cell) => {
    let s = typeof x === 'number' ? String(x).replace('.', ',') : x
    if (typeof x === 'string' && /^[=+\-@\t]/.test(s)) s = `'${s}` // neutralizes formula injection
    return /[;"\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
  }
  return '﻿' + [head, ...rows].map(r => r.map(esc).join(';')).join('\r\n')
}
export function downloadCSV(name: string, head: string[], rows: Cell[][]) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([toCSV(head, rows)], { type: 'text/csv;charset=utf-8' }))
  a.download = `scar-flow-${name}-${isoDay(new Date())}.csv`
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 2000)
}
