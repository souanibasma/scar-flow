/** Pure business helpers for display. The server (backend/app/services) is the only authority that changes data. */
import type { Db, Money, Order, OrderStatus, Shortage } from './types'

export class BusinessError extends Error {}
export const itemsTotal = (o: Pick<Order, 'items'>) => o.items.reduce((s, i) => s + i.price * i.qty, 0)
/** Cash on delivery: what the customer pays the courier. */
export const cod = (o: Order) => itemsTotal(o) + o.shippingCharged + (o.adjustment ?? 0)
/** What SCAR is owed: COD minus the delivery fee kept by the courier. */
export const netDue = (o: Order) => cod(o) - o.carrierFee
export const outstanding = (o: Order) => (o.status === 'delivered' ? Math.max(0, netDue(o) - o.received - (o.gapAccepted ?? 0)) : 0)
export const PRE_SHIP: OrderStatus[] = ['new', 'confirmed', 'preparing', 'ready']
export const WITH_CARRIER: OrderStatus[] = ['collected', 'at_agency', 'in_transit', 'out_for_delivery']
export const RETURNING: OrderStatus[] = ['return_requested', 'return_in_transit', 'return_at_agency']
export const TRANSITIONS: Record<OrderStatus, OrderStatus[]> = {
  new: ['confirmed', 'cancelled'], confirmed: ['preparing', 'cancelled'], preparing: ['ready', 'cancelled'], ready: ['collected', 'cancelled'],
  collected: ['at_agency', 'in_transit', 'return_requested'], at_agency: ['in_transit', 'out_for_delivery', 'return_requested'], in_transit: ['out_for_delivery', 'return_requested'],
  out_for_delivery: ['delivered', 'at_agency', 'return_requested'], delivered: ['return_requested'], return_requested: ['return_in_transit'], return_in_transit: ['return_at_agency'],
  return_at_agency: [], returned: [], cancelled: [],
}
export const variantPrice = (db: Db, v: string) => db.variants[v].price ?? db.products[db.variants[v].productId].price
export const variantCost = (db: Db, v: string) => db.variants[v].cost ?? db.products[db.variants[v].productId].cost
export const available = (db: Db, v: string) => { const s = db.stock[v]; return s ? s.main - s.reserved : 0 }
export interface CheckLine { variantId: string; requested: number; available: number; missing: number; price: Money }
export function checkAvailability(db: Db, items: { variantId: string; qty: number; price: Money }[]): { ok: boolean; lines: CheckLine[] } {
  const by = new Map<string, CheckLine>()
  for (const i of items) {
    const l = by.get(i.variantId) ?? { variantId: i.variantId, requested: 0, available: Math.max(0, available(db, i.variantId)), missing: 0, price: i.price }
    l.requested += i.qty
    l.missing = Math.max(0, l.requested - l.available)
    by.set(i.variantId, l)
  }
  const lines = [...by.values()]
  return { ok: lines.every(l => l.missing === 0), lines }
}
export const openShortage = (db: Db, orderId: string): Shortage | undefined => Object.values(db.shortages).find(s => s.orderId === orderId && s.resolution === 'open')
export const pendingTransferOrders = (db: Db) => new Set(Object.values(db.transfers).filter(t => t.status === 'announced').flatMap(t => t.lines.map(l => l.orderId)))
export const transferable = (db: Db, carrierId: string) => { const busy = pendingTransferOrders(db); return Object.values(db.orders).filter(o => o.carrierId === carrierId && outstanding(o) > 0 && !busy.has(o.id)) }
export const FIXED = ['Rent', 'Salaries', 'Subscriptions', 'Internet']
