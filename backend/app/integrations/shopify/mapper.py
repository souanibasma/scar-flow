"""Pure functions: Shopify structures → SCAR FLOW structures. No database, no network, fully unit-tested.

Identity rule: products, variants and orders are matched by Shopify numeric ID, never by SKU or title
(on scartn.shop most SKUs are empty, and titles can be edited).
"""
from datetime import datetime
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal


class MappingIssue(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message
        super().__init__(message)


def gid(x) -> int:
    return int(str(x).rsplit("/", 1)[-1].split("?")[0])


def millimes(x, rounding=ROUND_HALF_UP) -> int:
    return int((Decimal(str(x)) * 1000).quantize(Decimal(1), rounding=rounding))


COLOR = {"color", "colour", "couleur", "لون"}
SIZE = {"size", "taille", "sizes", "مقاس"}
TYPES = [("set", "Sets"), ("pack", "Sets"), ("hoodie", "Hoodies"), ("zip", "Zip-ups"), ("sweatpant", "Sweatpants"), ("tank", "Sleeveless"), ("sleeveless", "Sleeveless"), ("pump cover", "Pump covers"), ("compression", "Compression"), ("long sleeve", "Long sleeves"), ("shirt", "T-shirts")]


def category(title: str, product_type: str) -> str:
    for text in (title.lower(), (product_type or "").lower()):
        for k, v in TYPES:
            if k in text:
                return v
    return product_type.strip().capitalize() if product_type and product_type.strip() else "Other"


def gender(title: str) -> str:
    t = title.lower()
    return "Women" if "woman" in t or "women" in t or "girl" in t else "Unisex"


def color_size(options: list[tuple[str, str]]) -> tuple[str, str]:
    color, size, extra = None, None, []
    for name, value in options:
        n, value = name.strip().lower(), value.strip()
        if n == "title" and value.lower() == "default title":
            continue
        if n in COLOR and color is None:
            color = value
        elif n in SIZE and size is None:
            size = value.upper() if len(value) <= 3 else value
        else:
            extra.append(value)
    return " / ".join(([color] if color else []) + extra) or "Standard", size or "One size"


def product_from_graphql(n: dict) -> dict:
    if n["variants"]["pageInfo"]["hasNextPage"]:
        raise MappingIssue("too_many_variants", f"{n['title']} has more than 100 variants")
    img = ((n.get("featuredMedia") or {}).get("preview") or {}).get("image") or {}
    vs = []
    for v in n["variants"]["nodes"]:
        c, s = color_size([(o["name"], o["value"]) for o in v["selectedOptions"]])
        cost = (v.get("inventoryItem") or {}).get("unitCost")
        vs.append(dict(shopify_id=gid(v["id"]), color=c, size=s, price=millimes(v["price"]), shopify_sku=(v.get("sku") or "").strip() or None, cost=millimes(cost["amount"]) if cost else None))
    return dict(shopify_id=gid(n["id"]), name=n["title"].strip(), category=category(n["title"], n.get("productType") or ""), gender=gender(n["title"]), image=img.get("url") or "", archived=n["status"] != "ACTIVE", variants=vs)


def product_from_public(p: dict) -> dict:
    names = [o["name"] for o in p["options"]]
    vs = []
    for v in p["variants"]:
        vals = [v.get(f"option{i + 1}") for i in range(len(names))]
        c, s = color_size([(n, x) for n, x in zip(names, vals) if x])
        vs.append(dict(shopify_id=v["id"], color=c, size=s, price=millimes(v["price"]), shopify_sku=(v.get("sku") or "").strip() or None, cost=None))
    return dict(shopify_id=p["id"], name=p["title"].strip(), category=category(p["title"], p.get("product_type") or ""), gender=gender(p["title"]), image=p["images"][0]["src"] if p.get("images") else "", archived=all(v["price"] == 0 for v in vs), variants=vs)


def order_from_graphql(n: dict, variant_ids: dict[int, int]) -> dict:
    """variant_ids: Shopify variant id → SCAR FLOW variant id. Raises MappingIssue instead of guessing."""
    name = n["name"]
    total = n["currentTotalPriceSet"]["shopMoney"]
    if total["currencyCode"] != "TND":
        raise MappingIssue("currency", f"{name} is in {total['currencyCode']}, not TND")
    amount, due = millimes(total["amount"]), millimes(n["totalOutstandingSet"]["shopMoney"]["amount"])
    if due != amount and not n.get("cancelledAt"):
        raise MappingIssue("not_cod", f"{name} is already paid or partly paid in Shopify ({n.get('displayFinancialStatus')}): it is not a full cash-on-delivery order")
    if n["lineItems"]["pageInfo"]["hasNextPage"]:
        raise MappingIssue("too_many_lines", f"{name} has more than 100 lines")
    items = []
    for li in n["lineItems"]["nodes"]:
        q = li["currentQuantity"]
        if q <= 0:
            continue
        if not li.get("variant"):
            raise MappingIssue("no_variant", f"{name}: '{li['title']}' has no product variant in Shopify (custom or deleted item)")
        v = variant_ids.get(gid(li["variant"]["id"]))
        if v is None:
            raise MappingIssue("unknown_variant", f"{name}: '{li['title']} {li.get('variantTitle') or ''}' is not in the SCAR FLOW catalog yet. Import products first.")
        items.append(dict(variant_id=v, qty=q, price=millimes(li["discountedUnitPriceAfterAllDiscountsSet"]["shopMoney"]["amount"], ROUND_FLOOR)))
    if not items:
        raise MappingIssue("empty", f"{name} contains no items")
    ship = millimes(n["currentShippingPriceSet"]["shopMoney"]["amount"])
    a = n.get("shippingAddress") or {}
    return dict(shopify_id=gid(n["id"]), number=name, customer=a.get("name") or (n.get("customer") or {}).get("displayName") or "Unknown customer", phone=a.get("phone") or n.get("phone") or "", address=" ".join(x for x in (a.get("address1"), a.get("address2")) if x), city=a.get("city") or a.get("province") or "", items=items, shipping_charged=ship,
                adjustment=amount - ship - sum(i["price"] * i["qty"] for i in items), created_at=datetime.fromisoformat(n["createdAt"].replace("Z", "+00:00")))
