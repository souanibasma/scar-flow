"""Accounts, Google sign-in, password reset, team approval and the Shopify store connection."""
import base64
import hashlib
import hmac
import json
import logging
import re
import time
from types import SimpleNamespace as NS
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from app import auth, models as m
from app.db import SessionLocal
from app.main import app
from app.integrations.shopify import client as sc, oauth
from app.security import encrypt

H = {"x-scarflow": "1"}
PW = "correct-horse-1"


def fresh():
    from conftest import _clean
    import app.security as sec
    _clean()
    sec._fails.clear()
    return TestClient(app, headers=H)


def signup(c, email, name="X", pw=PW):
    return c.post("/api/auth/signup", json=dict(name=name, email=email, password=pw))


def test_first_account_is_owner_later_ones_wait_for_approval():
    a, b = fresh(), TestClient(app, headers=H)
    assert signup(a, "owner@example.test").json() == dict(status="active", user=dict(id=1, name="X", email="owner@example.test", role="owner", hasPassword=True, google=False))
    assert signup(b, "member@example.test").json() == dict(status="pending", user=None)
    assert b.get("/api/state").status_code == 401
    assert b.post("/api/auth/login", json=dict(email="member@example.test", password=PW)).json()["status"] == "pending"
    assert b.get("/api/auth/team").status_code == 401
    team = a.get("/api/auth/team").json()
    assert [u["status"] for u in team] == ["active", "pending"]
    assert a.post("/api/auth/team/2", json=dict(action="approve")).status_code == 200
    assert b.post("/api/auth/login", json=dict(email="member@example.test", password=PW)).json()["status"] == "active"
    assert b.get("/api/state").status_code == 200 and b.get("/api/auth/team").status_code == 403
    assert a.post("/api/auth/team/2", json=dict(action="disable")).status_code == 200
    assert b.get("/api/state").status_code == 401  # sessions closed at once
    assert a.post("/api/auth/team/1", json=dict(action="disable")).status_code == 400


@pytest.mark.parametrize("pw,ok", [("short1", False), ("onlyletterslong", False), ("1234567890", False), ("letters-and-1", True)])
def test_password_rules(pw, ok):
    c = fresh()
    assert (signup(c, "a@example.test", pw=pw).status_code == 200) == ok


@pytest.mark.parametrize("email", ["bad", "a@b", "a b@c.de", ""])
def test_email_validation(email):
    assert signup(fresh(), email).status_code == 422


def test_duplicate_email_and_wrong_password_messages():
    c = fresh()
    signup(c, "o@example.test")
    assert "already exists" in signup(c, "O@Example.test").json()["detail"]
    r = c.post("/api/auth/login", json=dict(email="o@example.test", password="nope-nope-1"))
    assert r.status_code == 401 and r.json()["detail"] == "Wrong email or password"
    r = c.post("/api/auth/login", json=dict(email="nobody@example.test", password="nope-nope-1"))
    assert r.json()["detail"] == "Wrong email or password"  # same message: no account discovery


def test_password_reset_full_flow(caplog):
    c = fresh()
    signup(c, "o@example.test")
    other = TestClient(app, headers=H)
    other.post("/api/auth/login", json=dict(email="o@example.test", password=PW))
    with caplog.at_level(logging.WARNING, logger="scarflow.mail"):
        r1 = c.post("/api/auth/forgot", json=dict(email="o@example.test"))
        r2 = c.post("/api/auth/forgot", json=dict(email="unknown@example.test"))
    assert r1.json() == r2.json() == dict(ok=True, emailConfigured=False)
    token = re.search(r"token=([\w-]+)", caplog.text).group(1)
    assert c.post("/api/auth/reset", json=dict(token=token, password="weak")).status_code == 422
    assert c.post("/api/auth/reset", json=dict(token=token, password="brand-new-pass-2")).status_code == 200
    assert c.post("/api/auth/reset", json=dict(token=token, password="another-pass-3")).status_code == 400  # single use
    assert other.get("/api/state").status_code == 401  # every device signed out
    assert c.post("/api/auth/login", json=dict(email="o@example.test", password=PW)).status_code == 401
    assert c.post("/api/auth/login", json=dict(email="o@example.test", password="brand-new-pass-2")).status_code == 200


def test_expired_reset_link_is_refused():
    c = fresh()
    signup(c, "o@example.test")
    from app.security import token_hash
    from app.db import utcnow
    from datetime import timedelta
    with SessionLocal() as s:
        s.add(m.PasswordReset(token_hash=token_hash("x" * 30), user_id=1, expires_at=utcnow() - timedelta(minutes=1)))
        s.commit()
    assert c.post("/api/auth/reset", json=dict(token="x" * 30, password="brand-new-pass-2")).status_code == 400


def test_change_password_needs_the_current_one():
    c = fresh()
    signup(c, "o@example.test")
    assert c.post("/api/auth/password", json=dict(current="wrong", password="brand-new-pass-2")).status_code == 400
    assert c.post("/api/auth/password", json=dict(current=PW, password="brand-new-pass-2")).status_code == 200
    assert c.get("/api/state").status_code == 200  # this device stays signed in


def test_forms_need_the_csrf_header():
    c = TestClient(app)
    fresh()
    for path in ("/api/auth/signup", "/api/auth/login", "/api/auth/forgot", "/api/auth/reset", "/api/auth/logout"):
        assert c.post(path, json={}).status_code == 403, path


# ── Google ───────────────────────────────────────────────
def id_token(**claims):
    b = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
    return f"{b({'alg': 'RS256'})}.{b(claims)}.sig"


def google(monkeypatch, c, **over):
    start = c.get("/api/auth/google/start", follow_redirects=False)
    assert start.status_code == 302
    q = parse_qs(urlparse(start.headers["location"]).query)
    assert q["code_challenge_method"] == ["S256"] and q["redirect_uri"] == ["http://testserver/api/auth/google/callback"]
    claims = dict(iss="https://accounts.google.com", aud="gid.apps.googleusercontent.com", exp=time.time() + 300, nonce=q["nonce"][0], sub="g-123", email="owner@gmail.test", email_verified=True, name="Basma")
    claims.update(over)

    def post(url, data):
        assert url == auth.GOOGLE_TOKEN and data["code_verifier"] and data["code"] == "abc"
        return httpx.Response(200, json=dict(id_token=id_token(**claims)))

    monkeypatch.setattr(auth.httpx, "Client", lambda **k: NS(post=post))
    return c.get("/api/auth/google/callback", params=dict(code="abc", state=q["state"][0]), follow_redirects=False)


def test_google_signup_then_login(monkeypatch):
    c = fresh()
    r = google(monkeypatch, c)
    assert r.headers["location"] == "/" and c.get("/api/auth/status").json()["user"]["role"] == "owner"
    c.post("/api/auth/logout")
    assert google(monkeypatch, c).headers["location"] == "/"
    assert c.get("/api/auth/status").json()["user"]["google"] is True


def test_google_links_existing_email_and_second_person_waits(monkeypatch):
    c = fresh()
    signup(c, "owner@gmail.test")
    c.post("/api/auth/logout")
    google(monkeypatch, c)
    assert c.get("/api/auth/status").json()["user"] == dict(id=1, name="X", email="owner@gmail.test", role="owner", hasPassword=True, google=True)
    other = TestClient(app, headers=H)
    assert google(monkeypatch, other, sub="g-999", email="new@gmail.test").headers["location"] == "/login?pending=1"


@pytest.mark.parametrize("bad", [dict(email_verified=False), dict(aud="someone-else"), dict(nonce="replayed"), dict(exp=1), dict(iss="https://evil.test")])
def test_google_rejects_unsafe_tokens(monkeypatch, bad):
    c = fresh()
    assert google(monkeypatch, c, **bad).headers["location"] == "/login?error=google_failed"
    assert c.get("/api/auth/status").json()["user"] is None


def test_google_state_is_checked(monkeypatch):
    c = fresh()
    c.get("/api/auth/google/start", follow_redirects=False)
    assert c.get("/api/auth/google/callback", params=dict(code="abc", state="forged"), follow_redirects=False).headers["location"] == "/login?error=google_expired"


# ── Shopify store connection (OAuth) ─────────────────────
def signed(params, secret="shpss"):
    msg = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    return {**params, "hmac": hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()}


@pytest.fixture
def shop_cfg(monkeypatch):
    from app.config import settings
    cfg = settings().model_copy(update=dict(shopify_enabled=True, shopify_client_id="cid", shopify_client_secret="shpss", shopify_store_domain="ca9263.myshopify.com", shopify_access_token=""))
    for mod in ("app.main", "app.integrations.shopify.oauth", "app.integrations.shopify.client"):
        monkeypatch.setattr(f"{mod}.settings", lambda: cfg)
    return cfg


def test_store_connection_flow(api, shop_cfg, monkeypatch):
    r = api.get("/api/integrations/shopify/connect", follow_redirects=False)
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert r.headers["location"].startswith("https://ca9263.myshopify.com/admin/oauth/authorize") and q["scope"] == [oauth.SCOPES] and "write" not in oauth.SCOPES
    calls = []

    def post(url, data):
        calls.append(data)
        return httpx.Response(200, json=dict(access_token="tok-1", scope=oauth.SCOPES, expires_in=3600, refresh_token="ref-1", refresh_token_expires_in=7776000))

    monkeypatch.setattr(oauth.httpx, "Client", lambda **k: NS(post=post))
    bad = api.get("/api/integrations/shopify/callback", params=signed(dict(code="c", shop="ca9263.myshopify.com", state=q["state"][0], timestamp="1"), "wrong"), follow_redirects=False)
    assert bad.headers["location"].endswith("shopify=invalid") and not calls
    ok = api.get("/api/integrations/shopify/callback", params=signed(dict(code="c", shop="ca9263.myshopify.com", state=q["state"][0], timestamp="1")), follow_redirects=False)
    assert ok.headers["location"].endswith("shopify=connected") and calls[0]["expiring"] == "1"
    with SessionLocal() as s:
        row = s.get(m.ShopifyConnection, "ca9263.myshopify.com")
        assert "tok-1" not in row.secrets and oauth.stored_token(s, "ca9263.myshopify.com") == "tok-1"
    assert api.get("/api/integrations").json()["shopify"]["connected"] is True


def test_other_shop_or_replayed_state_is_refused(api, shop_cfg):
    r = api.get("/api/integrations/shopify/connect", follow_redirects=False)
    st = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    assert api.get("/api/integrations/shopify/callback", params=signed(dict(code="c", shop="evil.myshopify.com", state=st)), follow_redirects=False).headers["location"].endswith("invalid")
    assert api.get("/api/integrations/shopify/callback", params=signed(dict(code="c", shop="ca9263.myshopify.com", state="x")), follow_redirects=False).headers["location"].endswith("expired")


def test_expired_token_is_refreshed_and_dead_refresh_disconnects(shop_cfg):
    from app.db import utcnow
    from datetime import timedelta
    from conftest import _clean
    _clean()
    with SessionLocal() as s:
        s.add(m.ShopifyConnection(shop="ca9263.myshopify.com", secrets=encrypt(dict(access_token="old", refresh_token="r1")), expires_at=utcnow() + timedelta(minutes=1)))
        s.commit()
        http = NS(post=lambda url, data: httpx.Response(200, json=dict(access_token="new", expires_in=3600, refresh_token="r2", refresh_token_expires_in=7776000)) if data["refresh_token"] in ("r1", "r2") else httpx.Response(401))
        assert oauth.stored_token(s, "ca9263.myshopify.com", http) == "new"
        row = s.get(m.ShopifyConnection, "ca9263.myshopify.com")
        row.expires_at = utcnow()
        s.commit()
        assert oauth.stored_token(s, "ca9263.myshopify.com", http) == "new"  # r2 → refreshed again
        row.expires_at, row.secrets = utcnow(), encrypt(dict(access_token="x", refresh_token="dead"))
        s.commit()
        assert oauth.stored_token(s, "ca9263.myshopify.com", http) is None and s.get(m.ShopifyConnection, "ca9263.myshopify.com") is None


def test_client_prefers_the_store_connection(shop_cfg):
    from conftest import _clean
    _clean()
    with SessionLocal() as s:
        s.add(m.ShopifyConnection(shop="ca9263.myshopify.com", secrets=encrypt(dict(access_token="conn-token")), expires_at=None))
        s.commit()
    seen = []
    http = httpx.Client(transport=httpx.MockTransport(lambda r: (seen.append(r.headers.get("x-shopify-access-token")), httpx.Response(200, json=dict(data=dict(ok=1))))[1]))
    c = sc.ShopifyClient(http)
    assert c.query("{ok}") == {"ok": 1} and seen == ["conn-token"] and c.method == "store connection"
