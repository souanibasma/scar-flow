"""Data modes: empty → demo (fictional) or live (real). Demo and real data can never be mixed."""
import gzip
import json
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import func, insert, select, text

from .. import models as m
from ..db import get_settings
from .core import Ctx, audit, fail

FIXTURE = Path(__file__).resolve().parents[1] / "demo" / "demo.json.gz"
WIPE = "transaction: financial_transactions, payment_transfer_lines, payment_transfers, stock_shortage_lines, stock_shortages, order_status_history, order_items, inventory_reservations, inventory_movements, shipments, orders, inventory, product_variants, products, expenses, audit_logs, forecasts, import_issues, sync_runs, webhook_events, ai_messages, ai_conversations".split(": ")[1]


def wipe(c: Ctx):
    c.s.execute(text(f"truncate {WIPE} restart identity"))
    c.s.execute(text("delete from delivery_companies where id not in (select carrier_id from delivery_integrations)"))
    c.s.execute(text("alter sequence order_number_seq restart with 1001"))
    c.s.execute(text("alter sequence transfer_number_seq restart with 1001"))
    c.s.expire_all()


def ensure_mode(c: Ctx, shopify_enabled: bool) -> str | None:
    """No more choice screen: with Shopify configured the application always works on real data.
    Fictional demo data, if any, is erased once. Real data is never erased."""
    st = get_settings(c.s)
    if not shopify_enabled or st.data_mode == "live":
        return None
    was = st.data_mode
    if was == "demo":
        wipe(c)
    st.data_mode, st.opening_cash, st.seeded_at = "live", 0, c.now
    audit(c, "Switched to real Shopify data", "SCAR")
    return was


def start_real(c: Ctx):
    st = get_settings(c.s)
    if st.data_mode == "live":
        fail("Real data is in use: it cannot be cleared from the application")
    wipe(c)
    st.data_mode, st.opening_cash, st.seeded_at = "live", 0, c.now
    audit(c, "Started with real data", "SCAR")


def load_demo(c: Ctx, fixture: dict | None = None):
    st = get_settings(c.s)
    if st.data_mode == "live":
        fail("Demo data cannot be loaded on top of real data")
    wipe(c)
    db = fixture or json.loads(gzip.decompress(FIXTURE.read_bytes()))
    # Shift by whole weeks' worth of days so the demo ends today, at the same time of day.
    shift = timedelta(days=(c.now - _ts(db["seededAt"])).days)
    d = lambda s: min(_ts(s) + shift, c.now) if s else None  # noqa: E731
    num = lambda k: int(k[1:])  # noqa: E731  fixture ids look like "o123"
    add = lambda t, rows: rows and c.s.execute(insert(t), rows)  # noqa: E731
    # companies get fresh ids: a configured company may already exist
    car = {}
    for k, x in db["carriers"].items():
        row = c.s.scalar(select(m.Carrier).where(m.Carrier.name == x["name"])) or m.Carrier(name=x["name"])
        row.fee, row.return_fee, row.pay_days, row.phone, row.active = x["fee"], x["returnFee"], x["payDays"], x["phone"], True
        c.s.add(row)
        c.s.flush()
        car[k] = row.id
    add(m.Product, [dict(id=num(p["id"]), name=p["name"], category=p["category"], gender=p["gender"], collection=p["collection"], image=p["image"], cost=p["cost"], price=p["price"], archived=p["archived"], restockable=p["restockable"], created_at=d(p["createdAt"])) for p in db["products"].values()])
    add(m.Variant, [dict(id=num(v["id"]), product_id=num(v["productId"]), color=v["color"], size=v["size"], sku=v["sku"], min_stock=v["minStock"], archived=False) for v in db["variants"].values()])
    add(m.Inventory, [dict(variant_id=num(k), main=s["main"], returns=s["returns"], damaged=s["damaged"], reserved=s["reserved"]) for k, s in db["stock"].items()])
    os = db["orders"].values()
    # every row must carry the same keys for a bulk insert
    add(m.Order, [dict(id=num(o["id"]), number=o["number"], source=o["source"], customer=o["customer"], phone=o["phone"], address=o["address"], city=o["city"], shipping_charged=o["shippingCharged"], adjustment=0, status=o["status"], finance=o["finance"], created_at=d(o["createdAt"]), paid_at=d(o.get("paidAt")), return_at=d(o.get("returnAt")), return_agency_at=d(o.get("returnAgencyAt")), return_received_at=d(o.get("returnReceivedAt")), return_fee=o.get("returnFee"), received=o["received"], refund_amount=(o.get("refund") or {}).get("amount"), refund_date=d((o.get("refund") or {}).get("date")), gap_accepted=o.get("gapAccepted"), reserved=o["reserved"]) for o in os])
    add(m.Shipment, [dict(order_id=num(o["id"]), carrier_id=car[o["carrierId"]], fee=o["carrierFee"], tracking=o.get("tracking"), collected_at=d(o.get("collectedAt")), delivered_at=d(o.get("deliveredAt"))) for o in os])
    add(m.OrderItem, [dict(order_id=num(o["id"]), variant_id=num(i["variantId"]), qty=i["qty"], price=i["price"], cost=i["cost"]) for o in os for i in o["items"]])
    add(m.StatusHistory, [dict(order_id=num(o["id"]), date=d(h["date"]), kind=h["kind"], value=h["value"], user=h["user"]) for o in os for h in o["history"]])
    add(m.Movement, [dict(id=num(x["id"]), date=d(x["date"]), variant_id=num(x["variantId"]), qty=x["qty"], from_loc=x["from"], to_loc=x["to"], type=x["type"], order_id=num(x["orderId"]) if x.get("orderId") else None, note=x.get("note"), user=x["user"], main_after=x["mainAfter"], returns_after=x["returnsAfter"]) for x in db["movements"]])
    add(m.Reservation, [dict(id=num(x["id"]), order_id=num(x["orderId"]), variant_id=num(x["variantId"]), qty=x["qty"], status=x["status"], created_at=d(x["createdAt"]), closed_at=d(x.get("closedAt"))) for x in db["reservations"]])
    add(m.Shortage, [dict(id=num(x["id"]), order_id=num(x["orderId"]), date=d(x["date"]), order_value=x["orderValue"], resolution=x["resolution"], resolved_at=d(x.get("resolvedAt")), lost_value=x["lostValue"]) for x in db["shortages"].values()])
    add(m.ShortageLine, [dict(shortage_id=num(x["id"]), variant_id=num(l["variantId"]), requested=l["requested"], available=l["available"], missing=l["missing"], price=l["price"]) for x in db["shortages"].values() for l in x["lines"]])
    ts = db["transfers"].values()
    add(m.Transfer, [dict(id=num(t["id"]), ref=t["ref"], carrier_id=car[t["carrierId"]], status=t["status"], announced_at=d(t["announcedAt"]), received_at=d(t.get("receivedAt")), reconciled_at=d(t.get("reconciledAt"))) for t in ts])
    add(m.TransferLine, [dict(transfer_id=num(t["id"]), order_id=num(l["orderId"]), expected=l["expected"], received=l["received"], open=t["status"] == "announced") for t in ts for l in t["lines"]])
    fin = [dict(date=d(t["receivedAt"]), type="transfer", amount=l["received"], order_id=num(l["orderId"]), transfer_id=num(t["id"]), dedupe_key=f"transfer:{num(t['id'])}:{num(l['orderId'])}") for t in ts if t.get("receivedAt") for l in t["lines"] if l["received"]]
    fin += [dict(date=d(o["refund"]["date"]), type="refund", amount=-o["refund"]["amount"], order_id=num(o["id"]), transfer_id=None, dedupe_key=f"refund:{num(o['id'])}") for o in os if o.get("refund")]
    fin += [dict(date=d(o["returnAt"]), type="return_fee", amount=-o["returnFee"], order_id=num(o["id"]), transfer_id=None, dedupe_key=f"return_fee:{num(o['id'])}") for o in os if o.get("returnFee")]
    add(m.FinancialTransaction, fin)
    add(m.Expense, [dict(id=num(e["id"]), name=e["name"], category=e["category"], amount=e["amount"], date=d(e["date"]), description=e["description"], kind=e["kind"], recurrence=e["recurrence"]) for e in db["expenses"].values()])
    for t in (m.Product, m.Variant, m.Order, m.Movement, m.Reservation, m.Shortage, m.Transfer, m.Expense):
        c.s.execute(select(func.setval(func.pg_get_serial_sequence(t.__tablename__, "id"), select(func.max(t.id)).scalar_subquery())))
    for seq, rows, key in (("order_number_seq", os, "number"), ("transfer_number_seq", ts, "ref")):
        c.s.execute(text("select setval(:s, :v)"), {"s": seq, "v": max(int(r[key].split("-")[1]) for r in rows)})
    st = get_settings(c.s)
    st.data_mode, st.opening_cash, st.seeded_at = "demo", db["settings"]["openingCash"], c.now
    audit(c, "Demo data loaded", f"{len(os)} fictional orders")


def _ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def integrity(s) -> list[str]:
    """Rebuild every balance from its journal and report differences (empty list = consistent)."""
    bad = []
    q = lambda label, sql: bad.extend(f"{label}: {r}" for r in s.execute(text(sql)).all())  # noqa: E731
    for loc in ("main", "returns", "damaged"):
        q(f"{loc} ≠ movements", f"select i.variant_id from inventory i left join inventory_movements m on m.variant_id=i.variant_id group by i.variant_id, i.{loc} having i.{loc} <> coalesce(sum(case when m.to_loc='{loc}' then m.qty else 0 end - case when m.from_loc='{loc}' then m.qty else 0 end),0)")
    q("reserved ≠ active reservations", "select i.variant_id from inventory i left join inventory_reservations r on r.variant_id=i.variant_id and r.status='active' group by i.variant_id, i.reserved having i.reserved <> coalesce(sum(r.qty),0)")
    q("order.received ≠ transfer lines", "select o.number from orders o left join payment_transfer_lines l on l.order_id=o.id group by o.id having o.received <> coalesce(sum(l.received),0)")
    q("transfer lines ≠ financial journal", "select l.transfer_id, l.order_id from payment_transfer_lines l left join financial_transactions f on f.transfer_id=l.transfer_id and f.order_id=l.order_id and f.type='transfer' where l.received <> coalesce(f.amount,0)")
    q("received more than due", "select o.number from orders o join shipments s on s.order_id=o.id where o.received > (select sum(qty*price) from order_items where order_id=o.id)+o.shipping_charged+o.adjustment-s.fee")
    q("reserved flag without reservation", "select o.number from orders o where o.reserved <> exists(select 1 from inventory_reservations r where r.order_id=o.id and r.status='active')")
    return bad
