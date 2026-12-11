"""Shopify synchronization. Read-only towards Shopify; idempotent; every write goes through the business layer."""
from datetime import datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from ... import models as m
from ...config import settings
from ...db import get_settings, utcnow
from ...services import orders as od
from ...services.core import PRE_SHIP, BusinessError, Ctx, audit, lock_stock, move
from . import mapper
from .client import ORDER, ORDERS, PRODUCTS, SHOP, STOCK, ShopifyClient

NEEDED = {"read_products", "read_orders", "read_inventory"}


def issue(c: Ctx, source, external_id, label, code, message):
    c.s.execute(insert(m.ImportIssue).values(source=source, external_id=str(external_id), label=label, code=code, message=message, resolved=False).on_conflict_do_nothing())


def clear_issues(c: Ctx, source, external_id):
    for i in c.s.scalars(select(m.ImportIssue).where(m.ImportIssue.source == source, m.ImportIssue.external_id == str(external_id))):
        i.resolved = True


def require_live(c: Ctx):
    st = get_settings(c.s)
    if st.data_mode == "demo":
        raise BusinessError("Demo data is loaded. Go to Settings → Data and choose 'Start with real data' first, so real and fictional figures never mix.")
    if st.data_mode == "empty":
        st.data_mode, st.seeded_at = "live", c.now


def _unique_sku(c: Ctx, base: str) -> str:
    sku, n = base, 2
    while c.s.scalar(select(m.Variant.id).where(m.Variant.sku == sku)):
        sku, n = f"{base}-{n}", n + 1
    return sku


def upsert_product(c: Ctx, d: dict) -> str:
    """Matched by Shopify ID. Local-only choices (category, gender, thresholds, SKU, stock) are kept on update."""
    p = c.s.scalar(select(m.Product).where(m.Product.shopify_id == d["shopify_id"]))
    new = p is None
    prices = [v["price"] for v in d["variants"]] or [0]
    costs = [v["cost"] for v in d["variants"] if v["cost"] is not None]
    if new:
        p = m.Product(shopify_id=d["shopify_id"], category=d["category"], gender=d["gender"], created_at=c.now, cost=costs[0] if costs else 0, collection="Shopify", restockable=True)
        c.s.add(p)
    elif costs:
        p.cost = costs[0]
    p.name, p.price, p.archived = d["name"], min(prices), d["archived"]
    if d["image"]:
        p.image = d["image"]
    c.s.flush()
    known = {v.shopify_id: v for v in c.s.scalars(select(m.Variant).where(m.Variant.product_id == p.id))}
    for x in d["variants"]:
        v = known.get(x["shopify_id"])
        if v is None:
            v = m.Variant(product_id=p.id, shopify_id=x["shopify_id"], sku=_unique_sku(c, (x["shopify_sku"] or f"SH-{x['shopify_id']}")[:100]), color=x["color"], size=x["size"], min_stock=3, archived=False)
            c.s.add(v)
            c.s.flush()
            c.s.add(m.Inventory(variant_id=v.id, main=0, returns=0, damaged=0, reserved=0))
        v.color, v.size, v.shopify_sku, v.archived = x["color"], x["size"], x["shopify_sku"], False
        v.price = x["price"] if x["price"] != p.price else None
        v.cost = x["cost"] if x["cost"] is not None and x["cost"] != p.cost else None
    keep = {x["shopify_id"] for x in d["variants"]}
    for sid, v in known.items():
        if sid and sid not in keep:
            v.archived = True
    c.s.flush()
    return "created" if new else "updated"


def import_public_catalog(c: Ctx, http: httpx.Client | None = None) -> dict:
    """Real products from the storefront's public products.json: no credentials needed, no quantities available."""
    require_live(c)
    http = http or httpx.Client(timeout=30)
    out, page = dict(created=0, updated=0), 1
    while True:
        r = http.get(f"{settings().shopify_public_url}/products.json", params={"limit": 250, "page": page})
        r.raise_for_status()
        ps = r.json()["products"]
        for p in ps:
            out[upsert_product(c, mapper.product_from_public(p))] += 1
        if len(ps) < 250:
            break
        page += 1
    audit(c, "Public catalog imported", f"{out['created']} created, {out['updated']} updated")
    return out


def test_connection(client: ShopifyClient) -> dict:
    d = client.query(SHOP)
    scopes = {s["handle"] for s in (d.get("currentAppInstallation") or {}).get("accessScopes", [])}
    return dict(shop=d["shop"]["name"], domain=d["shop"]["myshopifyDomain"], currency=d["shop"]["currencyCode"], missing_scopes=sorted(NEEDED - scopes))


def sync_products(c: Ctx, client: ShopifyClient) -> dict:
    require_live(c)
    out = dict(created=0, updated=0, issues=0)
    for n in client.pages(PRODUCTS, "products", {}):
        try:
            d = mapper.product_from_graphql(n)
        except mapper.MappingIssue as e:
            issue(c, "shopify", n["id"], n["title"], e.code, e.message)
            out["issues"] += 1
            continue
        # Drafts that were never imported are not useful here.
        if d["archived"] and not c.s.scalar(select(m.Product.id).where(m.Product.shopify_id == d["shopify_id"])):
            continue
        out[upsert_product(c, d)] += 1
    return out


def import_opening_stock(c: Ctx, client: ShopifyClient) -> dict:
    """One-time: copies Shopify on-hand quantities to Main Stock, only for variants that never had a movement."""
    require_live(c)
    out = dict(filled=0, skipped=0)
    for n in client.pages(STOCK, "productVariants", {}):
        v = c.s.scalar(select(m.Variant).where(m.Variant.shopify_id == mapper.gid(n["id"])))
        item = n.get("inventoryItem") or {}
        qty = sum(q["quantity"] for lv in (item.get("inventoryLevels") or {}).get("nodes", []) for q in lv["quantities"])
        if not v or not item.get("tracked") or qty <= 0 or c.s.scalar(select(m.Movement.id).where(m.Movement.variant_id == v.id).limit(1)):
            out["skipped"] += 1
            continue
        move(c, lock_stock(c, [v.id])[v.id], qty, "external", "main", "adjustment", note="Opening stock from Shopify")
        out["filled"] += 1
    return out


def unassigned(c: Ctx) -> m.Carrier:
    """Imported orders wait here until the owner picks a real delivery company (required before shipping)."""
    k = c.s.scalar(select(m.Carrier).where(m.Carrier.placeholder))
    if not k:
        k = m.Carrier(name="Not assigned yet", fee=0, return_fee=0, pay_days=0, phone="", active=True, placeholder=True)
        c.s.add(k)
        c.s.flush()
    return k


def upsert_order(c: Ctx, n: dict) -> str:
    sid = mapper.gid(n["id"])
    updated = datetime.fromisoformat(n["updatedAt"].replace("Z", "+00:00"))
    o = c.s.scalar(select(m.Order).where(m.Order.shopify_id == sid))
    if n.get("test"):
        return "skipped"
    ids = {k: v for k, v in c.s.execute(select(m.Variant.shopify_id, m.Variant.id).where(m.Variant.shopify_id.is_not(None)))}
    if o is None:
        if n.get("cancelledAt"):
            return "skipped"
        if n.get("displayFulfillmentStatus") not in ("UNFULFILLED", None):
            # Its stock already left and its cash history is unknown: importing it as new would reserve stock twice.
            if datetime.fromisoformat(n["createdAt"].replace("Z", "+00:00")) >= get_settings(c.s).seeded_at:
                issue(c, "shopify", sid, n["name"], "already_fulfilled", f"{n['name']} was fulfilled in Shopify before SCAR FLOW imported it. Create it manually if it must be tracked.")
            return "skipped"
        carrier = c.s.scalar(select(m.Carrier).where(m.Carrier.active, ~m.Carrier.placeholder).order_by(m.Carrier.id)) or unassigned(c)
        try:
            d = mapper.order_from_graphql(n, ids)
            if d["shipping_charged"] + d["adjustment"] + sum(i["price"] * i["qty"] for i in d["items"]) < carrier.fee:
                raise mapper.MappingIssue("below_fee", f"{n['name']}: total is lower than the delivery fee")
        except mapper.MappingIssue as e:
            issue(c, "shopify", sid, n["name"], e.code, e.message)
            return "issues"
        if c.s.scalar(select(m.Order.id).where(m.Order.number == d["number"])):
            d["number"] = f"{d['number']}-{sid}"
        o = od.create_order(c, **d, carrier_id=carrier.id, source="shopify")
        o.shopify_updated_at = updated
        clear_issues(c, "shopify", sid)
        return "created"
    if o.shopify_updated_at and updated <= o.shopify_updated_at:
        return "unchanged"
    o.shopify_updated_at = updated
    if n.get("cancelledAt"):
        if o.status in PRE_SHIP:
            od.set_status(c, o.id, "cancelled")
            return "cancelled"
        if o.status != "cancelled":
            issue(c, "shopify", sid, o.number, "cancelled_after_shipping", f"{o.number} was cancelled in Shopify but the parcel already left. Start a return if needed.")
            return "issues"
        return "unchanged"
    try:
        d = mapper.order_from_graphql(n, ids)
    except mapper.MappingIssue as e:
        issue(c, "shopify", sid, o.number, f"update_{e.code}", e.message)
        return "issues"
    want, have = {}, {}
    for i in d["items"]:
        want[i["variant_id"]] = want.get(i["variant_id"], 0) + i["qty"]
    for i in o.items:
        have[i.variant_id] = have.get(i.variant_id, 0) + i.qty
    if want != have and o.status != "cancelled":
        issue(c, "shopify", sid, o.number, f"items_changed_{int(updated.timestamp())}", f"{o.number}: items differ between Shopify and SCAR FLOW. Review the order before shipping.")
        return "issues"
    return "unchanged"


def sync_orders(c: Ctx, client: ShopifyClient, since: datetime | None) -> dict:
    require_live(c)
    out = dict(created=0, unchanged=0, cancelled=0, skipped=0, issues=0)
    start = (since or utcnow() - timedelta(days=59)) - timedelta(minutes=5)
    for n in client.pages(ORDERS, "orders", {"q": f"updated_at:>'{start:%Y-%m-%dT%H:%M:%SZ}'"}):
        out[upsert_order(c, n)] += 1
        c.s.commit()  # one transaction per order
    if client.warnings:
        out["warning"] = client.warnings[0]
    return out


def sync_one_order(c: Ctx, client: ShopifyClient, shopify_id: int):
    require_live(c)
    n = client.query(ORDER, {"id": f"gid://shopify/Order/{shopify_id}"})["order"]
    return upsert_order(c, n) if n else "skipped"


def compare(c: Ctx, client) -> dict:
    """Read-only comparison of Shopify with SCAR FLOW. Reports differences; never changes anything."""
    out = dict(products=0, variants=0, missing_products=[], extra_products=[], name_or_price=[], status=[], missing_variants=[], stock=[], open_orders_not_imported=[], cancelled_in_shopify=[])
    local_p = {p.shopify_id: p for p in c.s.scalars(select(m.Product).where(m.Product.shopify_id.is_not(None)))}
    local_v = {v.shopify_id: v for v in c.s.scalars(select(m.Variant).where(m.Variant.shopify_id.is_not(None)))}
    seen_p, seen_v = set(), set()
    for n in client.pages(PRODUCTS, "products", {}):
        try:
            d = mapper.product_from_graphql(n)
        except mapper.MappingIssue:
            continue
        out["products"] += 1
        seen_p.add(d["shopify_id"])
        p = local_p.get(d["shopify_id"])
        if p is None:
            if not d["archived"]:
                out["missing_products"].append(d["name"])
            continue
        if p.archived != d["archived"]:
            out["status"].append(f"{d['name']}: {'archived' if d['archived'] else 'active'} in Shopify, {'archived' if p.archived else 'active'} in SCAR FLOW")
        for x in d["variants"]:
            out["variants"] += 1
            seen_v.add(x["shopify_id"])
            v = local_v.get(x["shopify_id"])
            if v is None:
                out["missing_variants"].append(f"{d['name']} — {x['color']} / {x['size']}")
                continue
            price = v.price if v.price is not None else p.price
            if price != x["price"] or p.name != d["name"]:
                out["name_or_price"].append(f"{d['name']} — {x['size']}: Shopify {x['price'] / 1000:.3f} DT, SCAR FLOW {price / 1000:.3f} DT")
    out["extra_products"] = [p.name for sid, p in local_p.items() if sid not in seen_p and not p.archived]
    for n in client.pages(STOCK, "productVariants", {}):
        v = local_v.get(mapper.gid(n["id"]))
        item = n.get("inventoryItem") or {}
        if not v or not item.get("tracked"):
            continue
        qty = sum(q["quantity"] for lv in (item.get("inventoryLevels") or {}).get("nodes", []) for q in lv["quantities"])
        inv = c.s.get(m.Inventory, v.id)
        if inv and inv.main != qty:
            out["stock"].append(f"{v.product.name} — {v.color} / {v.size}: Shopify {qty}, SCAR FLOW Main Stock {inv.main}")
    known = {sid: (num, st) for sid, num, st in c.s.execute(select(m.Order.shopify_id, m.Order.number, m.Order.status).where(m.Order.shopify_id.is_not(None)))}
    for n in client.pages(ORDERS, "orders", {"q": "status:open fulfillment_status:unfulfilled"}):
        sid = mapper.gid(n["id"])
        if n.get("test"):
            continue
        if sid not in known and not n.get("cancelledAt"):
            out["open_orders_not_imported"].append(n["name"])
        elif sid in known and n.get("cancelledAt") and known[sid][1] != "cancelled":
            out["cancelled_in_shopify"].append(known[sid][0])
    out["ok"] = not any(isinstance(v, list) and v for v in out.values())
    return out
