/**
 * End-of-month forecast (deterministic, explainable). Mirrors backend/app/analytics.py.
 * level = 0.45·MA7 + 0.30·weighted average 28 d (linear weights) + 0.25·linear trend 28 d;
 * day-by-day projection × weekday index. Scenarios: ± 1.28·σ (P10/P90). Reliability: backtest (MAPE).
 */
import type { Db, Money } from './types'
import { expenseOccurrences, monthStart, pnl, revenueOf, sum } from './analytics'
import { RETURNING, WITH_CARRIER, netDue, outstanding } from './rules'
import { isoDay } from '../lib/format'

const DAY = 864e5
const addDays = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n)
const mean = (a: number[]) => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : 0)

export function dailyRevenue(db: Db): Map<string, number> {
  const m = new Map<string, number>()
  for (const o of Object.values(db.orders)) if (o.status === 'delivered' && o.deliveredAt) { const k = isoDay(new Date(o.deliveredAt)); m.set(k, (m.get(k) ?? 0) + revenueOf(o)) }
  return m
}
/** Daily series of the `n` days strictly before `end`. */
const series = (m: Map<string, number>, end: Date, n: number) => Array.from({ length: n }, (_, i) => { const d = addDays(end, i - n); return { d, v: m.get(isoDay(d)) ?? 0 } })

export function model(daily: Map<string, number>, today: Date) {
  const first = [...daily.keys()].sort()[0]
  const avail = first ? Math.max(0, Math.round((+today - +new Date(`${first}T00:00`)) / DAY)) : 0
  const n = Math.min(28, avail), s = series(daily, today, n).map(x => x.v)
  const ma7 = mean(s.slice(-7)), wma = s.length ? sum(s.map((v, i) => v * (i + 1)), x => x) / ((s.length * (s.length + 1)) / 2) : 0
  const mx = (s.length - 1) / 2, my = mean(s)
  const den = sum(s.map((_, i) => (i - mx) ** 2), x => x), slope = den ? sum(s.map((v, i) => (i - mx) * (v - my)), x => x) / den : 0
  const seasonal = avail >= 56
  const hist = series(daily, today, Math.min(avail, 84)), g = mean(hist.map(x => x.v)) || 1
  const idx = Array.from({ length: 7 }, (_, k) => (seasonal ? mean(hist.filter(x => x.d.getDay() === k).map(x => x.v)) / g : 1))
  const trendAt = (h: number) => Math.max(0, my + slope * (s.length - 1 - mx + Math.min(h, 14))) // trend frozen after 14 days
  const at = (d: Date) => { const h = Math.round((+d - +today) / DAY) + 1; return Math.max(0, (0.45 * ma7 + 0.3 * wma + 0.25 * trendAt(h)) * idx[d.getDay()]) }
  const sigma = Math.sqrt(mean(s.map((v, i) => (v - my * idx[addDays(today, i - s.length).getDay()]) ** 2)))
  return { at, sigma, ma7, wma, slope, seasonal, idx, history: avail }
}
export interface Scenario { key: 'conservative' | 'expected' | 'optimistic'; label: string; revenue: Money; expenses: Money; profit: Money }
export function forecast(db: Db, offset: 0 | 1, now = new Date()) {
  const daily = dailyRevenue(db), today = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  const from = monthStart(now, offset), to = monthStart(now, offset + 1), m = model(daily, today)
  const points: { date: Date; actual: number | null; proj: number | null; low: number | null; high: number | null }[] = []
  let cum = 0, exp = 0, k = 0
  for (let d = new Date(from); d < to; d = addDays(d, 1)) {
    if (d < today) { cum += daily.get(isoDay(d)) ?? 0; exp = cum; points.push({ date: new Date(d), actual: cum, proj: null, low: null, high: null }); continue }
    const real = isoDay(d) === isoDay(today) ? daily.get(isoDay(d)) ?? 0 : 0
    if (!k && points.length) { const l = points[points.length - 1]; l.proj = l.low = l.high = cum }
    exp += Math.max(real, m.at(d)); k++
    const band = 1.28 * m.sigma * Math.sqrt(k)
    points.push({ date: new Date(d), actual: null, proj: exp, low: Math.max(cum, exp - band), high: exp + band })
  }
  const realized = offset === 0 ? pnl(db, { from, to }).revenue : 0
  const band = 1.28 * m.sigma * Math.sqrt(k)
  // Expenses: planned fixed costs of the month + variable costs observed over 60 days, relative to revenue.
  const w = pnl(db, { from: new Date(+now - 60 * DAY), to: now })
  const varRatio = w.revenue ? (w.cogs + w.deliveryFees + w.returnFees + w.damaged + w.variable) / w.revenue : 0
  const fixed = sum(expenseOccurrences(db, { from, to }).filter(x => x.e.kind === 'fixed'), x => x.amount)
  const actual = offset === 0 ? pnl(db, { from, to }) : undefined
  const actVar = actual ? actual.cogs + actual.deliveryFees + actual.returnFees + actual.damaged + actual.gaps + actual.variable : 0
  const sc = (key: Scenario['key'], label: string, revenue: Money): Scenario => { const expenses = fixed + actVar + Math.max(0, revenue - realized) * varRatio; return { key, label, revenue, expenses, profit: revenue - expenses } }
  const scenarios = [sc('conservative', 'Conservative', Math.max(realized, exp - band)), sc('expected', 'Expected', Math.max(realized, exp)), sc('optimistic', 'Optimistic', Math.max(realized, exp + band))]
  const bt = backtest(daily, now)
  const mape = mean(bt.map(b => b.err))
  const confidence = !bt.length ? 'Not enough data' : mape < 0.1 ? 'High' : mape < 0.2 ? 'Medium' : 'Low'
  const recent = Object.values(db.orders).filter(o => +new Date(o.createdAt) > +now - 60 * DAY && o.collectedAt)
  const del = recent.filter(o => o.status === 'delivered').length, ret = recent.filter(o => RETURNING.includes(o.status) || o.status === 'returned').length
  const all = Object.values(db.orders)
  return { from, to, points, scenarios, realized, model: m, backtest: bt, mape, confidence, remaining: k, varRatio, fixed, deliveryRate: del + ret ? del / (del + ret) : 0, pending: sum(all, outstanding), inTransit: sum(all.filter(o => WITH_CARRIER.includes(o.status)), netDue) }
}
/** Replays the model on days 10, 15, 20 and 25 of the last three full months, with no later data. */
export function backtest(daily: Map<string, number>, now: Date) {
  const out: { cut: Date; predicted: number; real: number; err: number }[] = []
  for (let off = -3; off < 0; off++) for (const day of [10, 15, 20, 25]) {
    const from = monthStart(now, off), to = monthStart(now, off + 1), cut = new Date(from.getFullYear(), from.getMonth(), day)
    const past = new Map([...daily].filter(([k]) => k < isoDay(cut)))
    const m = model(past, cut); if (m.history < 14) continue
    let p = 0, real = 0
    for (let d = new Date(from); d < to; d = addDays(d, 1)) { const v = daily.get(isoDay(d)) ?? 0; real += v; p += d < cut ? v : m.at(d) }
    if (real) out.push({ cut, predicted: p, real, err: Math.abs(p - real) / real })
  }
  return out
}
