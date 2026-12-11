"""Stock operations, transfers & reconciliation, catalog, expenses, delivery companies."""
from datetime import datetime

from sqlalchemy import func, or_, select

from .. import models as m
from ..db import get_settings
from .core import Ctx, audit, book, fail, hist, lock_orders, lock_stock, move, next_number, outstanding, set_finance


def _sku(c, vid):
    return c.s.get(m.Variant, vid).sku


# ── stock ────────────────────────────────────────────────
LOCATIONS = {"main": "Main Stock", "returns": "Return Stock"}


def _tied_returns(c: Ctx, variant_id: int) -> int:
    """Units in Return Stock that belong to identified returns (order at the agency): only their reception can move them."""
    return c.s.scalar(select(func.coalesce(func.sum(m.OrderItem.qty), 0)).join(m.Order).where(m.Order.status == "return_at_agency", m.Order.return_received_at.is_(None), m.OrderItem.variant_id == variant_id))


def _change(c: Ctx, inv: m.Inventory, location: str, delta: int, note: str, purchase=False):
    if location not in LOCATIONS:
        fail("Unknown stock location")
    if delta > 0:
        move(c, inv, delta, "external", location, "purchase" if purchase and location == "main" else "adjustment", note=note)
    elif delta < 0:
        if location == "returns" and inv.returns + delta < _tied_returns(c, inv.variant_id):
            fail("These units belong to identified returns: confirm them in the 'Returns to receive' tab")
        move(c, inv, -delta, location, "external", "adjustment", note=note)


def adjust_stock(c: Ctx, variant_id: int, delta: int, note: str, purchase=False, location="main"):
    """Manual entry: +delta adds units to a location, -delta removes them. Available stock follows (main − reserved)."""
    if not delta:
        return
    _change(c, lock_stock(c, [variant_id])[variant_id], location, delta, note, purchase)
    audit(c, f"{LOCATIONS.get(location, location)} {delta:+d} ({note})", _sku(c, variant_id))


def set_stock_count(c: Ctx, variant_id: int, counted: int, note: str, location="main"):
    """Physical count: the location takes exactly `counted` units. The difference is recorded as one adjustment movement."""
    if counted < 0:
        fail("The counted quantity cannot be negative")
    inv = lock_stock(c, [variant_id])[variant_id]
    if location not in LOCATIONS:
        fail("Unknown stock location")
    before = getattr(inv, location)
    if location == "main" and counted < inv.reserved:
        fail(f"Not possible: {inv.reserved} unit(s) are reserved for orders. Count at least {inv.reserved}, or cancel those orders first")
    if counted == before:
        return
    _change(c, inv, location, counted - before, note)
    audit(c, f"{LOCATIONS[location]} counted: {before} → {counted} ({note})", _sku(c, variant_id))


def mark_damaged(c: Ctx, variant_id: int, qty: int, note: str):
    move(c, lock_stock(c, [variant_id])[variant_id], qty, "main", "damaged", "damaged", note=note)
    audit(c, f"{qty} unit(s) damaged", _sku(c, variant_id))


def add_return_stock(c: Ctx, variant_id: int, qty: int, note: str):
    move(c, lock_stock(c, [variant_id])[variant_id], qty, "external", "returns", "adjustment", note=note)
    audit(c, f"Return Stock +{qty}", _sku(c, variant_id))


def transfer_returns_to_main(c: Ctx, variant_id: int, qty: int, note: str):
    inv = lock_stock(c, [variant_id])[variant_id]
    if qty > inv.returns - _tied_returns(c, variant_id):
        fail("These units belong to identified returns: confirm them in the 'Returns to receive' tab")
    move(c, inv, qty, "returns", "main", "transfer", note=note)
    audit(c, f"Transfer Return → Main ×{qty}", _sku(c, variant_id))


# ── transfers ────────────────────────────────────────────
def announce_transfer(c: Ctx, carrier_id: int, order_ids: list[int], ref: str | None = None) -> m.Transfer:
    if (c.s.get(m.Carrier, carrier_id) or fail("Delivery company not found")).placeholder:
        fail("Choose a real delivery company")
    if not order_ids:
        fail("Select at least one order")
    ref = (ref or "").strip() or next_number(c, "transfer_number_seq", "TRF")
    if c.s.scalar(select(m.Transfer.id).where(m.Transfer.ref == ref)):
        fail("This transfer reference already exists")
    t = m.Transfer(ref=ref, carrier_id=carrier_id, status="announced", announced_at=c.now)
    for o in lock_orders(c, order_ids):
        if o.shipment.carrier_id != carrier_id:
            fail(f"{o.number} does not belong to this delivery company")
        if o.status != "delivered":
            fail(f"{o.number} is not delivered")
        if c.s.scalar(select(m.TransferLine.id).where(m.TransferLine.order_id == o.id, m.TransferLine.open)):
            fail(f"{o.number} is already in a pending transfer")
        if outstanding(o) <= 0:
            fail(f"{o.number} is already fully paid")
        t.lines.append(m.TransferLine(order_id=o.id, expected=outstanding(o), received=0, open=True))
        set_finance(c, o, "transfer_pending")
    c.s.add(t)
    c.s.flush()
    audit(c, "Transfer announced", ref)
    return t


def _lock_transfer(c: Ctx, tid: int) -> m.Transfer:
    c.s.flush()
    return c.s.scalar(select(m.Transfer).where(m.Transfer.id == tid).with_for_update().execution_options(populate_existing=True)) or fail("Transfer not found")


def receive_transfer(c: Ctx, transfer_id: int, amounts: dict[int, int]):
    t = _lock_transfer(c, transfer_id)
    if t.status != "announced":
        fail("This transfer has already been received")
    unknown = set(amounts) - {l.order_id for l in t.lines}
    if unknown:
        fail("An amount refers to an order that is not in this transfer")
    orders = {o.id: o for o in lock_orders(c, [l.order_id for l in t.lines])}
    for l in t.lines:
        o, a = orders[l.order_id], amounts.get(l.order_id, l.expected)
        if a < 0 or a > l.expected:
            fail(f"{o.number}: the received amount must be between 0 and the expected amount")
        l.received, l.open = a, False
        o.received += a
        if a:
            o.paid_at = c.now
            book(c, "transfer", a, f"transfer:{t.id}:{o.id}", o.id, t.id)
        set_finance(c, o, "received" if outstanding(o) == 0 else "partial" if o.received else "held")
    t.status, t.received_at = "received", c.now
    audit(c, "Transfer received", t.ref)


def reconcile_transfer(c: Ctx, transfer_id: int, accept_gaps=False):
    t = _lock_transfer(c, transfer_id)
    if t.status != "received":
        fail("Record the reception of this transfer first")
    for o in lock_orders(c, [l.order_id for l in t.lines]):
        if o.status != "delivered":
            continue
        pending = c.s.scalar(select(m.TransferLine.id).where(m.TransferLine.order_id == o.id, m.TransferLine.open))
        gap = outstanding(o)
        if accept_gaps and gap and not pending:
            o.gap_accepted = (o.gap_accepted or 0) + gap
            book(c, "gap_accepted", 0, f"gap:{t.id}:{o.id}", o.id, t.id)
            hist(c, o, "note", "Transfer gap accepted as a loss")
        if outstanding(o) == 0:
            set_finance(c, o, "reconciled")
    t.status, t.reconciled_at = "reconciled", c.now
    audit(c, "Transfer reconciled" + (" (gaps accepted)" if accept_gaps else ""), t.ref)


# ── catalog ──────────────────────────────────────────────
def save_product(c: Ctx, *, id=None, name, category, gender, image, cost, price, variants) -> m.Product:
    if not name.strip():
        fail("Product name is required")
    if not variants:
        fail("Add at least one variant")
    if price <= 0 or cost < 0:
        fail("Invalid price or cost")
    p = (c.s.get(m.Product, id) or fail("Product not found")) if id else m.Product(created_at=c.now, archived=False)
    p.name, p.category, p.gender, p.image, p.cost, p.price = name.strip(), category, gender, image, cost, price
    c.s.add(p)
    c.s.flush()
    existing = {v.id: v for v in c.s.scalars(select(m.Variant).where(m.Variant.product_id == p.id))}
    seen, kept = set(), set()
    for d in variants:
        color, size, sku = d["color"].strip(), d["size"].strip(), d["sku"].strip()
        if not (color and size and sku):
            fail("Color, size and SKU are required for every variant")
        if (color.lower(), size.lower()) in seen:
            fail(f"Duplicate variant: {color} / {size}")
        seen.add((color.lower(), size.lower()))
        clash = c.s.scalar(select(m.Variant).where(m.Variant.sku == sku))
        if clash and clash.id != d.get("id"):
            fail(f"SKU already used: {sku}")
        if d.get("id"):
            v = existing.get(d["id"]) or fail("Variant not found")
        else:
            v = m.Variant(product_id=p.id)
            c.s.add(v)
        if v.price is not None and v.price == p.price:
            v.price = None
        v.color, v.size, v.sku, v.min_stock, v.archived = color, size, sku, max(0, d.get("min_stock", 0)), False
        c.s.flush()
        kept.add(v.id)
        if not d.get("id"):
            c.s.add(m.Inventory(variant_id=v.id, main=0, returns=0, damaged=0, reserved=0))
            c.s.flush()
            if d.get("initial", 0) > 0:
                adjust_stock(c, v.id, d["initial"], "Opening stock")
    for v in existing.values():
        if v.id not in kept and not v.archived:
            inv = lock_stock(c, [v.id])[v.id]
            if inv.main or inv.returns or inv.reserved:
                fail(f"{v.sku} still has stock: empty it before removing the variant")
            v.archived = True
    audit(c, "Product updated" if id else "Product created", p.name)
    return p


def set_archived(c: Ctx, product_id: int, archived: bool):
    p = c.s.get(m.Product, product_id) or fail("Product not found")
    p.archived = archived
    audit(c, "Product archived" if archived else "Product restored", p.name)


def delete_product(c: Ctx, product_id: int):
    p = c.s.get(m.Product, product_id) or fail("Product not found")
    vs = c.s.scalars(select(m.Variant).where(m.Variant.product_id == p.id)).all()
    ids = [v.id for v in vs]
    used = any(c.s.scalar(select(t.id).where(t.variant_id.in_(ids)).limit(1)) for t in (m.Movement, m.OrderItem, m.ShortageLine, m.Reservation))
    if used:
        fail("This product has history: archive it instead of deleting it")
    for v in vs:
        c.s.delete(c.s.get(m.Inventory, v.id))
    c.s.flush()
    for v in vs:
        c.s.delete(v)
    c.s.flush()
    c.s.delete(p)
    audit(c, "Product deleted", p.name)


# ── expenses, companies, settings ────────────────────────
CATEGORIES = ("Rent", "Salaries", "Subscriptions", "Internet", "Stock purchase", "Packaging", "Advertising", "Other")


def save_expense(c: Ctx, *, id=None, name, category, amount, date: datetime, description="", kind, recurrence="none", end_date=None):
    if not name.strip():
        fail("Expense name is required")
    if amount <= 0:
        fail("The amount must be positive")
    if category not in CATEGORIES:
        fail("Unknown category")
    e = (c.s.get(m.Expense, id) or fail("Expense not found")) if id else m.Expense()
    e.name, e.category, e.amount, e.date, e.description, e.kind, e.recurrence, e.end_date = name.strip(), category, amount, date, description, kind, recurrence, end_date
    c.s.add(e)
    audit(c, "Expense updated" if id else "Expense added", e.name)


def delete_expense(c: Ctx, expense_id: int):
    e = c.s.get(m.Expense, expense_id) or fail("Expense not found")
    c.s.delete(e)
    audit(c, "Expense deleted", e.name)


def save_carrier(c: Ctx, *, id=None, name, fee, return_fee, pay_days, phone="", active=True) -> m.Carrier:
    if not name.strip():
        fail("Name is required")
    if fee < 0 or return_fee < 0 or pay_days < 0:
        fail("Invalid values")
    if c.s.scalar(select(m.Carrier.id).where(func.lower(m.Carrier.name) == name.strip().lower(), or_(id is None, m.Carrier.id != id))):
        fail("A delivery company with this name already exists")
    k = (c.s.get(m.Carrier, id) or fail("Delivery company not found")) if id else m.Carrier()
    if k.placeholder:
        fail("This entry only holds orders waiting for a company: it cannot be edited")
    k.name, k.fee, k.return_fee, k.pay_days, k.phone, k.active = name.strip(), fee, return_fee, pay_days, phone, active
    c.s.add(k)
    c.s.flush()
    audit(c, "Delivery company saved", k.name)
    return k


def update_settings(c: Ctx, *, opening_cash, shipping_charged, transit_alert_days, company_name, phone, address):
    if shipping_charged < 0 or transit_alert_days < 1:
        fail("Check the amounts and delays entered")
    st = get_settings(c.s)
    st.opening_cash, st.shipping_charged, st.transit_alert_days, st.company_name, st.phone, st.address = opening_cash, shipping_charged, transit_alert_days, company_name, phone, address
    audit(c, "Settings updated", company_name)
