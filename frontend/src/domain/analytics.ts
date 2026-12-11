/** Read-only calculations, mirrored by backend/app/analytics.py (tests/test_parity.py keeps both identical). */
import type { Db, Expense, ISO, Money, Order, Shortage } from './types'
import { available, cod, itemsTotal, netDue, outstanding, PRE_SHIP, RETURNING, variantCost, variantPrice, WITH_CARRIER } from './rules'

export const orders = (db: Db) => Object.values(db.orders).sort((a, b) => (a.createdAt < b.createdAt ? 1 : -1))
export const monthStart = (d: Date | number, off = 0) => { const x = new Date(d); return new Date(x.getFullYear(), x.getMonth() + off, 1) }
export const sum = <T,>(a: T[], f: (x: T) => number) => a.reduce((s, x) => s + f(x), 0)
export interface Range { from: Date; to: Date }
export const within = (s: ISO | undefined, r: Range) => !!s && +new Date(s) >= +r.from && +new Date(s) < +r.to
export const monthRange = (off = 0, now = Date.now()): Range => ({ from: monthStart(now, off), to: monthStart(now, off + 1) })
export const variantName = (db: Db, id: string) => { const v = db.variants[id]; return v ? `${db.products[v.productId].name} — ${v.color} / ${v.size}` : '—' }

// ───────────── Where is the money?
export const BUCKETS = ['to_ship', 'with_courier', 'delivered_unpaid', 'transfer_pending', 'received', 'gap_accepted', 'returning'] as const
export type Bucket = (typeof BUCKETS)[number]
export const BUCKET_LABEL: Record<Bucket, string> = { to_ship: 'Not shipped yet', with_courier: 'On the way to customers', delivered_unpaid: 'Delivered, courier holds the cash', transfer_pending: 'Transfer announced', received: 'Received', gap_accepted: 'Gap accepted', returning: 'Coming back' }
/** Splits an order net amount into DISJOINT buckets. They always sum to netDue (0 when cancelled or returned). */
export function bucketsOf(o: Order): { bucket: Bucket; amount: Money }[] {
  const n = netDue(o)
  if (PRE_SHIP.includes(o.status)) return [{ bucket: 'to_ship', amount: n }]
  if (WITH_CARRIER.includes(o.status)) return [{ bucket: 'with_courier', amount: n }]
  if (RETURNING.includes(o.status)) return [{ bucket: 'returning', amount: n }]
  if (o.status !== 'delivered') return []
  const out: { bucket: Bucket; amount: Money }[] = []
  if (o.received) out.push({ bucket: 'received', amount: o.received })
  if (o.gapAccepted) out.push({ bucket: 'gap_accepted', amount: o.gapAccepted })
  const rest = outstanding(o)
  if (rest) out.push({ bucket: o.finance === 'transfer_pending' ? 'transfer_pending' : 'delivered_unpaid', amount: rest })
  return out
}
export interface MoneyMap { amount: Record<Bucket, Money>; count: Record<Bucket, number>; orders: Record<Bucket, Order[]> }
export function moneyMap(list: Order[]): MoneyMap {
  const m = { amount: {}, count: {}, orders: {} } as MoneyMap
  for (const b of BUCKETS) { m.amount[b] = 0; m.count[b] = 0; m.orders[b] = [] }
  for (const o of list) for (const x of bucketsOf(o)) { m.amount[x.bucket] += x.amount; m.count[x.bucket]++; m.orders[x.bucket].push(o) }
  return m
}
/** Cash physically collected by couriers and owed to SCAR. */
export const heldByCarriers = (m: MoneyMap) => m.amount.delivered_unpaid + m.amount.transfer_pending
export function carrierStats(db: Db, range?: Range) {
  return Object.values(db.carriers).filter(c => !c.placeholder).map(c => {
    const all = Object.values(db.orders).filter(o => o.carrierId === c.id)
    const m = moneyMap(all), scoped = range ? all.filter(o => within(o.createdAt, range)) : all
    const shipped = scoped.filter(o => o.collectedAt), delivered = shipped.filter(o => o.status === 'delivered'), returned = shipped.filter(o => RETURNING.includes(o.status) || o.status === 'returned')
    const done = delivered.length + returned.length
    const late = all.filter(o => outstanding(o) > 0 && (Date.now() - +new Date(o.deliveredAt!)) / 864e5 > c.payDays)
    const avg = (a: number[]) => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : 0)
    return {
      carrier: c, money: m, held: heldByCarriers(m), shipped: shipped.length, delivered: delivered.length, returned: returned.length,
      deliveryRate: done ? delivered.length / done : 0, returnRate: done ? returned.length / done : 0,
      avgDeliveryDays: avg(delivered.filter(o => o.deliveredAt).map(o => (+new Date(o.deliveredAt!) - +new Date(o.collectedAt!)) / 864e5)),
      avgPayDays: avg(delivered.filter(o => o.paidAt).map(o => (+new Date(o.paidAt!) - +new Date(o.deliveredAt!)) / 864e5)),
      late, lateAmount: sum(late, outstanding), revenue: sum(delivered, revenueOf),
    }
  })
}
export function latePayments(db: Db) {
  return Object.values(db.orders).filter(o => outstanding(o) > 0).map(o => ({ o, age: Math.floor((Date.now() - +new Date(o.deliveredAt!)) / 864e5), limit: db.carriers[o.carrierId].payDays, amount: outstanding(o) })).filter(x => x.age > x.limit).sort((a, b) => b.age - a.age)
}
/** Received transfer lines that were short and whose order is still not settled. */
export function discrepancies(db: Db) {
  return Object.values(db.transfers).filter(t => t.status !== 'announced').flatMap(t => t.lines.filter(l => l.received < l.expected && outstanding(db.orders[l.orderId]) > 0).map(l => ({ t, l, o: db.orders[l.orderId], gap: outstanding(db.orders[l.orderId]) })))
    .filter((x, i, a) => a.findIndex(y => y.o.id === x.o.id) === i)
}

// ───────────── Expenses & cash
export interface Occurrence { e: Expense; date: Date; amount: Money }
/** Expands recurring expenses into dated occurrences in [from, to). */
export function expenseOccurrences(db: Db, r: Range): Occurrence[] {
  const out: Occurrence[] = []
  for (const e of Object.values(db.expenses)) {
    const d0 = new Date(e.date), end = e.endDate ? +new Date(e.endDate) : Infinity
    for (let k = 0; k < 600; k++) {
      let d = new Date(d0)
      if (e.recurrence === 'weekly') d.setDate(d.getDate() + 7 * k)
      else if (e.recurrence === 'monthly' || e.recurrence === 'yearly') {
        const y = new Date(d0.getFullYear(), d0.getMonth() + (e.recurrence === 'yearly' ? 12 : 1) * k, 1)
        const last = new Date(y.getFullYear(), y.getMonth() + 1, 0).getDate()
        d = new Date(y.getFullYear(), y.getMonth(), Math.min(d0.getDate(), last), d0.getHours(), d0.getMinutes())
      }
      if (+d >= +r.to || +d > end) break
      if (+d >= +r.from) out.push({ e, date: d, amount: e.amount })
      if (e.recurrence === 'none') break
    }
  }
  return out.sort((a, b) => +b.date - +a.date)
}
export interface LedgerLine { date: ISO; type: 'Transfer' | 'Expense' | 'Return fee' | 'Refund'; label: string; amount: Money; orderId?: string; transferId?: string }
/** Cash journal: one line per event, so nothing is counted twice. */
export function ledger(db: Db, now = Date.now()): LedgerLine[] {
  const l: LedgerLine[] = []
  for (const t of Object.values(db.transfers)) if (t.receivedAt) l.push({ date: t.receivedAt, type: 'Transfer', label: `${t.ref} · ${db.carriers[t.carrierId].name}`, amount: sum(t.lines, x => x.received), transferId: t.id })
  for (const x of expenseOccurrences(db, { from: new Date(0), to: new Date(now) })) l.push({ date: x.date.toISOString(), type: 'Expense', label: x.e.name, amount: -x.amount })
  for (const o of Object.values(db.orders)) {
    if (o.returnFee && o.returnAt) l.push({ date: o.returnAt, type: 'Return fee', label: `${o.number} · ${db.carriers[o.carrierId].name}`, amount: -o.returnFee, orderId: o.id })
    if (o.refund) l.push({ date: o.refund.date, type: 'Refund', label: o.number, amount: -o.refund.amount, orderId: o.id })
  }
  return l.sort((a, b) => (a.date < b.date ? 1 : -1))
}
export const cashBalance = (db: Db) => db.settings.openingCash + sum(ledger(db), x => x.amount)

// ───────────── Accounting
/** Revenue of a delivered order = items + delivery charged to the customer. */
export const revenueOf = (o: Order) => cod(o)
export const cogsOf = (o: Order) => sum(o.items, i => i.cost * i.qty)
export const deliveredIn = (db: Db, r: Range) => Object.values(db.orders).filter(o => o.status === 'delivered' && within(o.deliveredAt, r))
export interface Pnl { revenue: Money; collected: Money; cogs: Money; gross: Money; deliveryFees: Money; returnFees: Money; damaged: Money; gaps: Money; fixed: Money; variable: Money; byCategory: Record<string, Money>; purchases: Money; totalExpenses: Money; net: Money; orders: number; aov: Money; costPerOrder: Money; returnRate: number; grossMargin: number; netMargin: number }
export function pnl(db: Db, r: Range, now = Date.now()): Pnl {
  const del = deliveredIn(db, r), all = Object.values(db.orders)
  const revenue = sum(del, revenueOf), cogs = sum(del, cogsOf), deliveryFees = sum(del, o => o.carrierFee)
  const returnFees = sum(all.filter(o => within(o.returnAt, r)), o => o.returnFee ?? 0)
  const damaged = sum(db.movements.filter(m => m.to === 'damaged' && within(m.date, r)), m => m.qty * variantCost(db, m.variantId))
  const gaps = sum(del, o => o.gapAccepted ?? 0)
  const occ = expenseOccurrences(db, { from: r.from, to: new Date(Math.min(+r.to, now)) })
  const byCategory: Record<string, Money> = {}
  let fixed = 0, variable = 0, purchases = 0
  for (const x of occ) {
    if (x.e.category === 'Stock purchase') { purchases += x.amount; continue } // affects cash only; profit carries the cost of items sold
    byCategory[x.e.category] = (byCategory[x.e.category] ?? 0) + x.amount
    if (x.e.kind === 'fixed') fixed += x.amount; else variable += x.amount
  }
  const led = ledger(db, now).filter(l => within(l.date, r))
  const collected = sum(led.filter(l => l.type === 'Transfer' || l.type === 'Refund'), l => l.amount)
  const gross = revenue - cogs
  const totalExpenses = cogs + deliveryFees + returnFees + damaged + gaps + fixed + variable
  const returned = all.filter(o => within(o.returnAt, r)).length
  return { revenue, collected, cogs, gross, deliveryFees, returnFees, damaged, gaps, fixed, variable, byCategory, purchases, totalExpenses, net: revenue - totalExpenses, orders: del.length, aov: del.length ? revenue / del.length : 0, costPerOrder: del.length ? totalExpenses / del.length : 0, returnRate: del.length + returned ? returned / (del.length + returned) : 0, grossMargin: revenue ? gross / revenue : 0, netMargin: revenue ? (revenue - totalExpenses) / revenue : 0 }
}
export const monthly = (db: Db, count = 6) => Array.from({ length: count }, (_, i) => { const r = monthRange(i - count + 1); return { r, ...pnl(db, r) } })

export function productStats(db: Db, r: Range) {
  const m = new Map<string, { id: string; sold: number; revenue: Money; profit: Money; returned: number; shipped: number }>()
  const row = (v: string) => { const id = db.variants[v].productId; let x = m.get(id); if (!x) m.set(id, (x = { id, sold: 0, revenue: 0, profit: 0, returned: 0, shipped: 0 })); return x }
  for (const o of Object.values(db.orders)) {
    const isRet = RETURNING.includes(o.status) || o.status === 'returned'
    const ref = o.status === 'delivered' ? o.deliveredAt : isRet ? o.returnAt ?? o.collectedAt : undefined
    if (!within(ref, r)) continue
    const tot = itemsTotal(o) || 1
    for (const i of o.items) {
      const x = row(i.variantId); x.shipped += i.qty
      if (isRet) { x.returned += i.qty; continue }
      x.sold += i.qty; x.revenue += i.price * i.qty
      x.profit += i.price * i.qty - i.cost * i.qty + ((o.shippingCharged + (o.adjustment ?? 0) - o.carrierFee) * i.price * i.qty) / tot
    }
  }
  return [...m.values()].map(x => ({ ...x, returnRate: x.shipped ? x.returned / x.shipped : 0, p: db.products[x.id] })).sort((a, b) => b.revenue - a.revenue)
}

// ───────────── Stock
export interface VRow { id: string; productId: string; name: string; color: string; size: string; sku: string; main: number; reserved: number; available: number; returns: number; damaged: number; min: number; cost: Money; price: Money; state: 'ok' | 'low' | 'out' }
export function stockRows(db: Db): VRow[] {
  return Object.values(db.variants).filter(v => !v.archived && db.products[v.productId] && !db.products[v.productId].archived).map(v => {
    const s = db.stock[v.id], p = db.products[v.productId], a = available(db, v.id)
    return { id: v.id, productId: p.id, name: p.name, color: v.color, size: v.size, sku: v.sku, main: s.main, reserved: s.reserved, available: a, returns: s.returns, damaged: s.damaged, min: v.minStock, cost: variantCost(db, v.id), price: variantPrice(db, v.id), state: a <= 0 ? 'out' : a <= v.minStock ? 'low' : 'ok' }
  })
}
export const stockValue = (db: Db, loc: 'main' | 'returns' | 'damaged') => sum(Object.values(db.variants), v => db.stock[v.id][loc] * variantCost(db, v.id))
export const pendingReturns = (db: Db) => Object.values(db.orders).filter(o => o.status === 'return_at_agency').sort((a, b) => (a.returnAgencyAt! < b.returnAgencyAt! ? -1 : 1))
/** Sales speed (units/day over 30 days) and quantity to reorder for the chosen cover. */
export function restockPlan(db: Db, cover = 21) {
  const from = Date.now() - 30 * 864e5, d: Record<string, number> = {}
  for (const o of Object.values(db.orders)) if (+new Date(o.createdAt) >= from) for (const i of o.items) d[i.variantId] = (d[i.variantId] ?? 0) + i.qty
  for (const s of Object.values(db.shortages)) if (+new Date(s.date) >= from && s.resolution !== 'open' && s.resolution !== 'restocked') for (const l of s.lines) if (!db.orders[s.orderId].items.some(i => i.variantId === l.variantId)) d[l.variantId] = (d[l.variantId] ?? 0) + l.missing
  return stockRows(db).map(v => { const speed = (d[v.id] ?? 0) / 30; return { ...v, speed, coverDays: speed ? v.available / speed : Infinity, suggest: Math.max(0, Math.ceil(speed * cover - v.available - v.returns)) } })
    .filter(v => v.suggest > 0).sort((a, b) => b.suggest * b.price - a.suggest * a.price)
}
export function dormant(db: Db) {
  const r: Range = { from: new Date(Date.now() - 45 * 864e5), to: new Date() }, s = new Map(productStats(db, r).map(x => [x.id, x.sold]))
  const g = new Map<string, number>(); stockRows(db).forEach(v => g.set(v.productId, (g.get(v.productId) ?? 0) + v.main))
  return [...g].map(([id, stock]) => ({ p: db.products[id], stock, sold: s.get(id) ?? 0 })).filter(x => x.stock >= 12 && x.sold < x.stock * 0.3).sort((a, b) => b.stock - a.stock)
}

// ───────────── Stock leakage
export const missingValue = (s: Shortage) => sum(s.lines, l => l.missing * l.price)
export const openShortages = (db: Db) => Object.values(db.shortages).filter(s => s.resolution === 'open').sort((a, b) => (a.date < b.date ? -1 : 1))
/** Blocked orders that can now be served, first come first served (availability is consumed along the way). */
export function nowFulfillable(db: Db) {
  const left: Record<string, number> = {}, ok: string[] = []
  for (const s of openShortages(db)) {
    const need: Record<string, number> = {}
    for (const i of db.orders[s.orderId].items) need[i.variantId] = (need[i.variantId] ?? 0) + i.qty
    const ids = Object.keys(need)
    for (const v of ids) left[v] ??= Math.max(0, available(db, v))
    if (ids.every(v => left[v] >= need[v])) { ids.forEach(v => { left[v] -= need[v] }); ok.push(s.orderId) }
  }
  return ok
}
export function leakage(db: Db, r?: Range) {
  const list = Object.values(db.shortages).filter(s => !r || within(s.date, r))
  const open = list.filter(s => s.resolution === 'open'), closed = list.filter(s => s.resolution !== 'open')
  const recovered = sum(closed, s => Math.max(0, s.orderValue - s.lostValue)), lost = sum(closed, s => s.lostValue)
  const prod = new Map<string, { id: string; events: number; missing: number; value: Money }>()
  for (const s of list) for (const l of s.lines) { const x = prod.get(l.variantId) ?? { id: l.variantId, events: 0, missing: 0, value: 0 }; x.events++; x.missing += l.missing; x.value += l.missing * l.price; prod.set(l.variantId, x) }
  return { list, open, openValue: sum(open, s => s.orderValue), potential: sum(open, missingValue), missing: sum(open, s => sum(s.lines, l => l.missing)), recovered, lost, recoveryRate: recovered + lost ? recovered / (recovered + lost) : 0, byVariant: [...prod.values()].sort((a, b) => b.value - a.value) }
}

// ───────────── Alerts
export interface Alert { id: string; level: 'bad' | 'warn' | 'info'; title: string; detail: string; to: string }
export function alerts(db: Db, fmt: (m: Money) => string): Alert[] {
  const out: Alert[] = [], open = openShortages(db), ready = nowFulfillable(db), gaps = discrepancies(db), ret = pendingReturns(db)
  const n = (k: number, w: string) => `${k} ${w}${k > 1 ? 's' : ''}`
  if (open.length) out.push({ id: 'short', level: 'bad', title: `${n(open.length, 'order')} blocked by missing stock`, detail: `${fmt(sum(open, s => s.orderValue))} of sales at stake`, to: '/loss-prevention' })
  if (ready.length) out.push({ id: 'ready', level: 'info', title: `${n(ready.length, 'order')} can be unblocked`, detail: 'Stock is available again', to: '/loss-prevention' })
  for (const c of carrierStats(db)) if (c.late.length) out.push({ id: `late-${c.carrier.id}`, level: 'bad', title: `${c.carrier.name}: ${n(c.late.length, 'overdue payment')}`, detail: `${fmt(c.lateAmount)} past the agreed ${c.carrier.payDays} days`, to: `/finance?tab=unpaid&company=${c.carrier.id}` })
  if (gaps.length) out.push({ id: 'gap', level: 'warn', title: n(gaps.length, 'transfer gap'), detail: `${fmt(sum(gaps, g => g.gap))} to claim`, to: '/finance?tab=reconcile' })
  if (ret.length) out.push({ id: 'ret', level: 'warn', title: `${n(ret.length, 'return')} to receive`, detail: `${n(sum(ret, o => sum(o.items, i => i.qty)), 'item')} in Return Stock`, to: '/inventory?tab=returns' })
  const stuck = Object.values(db.orders).filter(o => WITH_CARRIER.includes(o.status) && (Date.now() - +new Date(o.collectedAt!)) / 864e5 > db.settings.transitAlertDays)
  if (stuck.length) out.push({ id: 'stuck', level: 'warn', title: `${n(stuck.length, 'parcel')} in transit too long`, detail: `More than ${db.settings.transitAlertDays} days with the courier`, to: '/orders?view=slow' })
  const low = stockRows(db).filter(v => v.state === 'low' && db.products[v.productId].restockable)
  if (low.length) out.push({ id: 'low', level: 'info', title: `${n(low.length, 'variant')} running low`, detail: 'Restock recommended', to: '/inventory?state=low' })
  for (const p of unusualReturns(db)) out.push({ id: `ur-${p.id}`, level: 'warn', title: `Unusual returns: ${p.p.name}`, detail: `${Math.round(p.returnRate * 100)}% over 30 days (${p.returned} of ${p.shipped})`, to: '/reports' })
  return out
}
/** Unusual: ≥ 8 finished units over 30 days and rate > average + 1.64 standard errors (one-sided binomial test, 5%). */
export function unusualReturns(db: Db) {
  const st = productStats(db, { from: new Date(Date.now() - 30 * 864e5), to: new Date() }), n = sum(st, x => x.shipped)
  const p = n ? sum(st, x => x.returned) / n : 0
  return st.filter(x => x.shipped >= 8 && x.returnRate > p + 1.64 * Math.sqrt((p * (1 - p)) / x.shipped))
}
