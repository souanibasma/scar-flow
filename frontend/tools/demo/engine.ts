/**
 * Moteur métier SCAR FLOW : seul endroit où l'état est modifié.
 * Chaque fonction lève une BusinessError si une règle est violée. Appelée dans un `produce` (immer),
 * toute la modification est alors annulée : comportement transactionnel, transposable en transaction SQL.
 */
import type { Carrier, Db, Expense, ExpenseCategory, FinanceStatus, Location, Money, MovementType, Order, OrderItem, OrderStatus, Product, Shortage, Transfer } from './types'
import { STATUS } from './labels'

export class BusinessError extends Error {}
export interface Ctx { now: string; user: string }
function fail(m: string): never { throw new BusinessError(m) }
export const uid = (db: Db, p: string) => `${p}${++db.seq}`
export const ctxNow = (): Ctx => ({ now: new Date().toISOString(), user: 'Owner' })

export const itemsTotal = (o: Pick<Order, 'items'>) => o.items.reduce((s, i) => s + i.price * i.qty, 0)
/** Montant COD : ce que le client paie au livreur. */
export const cod = (o: Order) => itemsTotal(o) + o.shippingCharged
/** Net dû à SCAR : COD − frais de livraison retenus par la société de livraison. */
export const netDue = (o: Order) => cod(o) - o.carrierFee
export const PRE_SHIP: OrderStatus[] = ['new', 'confirmed', 'preparing', 'ready']
export const WITH_CARRIER: OrderStatus[] = ['collected', 'at_agency', 'in_transit', 'out_for_delivery']
export const RETURNING: OrderStatus[] = ['return_requested', 'return_in_transit', 'return_at_agency']

export const TRANSITIONS: Record<OrderStatus, OrderStatus[]> = {
  new: ['confirmed', 'cancelled'], confirmed: ['preparing', 'cancelled'], preparing: ['ready', 'cancelled'], ready: ['collected', 'cancelled'],
  collected: ['at_agency', 'in_transit', 'return_requested'], at_agency: ['in_transit', 'out_for_delivery', 'return_requested'], in_transit: ['out_for_delivery', 'return_requested'],
  out_for_delivery: ['delivered', 'at_agency', 'return_requested'], delivered: ['return_requested'], return_requested: ['return_in_transit'], return_in_transit: ['return_at_agency'],
  return_at_agency: [], returned: [], cancelled: [],
}

const audit = (db: Db, c: Ctx, action: string, target: string) => { db.audit.push({ id: uid(db, 'a'), date: c.now, user: c.user, action, target }) }
const hist = (o: Order, c: Ctx, kind: 'status' | 'finance' | 'note', value: string) => { o.history.push({ date: c.now, kind, value, user: c.user }) }
const setFinance = (o: Order, c: Ctx, f: FinanceStatus) => { if (o.finance !== f) { o.finance = f; hist(o, c, 'finance', f) } }
export const getOrder = (db: Db, id: string): Order => db.orders[id] ?? fail('Commande introuvable')

// ───────────── Stock
export const available = (db: Db, v: string) => { const s = db.stock[v]; return s ? s.main - s.reserved : 0 }

function move(db: Db, c: Ctx, variantId: string, qty: number, from: Location, to: Location, type: MovementType, extra: { orderId?: string; note?: string } = {}) {
  if (!Number.isInteger(qty) || qty <= 0) fail('La quantité doit être un entier positif')
  const s = db.stock[variantId] ?? fail('Variante introuvable')
  if (from !== 'external' && s[from] < qty) fail(`Stock insuffisant : ${s[from]} unité(s) présente(s), ${qty} demandée(s)`)
  if (from !== 'external') s[from] -= qty
  if (to !== 'external') s[to] += qty
  if (s.main < s.reserved) fail(`Opération impossible : ${s.reserved} unité(s) sont réservées à des commandes`)
  db.movements.push({ id: uid(db, 'm'), date: c.now, variantId, qty, from, to, type, user: c.user, mainAfter: s.main, returnsAfter: s.returns, ...extra })
}

export function adjustStock(db: Db, c: Ctx, variantId: string, delta: number, note: string, purchase = false) {
  if (delta === 0) return
  if (delta > 0) move(db, c, variantId, delta, 'external', 'main', purchase ? 'purchase' : 'adjustment', { note })
  else move(db, c, variantId, -delta, 'main', 'external', 'adjustment', { note })
  audit(db, c, `Stock ${delta > 0 ? '+' : ''}${delta} (${note})`, db.variants[variantId].sku)
}
export function markDamaged(db: Db, c: Ctx, variantId: string, qty: number, note: string) {
  move(db, c, variantId, qty, 'main', 'damaged', 'damaged', { note })
  audit(db, c, `${qty} unité(s) endommagée(s)`, db.variants[variantId].sku)
}
/** Unités du Dépôt rattachées à un retour identifié : elles ne sortent du Dépôt que par la réception du retour. */
export const depotTied = (db: Db, v: string) => Object.values(db.orders).filter(o => o.status === 'return_at_agency').reduce((s, o) => s + o.items.filter(i => i.variantId === v).reduce((a, i) => a + i.qty, 0), 0)
export function transferDepotToMaison(db: Db, c: Ctx, variantId: string, qty: number, note: string) {
  if (qty > db.stock[variantId].returns - depotTied(db, variantId)) fail('Ces unités sont rattachées à des retours : confirmez leur réception dans l’onglet « Retours à réceptionner »')
  move(db, c, variantId, qty, 'returns', 'main', 'transfer', { note })
  audit(db, c, `Transfert Dépôt → Maison ×${qty}`, db.variants[variantId].sku)
}
export function addDepot(db: Db, c: Ctx, variantId: string, qty: number, note: string) {
  move(db, c, variantId, qty, 'external', 'returns', 'adjustment', { note })
  audit(db, c, `Ajout Stock Dépôt ×${qty}`, db.variants[variantId].sku)
}

// ───────────── Disponibilité & réservation
export interface CheckLine { variantId: string; requested: number; available: number; missing: number; price: Money }
/** Regroupe par variante (une même variante peut figurer sur plusieurs lignes) puis compare au disponible. */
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
/** Tout ou rien : une commande incomplète n'immobilise aucune unité. */
export function tryReserve(db: Db, c: Ctx, o: Order): boolean {
  if (o.reserved) return true
  const chk = checkAvailability(db, o.items)
  if (!chk.ok) return false
  for (const l of chk.lines) {
    db.stock[l.variantId].reserved += l.requested
    db.reservations.push({ id: uid(db, 'r'), orderId: o.id, variantId: l.variantId, qty: l.requested, status: 'active', createdAt: c.now })
  }
  o.reserved = true
  return true
}
function closeReservations(db: Db, c: Ctx, o: Order, status: 'consumed' | 'released') {
  for (const r of db.reservations) {
    if (r.orderId === o.id && r.status === 'active') { r.status = status; r.closedAt = c.now; db.stock[r.variantId].reserved -= r.qty }
  }
  o.reserved = false
}

// ───────────── Commandes
export interface NewOrder { customer: string; phone: string; address: string; city: string; items: { variantId: string; qty: number; price?: Money }[]; carrierId: string; source?: 'shopify' | 'manual'; shippingCharged?: Money }
export function createOrder(db: Db, c: Ctx, d: NewOrder): Order {
  if (!d.customer.trim() || !d.phone.trim()) fail('Nom et téléphone du client obligatoires')
  if (!d.items.length) fail('Ajoutez au moins un article')
  const carrier = db.carriers[d.carrierId] ?? fail('Société de livraison introuvable')
  const items: OrderItem[] = d.items.map(i => {
    const v = db.variants[i.variantId] ?? fail('Variante introuvable')
    const p = db.products[v.productId]
    if (!Number.isInteger(i.qty) || i.qty <= 0) fail('Quantité invalide')
    return { variantId: i.variantId, qty: i.qty, price: i.price ?? p.price, cost: p.cost }
  })
  const id = uid(db, 'o')
  const o: Order = { id, number: `SC-${1000 + Object.keys(db.orders).length + 1}`, source: d.source ?? 'manual', customer: d.customer.trim(), phone: d.phone.trim(), address: d.address, city: d.city, items, shippingCharged: d.shippingCharged ?? db.settings.shippingCharged, carrierId: carrier.id, carrierFee: carrier.fee, status: 'new', finance: 'expected', createdAt: c.now, received: 0, reserved: false, history: [] }
  hist(o, c, 'status', 'new')
  if (!tryReserve(db, c, o)) {
    const lines = checkAvailability(db, items).lines.filter(l => l.missing > 0)
    const sid = uid(db, 's')
    db.shortages[sid] = { id: sid, orderId: id, date: c.now, lines, orderValue: itemsTotal(o), resolution: 'open', lostValue: 0 }
    hist(o, c, 'note', `Stock shortage: ${lines.map(l => `${db.variants[l.variantId].sku} (missing ${l.missing})`).join(', ')}`)
  }
  db.orders[id] = o
  audit(db, c, 'Commande créée', o.number)
  return db.orders[id]
}
export const openShortage = (db: Db, orderId: string): Shortage | undefined => Object.values(db.shortages).find(s => s.orderId === orderId && s.resolution === 'open')
function resolve(s: Shortage | undefined, c: Ctx, r: Shortage['resolution'], lost = 0) { if (s) { s.resolution = r; s.resolvedAt = c.now; s.lostValue = lost } }

export function setStatus(db: Db, c: Ctx, id: string, next: OrderStatus) {
  const o = getOrder(db, id)
  if (!TRANSITIONS[o.status].includes(next)) fail(`Transition impossible : ${STATUS[o.status].label} → ${STATUS[next].label}`)
  if (PRE_SHIP.includes(next) && !o.reserved) fail('Confirmation bloquée : le stock de cette commande n’est pas garanti')
  if (next === 'collected') {
    if (!o.reserved) fail('Expédition bloquée : aucune réservation active')
    closeReservations(db, c, o, 'consumed')
    for (const i of o.items) move(db, c, i.variantId, i.qty, 'main', 'external', 'shipment', { orderId: o.id })
    o.collectedAt = c.now
    o.tracking ??= `${db.carriers[o.carrierId].name.slice(0, 2).toUpperCase()}${100000 + Number(o.id.slice(1))}`
  }
  if (next === 'cancelled') { closeReservations(db, c, o, 'released'); resolve(openShortage(db, id), c, 'cancelled', itemsTotal(o)); setFinance(o, c, 'adjusted') }
  if (next === 'delivered') { o.deliveredAt = c.now; setFinance(o, c, 'held') }
  if (next === 'return_requested') {
    if (inOpenTransfer(db, id)) fail('Cette commande figure dans un versement annoncé : enregistrez d’abord sa réception')
    if (o.received > 0) o.refund = { date: c.now, amount: o.received }
    setFinance(o, c, 'adjusted')
  }
  if (next === 'return_in_transit') { o.returnFee = db.carriers[o.carrierId].returnFee; o.returnAt = c.now }
  if (next === 'return_at_agency') {
    if (o.returnAgencyAt) fail('Ce retour a déjà été enregistré au Stock Dépôt')
    for (const i of o.items) move(db, c, i.variantId, i.qty, 'external', 'returns', 'return_to_agency', { orderId: o.id })
    o.returnAgencyAt = c.now
  }
  o.status = next
  hist(o, c, 'status', next)
  audit(db, c, `Statut → ${STATUS[next].label}`, o.number)
}

/** Réception physique d'un retour : Dépôt → Maison (conforme) ou → Endommagé. Idempotence garantie par returnReceivedAt. */
export function receiveReturn(db: Db, c: Ctx, id: string, damaged: Record<number, number>) {
  const o = getOrder(db, id)
  if (o.returnReceivedAt) fail('Ce retour a déjà été réceptionné : stock non modifié')
  if (o.status !== 'return_at_agency') fail('Seul un retour arrivé en agence peut être réceptionné')
  o.items.forEach((i, idx) => {
    const bad = damaged[idx] ?? 0
    if (!Number.isInteger(bad) || bad < 0 || bad > i.qty) fail('Quantité endommagée invalide')
    if (i.qty - bad) move(db, c, i.variantId, i.qty - bad, 'returns', 'main', 'return_received', { orderId: o.id, note: 'Quality control passed' })
    if (bad) move(db, c, i.variantId, bad, 'returns', 'damaged', 'damaged', { orderId: o.id, note: 'Quality control failed' })
  })
  o.returnReceivedAt = c.now
  o.status = 'returned'
  hist(o, c, 'status', 'returned')
  audit(db, c, 'Retour réceptionné', o.number)
}

// ───────────── Résolution des ruptures
export function retryReservation(db: Db, c: Ctx, id: string) {
  const o = getOrder(db, id)
  if (o.status !== 'new') fail('Cette commande n’attend plus de stock')
  if (!tryReserve(db, c, o)) fail('Stock toujours insuffisant pour cette commande')
  resolve(openShortage(db, id), c, 'restocked')
  hist(o, c, 'note', 'Stock reserved after restock')
  audit(db, c, 'Rupture résolue (réassort)', o.number)
}
export function fulfillPartially(db: Db, c: Ctx, id: string) {
  const o = getOrder(db, id)
  const s = openShortage(db, id) ?? fail('Aucune rupture open')
  const before = itemsTotal(o)
  const left: Record<string, number> = {}
  for (const i of o.items) left[i.variantId] ??= Math.max(0, available(db, i.variantId))
  const items = o.items.map(i => { const q = Math.min(i.qty, left[i.variantId]); left[i.variantId] -= q; return { ...i, qty: q } }).filter(i => i.qty > 0)
  if (!items.length) fail('Aucun article disponible : livraison partial impossible')
  o.items = items
  if (!tryReserve(db, c, o)) fail('Réservation impossible')
  resolve(s, c, 'partial', before - itemsTotal(o))
  hist(o, c, 'note', 'Order reduced to available quantities')
  audit(db, c, 'Livraison partial', o.number)
}
export function substitute(db: Db, c: Ctx, id: string, from: string, to: string) {
  const o = getOrder(db, id)
  if (!PRE_SHIP.includes(o.status) || o.reserved) fail('Substitution impossible à ce stade')
  const a = db.variants[from] ?? fail('Variante introuvable')
  const b = db.variants[to] ?? fail('Variante introuvable')
  const p = db.products[b.productId]
  for (const i of o.items) if (i.variantId === from) { i.variantId = to; if (a.productId !== b.productId) { i.price = p.price; i.cost = p.cost } }
  hist(o, c, 'note', `${a.sku} replaced by ${b.sku}`)
  if (tryReserve(db, c, o)) resolve(openShortage(db, id), c, 'substituted')
  audit(db, c, 'Variante substituée', o.number)
}

// ───────────── Versements & rapprochement
/** Reste à verser par la société de livraison pour une commande. */
export const outstanding = (o: Order) => (o.status === 'delivered' ? Math.max(0, netDue(o) - o.received - (o.gapAccepted ?? 0)) : 0)
const inOpenTransfer = (db: Db, id: string) => Object.values(db.transfers).some(t => t.status === 'announced' && t.lines.some(l => l.orderId === id))
export const transferable = (db: Db, carrierId: string) => {
  const busy = new Set(Object.values(db.transfers).filter(t => t.status === 'announced').flatMap(t => t.lines.map(l => l.orderId)))
  return Object.values(db.orders).filter(o => o.carrierId === carrierId && outstanding(o) > 0 && !busy.has(o.id))
}
export function announceTransfer(db: Db, c: Ctx, carrierId: string, orderIds: string[], ref?: string): Transfer {
  const ids = [...new Set(orderIds)]
  if (!ids.length) fail('Sélectionnez au moins une commande')
  const lines = ids.map(oid => {
    const o = getOrder(db, oid)
    if (o.carrierId !== carrierId) fail(`${o.number} n’appartient pas à cette société de livraison`)
    if (o.status !== 'delivered') fail(`${o.number} n’est pas livrée`)
    if (inOpenTransfer(db, oid)) fail(`${o.number} figure déjà dans un versement en attente`)
    const expected = outstanding(o)
    if (expected <= 0) fail(`${o.number} est déjà entièrement versée`)
    setFinance(o, c, 'transfer_pending')
    return { orderId: oid, expected, received: 0 }
  })
  const r = ref?.trim() || `TRF-${1000 + Object.keys(db.transfers).length + 1}`
  if (Object.values(db.transfers).some(t => t.ref === r)) fail('Cette référence de versement existe déjà')
  const id = uid(db, 't')
  db.transfers[id] = { id, ref: r, carrierId, status: 'announced', announcedAt: c.now, lines }
  audit(db, c, 'Versement annoncé', r)
  return db.transfers[id]
}
export function receiveTransfer(db: Db, c: Ctx, id: string, amounts: Record<string, Money>) {
  const t = db.transfers[id] ?? fail('Versement introuvable')
  if (t.status !== 'announced') fail('Ce versement a déjà été encaissé')
  for (const l of t.lines) {
    const o = getOrder(db, l.orderId)
    const a = amounts[l.orderId] ?? l.expected
    if (!(a >= 0) || a > l.expected) fail(`${o.number} : le montant reçu doit être compris entre 0 et le montant attendu`)
    l.received = a
    o.received += a
    if (a > 0) o.paidAt = c.now
    setFinance(o, c, outstanding(o) === 0 ? 'received' : o.received > 0 ? 'partial' : 'held')
  }
  t.status = 'received'
  t.receivedAt = c.now
  audit(db, c, 'Versement encaissé', t.ref)
}
export function reconcileTransfer(db: Db, c: Ctx, id: string, acceptGaps = false) {
  const t = db.transfers[id] ?? fail('Versement introuvable')
  if (t.status !== 'received') fail('Enregistrez d’abord la réception du versement')
  for (const l of t.lines) {
    const o = getOrder(db, l.orderId)
    if (o.status !== 'delivered') continue
    if (acceptGaps && outstanding(o) > 0 && !inOpenTransfer(db, o.id)) {
      o.gapAccepted = (o.gapAccepted ?? 0) + outstanding(o)
      hist(o, c, 'note', 'Écart de versement accepté en perte')
    }
    if (outstanding(o) === 0) setFinance(o, c, 'reconciled')
  }
  t.status = 'reconciled'
  t.reconciledAt = c.now
  audit(db, c, acceptGaps ? 'Versement rapproché (écarts acceptés)' : 'Versement rapproché', t.ref)
}

// ───────────── Produits, dépenses, livreurs
export interface ProductInput { id?: string; name: string; category: string; gender: Product['gender']; image: string; cost: Money; price: Money; variants: { id?: string; color: string; size: string; sku: string; minStock: number; initial?: number }[] }
export function saveProduct(db: Db, c: Ctx, d: ProductInput): string {
  if (!d.name.trim()) fail('Nom du produit obligatoire')
  if (!d.variants.length) fail('Ajoutez au moins une variante')
  if (!(d.price > 0) || !(d.cost >= 0)) fail('Prix ou coût invalide')
  const id = d.id ?? uid(db, 'p')
  const prev = db.products[id]
  db.products[id] = { ...(prev ?? { restockable: true, archived: false, createdAt: c.now, collection: 'SCAR' }), id, name: d.name.trim(), category: d.category, gender: d.gender, image: d.image, cost: d.cost, price: d.price }
  const keys = new Set<string>(), kept = new Set<string>()
  for (const v of d.variants) {
    if (!v.color.trim() || !v.size.trim() || !v.sku.trim()) fail('Couleur, taille et SKU sont obligatoires pour chaque variante')
    const k = `${v.color.trim().toLowerCase()}/${v.size.trim().toLowerCase()}`
    if (keys.has(k)) fail(`Variante en double : ${v.color} / ${v.size}`)
    keys.add(k)
    if (Object.values(db.variants).some(x => x.sku === v.sku && x.id !== v.id)) fail(`SKU déjà utilisé : ${v.sku}`)
    const vid = v.id ?? uid(db, 'v')
    kept.add(vid)
    db.variants[vid] = { id: vid, productId: id, color: v.color.trim(), size: v.size.trim(), sku: v.sku, minStock: v.minStock }
    if (!db.stock[vid]) {
      db.stock[vid] = { main: 0, returns: 0, damaged: 0, reserved: 0 }
      if (v.initial) adjustStock(db, c, vid, v.initial, 'Opening stock')
    }
  }
  for (const v of Object.values(db.variants)) {
    if (v.productId !== id || kept.has(v.id) || v.archived) continue
    const s = db.stock[v.id]
    if (s.main || s.returns || s.reserved) fail(`${v.sku} a encore du stock : soldez-le avant de retirer la variante`)
    v.archived = true
  }
  audit(db, c, prev ? 'Produit modifié' : 'Produit créé', d.name)
  return id
}
export function setArchived(db: Db, c: Ctx, id: string, archived: boolean) {
  db.products[id].archived = archived
  audit(db, c, archived ? 'Produit archivé' : 'Produit restauré', db.products[id].name)
}
/** Suppression définitive réservée aux produits sans historique ; sinon archiver. */
export function deleteProduct(db: Db, c: Ctx, id: string) {
  const vs = Object.values(db.variants).filter(v => v.productId === id).map(v => v.id)
  if (db.movements.some(m => vs.includes(m.variantId)) || Object.values(db.orders).some(o => o.items.some(i => vs.includes(i.variantId)))) fail('Ce produit possède un historique : archivez-le plutôt que de le supprimer')
  audit(db, c, 'Produit supprimé', db.products[id].name)
  vs.forEach(v => { delete db.variants[v]; delete db.stock[v] })
  delete db.products[id]
}
export const FIXED: ExpenseCategory[] = ['Rent', 'Salaries', 'Subscriptions', 'Internet']
export function saveExpense(db: Db, c: Ctx, e: Omit<Expense, 'id'> & { id?: string }) {
  if (!e.name.trim()) fail('Nom de la dépense obligatoire')
  if (!(e.amount > 0)) fail('Le montant doit être positif')
  const id = e.id ?? uid(db, 'e')
  db.expenses[id] = { ...e, id }
  audit(db, c, e.id ? 'Dépense modifiée' : 'Dépense ajoutée', e.name)
}
export function deleteExpense(db: Db, c: Ctx, id: string) {
  audit(db, c, 'Dépense supprimée', db.expenses[id].name)
  delete db.expenses[id]
}
export function saveCarrier(db: Db, c: Ctx, d: Omit<Carrier, 'id'> & { id?: string }) {
  if (!d.name.trim()) fail('Nom obligatoire')
  if (!(d.fee >= 0) || !(d.returnFee >= 0) || !(d.payDays >= 0)) fail('Valeurs invalides')
  const id = d.id ?? uid(db, 'c')
  db.carriers[id] = { ...d, id }
  audit(db, c, 'Société de livraison enregistrée', d.name)
}
