"""Read model: turns rows into the JSON shape shared by the frontend and the analytics module."""
from collections import defaultdict
from datetime import timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from . import models as m
from .db import current_version, get_settings


def iso(d):
    return d.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z") if d else None


def clean(d):
    return {k: v for k, v in d.items() if v is not None}


def product(p):
    return dict(id=str(p.id), name=p.name, category=p.category, gender=p.gender, image=p.image, cost=p.cost, price=p.price, archived=p.archived, createdAt=iso(p.created_at), restockable=p.restockable, collection=p.collection, shopify=p.shopify_id is not None)


def variant(v):
    return clean(dict(id=str(v.id), productId=str(v.product_id), color=v.color, size=v.size, sku=v.sku, minStock=v.min_stock, archived=v.archived, price=v.price, cost=v.cost, shopify=v.shopify_id is not None))


def stock(i):
    return dict(main=i.main, returns=i.returns, damaged=i.damaged, reserved=i.reserved)


def movement(x):
    return clean(dict(id=str(x.id), date=iso(x.date), variantId=str(x.variant_id), qty=x.qty, type=x.type, orderId=str(x.order_id) if x.order_id else None, note=x.note, user=x.user, mainAfter=x.main_after, returnsAfter=x.returns_after, **{"from": x.from_loc, "to": x.to_loc}))


def order(o):
    sh = o.shipment
    return clean(dict(
        id=str(o.id), number=o.number, source=o.source, customer=o.customer, phone=o.phone, address=o.address, city=o.city,
        items=[dict(variantId=str(i.variant_id), qty=i.qty, price=i.price, cost=i.cost) for i in o.items], shippingCharged=o.shipping_charged, adjustment=o.adjustment,
        carrierId=str(sh.carrier_id), carrierFee=sh.fee, tracking=sh.tracking, externalStatus=sh.external_status, syncedAt=iso(sh.synced_at), status=o.status, finance=o.finance, createdAt=iso(o.created_at),
        collectedAt=iso(sh.collected_at), deliveredAt=iso(sh.delivered_at), paidAt=iso(o.paid_at), returnAgencyAt=iso(o.return_agency_at), returnReceivedAt=iso(o.return_received_at), returnFee=o.return_fee, returnAt=iso(o.return_at),
        received=o.received, refund=dict(date=iso(o.refund_date), amount=o.refund_amount) if o.refund_amount else None, gapAccepted=o.gap_accepted, reserved=o.reserved,
        history=[dict(date=iso(h.date), kind=h.kind, value=h.value, user=h.user) for h in o.history]))


def carrier(c):
    return dict(id=str(c.id), name=c.name, fee=c.fee, returnFee=c.return_fee, payDays=c.pay_days, phone=c.phone, active=c.active, placeholder=c.placeholder)


def transfer(t):
    return clean(dict(id=str(t.id), ref=t.ref, carrierId=str(t.carrier_id), status=t.status, announcedAt=iso(t.announced_at), receivedAt=iso(t.received_at), reconciledAt=iso(t.reconciled_at), lines=[dict(orderId=str(l.order_id), expected=l.expected, received=l.received) for l in t.lines]))


def expense(e):
    return clean(dict(id=str(e.id), name=e.name, category=e.category, amount=e.amount, date=iso(e.date), description=e.description, kind=e.kind, recurrence=e.recurrence, endDate=iso(e.end_date)))


def shortage(x):
    return clean(dict(id=str(x.id), orderId=str(x.order_id), date=iso(x.date), orderValue=x.order_value, resolution=x.resolution, resolvedAt=iso(x.resolved_at), lostValue=x.lost_value, lines=[dict(variantId=str(l.variant_id), requested=l.requested, available=l.available, missing=l.missing, price=l.price) for l in x.lines]))


def audit(a):
    return dict(id=str(a.id), date=iso(a.date), user=a.user, action=a.action, target=a.target)


def app_settings(st):
    return dict(openingCash=st.opening_cash, shippingCharged=st.shipping_charged, transitAlertDays=st.transit_alert_days, companyName=st.company_name, phone=st.phone, address=st.address)


def snapshot(s: Session) -> dict:
    v = current_version(s)  # read first: a concurrent commit then only causes one extra refresh
    al = lambda cls, *opt: s.scalars(select(cls).options(*opt).order_by(list(cls.__table__.primary_key)[0])).all()  # noqa: E731
    st = get_settings(s)
    return dict(
        version=v, dataMode=st.data_mode, seededAt=iso(st.seeded_at), settings=app_settings(st),
        products={str(p.id): product(p) for p in al(m.Product)}, variants={str(x.id): variant(x) for x in al(m.Variant)}, stock={str(i.variant_id): stock(i) for i in al(m.Inventory)},
        movements=[movement(x) for x in al(m.Movement)],
        orders={str(o.id): order(o) for o in al(m.Order, selectinload(m.Order.items), selectinload(m.Order.history), selectinload(m.Order.shipment))},
        carriers={str(c.id): carrier(c) for c in al(m.Carrier)}, transfers={str(t.id): transfer(t) for t in al(m.Transfer, selectinload(m.Transfer.lines))},
        expenses={str(e.id): expense(e) for e in al(m.Expense)}, shortages={str(x.id): shortage(x) for x in al(m.Shortage, selectinload(m.Shortage.lines))},
        audit=[audit(a) for a in reversed(s.scalars(select(m.AuditLog).order_by(m.AuditLog.id.desc()).limit(400)).all())])


KEYED = {m.Product: ("products", product), m.Variant: ("variants", variant), m.Order: ("orders", order), m.Carrier: ("carriers", carrier), m.Transfer: ("transfers", transfer), m.Expense: ("expenses", expense), m.Shortage: ("shortages", shortage)}
CHILD = {m.OrderItem: (m.Order, "order_id"), m.StatusHistory: (m.Order, "order_id"), m.Shipment: (m.Order, "order_id"), m.TransferLine: (m.Transfer, "transfer_id"), m.ShortageLine: (m.Shortage, "shortage_id")}


def delta(s: Session) -> dict:
    """Records changed by this transaction (called after commit; instances are not expired)."""
    out, deleted, roots = defaultdict(dict), defaultdict(list), set()
    for o in s.info.get("touched", ()):
        cls = type(o)
        gone = o not in s
        if cls in KEYED:
            if gone:
                deleted[KEYED[cls][0]].append(str(o.id))
            else:
                roots.add(o)
        elif cls in CHILD:
            parent, attr = CHILD[cls]
            if getattr(o, attr):
                roots.add(s.get(parent, getattr(o, attr)))
        elif cls is m.Inventory and not gone:
            out["stock"][str(o.variant_id)] = stock(o)
        elif cls is m.Movement:
            out["movements"][str(o.id)] = movement(o)
        elif cls is m.AuditLog:
            out["audit"][str(o.id)] = audit(o)
        elif cls is m.AppSettings:
            out["settings"] = app_settings(o)
    for o in roots - {None}:
        key, f = KEYED[type(o)]
        out[key][str(o.id)] = f(o)
    for k in ("movements", "audit"):
        if k in out:
            out[k] = [out[k][i] for i in sorted(out[k], key=int)]
    return {**out, "deleted": deleted}
