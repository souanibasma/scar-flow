"""Shared helpers of the business layer: errors, audit, row locking, stock movements, money formulas."""
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .. import models as m
from ..db import utcnow


class BusinessError(Exception):
    """A business rule refused the operation. The whole transaction is rolled back."""


@dataclass
class Ctx:
    s: Session
    user: str = "System"
    now: datetime = None

    def __post_init__(self):
        self.now = self.now or utcnow()


PRE_SHIP = ("new", "confirmed", "preparing", "ready")
WITH_CARRIER = ("collected", "at_agency", "in_transit", "out_for_delivery")
RETURNING = ("return_requested", "return_in_transit", "return_at_agency")
TRANSITIONS = {
    "new": ["confirmed", "cancelled"], "confirmed": ["preparing", "cancelled"], "preparing": ["ready", "cancelled"], "ready": ["collected", "cancelled"],
    "collected": ["at_agency", "in_transit", "return_requested"], "at_agency": ["in_transit", "out_for_delivery", "return_requested"],
    "in_transit": ["out_for_delivery", "return_requested"], "out_for_delivery": ["delivered", "at_agency", "return_requested"], "delivered": ["return_requested"],
    "return_requested": ["return_in_transit"], "return_in_transit": ["return_at_agency"], "return_at_agency": [], "returned": [], "cancelled": [],
}


def fail(msg: str):
    raise BusinessError(msg)


def audit(c: Ctx, action: str, target: str):
    c.s.add(m.AuditLog(date=c.now, user=c.user, action=action, target=target))


def hist(c: Ctx, o: m.Order, kind: str, value: str):
    o.history.append(m.StatusHistory(date=c.now, kind=kind, value=value, user=c.user))


def set_finance(c: Ctx, o: m.Order, f: str):
    if o.finance != f:
        o.finance = f
        hist(c, o, "finance", f)


def lock_order(c: Ctx, order_id: int) -> m.Order:
    return lock_orders(c, [order_id])[0]


def lock_orders(c: Ctx, ids) -> list[m.Order]:
    ids = sorted(set(ids))
    c.s.flush()
    rows = c.s.scalars(select(m.Order).where(m.Order.id.in_(ids)).order_by(m.Order.id).with_for_update().execution_options(populate_existing=True)).all()
    if len(rows) != len(ids):
        fail("Order not found")
    return list(rows)


def lock_stock(c: Ctx, variant_ids) -> dict[int, m.Inventory]:
    """SELECT … FOR UPDATE, always in variant order: concurrent orders wait for each other instead of reading stale stock."""
    ids = sorted(set(variant_ids))
    c.s.flush()
    rows = c.s.scalars(select(m.Inventory).where(m.Inventory.variant_id.in_(ids)).order_by(m.Inventory.variant_id).with_for_update().execution_options(populate_existing=True)).all()
    if len(rows) != len(ids):
        fail("Variant not found")
    return {r.variant_id: r for r in rows}


def by_variant(items) -> dict[int, int]:
    out: dict[int, int] = {}
    for i in items:
        out[i.variant_id] = out.get(i.variant_id, 0) + i.qty
    return out


def move(c: Ctx, inv: m.Inventory, qty: int, src: str, dst: str, type_: str, order_id=None, note=None):
    """The only function that changes physical stock. `inv` must be locked."""
    if qty <= 0:
        fail("Quantity must be a positive whole number")
    if src != "external":
        have = getattr(inv, src)
        if have < qty:
            fail(f"Not enough stock: {have} unit(s) present, {qty} requested")
        setattr(inv, src, have - qty)
    if dst != "external":
        setattr(inv, dst, getattr(inv, dst) + qty)
    if inv.main < inv.reserved:
        fail(f"Not possible: {inv.reserved} unit(s) are reserved for orders")
    c.s.add(m.Movement(date=c.now, variant_id=inv.variant_id, qty=qty, from_loc=src, to_loc=dst, type=type_, order_id=order_id, note=note, user=c.user, main_after=inv.main, returns_after=inv.returns))


# money formulas
def items_total(o) -> int:
    return sum(i.price * i.qty for i in o.items)


def cod(o) -> int:
    return items_total(o) + o.shipping_charged + o.adjustment


def net_due(o) -> int:
    return cod(o) - o.shipment.fee


def outstanding(o) -> int:
    return max(0, net_due(o) - o.received - (o.gap_accepted or 0)) if o.status == "delivered" else 0


def book(c: Ctx, type_: str, amount: int, key: str, order_id=None, transfer_id=None):
    c.s.add(m.FinancialTransaction(date=c.now, type=type_, amount=amount, dedupe_key=key, order_id=order_id, transfer_id=transfer_id))


def next_number(c: Ctx, seq: str, prefix: str) -> str:
    return f"{prefix}-{c.s.execute(text(f'select nextval(:q)'), {'q': seq}).scalar_one()}"
