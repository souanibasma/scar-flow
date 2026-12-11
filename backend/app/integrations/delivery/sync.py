"""Delivery synchronization, identical for every company."""
from collections import defaultdict, deque

from sqlalchemy import func, select

from ... import models as m
from ...security import decrypt
from ...services import operations as op
from ...services import orders as od
from ...services.core import TRANSITIONS, BusinessError, Ctx, outstanding
from ..shopify.sync import issue
from .base import ConnectorError, DeliveryConnector
from .generic_rest import GenericRest

# ↓ register a dedicated connector here when a company's API does not fit the generic one
REGISTRY: dict[str, type[DeliveryConnector]] = {"generic_rest": GenericRest}

TRACKABLE = ("ready", "collected", "at_agency", "in_transit", "out_for_delivery", "return_requested", "return_in_transit")


def connector(i: m.CarrierIntegration) -> DeliveryConnector:
    return REGISTRY[i.connector](i.config, decrypt(i.secrets))


def path_to(src: str, dst: str) -> list[str] | None:
    """Shortest legal sequence of statuses. Never cancels; never enters the return flow unless it is the goal."""
    ok = lambda s: s == dst or (s != "cancelled" and (not s.startswith("return") or dst.startswith("return")))  # noqa: E731
    q, seen = deque([(src, [])]), {src}
    while q:
        s, p = q.popleft()
        if s == dst:
            return p
        for n in TRANSITIONS[s]:
            if n not in seen and ok(n):
                seen.add(n)
                q.append((n, p + [n]))
    return None


def sync_carrier(c: Ctx, carrier: m.Carrier, conn: DeliveryConnector) -> dict:
    out = dict(checked=0, updated=0, unmapped=0, errors=0, payouts=0)
    user, c.user = c.user, carrier.name
    src = f"delivery:{carrier.id}"
    if conn.can_track:
        rows = c.s.execute(select(m.Order.id, m.Shipment.tracking).join(m.Shipment).where(m.Shipment.carrier_id == carrier.id, m.Shipment.tracking.is_not(None), m.Order.status.in_(TRACKABLE))).all()
        for oid, tracking in rows:
            c.s.commit()  # keep row locks short: nothing is held during network calls
            out["checked"] += 1
            try:
                st = conn.parcel(tracking)
            except ConnectorError as e:
                out["errors"] += 1
                out["last_error"] = str(e)
                if out["errors"] >= 5 and out["errors"] == out["checked"]:
                    raise  # the whole API is down: stop early
                continue
            sh = c.s.get(m.Shipment, oid)
            sh.external_status, sh.synced_at = st.external, c.now
            if st.internal is None:
                out["unmapped"] += 1
                issue(c, src, st.external, carrier.name, "unmapped_status", f"{carrier.name}: status '{st.external}' is not mapped. Add it in the API connection settings.")
                continue
            o = c.s.get(m.Order, oid)
            if st.internal == o.status:
                continue
            steps = path_to(o.status, st.internal)
            if steps is None:
                issue(c, src, f"{tracking}:{st.external}", o.number, "illegal_status", f"{o.number}: the company reports '{st.external}', which cannot follow '{o.status.replace('_', ' ')}'.")
                continue
            try:
                with c.s.begin_nested():
                    for s in steps:
                        od.set_status(c, oid, s)
                out["updated"] += 1
            except BusinessError as e:
                issue(c, src, f"{tracking}:{st.external}", o.number, "refused", str(e))
    groups = defaultdict(list)
    for p in conn.payouts():
        groups[p.ref].append(p)
    for ref, lines in groups.items():
        full = f"{carrier.name}-{ref}"[:80]
        if c.s.scalar(select(m.Transfer.id).where(m.Transfer.ref == full)):
            continue
        ids = []
        for p in lines:
            o = c.s.scalar(select(m.Order).join(m.Shipment).where(m.Shipment.carrier_id == carrier.id, m.Shipment.tracking == p.tracking))
            pend = o and c.s.scalar(select(func.count()).select_from(m.TransferLine).where(m.TransferLine.order_id == o.id, m.TransferLine.open))
            if not o or pend or outstanding(o) <= 0:
                issue(c, src, f"{ref}:{p.tracking}", full, "payout_unmatched", f"Payout {ref}: parcel {p.tracking} matches no unpaid delivered order.")
                continue
            if p.amount != outstanding(o):
                issue(c, src, f"{ref}:{p.tracking}:amount", o.number, "payout_amount", f"{o.number}: payout {ref} announces {p.amount / 1000:.3f} DT but {outstanding(o) / 1000:.3f} DT is due.")
            ids.append(o.id)
        if ids:
            # Announced only. Cash counts as received when a person confirms it arrived.
            op.announce_transfer(c, carrier.id, ids, full)
            out["payouts"] += 1
    c.user = user
    return out
