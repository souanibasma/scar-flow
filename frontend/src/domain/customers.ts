import type { Db, Order } from './types'
import { cod, RETURNING } from './rules'

export interface Customer { key: string; name: string; phone: string; city: string; orders: Order[]; delivered: number; returned: number; cancelled: number; spent: number; last: string; risk: 'high' | 'medium' | 'low' | 'unknown' }
/** Same person = same phone number (digits only, Tunisian prefix removed). */
export const phoneKey = (p: string) => p.replace(/\D/g, '').replace(/^(00)?216(?=\d{8}$)/, '')
export function customers(db: Db): Customer[] {
  const m = new Map<string, Customer>()
  for (const o of Object.values(db.orders).sort((a, b) => (a.createdAt < b.createdAt ? -1 : 1))) {
    const key = phoneKey(o.phone) || `name:${o.customer.toLowerCase()}`
    const c = m.get(key) ?? { key, name: o.customer, phone: o.phone, city: o.city, orders: [], delivered: 0, returned: 0, cancelled: 0, spent: 0, last: '', risk: 'unknown' as const }
    c.orders.push(o); c.name = o.customer; c.city = o.city; c.last = o.createdAt
    if (o.status === 'delivered') { c.delivered++; c.spent += cod(o) } else if (RETURNING.includes(o.status) || o.status === 'returned') c.returned++
    else if (o.status === 'cancelled') c.cancelled++
    m.set(key, c)
  }
  for (const c of m.values()) { const n = c.delivered + c.returned; c.risk = !n ? 'unknown' : c.returned / n >= 0.5 ? 'high' : c.returned > 0 ? 'medium' : 'low' }
  return [...m.values()]
}
export const RISK = { high: ['bad', 'High return risk'], medium: ['warn', 'Returned before'], low: ['good', 'Reliable'], unknown: ['neutral', 'New customer'] } as const
