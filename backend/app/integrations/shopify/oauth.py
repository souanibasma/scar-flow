"""Shopify OAuth install flow (authorization code grant) for a store outside the app's organization.

Flow: owner clicks "Connect store" → Shopify asks the store owner to approve → callback here → offline token,
expiring (1 h) with a refresh token (90 days), stored encrypted. Docs read 6 Dec 2026:
shopify.dev authenticate-standalone-apps and "Expiring offline access tokens required for new custom apps".
"""
import hashlib
import hmac
import re
from datetime import timedelta
from urllib.parse import urlencode

import httpx
from sqlalchemy.orm import Session

from ... import models as m
from ...config import settings
from ...db import utcnow
from ...security import decrypt, encrypt

SCOPES = "read_products,read_orders,read_inventory,read_locations,read_customers"
SHOP_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9\-]*\.myshopify\.com$")


def redirect_uri() -> str:
    return f"{settings().app_url}/api/integrations/shopify/callback"


def authorize_url(state: str) -> str:
    c = settings()
    q = dict(client_id=c.shopify_client_id, scope=SCOPES, redirect_uri=redirect_uri(), state=state)
    return f"https://{c.shopify_store_domain}/admin/oauth/authorize?{urlencode(q)}"


def valid_callback(params: dict[str, str]) -> bool:
    """Shopify signs the callback query: HMAC-SHA256 (hex) of the sorted parameters without `hmac`, keyed with the client secret."""
    given = params.get("hmac", "")
    msg = "&".join(f"{k}={v}" for k, v in sorted(params.items()) if k not in ("hmac", "signature"))
    good = hmac.new(settings().shopify_client_secret.encode(), msg.encode(), hashlib.sha256).hexdigest()
    return bool(given) and hmac.compare_digest(good, given) and bool(SHOP_RE.match(params.get("shop", "")))


def _save(s: Session, shop: str, d: dict):
    now = utcnow()
    row = s.get(m.ShopifyConnection, shop) or m.ShopifyConnection(shop=shop)
    row.secrets = encrypt(dict(access_token=d["access_token"], refresh_token=d.get("refresh_token")))
    row.scope = d.get("scope", row.scope or "")
    row.expires_at = now + timedelta(seconds=int(d["expires_in"])) if d.get("expires_in") else None
    row.refresh_expires_at = now + timedelta(seconds=int(d["refresh_token_expires_in"])) if d.get("refresh_token_expires_in") else row.refresh_expires_at
    s.add(row)


def exchange_code(s: Session, shop: str, code: str, http: httpx.Client | None = None):
    c = settings()
    http = http or httpx.Client(timeout=30)
    r = http.post(f"https://{shop}/admin/oauth/access_token", data=dict(client_id=c.shopify_client_id, client_secret=c.shopify_client_secret, code=code, expiring="1"))
    if r.status_code != 200:
        raise ValueError(f"Shopify refused the connection (HTTP {r.status_code})")
    _save(s, shop, r.json())


def stored_token(s: Session, shop: str, http: httpx.Client | None = None) -> str | None:
    """The OAuth token for this store, refreshed 5 minutes before expiry. None if the store was never connected this way."""
    row = s.get(m.ShopifyConnection, shop)
    if not row:
        return None
    sec = decrypt(row.secrets)
    if row.expires_at is None or row.expires_at - utcnow() > timedelta(minutes=5):
        return sec["access_token"]
    if not sec.get("refresh_token"):
        return None
    c = settings()
    http = http or httpx.Client(timeout=30)
    r = http.post(f"https://{shop}/admin/oauth/access_token", data=dict(client_id=c.shopify_client_id, client_secret=c.shopify_client_secret, grant_type="refresh_token", refresh_token=sec["refresh_token"]))
    if r.status_code != 200:
        s.delete(row)  # refresh token invalid or expired: the store must be connected again
        s.commit()
        return None
    _save(s, shop, r.json())
    s.commit()
    return r.json()["access_token"]
