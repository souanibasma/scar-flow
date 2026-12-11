"""Integrations are tested against simulated servers: no real Shopify, courier or AI account is contacted."""
import base64
import copy
import hashlib
import hmac
import json
from types import SimpleNamespace as NS

import httpx
import pytest
from conftest import SHIP, World

from app import models as m
from app import serialize
from app.config import Settings, settings
from app.db import get_settings
from app.integrations.ai import builtin, claude, tools
from app.integrations.delivery import generic_rest, sync as dsync
from app.integrations.delivery.base import ConnectorError
from app.integrations.shopify import client as sc
from app.integrations.shopify import mapper, sync as ssync
from app.services import data
from app.services.core import BusinessError, Ctx, cod

# ── Shopify ──────────────────────────────────────────────
money = lambda a: {"shopMoney": {"amount": a, "currencyCode": "TND"}}  # noqa: E731
P = dict(id="gid://shopify/Product/10", title="Icebreaker Hoodie", productType="hoodie", status="ACTIVE", featuredMedia={"preview": {"image": {"url": "https://cdn/x.jpg"}}},
         variants=dict(pageInfo={"hasNextPage": False}, nodes=[dict(id=f"gid://shopify/ProductVariant/{i}", sku=sku, price=price, selectedOptions=[{"name": "Size", "value": size}], inventoryItem={"unitCost": {"amount": "40.0", "currencyCode": "TND"}}) for i, sku, price, size in ((101, "", "95.000", "S"), (102, "DUP", "95.000", "Xl"), (103, "DUP", "99.000", "M"))]))
O = dict(id="gid://shopify/Order/900", name="#1234", test=False, createdAt="2026-11-29T10:00:00Z", updatedAt="2026-11-29T10:00:00Z", cancelledAt=None, displayFinancialStatus="PENDING", displayFulfillmentStatus="UNFULFILLED", phone=None, customer={"displayName": "A B"},
         shippingAddress=dict(name="Ali B", phone="+216 20 000 000", address1="Rue 1", address2=None, city="Tunis", province=None), totalOutstandingSet=money("187.990"), currentTotalPriceSet=money("187.990"), currentShippingPriceSet=money("8.000"),
         lineItems=dict(pageInfo={"hasNextPage": False}, nodes=[dict(title="Hoodie", variantTitle="S", sku="", currentQuantity=2, variant={"id": "gid://shopify/ProductVariant/101"}, discountedUnitPriceAfterAllDiscountsSet=money("89.995")), dict(title="Removed", variantTitle="", sku="", currentQuantity=0, variant=None, discountedUnitPriceAfterAllDiscountsSet=money("1"))]))


class FakeShopify:
    warnings = []

    def __init__(self, products=(), orders=(), stock=()):
        self.d = dict(products=products, orders=orders, productVariants=stock)

    def pages(self, q, root, v):
        yield from copy.deepcopy(list(self.d[root]))


def order(**k):
    return {**copy.deepcopy(O), **k}


@pytest.fixture
def shop(w):
    get_settings(w.s).data_mode = "live"
    assert ssync.sync_products(w.c, FakeShopify([P])) == dict(created=1, updated=0, issues=0)
    for v in w.s.query(m.Variant).filter(m.Variant.shopify_id.is_not(None)):
        from app.services.operations import adjust_stock
        adjust_stock(w.c, v.id, 5, "opening")
    w.s.commit()
    return w


def test_products_match_by_id_with_empty_and_duplicate_skus(shop):
    vs = shop.s.query(m.Variant).filter(m.Variant.shopify_id.is_not(None)).order_by(m.Variant.shopify_id).all()
    assert [v.sku for v in vs] == ["SH-101", "DUP", "DUP-2"] and [v.size for v in vs] == ["S", "XL", "M"]
    assert [v.price for v in vs] == [None, None, 99000] and vs[0].product.cost == 40000


def test_product_sync_is_idempotent_and_keeps_local_choices(shop):
    p = shop.s.query(m.Product).filter_by(shopify_id=10).one()
    p.category, p.gender = "My category", "Women"
    shop.s.commit()
    q = copy.deepcopy(P)
    q["title"] = "Renamed"
    q["variants"]["nodes"].pop()
    assert ssync.sync_products(shop.c, FakeShopify([q]))["updated"] == 1
    shop.s.commit()
    shop.s.refresh(p)
    assert (p.name, p.category, p.gender) == ("Renamed", "My category", "Women")
    assert [v.archived for v in shop.s.query(m.Variant).filter_by(product_id=p.id).order_by(m.Variant.shopify_id)] == [False, False, True]


def test_order_import_matches_shopify_total_to_the_millime_and_reserves(shop):
    r = ssync.sync_orders(shop.c, FakeShopify(orders=[order()]), None)
    o = shop.s.query(m.Order).one()
    assert r["created"] == 1 and cod(o) == 187990 and o.reserved and o.customer == "Ali B" and o.number == "#1234"
    assert [i.qty for i in o.items] == [2] and o.adjustment == 0


def test_discount_rounding_goes_to_adjustment(shop):
    x = order(currentTotalPriceSet=money("188.000"), totalOutstandingSet=money("188.000"))
    ssync.sync_orders(shop.c, FakeShopify(orders=[x]), None)
    o = shop.s.query(m.Order).one()
    assert cod(o) == 188000 and o.adjustment == 10


def test_order_import_is_idempotent(shop):
    for _ in range(3):
        ssync.sync_orders(shop.c, FakeShopify(orders=[order()]), None)
    assert shop.s.query(m.Order).count() == 1 and shop.s.query(m.Reservation).count() == 1


@pytest.mark.parametrize("patch,code", [
    (dict(totalOutstandingSet=money("0.000")), "not_cod"),
    (dict(currentTotalPriceSet={"shopMoney": {"amount": "50", "currencyCode": "EUR"}}), "currency"),
    (dict(lineItems=dict(pageInfo={"hasNextPage": False}, nodes=[dict(title="Custom", variantTitle=None, sku="", currentQuantity=1, variant=None, discountedUnitPriceAfterAllDiscountsSet=money("5"))])), "no_variant"),
    (dict(lineItems=dict(pageInfo={"hasNextPage": False}, nodes=[dict(title="New", variantTitle=None, sku="", currentQuantity=1, variant={"id": "gid://shopify/ProductVariant/999"}, discountedUnitPriceAfterAllDiscountsSet=money("5"))])), "unknown_variant"),
])
def test_ambiguous_orders_become_issues_not_guesses(shop, patch, code):
    assert ssync.sync_orders(shop.c, FakeShopify(orders=[order(**patch)]), None)["issues"] == 1
    assert shop.s.query(m.Order).count() == 0 and shop.s.query(m.ImportIssue).one().code == code


def test_fulfilled_and_test_orders_are_not_imported(shop):
    r = ssync.sync_orders(shop.c, FakeShopify(orders=[order(displayFulfillmentStatus="FULFILLED"), order(test=True)]), None)
    assert r["skipped"] == 2 and shop.s.query(m.Order).count() == 0


def test_shopify_cancellation_releases_stock(shop):
    ssync.sync_orders(shop.c, FakeShopify(orders=[order()]), None)
    ssync.sync_orders(shop.c, FakeShopify(orders=[order(cancelledAt="2026-11-29T11:00:00Z", updatedAt="2026-11-29T11:00:00Z")]), None)
    o = shop.s.query(m.Order).one()
    shop.s.refresh(o)
    assert o.status == "cancelled" and shop.s.query(m.Reservation).one().status == "released"


def test_cancellation_after_shipping_is_reported(shop):
    ssync.sync_orders(shop.c, FakeShopify(orders=[order()]), None)
    shop.go(shop.s.query(m.Order).one(), *SHIP)
    ssync.sync_orders(shop.c, FakeShopify(orders=[order(cancelledAt="2026-11-29T11:00:00Z", updatedAt="2026-11-29T11:00:00Z")]), None)
    assert shop.s.query(m.ImportIssue).one().code == "cancelled_after_shipping"


def test_opening_stock_only_fills_untouched_variants(w):
    get_settings(w.s).data_mode = "live"
    ssync.sync_products(w.c, FakeShopify([P]))
    lv = lambda i, q: dict(id=f"gid://shopify/ProductVariant/{i}", inventoryItem=dict(tracked=True, inventoryLevels=dict(nodes=[dict(quantities=[dict(quantity=q)])])))  # noqa: E731
    stock = [lv(101, 4), lv(102, -2), lv(103, 6)]
    assert ssync.import_opening_stock(w.c, FakeShopify(stock=stock))["filled"] == 2
    w.s.commit()
    assert ssync.import_opening_stock(w.c, FakeShopify(stock=stock))["filled"] == 0


def test_real_data_is_refused_on_top_of_demo(w):
    get_settings(w.s).data_mode = "demo"
    with pytest.raises(BusinessError, match="Demo data"):
        ssync.sync_products(w.c, FakeShopify([P]))


def test_public_catalog_shape(w):
    pub = {"products": [dict(id=5, title="Bound For Glory tshirt (woman)", product_type="", options=[{"name": "Size", "values": ["S"]}], variants=[dict(id=51, option1="S", price="49.000", sku=None)], images=[{"src": "https://cdn/a.jpg"}]), dict(id=6, title="Draft", product_type="long sleeve shirt", options=[{"name": "Title", "values": ["Default Title"]}], variants=[dict(id=61, option1="Default Title", price="0.000", sku="")], images=[])]}
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=pub)))
    assert ssync.import_public_catalog(w.c, http) == dict(created=2, updated=0)
    assert ssync.import_public_catalog(w.c, http) == dict(created=0, updated=2)
    w.s.commit()
    a, b = (w.s.query(m.Product).filter_by(shopify_id=i).one() for i in (5, 6))
    assert (a.gender, a.category, a.price, a.archived) == ("Women", "T-shirts", 49000, False) and b.archived


def test_client_credentials_flow_and_expired_token(monkeypatch):
    calls = []

    def server(r):
        calls.append(r.url.path)
        if r.url.path.endswith("access_token"):
            assert dict(x.split("=") for x in r.content.decode().split("&"))["grant_type"] == "client_credentials"
            return httpx.Response(200, json=dict(access_token=f"tok{len(calls)}", expires_in=86399))
        if r.headers["x-shopify-access-token"] == "tok1":
            return httpx.Response(401)
        return httpx.Response(200, json=dict(data=dict(shop=1)))

    monkeypatch.setattr(sc, "settings", lambda: NS(shopify_store_domain="x.myshopify.com", shopify_access_token="", shopify_client_id="a", shopify_client_secret="b", shopify_api_version="2026-10"))
    sc.ShopifyClient._token = None
    assert sc.ShopifyClient(httpx.Client(transport=httpx.MockTransport(server))).query("{shop}") == {"shop": 1}
    assert [c.rsplit("/", 1)[-1] for c in calls] == ["access_token", "graphql.json", "access_token", "graphql.json"]
    sc.ShopifyClient._token = None


def test_wrong_shopify_credentials_give_a_clear_message(monkeypatch):
    monkeypatch.setattr(sc, "settings", lambda: NS(shopify_store_domain="x.myshopify.com", shopify_access_token="", shopify_client_id="a", shopify_client_secret="b", shopify_api_version="2026-10"))
    sc.ShopifyClient._token = None
    with pytest.raises(sc.ShopifyError, match="Connect store"):
        sc.ShopifyClient(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(400, json={"error": "shop_not_permitted"})))).token()


def test_webhook_signature_and_dedupe(api, monkeypatch):
    import app.main as main
    jobs = []
    monkeypatch.setattr(main, "settings", lambda: NS(shopify_enabled=True, shopify_client_secret="sec"))
    monkeypatch.setattr(main, "_webhook_job", lambda *a: jobs.append(a))
    raw = json.dumps({"id": 900}).encode()
    sig = base64.b64encode(hmac.new(b"sec", raw, hashlib.sha256).digest()).decode()
    h = {"x-shopify-topic": "orders/create", "x-shopify-webhook-id": "w1"}
    assert api.post("/api/webhooks/shopify", content=raw, headers={**h, "x-shopify-hmac-sha256": "bad"}).status_code == 401
    for _ in range(2):
        assert api.post("/api/webhooks/shopify", content=raw, headers={**h, "x-shopify-hmac-sha256": sig}).status_code == 200
    assert jobs == [("orders/create", 900)]


@pytest.mark.parametrize("bad", [dict(shopify_enabled=True), dict(shopify_enabled=True, shopify_client_id="a", shopify_client_secret="b", shopify_store_domain="scartn.shop"), dict(ai_enabled=True), dict(app_secret_key="short")])
def test_invalid_configuration_stops_startup(bad):
    with pytest.raises(ValueError):
        Settings(_env_file=None, **{"app_secret_key": "x" * 40, "shopify_access_token": "", **bad})


# ── delivery ─────────────────────────────────────────────
CFG = dict(base_url="https://courier.test", auth_type="header", auth_name="X-Key", test_path="/me", status_path="/p/{tracking}", status_field="data.state", status_map={"Livré": "delivered", "Retour": "return_at_agency"}, payout_path="/pay", payout_list="rows", payout_ref="ref", payout_tracking="code", payout_amount="amt")


class Courier:
    def __init__(self):
        self.state, self.rows, self.seen = {}, [], []

    def __call__(self, r):
        self.seen.append(r)
        if r.headers.get("x-key") != "k":
            return httpx.Response(401)
        if r.url.path == "/me":
            return httpx.Response(200, json={})
        if r.url.path == "/pay":
            return httpx.Response(200, json={"rows": self.rows})
        t = r.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json={"data": {"state": self.state[t]}}) if t in self.state else httpx.Response(404)


@pytest.fixture
def courier(monkeypatch):
    c = Courier()
    monkeypatch.setattr(generic_rest.GenericRest, "transport", httpx.MockTransport(c))
    return c


def conn(**k):
    return generic_rest.GenericRest({**CFG, **k}, {"api_key": "k"})


def shipped(w, tracking="T1", q=1):
    o = w.order(q)
    w.go(o, "confirmed", "preparing", "ready", "collected")
    o.shipment.tracking = tracking
    w.s.commit()
    return o


def test_sync_walks_legal_steps_to_delivered(w, courier):
    o = shipped(w)
    courier.state["T1"] = "livré"
    assert dsync.sync_carrier(w.c, w.car, conn(payout_path=""))["updated"] == 1
    w.s.commit()
    w.s.refresh(o)
    assert o.status == "delivered" and o.finance == "held" and o.received == 0 and o.shipment.external_status == "livré"


def test_sync_return_restores_return_stock_only_once(w, courier):
    shipped(w)
    courier.state["T1"] = "Retour"
    for _ in range(3):
        dsync.sync_carrier(w.c, w.car, conn(payout_path=""))
    w.s.commit()
    assert (w.inv().main, w.inv().returns) == (4, 1)


def test_unknown_wording_is_reported_not_guessed(w, courier):
    o = shipped(w)
    courier.state["T1"] = "Mystère"
    assert dsync.sync_carrier(w.c, w.car, conn(payout_path=""))["unmapped"] == 1
    assert o.status == "collected" and w.s.query(m.ImportIssue).one().code == "unmapped_status"


def test_payout_is_announced_not_received_and_not_duplicated(w, courier):
    o = shipped(w)
    courier.state["T1"] = "Livré"
    courier.rows = [dict(ref="P1", code="T1", amt="51.000"), dict(ref="P1", code="ZZ", amt="9")]
    for _ in range(2):
        dsync.sync_carrier(w.c, w.car, conn())
    w.s.commit()
    t = w.s.query(m.Transfer).one()
    assert t.status == "announced" and o.received == 0 and w.s.query(m.ImportIssue).one().code == "payout_unmatched"


def test_second_company_is_independent(w, courier):
    from app.services import operations as op
    b = op.save_carrier(w.c, name="Second", fee=1000, return_fee=0, pay_days=2)
    shipped(w)
    courier.state["T1"] = "Livré"
    assert dsync.sync_carrier(w.c, b, conn(payout_path=""))["checked"] == 0


def test_path_never_passes_through_return_or_cancel():
    assert dsync.path_to("collected", "delivered") == ["at_agency", "out_for_delivery", "delivered"]
    assert dsync.path_to("delivered", "in_transit") is None


@pytest.mark.parametrize("url", ["http://api.example.com", "https://127.0.0.1/x", "https://localhost", "https://169.254.169.254", "https://192.168.1.4", "ftp://x", "https://u:p@example.com", ""])
def test_unsafe_addresses_are_refused(url):
    with pytest.raises(ConnectorError):
        generic_rest.check_url(url)


def test_path_cannot_change_host(courier):
    for p in ("//evil.test/x", "@evil.test/x", "http://evil.test"):
        with pytest.raises(ConnectorError):
            conn(test_path=p).test()
    assert all(r.url.host == "courier.test" for r in courier.seen)


def test_credentials_api_never_returns_secrets(api, courier):
    cid = api.post("/api/commands", json=dict(key="k" * 10, commands=[dict(type="saveCarrier", name="C", fee=1, returnFee=1, payDays=1)])).json()["results"][0]
    url = f"/api/integrations/delivery/{cid}"
    secret = "super-secret-value-9876"
    r = api.put(url, json=dict(config=CFG, secrets={"api_key": secret}))
    assert r.status_code == 200 and secret not in r.text and r.json()["secretHints"] == {"api_key": "••••9876"}
    assert secret not in api.get("/api/integrations").text and secret not in api.get("/api/state").text
    t = api.post(url + "/test").json()
    assert t["lastTestOk"] is False and "refused" in t["lastTestMessage"]
    assert api.put(url, json=dict(config=CFG, secrets={"api_key": "k"})).status_code == 200
    assert api.post(url + "/test").json()["lastTestOk"] is True
    assert api.post(url + "/enable").json()["enabled"] is True
    # moving the address without re-entering the key must fail: the key would go to another host
    r = api.put(url, json=dict(config={**CFG, "base_url": "https://evil.test"}))
    assert r.status_code == 409 and "credentials again" in r.text
    assert api.put(url, json=dict(config={**CFG, "test_path": "@evil.test"})).status_code == 409


# ── API & security ───────────────────────────────────────
def test_everything_requires_login(api):
    from app.main import app
    from fastapi.testclient import TestClient
    anon = TestClient(app, headers={"x-scarflow": "1"})
    for path in app.openapi()["paths"]:
        if path.startswith(("/api/auth", "/api/webhooks", "/api/health")):
            continue
        for method in app.openapi()["paths"][path]:
            p = path.replace("{carrier_id}", "1").replace("{cid}", "1").replace("{issue_id}", "1").replace("{action}", "test")
            assert anon.request(method, p, json={}).status_code in (401,), (method, path)


def test_auth_rules(api):
    assert api.post("/api/commands", json={}, headers={"x-scarflow": "0"}).status_code == 403
    assert "httponly" in api.post("/api/auth/login", json=dict(email="owner@example.test", password="correct-horse-1")).headers["set-cookie"].lower()
    codes = [api.post("/api/auth/login", json=dict(email="owner@example.test", password="no")).status_code for _ in range(9)]
    assert codes[0] == 401 and codes[-1] == 429
    api.post("/api/auth/logout")
    assert api.get("/api/state").status_code == 401


def cmd(api, *c, key=None):
    import uuid
    return api.post("/api/commands", json=dict(key=key or str(uuid.uuid4()), commands=list(c)))


def test_batch_is_atomic_and_idempotent(api):
    car = cmd(api, dict(type="saveCarrier", name="C", fee=7000, returnFee=1, payDays=1)).json()["results"][0]
    r = cmd(api, dict(type="saveProduct", name="P", category="x", gender="Men", cost=1, price=50000, variants=[dict(color="a", size="b", sku="s", initial=3)])).json()
    vid = next(iter(r["delta"]["variants"]))
    assert r["delta"]["stock"][vid]["main"] == 3
    bad = cmd(api, dict(type="adjustStock", variantId=vid, delta=5, note="x"), dict(type="adjustStock", variantId=vid, delta=-99, note="x"))
    assert bad.status_code == 409 and api.get("/api/state").json()["stock"][vid]["main"] == 3
    body = dict(type="createOrder", customer="A", phone="1", items=[dict(variantId=vid, qty=1)], carrierId=car)
    assert cmd(api, body, key="same-key-123").status_code == 200
    assert cmd(api, body, key="same-key-123").status_code == 409
    st = api.get("/api/state").json()
    assert len(st["orders"]) == 1 and st["stock"][vid] == dict(main=3, returns=0, damaged=0, reserved=1)


def test_delta_equals_full_reload(api):
    car = cmd(api, dict(type="saveCarrier", name="C", fee=7000, returnFee=1, payDays=1)).json()["results"][0]
    r = cmd(api, dict(type="saveProduct", name="P", category="x", gender="Men", cost=1, price=50000, variants=[dict(color="a", size="b", sku="s", initial=3)])).json()
    vid = next(iter(r["delta"]["variants"]))
    r = cmd(api, dict(type="createOrder", customer="A", phone="1", items=[dict(variantId=vid, qty=1)], carrierId=car))
    oid = r.json()["results"][0]
    r = cmd(api, *[dict(type="setStatus", orderId=oid, to=x) for x in ("confirmed", "preparing", "ready", "collected")]).json()
    st = api.get("/api/state").json()
    assert r["delta"]["orders"][oid] == st["orders"][oid] and r["delta"]["stock"][vid] == st["stock"][vid]


def test_switching_to_real_data_erases_demo_once_and_never_real_data(s):
    from app.db import get_settings
    data.load_demo(Ctx(s, "t"))
    s.commit()
    assert data.ensure_mode(Ctx(s, "t"), shopify_enabled=False) is None and get_settings(s).data_mode == "demo"
    assert data.ensure_mode(Ctx(s, "t"), shopify_enabled=True) == "demo"
    s.commit()
    assert get_settings(s).data_mode == "live" and s.query(m.Order).count() == 0 and s.query(m.Product).count() == 0
    ssync.upsert_product(Ctx(s, "t"), mapper.product_from_graphql(P))
    s.commit()
    assert data.ensure_mode(Ctx(s, "t"), shopify_enabled=True) is None and s.query(m.Product).count() == 1


def test_demo_endpoint_is_gone(api):
    assert api.post("/api/data", json=dict(action="load_demo", confirm="yes")).status_code in (404, 405)


# ── AI ───────────────────────────────────────────────────
@pytest.fixture(scope="module")
def demo():
    from conftest import _clean
    from app.db import SessionLocal
    _clean()
    with SessionLocal() as s:
        data.load_demo(Ctx(s, "t"))
        s.commit()
        return serialize.snapshot(s)


def test_every_tool_runs_on_real_figures(demo):
    for n in tools.TOOLS:
        json.dumps(tools.call(demo, n, {"number": next(iter(demo["orders"].values()))["number"]} if n == "order_details" else {}))
    assert "+216" not in json.dumps(tools.call(demo, "search_orders", {"limit": 40}))
    sample = next(iter(demo["orders"].values()))
    assert sample["phone"] not in json.dumps(tools.call(demo, "order_details", {"number": sample["number"]}))


@pytest.mark.parametrize("name,args", [("nope", {}), ("search_orders", {"status": "x"}), ("search_orders", {"limit": 5000}), ("search_orders", {"evil": 1}), ("order_details", {})])
def test_invalid_tool_calls_are_rejected(demo, name, args):
    with pytest.raises(ValueError):
        tools.call(demo, name, args)


def talk(demo, *qs):
    ctx, out = {}, []
    for q in qs:
        d = [e for e in builtin.BuiltinEngine().reply(demo, [], q, ctx)][-1]
        ctx = d["context"]
        out.append(d)
    return out


@pytest.mark.parametrize("q,src", [("Where is my money currently?", "Money map"), ("Which delivery company owes me the most?", "Delivery companies"), ("Which orders are delivered but unpaid?", "Orders"), ("Which products are frequently out of stock?", "Stock shortages"), ("What products should I restock?", "Restock plan"), ("What caused my profit to decrease?", "Profit and loss"), ("Which products have the highest return rate?", "Products"), ("What can I expect to earn this month?", "Forecast"), ("give me a weekly summary", "Activity"), ("what should I do first?", "Alerts"), ("how much did I spend on advertising last month", "Expenses")])
def test_builtin_engine_answers_the_requested_questions(demo, q, src):
    d = talk(demo, q)[0]
    assert src in d["sources"] and len(d["text"]) > 60


def test_builtin_engine_follows_up(demo):
    r = talk(demo, "how much profit did I make this month?", "and last month?", "why?", "which delivery company owes me the most?", "which ones?")
    assert "Last month" in r[1]["text"] and "what moved it" in r[2]["text"] and "Orders" in r[4]["sources"]


def test_builtin_engine_admits_not_understanding(demo):
    d = talk(demo, "qwerty zxcv blorp flumph grault")[0]
    assert "didn't understand" in d["text"] and d["sources"] == []


class Block(NS):
    def model_dump(self, **_):
        return dict(self.__dict__)


class FakeClaude:
    def __init__(self, turns):
        self.turns, self.requests = turns, []
        self.beta = NS(messages=NS(stream=self.stream))

    def stream(self, **k):
        self.requests.append(copy.deepcopy(k))
        blocks, stop = self.turns.pop(0)

        class St:
            text_stream = [b.text for b in blocks if b.type == "text"]
            __enter__ = lambda s: s
            __exit__ = lambda *a: False
            get_final_message = lambda s: NS(content=blocks, stop_reason=stop)
        return St()


def test_claude_loop_reads_tools_and_replays_history_unchanged(demo):
    t1 = [Block(type="thinking", thinking="", signature="sig"), Block(type="tool_use", id="u1", name="money_overview", input={}), Block(type="tool_use", id="u2", name="search_orders", input={"status": "bad"})]
    fake = FakeClaude([(t1, "tool_use"), ([Block(type="text", text="You have cash.")], "end_turn"), ([Block(type="text", text="Yes.")], "end_turn")])
    e = claude.ClaudeEngine(client=fake)
    d = list(e.reply(demo, [], "money?", {}))[-1]
    assert d["text"] == "You have cash." and d["sources"] == ["Money map"]
    res = fake.requests[1]["messages"][-1]["content"]
    assert [r.get("is_error", False) for r in res] == [False, True] and "cash_available" in res[0]["content"]
    list(e.reply(demo, d["payload"], "sure?", {}))
    assert fake.requests[2]["messages"][: len(d["payload"])] == d["payload"]
    assert fake.requests[2]["system"] == fake.requests[0]["system"] and fake.requests[2]["tools"] == fake.requests[0]["tools"]


def test_claude_refusal_is_reported(demo):
    ev = list(claude.ClaudeEngine(client=FakeClaude([([], "refusal")])).reply(demo, [], "x", {}))
    assert ev[-1]["type"] == "error"


def test_chat_api_persists_conversation(api):
    from app.db import SessionLocal
    with SessionLocal() as s:
        data.load_demo(Ctx(s, "t"))
        s.commit()
    r = api.post("/api/chat", json=dict(question="Where is my money?"))
    ev = [json.loads(x[6:]) for x in r.text.split("\n\n") if x]
    assert ev[0]["type"] == "start" and ev[-1]["type"] == "done"
    cid = ev[0]["conversation"]
    api.post("/api/chat", json=dict(question="which ones?", conversation_id=cid))
    ms = api.get(f"/api/chat/{cid}").json()
    assert [x["role"] for x in ms] == ["user", "assistant"] * 2 and ms[3]["sources"] == ["Orders"]
    assert api.delete(f"/api/chat/{cid}").status_code == 200 and api.get(f"/api/chat/{cid}").status_code == 404


def test_unassigned_company_holds_imports_and_blocks_shipping(w):
    get_settings(w.s).data_mode = "live"
    w.car.active = False
    ssync.sync_products(w.c, FakeShopify([P]))
    for v in w.s.query(m.Variant).filter(m.Variant.shopify_id.is_not(None)):
        from app.services.operations import adjust_stock
        adjust_stock(w.c, v.id, 5, "opening")
    ssync.sync_orders(w.c, FakeShopify(orders=[order()]), None)
    w.s.commit()
    o = w.s.query(m.Order).filter_by(number="#1234").one()
    k = w.s.get(m.Carrier, o.shipment.carrier_id)
    assert k.placeholder and o.shipment.fee == 0 and o.reserved
    w.go(o, "confirmed", "preparing", "ready")
    with pytest.raises(BusinessError, match="choose its delivery company"):
        w.go(o, "collected")
    w.s.rollback()
    from app.services import orders as od
    w.car.active = True
    od.update_details(w.c, o.id, customer="A", phone="1", address="", city="", carrier_id=w.car.id, tracking="")
    w.go(o, "collected")
    assert o.shipment.fee == 7000


def test_mismatch_report(shop):
    ssync.sync_orders(shop.c, FakeShopify(orders=[order()]), None)
    shop.s.commit()
    q = copy.deepcopy(P)
    q["variants"]["nodes"][0]["price"] = "80.000"
    q["variants"]["nodes"].append(dict(id="gid://shopify/ProductVariant/104", sku="", price="95.000", selectedOptions=[{"name": "Size", "value": "XXL"}], inventoryItem={"unitCost": None}))
    other = dict(P, id="gid://shopify/Product/11", title="New Tee")
    lv = lambda i, n: dict(id=f"gid://shopify/ProductVariant/{i}", inventoryItem=dict(tracked=True, inventoryLevels=dict(nodes=[dict(quantities=[dict(quantity=n)])])))  # noqa: E731
    new = order(id="gid://shopify/Order/901", name="#1235")
    r = ssync.compare(shop.c, FakeShopify(products=[q, other], orders=[new, order(cancelledAt="2026-11-29T11:00:00Z")], stock=[lv(101, 9), lv(102, 5)]))
    assert r["missing_products"] == ["New Tee"] and len(r["missing_variants"]) == 1 and "80.000" in r["name_or_price"][0]
    assert r["stock"] == ["Icebreaker Hoodie — Standard / S: Shopify 9, SCAR FLOW Main Stock 5"]
    assert r["open_orders_not_imported"] == ["#1235"] and r["cancelled_in_shopify"] == ["#1234"] and r["ok"] is False
