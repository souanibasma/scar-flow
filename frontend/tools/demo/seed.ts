/**
 * Données de démonstration : ~6 mois d'activité simulés EN APPELANT LE MOTEUR MÉTIER, événement par événement.
 * Les soldes sont donc cohérents par construction. Générateur déterministe ; clients et chiffres fictifs.
 */
import type { Db, Order, OrderStatus } from './types'
import { CATALOG } from './catalog'
import * as E from './engine'

const rng = (seed: number) => () => { seed |= 0; seed = (seed + 0x6d2b79f5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296 }
const H = 36e5, DAY = 24 * H
const FIRST = ['Yassine', 'Ahmed', 'Mohamed', 'Aziz', 'Skander', 'Rayen', 'Iheb', 'Oussama', 'Malek', 'Wassim', 'Hamza', 'Firas', 'Seif', 'Khalil', 'Amine', 'Nour', 'Ines', 'Sarra', 'Yosr', 'Emna', 'Chaima', 'Rania', 'Mariem', 'Eya', 'Adem', 'Louay']
const LAST = ['Ben Salah', 'Trabelsi', 'Jaziri', 'Mansouri', 'Gharbi', 'Hammami', 'Bouazizi', 'Chaabane', 'Ayari', 'Dridi', 'Mejri', 'Khelifi', 'Sassi', 'Ferchichi', 'Zouari', 'Baccouche', 'Ben Amor', 'Nasri', 'Guesmi', 'Riahi']
const CITIES = ['Tunis', 'Ariana', 'La Marsa', 'Ben Arous', 'Sousse', 'Sfax', 'Monastir', 'Nabeul', 'Bizerte', 'Hammamet', 'Gabès', 'Kairouan', 'Mahdia', 'Manouba', 'Béja', 'Gafsa']
const STREETS = ['Rue de la Liberté', 'Avenue Habib Bourguiba', 'Rue Ibn Khaldoun', 'Cité El Khadra', 'Rue des Jasmins', 'Avenue de Carthage', 'Cité Ennasr 2', 'Rue Farhat Hached', 'Résidence Les Palmiers', 'Rue de Marseille']

export function emptyDb(now: number): Db {
  return {
    seq: 0, products: {}, variants: {}, stock: {}, movements: [], reservations: [], orders: {}, transfers: {}, expenses: {}, shortages: {}, audit: [],
    carriers: {
      c1: { id: 'c1', name: 'Express North (demo)', fee: 7000, returnFee: 4000, payDays: 7, phone: '71 000 001', active: true },
      c2: { id: 'c2', name: 'Sahel Parcels (demo)', fee: 6500, returnFee: 5000, payDays: 10, phone: '73 000 002', active: true },
    },
    settings: { openingCash: 6000000, shippingCharged: 8000, transitAlertDays: 6, companyName: 'SCAR', phone: '', address: 'Tunisia' },
    seededAt: new Date(now).toISOString(),
  }
}

export function seed(now = Date.now()): Db {
  const r = rng(20261129), db = emptyDb(now)
  const pick = <T,>(a: T[]) => a[Math.floor(r() * a.length)]
  const iso = (t: number) => new Date(t).toISOString()
  const C = (t: number, user = 'Owner'): E.Ctx => ({ now: iso(t), user })
  const first = new Date(now); first.setDate(1); first.setHours(9, 0, 0, 0); first.setMonth(first.getMonth() - 5)
  const start = +first

  // ── file d'événements ordonnée (tas binaire)
  type Ev = { t: number; n: number; f: (t: number) => void }
  const heap: Ev[] = []; let n = 0
  const less = (a: Ev, b: Ev) => a.t < b.t || (a.t === b.t && a.n < b.n)
  const at = (t: number, f: (t: number) => void) => {
    if (t > now) return
    heap.push({ t, n: n++, f }); let i = heap.length - 1
    while (i) { const p = (i - 1) >> 1; if (!less(heap[i], heap[p])) break; [heap[i], heap[p]] = [heap[p], heap[i]]; i = p }
  }
  const pop = () => {
    const top = heap[0], last = heap.pop()!
    if (heap.length) { heap[0] = last; let i = 0; for (;;) { const l = 2 * i + 1, k = l + 1; let m = i; if (l < heap.length && less(heap[l], heap[m])) m = l; if (k < heap.length && less(heap[k], heap[m])) m = k; if (m === i) break; [heap[i], heap[m]] = [heap[m], heap[i]]; i = m } }
    return top
  }
  const attempt = (f: () => void) => { try { f(); return true } catch (e) { if (e instanceof E.BusinessError) return false; throw e } }

  // ── catalogue et stock initial
  const SZ: Record<string, number> = { S: 0.7, M: 1.25, L: 1.2, XL: 0.75 }
  const pool: { id: string; w: number; live: boolean; price: number }[] = []
  const round = (v: number) => Math.round(v / 500) * 500
  for (const p of CATALOG) {
    const price = p.price * 1000, code = p.name.replace(/[^A-Za-z0-9 ]/g, '').split(' ').map(w => w.slice(0, 2)).join('').slice(0, 8).toUpperCase()
    const id = E.saveProduct(db, C(start - DAY), {
      name: p.name, category: p.category, gender: p.gender, image: `${p.img}&width=240`, cost: round(price * (0.36 + r() * 0.07)), price,
      variants: p.sizes.map(s => ({ color: p.color, size: s, sku: `${code}${Object.keys(db.products).length + 1}-${s}`, minStock: p.live ? 4 : 3, initial: Math.max(3, Math.round(p.w * SZ[s] * (p.live ? 1.5 : 2.3) * (0.8 + r() * 0.5))) })),
    })
    db.products[id].restockable = p.live; db.products[id].collection = p.col
    for (const v of Object.values(db.variants)) if (v.productId === id) pool.push({ id: v.id, w: p.w * SZ[v.size], live: p.live, price })
  }
  db.movements.forEach(m => { m.type = 'purchase' })

  // ── charges récurrentes
  const exp = (name: string, category: Parameters<typeof E.saveExpense>[2]['category'], amount: number, t: number, recurrence: 'none' | 'monthly' = 'monthly', description = '') =>
    E.saveExpense(db, C(t), { name, category, amount: amount * 1000, date: iso(t), description, kind: E.FIXED.includes(category) ? 'fixed' : 'variable', recurrence })
  exp('Store & storage rent', 'Rent', 650, start + 2 * DAY); exp('Order preparer salary', 'Salaries', 900, start + 3 * DAY); exp('Customer service salary', 'Salaries', 750, start + 3 * DAY)
  exp('Shopify subscription', 'Subscriptions', 125, start + 4 * DAY); exp('Design tools', 'Subscriptions', 65, start + 4 * DAY); exp('Fiber & phone', 'Internet', 75, start + 5 * DAY)
  for (let m = 0; m < 6; m++) {
    const b = new Date(start); b.setMonth(b.getMonth() + m)
    for (const d of [4, 12, 20, 25]) { const t = +b + d * DAY; if (t < now) exp(`Meta Ads campaign W${Math.ceil(d / 7)}`, 'Advertising', Math.round((240 + m * 22) * (0.8 + r() * 0.4) * (m === 5 && d > 18 ? 1.7 : 1)), t, 'none', 'Instagram & Facebook') }
    const t = +b + 8 * DAY; if (t < now) exp('Mailers & labels', 'Packaging', Math.round(130 + r() * 80), t, 'none')
    const t2 = +b + 16 * DAY; if (t2 < now && m % 2) exp('Collection photo shoot', 'Other', 380, t2, 'none', 'Photographer and studio')
  }

  // ── cycle de vie d'une commande
  const go = (o: Order, t: number, s: OrderStatus, user: string, then?: (t: number) => void) => at(t, tt => { if (attempt(() => E.setStatus(db, C(tt, user), o.id, s))) then?.(tt) })
  const ret = (o: Order, t: number, carrier: string) => go(o, t, 'return_requested', carrier, t1 => go(o, t1 + (0.5 + r()) * DAY, 'return_in_transit', carrier, t2 => go(o, t2 + (1.5 + r() * 2.5) * DAY, 'return_at_agency', carrier, t3 =>
    at(t3 + (1 + r() * 6) * DAY, t4 => { attempt(() => E.receiveReturn(db, C(t4), o.id, Object.fromEntries(o.items.map((i, k) => [k, r() < 0.07 ? i.qty : 0])))) }))))
  const ship = (o: Order, t: number) => {
    const car = db.carriers[o.carrierId], slow = o.carrierId === 'c2' ? 1.45 : 1, A = car.name
    go(o, t + (1 + r() * 10) * H, 'confirmed', 'Owner', t1 => {
      if (r() < 0.035) return go(o, t1 + 10 * H, 'cancelled', 'Owner')
      go(o, t1 + (2 + r() * 8) * H, 'preparing', 'Owner', t2 => go(o, t2 + (1 + r() * 6) * H, 'ready', 'Owner', t3 => go(o, t3 + (6 + r() * 20) * H, 'collected', A, t4 =>
        go(o, t4 + (4 + r() * 10) * H, 'at_agency', A, t5 => go(o, t5 + (8 + r() * 16) * H * slow, 'in_transit', A, t6 => go(o, t6 + (6 + r() * 26) * H * slow, 'out_for_delivery', A, t7 => {
          const bad = r() < (o.carrierId === 'c2' ? 0.235 : 0.155)
          if (bad) return ret(o, t7 + (8 + r() * 30) * H, A)
          go(o, t7 + (3 + r() * 9) * H, 'delivered', A, t8 => { if (r() < 0.012) ret(o, t8 + 3 * DAY, A) })
        }))))))
    })
  }
  const place = (t: number) => {
    const weights = pool.map(p => { const a = E.available(db, p.id); return p.w * (a > 0 ? 1 : p.live ? 1 : 0.22) })
    const tot = weights.reduce((a, b) => a + b, 0)
    const draw = () => { let x = r() * tot; for (let i = 0; i < pool.length; i++) { x -= weights[i]; if (x <= 0) return pool[i].id } return pool[0].id }
    const k = r() < 0.68 ? 1 : r() < 0.8 ? 2 : 3
    const ids = [...new Set(Array.from({ length: k }, draw))]
    const o = E.createOrder(db, C(t, 'Shopify'), {
      customer: `${pick(FIRST)} ${pick(LAST)}`, phone: `${pick(['20', '22', '24', '26', '50', '52', '54', '55', '58', '92', '97', '98'])} ${String(Math.floor(r() * 1000)).padStart(3, '0')} ${String(Math.floor(r() * 1000)).padStart(3, '0')}`,
      address: `${1 + Math.floor(r() * 120)}, ${pick(STREETS)}`, city: pick(CITIES), carrierId: r() < 0.62 ? 'c1' : 'c2', source: r() < 0.93 ? 'shopify' : 'manual',
      items: ids.map(id => ({ variantId: id, qty: r() < 0.91 ? 1 : 2 })),
    })
    if (o.reserved) return ship(o, t)
    at(t + (14 + r() * 40) * H, t1 => {
      const c = C(t1), x = r()
      if (attempt(() => E.retryReservation(db, c, o.id))) return ship(o, t1)
      if (x < 0.3) {
        const alt = pool.find(p => db.variants[p.id].productId === db.variants[o.items[0].variantId].productId && E.available(db, p.id) > 1)
        if (alt && attempt(() => { const s = E.openShortage(db, o.id); if (!s || s.lines.length > 1) throw new E.BusinessError(''); E.substitute(db, c, o.id, s.lines[0].variantId, alt.id) }) && o.reserved) return ship(o, t1)
      }
      if (x < 0.55 && o.items.length > 1 && attempt(() => E.fulfillPartially(db, c, o.id))) return ship(o, t1)
      at(t1 + (30 + r() * 50) * H, t2 => { if (attempt(() => E.retryReservation(db, C(t2), o.id))) ship(o, t2); else attempt(() => E.setStatus(db, C(t2), o.id, 'cancelled')) })
    })
  }

  // ── commandes : tendance, saisonnalité weekly, Black Friday
  const WD = [1.15, 0.85, 0.9, 0.95, 1, 1.15, 1.2]
  const total = Math.ceil((now - start) / DAY)
  for (let d = 0; d < total; d++) {
    const t = start + d * DAY, dd = new Date(t)
    let rate = (4.6 + (d / 180) * 2.6) * WD[dd.getDay()]
    if (dd.getMonth() === 10 && dd.getDate() >= 24) rate *= 1.75
    const k = Math.floor(rate + r())
    for (let i = 0; i < k; i++) at(t + r() * 13.5 * H, place)
  }
  // ── réassorts bimensuels des lignes actives et achats associés
  for (let d = 9; d < total; d += 8) at(start + d * DAY + 2 * H, t => {
    let cost = 0
    for (const p of pool) {
      const s = db.stock[p.id], v = db.variants[p.id]
      if (!p.live && r() > 0.2) continue
      if (s.main - s.reserved > v.minStock * 1.1 || r() < 0.3) continue
      const q = Math.round(p.w * (0.4 + r() * 0.65)) + 1
      E.adjustStock(db, C(t), p.id, q, 'Workshop restock', true); cost += q * db.products[v.productId].cost
    }
    if (cost) E.saveExpense(db, C(t), { name: 'Workshop restock', category: 'Stock purchase', amount: cost, date: iso(t), description: 'Textile production', kind: 'variable', recurrence: 'none' })
  })
  // ── petits écarts d'inventaire
  for (let d = 20; d < total; d += 23) at(start + d * DAY + 5 * H, t => { const p = pick(pool); if (E.available(db, p.id) > 2) attempt(() => r() < 0.5 ? E.markDamaged(db, C(t), p.id, 1, 'Printing defect') : E.adjustStock(db, C(t), p.id, -1, 'Physical count')) })
  // ── versements
  const payday = (car: string, every: number, offset: number, miss: number) => {
    for (let d = offset; d < total + 1; d += every) at(start + d * DAY + 3 * H, t => {
      const ids = E.transferable(db, car).filter(o => t - +new Date(o.deliveredAt!) > 2.5 * DAY && (r() > miss || o.received > 0)).map(o => o.id)
      if (!ids.length) return
      const tr = E.announceTransfer(db, C(t, db.carriers[car].name), car, ids)
      at(t + (1.4 + r() * 1.6) * DAY, t1 => {
        const amounts = Object.fromEntries(tr.lines.map(l => { const x = r(); return [l.orderId, x < 0.012 ? 0 : x < 0.028 ? Math.max(0, l.expected - 10000) : l.expected] }))
        E.receiveTransfer(db, C(t1), tr.id, amounts)
        at(t1 + (1 + r() * 2) * DAY, t2 => E.reconcileTransfer(db, C(t2), tr.id))
      })
    })
  }
  payday('c1', 7, 8, 0.04); payday('c2', 10, 11, 0.09)

  while (heap.length) { const e = pop(); e.f(e.t) }
  db.audit = db.audit.slice(-400)
  return db
}
