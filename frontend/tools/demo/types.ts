/** Tous les montants sont des entiers en millimes (1 DT = 1000) : aucune erreur d'arrondi. */
export type Money = number
export type ISO = string

export const ORDER_STATUSES = ['new', 'confirmed', 'preparing', 'ready', 'collected', 'at_agency', 'in_transit', 'out_for_delivery', 'delivered', 'return_requested', 'return_in_transit', 'return_at_agency', 'returned', 'cancelled'] as const
export type OrderStatus = (typeof ORDER_STATUSES)[number]
export type FinanceStatus = 'expected' | 'held' | 'transfer_pending' | 'partial' | 'received' | 'reconciled' | 'adjusted'
export type Gender = 'Men' | 'Women' | 'Unisex'
export type Location = 'main' | 'returns' | 'damaged' | 'external'
export type MovementType = 'purchase' | 'adjustment' | 'shipment' | 'return_to_agency' | 'return_received' | 'damaged' | 'transfer'

export interface Product { id: string; name: string; category: string; gender: Gender; image: string; cost: Money; price: Money; archived: boolean; createdAt: ISO; restockable: boolean; collection: string }
export interface Variant { id: string; productId: string; color: string; size: string; sku: string; minStock: number; archived?: boolean }
export interface StockLevel { main: number; returns: number; damaged: number; reserved: number }
export interface Movement { id: string; date: ISO; variantId: string; qty: number; from: Location; to: Location; type: MovementType; orderId?: string; note?: string; user: string; mainAfter: number; returnsAfter: number }
export interface Reservation { id: string; orderId: string; variantId: string; qty: number; status: 'active' | 'consumed' | 'released'; createdAt: ISO; closedAt?: ISO }
export interface OrderItem { variantId: string; qty: number; price: Money; cost: Money }
export interface HistoryEntry { date: ISO; kind: 'status' | 'finance' | 'note'; value: string; user: string }
export interface Order {
  id: string; number: string; source: 'shopify' | 'manual'; customer: string; phone: string; address: string; city: string
  items: OrderItem[]; shippingCharged: Money; carrierId: string; carrierFee: Money; tracking?: string
  status: OrderStatus; finance: FinanceStatus; createdAt: ISO; collectedAt?: ISO; deliveredAt?: ISO; paidAt?: ISO
  returnAgencyAt?: ISO; returnReceivedAt?: ISO; returnFee?: Money; returnAt?: ISO; received: Money; refund?: { date: ISO; amount: Money }
  gapAccepted?: Money; reserved: boolean; history: HistoryEntry[]
}
export interface Carrier { id: string; name: string; fee: Money; returnFee: Money; payDays: number; phone: string; active: boolean }
export interface TransferLine { orderId: string; expected: Money; received: Money }
export interface Transfer { id: string; ref: string; carrierId: string; status: 'announced' | 'received' | 'reconciled'; announcedAt: ISO; receivedAt?: ISO; reconciledAt?: ISO; lines: TransferLine[] }
export type ExpenseCategory = 'Rent' | 'Salaries' | 'Subscriptions' | 'Internet' | 'Stock purchase' | 'Packaging' | 'Advertising' | 'Other'
export interface Expense { id: string; name: string; category: ExpenseCategory; amount: Money; date: ISO; description: string; kind: 'fixed' | 'variable'; recurrence: 'none' | 'weekly' | 'monthly' | 'yearly'; endDate?: ISO }
export interface Shortage { id: string; orderId: string; date: ISO; lines: { variantId: string; requested: number; available: number; missing: number; price: Money }[]; orderValue: Money; resolution: 'open' | 'restocked' | 'partial' | 'substituted' | 'cancelled'; resolvedAt?: ISO; lostValue: Money }
export interface AuditEntry { id: string; date: ISO; user: string; action: string; target: string }
export interface Settings { openingCash: Money; shippingCharged: Money; transitAlertDays: number; companyName: string; phone: string; address: string }
export interface Db {
  seq: number; products: Record<string, Product>; variants: Record<string, Variant>; stock: Record<string, StockLevel>
  movements: Movement[]; reservations: Reservation[]; orders: Record<string, Order>; carriers: Record<string, Carrier>
  transfers: Record<string, Transfer>; expenses: Record<string, Expense>; shortages: Record<string, Shortage>; audit: AuditEntry[]
  settings: Settings; seededAt: ISO
}
