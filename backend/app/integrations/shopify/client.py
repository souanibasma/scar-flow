"""Shopify Admin GraphQL client (read-only). Docs checked 29 Nov 2026: shopify.dev client credentials grant, API 2026-10."""
import time

import httpx

from ...config import settings


class ShopifyError(Exception):
    pass


class ShopifyClient:
    _token: str | None = None
    _expires = 0.0

    method = ""
    warnings: list = []

    def __init__(self, http: httpx.Client | None = None, use_oauth: bool = True):
        self.cfg, self.use_oauth = settings(), use_oauth
        self.http = http or httpx.Client(timeout=30)
        self.base = f"https://{self.cfg.shopify_store_domain}/admin"

    def token(self) -> str:
        """Order: legacy static token → token from the OAuth install flow (Connect store) → client credentials grant."""
        c = self.cfg
        if c.shopify_access_token:
            self.method = "legacy token"
            return c.shopify_access_token
        if self.use_oauth:
            from ...db import SessionLocal
            from .oauth import stored_token
            with SessionLocal() as s:
                t = stored_token(s, c.shopify_store_domain, self.http)
            if t:
                self.method = "store connection"
                return t
        self.method = "client credentials"
        cls = type(self)
        if cls._token and time.time() < cls._expires:
            return cls._token
        r = self.http.post(f"{self.base}/oauth/access_token", data={"grant_type": "client_credentials", "client_id": c.shopify_client_id, "client_secret": c.shopify_client_secret})
        if r.status_code != 200:
            if "shop_not_permitted" in r.text:
                raise ShopifyError("shop_not_permitted: Shopify does not allow this app on this store yet. Click “Connect store” in Settings → Shopify, or install the app on the store from the Dev Dashboard.")
            raise ShopifyError(f"Shopify refused the Client ID / Secret (HTTP {r.status_code}). Check both values and that the app is installed on the store.")
        d = r.json()
        cls._token, cls._expires = d["access_token"], time.time() + d.get("expires_in", 86399) - 60
        return cls._token

    def query(self, q: str, variables: dict | None = None) -> dict:
        for attempt in range(6):
            r = self.http.post(f"{self.base}/api/{self.cfg.shopify_api_version}/graphql.json", json={"query": q, "variables": variables or {}}, headers={"X-Shopify-Access-Token": self.token()})
            if r.status_code == 401:
                type(self)._token = None
                if attempt == 0:
                    continue
                raise ShopifyError("Shopify rejected the access token (HTTP 401).")
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(min(2**attempt, 10))
                continue
            if r.status_code != 200:
                raise ShopifyError(f"Shopify returned HTTP {r.status_code}")
            d = r.json()
            errs = d.get("errors") or []
            if any((e.get("extensions") or {}).get("code") == "THROTTLED" for e in errs):
                time.sleep(2)
                continue
            # A field the app may not read comes back null with an error, next to usable data.
            if errs and not d.get("data"):
                raise ShopifyError("; ".join(e.get("message", "error") for e in errs)[:500])
            self.warnings = [e.get("message", "") for e in errs]
            return d["data"]
        raise ShopifyError("Shopify is throttling or unavailable. Try again in a minute.")

    def pages(self, q: str, root: str, variables: dict):
        cursor = None
        while True:
            conn = self.query(q, {**variables, "after": cursor})[root]
            yield from conn["nodes"]
            if not conn["pageInfo"]["hasNextPage"]:
                return
            cursor = conn["pageInfo"]["endCursor"]


SHOP = "{ shop { name myshopifyDomain currencyCode } currentAppInstallation { accessScopes { handle } } }"

PRODUCTS = """query($after: String) { products(first: 25, after: $after) { pageInfo { hasNextPage endCursor } nodes {
  id title productType status featuredMedia { preview { image { url } } }
  variants(first: 100) { pageInfo { hasNextPage } nodes { id sku price selectedOptions { name value } inventoryItem { unitCost { amount currencyCode } } } } } } }"""

ORDER_FIELDS = """id name test createdAt updatedAt cancelledAt displayFinancialStatus displayFulfillmentStatus phone
  customer { displayName } shippingAddress { name phone address1 address2 city province }
  totalOutstandingSet { shopMoney { amount currencyCode } } currentTotalPriceSet { shopMoney { amount currencyCode } } currentShippingPriceSet { shopMoney { amount } }
  lineItems(first: 100) { pageInfo { hasNextPage } nodes { title variantTitle sku currentQuantity variant { id } discountedUnitPriceAfterAllDiscountsSet { shopMoney { amount } } } }"""
ORDERS = "query($after: String, $q: String) { orders(first: 25, after: $after, query: $q, sortKey: UPDATED_AT) { pageInfo { hasNextPage endCursor } nodes { %s } } }" % ORDER_FIELDS
ORDER = "query($id: ID!) { order(id: $id) { %s } }" % ORDER_FIELDS

STOCK = """query($after: String) { productVariants(first: 50, after: $after) { pageInfo { hasNextPage endCursor } nodes {
  id inventoryItem { tracked inventoryLevels(first: 20) { nodes { quantities(names: ["on_hand"]) { quantity } } } } } } }"""
