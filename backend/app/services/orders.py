"""Order life cycle, stock reservation and shortage resolution (PFE core contribution)."""
from sqlalchemy import select

from .. import models as m
from ..db import get_settings
from .core import PRE_SHIP, TRANSITIONS, Ctx, audit, book, by_variant, cod, fail, hist, items_total, lock_order, lock_stock, move, next_number, set_finance


def try_reserve(c: Ctx, o: m.Order) -> list[tuple[int, int, int]]:
    """All-or-nothing reservation. Returns [] on success, else [(variant, requested, available)] for missing lines."""
    if o.reserved:
        return []
    need = by_variant(o.items)
    inv = lock_stock(c, need)  # ← concurrent orders on the same variant serialize here
    missing = [(v, q, inv[v].main - inv[v].reserved) for v, q in need.items() if inv[v].main - inv[v].reserved < q]
    if missing:
        return missing
    for v, q in need.items():
        inv[v].reserved += q
        c.s.add(m.Reservation(order_id=o.id, variant_id=v, qty=q, status="active", created_at=c.now))
    o.reserved = True
    return []


def close_reservations(c: Ctx, o: m.Order, status: str):
    rows = c.s.scalars(select(m.Reservation).where(m.Reservation.order_id == o.id, m.Reservation.status == "active")).all()
    inv = lock_stock(c, [r.variant_id for r in rows]) if rows else {}
    for r in rows:
        r.status, r.closed_at = status, c.now
        inv[r.variant_id].reserved -= r.qty
    o.reserved = False


def create_order(c: Ctx, *, customer, phone, address="", city="", items, carrier_id, source="manual", shipping_charged=None, adjustment=0, number=None, shopify_id=None, created_at=None) -> m.Order:
    if not customer.strip() or (source == "manual" and not phone.strip()):
        fail("Customer name and phone number are required")
    if not items:
        fail("Add at least one item")
    carrier = c.s.get(m.Carrier, carrier_id) or fail("Delivery company not found")
    o = m.Order(number=number or next_number(c, "order_number_seq", "SC"), source=source, shopify_id=shopify_id, customer=customer.strip(), phone=phone.strip(), address=address, city=city,
                shipping_charged=get_settings(c.s).shipping_charged if shipping_charged is None else shipping_charged, adjustment=adjustment, status="new", finance="expected", created_at=created_at or c.now, received=0, reserved=False)
    for i in items:
        v = c.s.get(m.Variant, i["variant_id"]) or fail("Variant not found")
        if i["qty"] <= 0:
            fail("Invalid quantity")
        if source == "manual" and (v.archived or v.product.archived):
            fail(f"{v.sku} is archived and cannot be ordered")
        price = i.get("price")
        o.items.append(m.OrderItem(variant_id=v.id, qty=i["qty"], price=price if price is not None else (v.price if v.price is not None else v.product.price), cost=v.cost if v.cost is not None else v.product.cost))
    o.shipment = m.Shipment(carrier_id=carrier.id, fee=carrier.fee)
    c.s.add(o)
    hist(c, o, "status", "new")
    c.s.flush()
    reserve_or_flag(c, o)
    audit(c, "Order created", o.number)
    return o


def reserve_or_flag(c: Ctx, o: m.Order):
    missing = try_reserve(c, o)
    if not missing:
        return
    price = {i.variant_id: i.price for i in o.items}
    c.s.add(m.Shortage(order_id=o.id, date=c.now, order_value=items_total(o), resolution="open", lost_value=0,
                       lines=[m.ShortageLine(variant_id=v, requested=q, available=max(0, a), missing=q - max(0, a), price=price[v]) for v, q, a in missing]))
    hist(c, o, "note", "Stock shortage: " + ", ".join(f"{c.s.get(m.Variant, v).sku} (missing {q - max(0, a)})" for v, q, a in missing))


def open_shortage(c: Ctx, oid: int):
    return c.s.scalar(select(m.Shortage).where(m.Shortage.order_id == oid, m.Shortage.resolution == "open"))


def _resolve(c: Ctx, sh, how: str, lost=0):
    if sh:
        sh.resolution, sh.resolved_at, sh.lost_value = how, c.now, lost


def set_status(c: Ctx, order_id: int, to: str):
    o = lock_order(c, order_id)
    if to not in TRANSITIONS[o.status]:
        fail(f"{o.number}: cannot go from {o.status.replace('_', ' ')} to {to.replace('_', ' ')}")
    if to in PRE_SHIP and not o.reserved:
        fail(f"{o.number} cannot be confirmed: its stock is not guaranteed")
    if to == "collected":
        if c.s.get(m.Carrier, o.shipment.carrier_id).placeholder:
            fail(f"{o.number}: choose its delivery company first (order → Details → Edit)")
        if not o.reserved:
            fail(f"{o.number} cannot ship: no active reservation")
        close_reservations(c, o, "consumed")
        need = by_variant(o.items)
        inv = lock_stock(c, need)
        for v, q in need.items():
            move(c, inv[v], q, "main", "external", "shipment", o.id)
        o.shipment.collected_at = c.now
    elif to == "cancelled":
        close_reservations(c, o, "released")
        _resolve(c, open_shortage(c, o.id), "cancelled", items_total(o))
        set_finance(c, o, "adjusted")
    elif to == "delivered":
        o.shipment.delivered_at = c.now
        set_finance(c, o, "held")
    elif to == "return_requested":
        if c.s.scalar(select(m.TransferLine.id).where(m.TransferLine.order_id == o.id, m.TransferLine.open)):
            fail(f"{o.number} is part of an announced transfer: record its reception first")
        if o.received > 0:
            o.refund_amount, o.refund_date = o.received, c.now
            book(c, "refund", -o.received, f"refund:{o.id}", o.id)
        set_finance(c, o, "adjusted")
    elif to == "return_in_transit":
        o.return_fee, o.return_at = c.s.get(m.Carrier, o.shipment.carrier_id).return_fee, c.now
        if o.return_fee:
            book(c, "return_fee", -o.return_fee, f"return_fee:{o.id}", o.id)
    elif to == "return_at_agency":
        need = by_variant(o.items)
        inv = lock_stock(c, need)
        for v, q in need.items():
            move(c, inv[v], q, "external", "returns", "return_to_agency", o.id)
        o.return_agency_at = c.now
    o.status = to
    hist(c, o, "status", to)
    audit(c, f"Status → {to.replace('_', ' ')}", o.number)


def receive_return(c: Ctx, order_id: int, damaged: dict[int, int]):
    """Physical reception with quality control. `damaged`: {item index: quantity}."""
    o = lock_order(c, order_id)
    if o.return_received_at:
        fail("This return has already been received: stock was not changed")
    if o.status != "return_at_agency":
        fail("Only a return that reached the agency can be received")
    good, bad = {}, {}
    for idx, i in enumerate(o.items):
        b = damaged.get(idx, 0)
        if b < 0 or b > i.qty:
            fail("Invalid damaged quantity")
        good[i.variant_id] = good.get(i.variant_id, 0) + i.qty - b
        bad[i.variant_id] = bad.get(i.variant_id, 0) + b
    inv = lock_stock(c, good)
    for v in good:
        if good[v]:
            move(c, inv[v], good[v], "returns", "main", "return_received", o.id, "Quality control passed")
        if bad[v]:
            move(c, inv[v], bad[v], "returns", "damaged", "damaged", o.id, "Quality control failed")
    o.return_received_at, o.status = c.now, "returned"
    hist(c, o, "status", "returned")
    audit(c, "Return received", o.number)


def retry_reservation(c: Ctx, order_id: int):
    o = lock_order(c, order_id)
    if o.status != "new":
        fail("This order is no longer waiting for stock")
    if try_reserve(c, o):
        fail(f"{o.number}: stock is still insufficient")
    _resolve(c, open_shortage(c, o.id), "restocked")
    hist(c, o, "note", "Stock reserved after restock")
    audit(c, "Shortage resolved (restock)", o.number)


def fulfill_partially(c: Ctx, order_id: int):
    o = lock_order(c, order_id)
    sh = open_shortage(c, o.id) or fail("No open shortage on this order")
    inv = lock_stock(c, by_variant(o.items))
    before = items_total(o)
    left = {v: max(0, i.main - i.reserved) for v, i in inv.items()}
    for i in list(o.items):
        q = min(i.qty, left[i.variant_id])
        left[i.variant_id] -= q
        if q:
            i.qty = q
        else:
            o.items.remove(i)
    if not o.items:
        fail("Nothing is available: partial fulfilment is impossible")
    if cod(o) < o.shipment.fee:
        fail("The reduced order would be worth less than its delivery fee")
    if try_reserve(c, o):
        fail("Reservation failed")
    _resolve(c, sh, "partial", before - items_total(o))
    hist(c, o, "note", "Order reduced to available quantities")
    audit(c, "Partial fulfilment", o.number)


def substitute(c: Ctx, order_id: int, from_variant: int, to_variant: int):
    o = lock_order(c, order_id)
    if o.status not in PRE_SHIP or o.reserved:
        fail("Substitution is not possible at this stage")
    a, b = (c.s.get(m.Variant, x) or fail("Variant not found") for x in (from_variant, to_variant))
    if not any(i.variant_id == a.id for i in o.items):
        fail("This variant is not in the order")
    for i in o.items:
        if i.variant_id == a.id:
            i.variant_id = b.id
            if a.product_id != b.product_id:
                i.price, i.cost = (b.price if b.price is not None else b.product.price), (b.cost if b.cost is not None else b.product.cost)
    hist(c, o, "note", f"{a.sku} replaced by {b.sku}")
    if not try_reserve(c, o):
        _resolve(c, open_shortage(c, o.id), "substituted")
    audit(c, "Variant substituted", o.number)


def add_note(c: Ctx, order_id: int, text: str, kind: str = "note"):
    o = lock_order(c, order_id)
    if not text.strip():
        fail("Write something first")
    hist(c, o, kind, text.strip())
    audit(c, "Call logged" if kind == "call" else "Note added", o.number)


def update_details(c: Ctx, order_id: int, *, customer, phone, address, city, carrier_id, tracking):
    o = lock_order(c, order_id)
    if not customer.strip() or not phone.strip():
        fail("Customer name and phone number are required")
    if carrier_id != o.shipment.carrier_id:
        if o.status not in PRE_SHIP:
            fail("The delivery company cannot change after the parcel was handed over")
        car = c.s.get(m.Carrier, carrier_id) or fail("Delivery company not found")
        o.shipment.carrier_id, o.shipment.fee = car.id, car.fee
        hist(c, o, "note", f"Delivery company changed to {car.name}")
    tracking = (tracking or "").strip() or None
    if tracking != o.shipment.tracking:
        if tracking and c.s.scalar(select(m.Shipment.order_id).where(m.Shipment.carrier_id == carrier_id, m.Shipment.tracking == tracking, m.Shipment.order_id != o.id)):
            fail("This tracking number is already used by another order")
        o.shipment.tracking = tracking
    o.customer, o.phone, o.address, o.city = customer.strip(), phone.strip(), address.strip(), city.strip()
    audit(c, "Order details updated", o.number)
