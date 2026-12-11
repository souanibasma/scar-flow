import type { FinanceStatus, MovementType, OrderStatus, Shortage } from './types'
import { t } from '../lib/i18n'
export type Tone = 'neutral' | 'ink' | 'info' | 'good' | 'warn' | 'bad'
const L = (label: string, tone: Tone) => ({ get label() { return t(label) }, tone })
export const STATUS: Record<OrderStatus, { label: string; tone: Tone }> = {
  new: L('New', 'neutral'), confirmed: L('Confirmed', 'ink'), preparing: L('Preparing', 'ink'), ready: L('Ready for pickup', 'ink'),
  collected: L('Collected', 'info'), at_agency: L('In delivery agency', 'info'), in_transit: L('In transit', 'info'), out_for_delivery: L('Out for delivery', 'info'),
  delivered: L('Delivered', 'good'), return_requested: L('Return requested', 'warn'), return_in_transit: L('Return in progress', 'warn'), return_at_agency: L('Returned to agency', 'warn'),
  returned: L('Returned to SCAR', 'neutral'), cancelled: L('Cancelled', 'bad'),
}
export const FINANCE: Record<FinanceStatus, { label: string; tone: Tone }> = {
  expected: L('Payment expected', 'neutral'), held: L('Held by courier', 'warn'), transfer_pending: L('Transfer pending', 'info'), partial: L('Partially paid', 'bad'),
  received: L('Payment received', 'good'), reconciled: L('Reconciled', 'good'), adjusted: L('Adjusted / refunded', 'neutral'),
}
export const MOVE: Record<MovementType, { label: string; tone: Tone }> = {
  purchase: L('Restock', 'good'), adjustment: L('Adjustment', 'neutral'), shipment: L('Shipped', 'info'), return_to_agency: L('Return → Return Stock', 'warn'),
  return_received: L('Return → Main Stock', 'good'), damaged: L('Damaged', 'bad'), transfer: L('Transfer', 'ink'),
}
export const RESOLUTION: Record<Shortage['resolution'], { label: string; tone: Tone }> = {
  open: L('Open', 'bad'), restocked: L('Restocked', 'good'), partial: L('Partial delivery', 'warn'), substituted: L('Replaced', 'good'), cancelled: L('Cancelled', 'neutral'),
}
