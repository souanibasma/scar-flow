/** Builders for the server's write API. Each call records one command; `act` sends them as one atomic transaction. */
import type { Carrier, Db, Expense, Money, OrderStatus } from './types'
export * from './rules'

export interface Recorder { commands: Record<string, unknown>[] }
const push = (c: Recorder, type: string, args: object) => { c.commands.push({ type, ...args }) }
export interface NewOrder { customer: string; phone: string; address: string; city: string; items: { variantId: string; qty: number; price?: Money }[]; carrierId: string }
export interface ProductInput { id?: string; name: string; category: string; gender: string; image: string; cost: Money; price: Money; variants: { id?: string; color: string; size: string; sku: string; minStock: number; initial?: number }[] }
type D = Db
export const createOrder = (_: D, c: Recorder, o: NewOrder) => push(c, 'createOrder', o)
export const setStatus = (_: D, c: Recorder, orderId: string, to: OrderStatus) => push(c, 'setStatus', { orderId, to })
export const receiveReturn = (_: D, c: Recorder, orderId: string, damaged: Record<number, number>) => push(c, 'receiveReturn', { orderId, damaged })
export const retryReservation = (_: D, c: Recorder, orderId: string) => push(c, 'retryReservation', { orderId })
export const fulfillPartially = (_: D, c: Recorder, orderId: string) => push(c, 'fulfillPartially', { orderId })
export const substitute = (_: D, c: Recorder, orderId: string, fromVariant: string, toVariant: string) => push(c, 'substitute', { orderId, fromVariant, toVariant })
export const addNote = (_: D, c: Recorder, orderId: string, text: string, kind: 'note' | 'call' = 'note') => push(c, 'addNote', { orderId, text, kind })
export const updateDetails = (_: D, c: Recorder, orderId: string, d: { customer: string; phone: string; address: string; city: string; carrierId: string; tracking: string }) => push(c, 'updateDetails', { orderId, ...d })
export const adjustStock = (_: D, c: Recorder, variantId: string, delta: number, note: string, purchase = false, location: 'main' | 'returns' = 'main') => push(c, 'adjustStock', { variantId, delta, note, purchase, location })
/** Physical count: the location takes exactly `counted` units; the server records the difference as one movement. */
export const setStockCount = (_: D, c: Recorder, variantId: string, counted: number, note: string, location: 'main' | 'returns' = 'main') => push(c, 'setStockCount', { variantId, counted, note, location })
export const markDamaged = (_: D, c: Recorder, variantId: string, qty: number, note: string) => push(c, 'markDamaged', { variantId, qty, note })
export const addReturnStock = (_: D, c: Recorder, variantId: string, qty: number, note: string) => push(c, 'addReturnStock', { variantId, qty, note })
export const transferReturnsToMain = (_: D, c: Recorder, variantId: string, qty: number, note: string) => push(c, 'transferReturnsToMain', { variantId, qty, note })
export const announceTransfer = (_: D, c: Recorder, carrierId: string, orderIds: string[], ref?: string) => push(c, 'announceTransfer', { carrierId, orderIds, ref: ref || null })
export const receiveTransfer = (_: D, c: Recorder, transferId: string, amounts: Record<string, Money>) => push(c, 'receiveTransfer', { transferId, amounts })
export const reconcileTransfer = (_: D, c: Recorder, transferId: string, acceptGaps = false) => push(c, 'reconcileTransfer', { transferId, acceptGaps })
export const saveProduct = (_: D, c: Recorder, p: ProductInput) => push(c, 'saveProduct', p)
export const setArchived = (_: D, c: Recorder, productId: string, archived: boolean) => push(c, 'setArchived', { productId, archived })
export const deleteProduct = (_: D, c: Recorder, productId: string) => push(c, 'deleteProduct', { productId })
export const saveExpense = (_: D, c: Recorder, e: Omit<Expense, 'id'> & { id?: string }) => push(c, 'saveExpense', e)
export const deleteExpense = (_: D, c: Recorder, expenseId: string) => push(c, 'deleteExpense', { expenseId })
export const saveCarrier = (_: D, c: Recorder, k: Omit<Carrier, 'id'> & { id?: string }) => push(c, 'saveCarrier', k)
export const updateSettings = (_: D, c: Recorder, s: Db['settings']) => push(c, 'updateSettings', s)
