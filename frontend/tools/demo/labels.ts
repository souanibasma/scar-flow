import type { FinanceStatus, MovementType, OrderStatus, Shortage } from './types'
const t = (s: string) => s
export type Tone = 'neutral' | 'ink' | 'info' | 'good' | 'warn' | 'bad'
const L = (label: string, tone: Tone) => ({ get label() { return t(label) }, tone })
export const STATUS: Record<OrderStatus, { label: string; tone: Tone }> = {
  new: L('Nouvelle', 'neutral'), confirmed: L('Confirmée', 'ink'), preparing: L('En préparation', 'ink'), ready: L('Prête', 'ink'),
  collected: L('Collectée', 'info'), at_agency: L('En agence', 'info'), in_transit: L('En transit', 'info'), out_for_delivery: L('En livraison', 'info'),
  delivered: L('Livrée', 'good'), return_requested: L('Retour demandé', 'warn'), return_in_transit: L('Retour en cours', 'warn'), return_at_agency: L('Retour en agence', 'warn'),
  returned: L('Retournée SCAR', 'neutral'), cancelled: L('Annulée', 'bad'),
}
export const FINANCE: Record<FinanceStatus, { label: string; tone: Tone }> = {
  expected: L('Paiement attendu', 'neutral'), held: L('Détenu par le livreur', 'warn'), transfer_pending: L('Versement en attente', 'info'), partial: L('Partiellement versé', 'bad'),
  received: L('Paiement reçu', 'good'), reconciled: L('Rapproché', 'good'), adjusted: L('Ajusté / remboursé', 'neutral'),
}
export const MOVE: Record<MovementType, { label: string; tone: Tone }> = {
  purchase: L('Réassort', 'good'), adjustment: L('Ajustement', 'neutral'), shipment: L('Expédition', 'info'), return_to_agency: L('Retour → Dépôt', 'warn'),
  return_received: L('Dépôt → Maison', 'good'), damaged: L('Endommagé', 'bad'), transfer: L('Transfert', 'ink'),
}
export const RESOLUTION: Record<Shortage['resolution'], { label: string; tone: Tone }> = {
  open: L('Ouverte', 'bad'), restocked: L('Réassort', 'good'), partial: L('Livraison partial', 'warn'), substituted: L('Substituée', 'good'), cancelled: L('Annulée', 'neutral'),
}
