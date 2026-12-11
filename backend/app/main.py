import base64
import hashlib
import hmac
import json
import logging
import secrets
import threading
import time

import httpx
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import analytics, models as m, serialize
from .config import ROOT, settings
from .db import SessionLocal, bump, current_version, get_settings, transaction, utcnow
from .integrations import runner
from .integrations.ai.base import engine as ai_engine
from .integrations.delivery.base import ConnectorError
from .integrations.delivery.generic_rest import check_url
from .integrations.delivery.sync import REGISTRY, connector
from .integrations.shopify import sync as shopify
from .integrations.shopify.client import ShopifyClient, ShopifyError
from .auth import router as auth_router
from .integrations.shopify import oauth as shopify_oauth
from .security import current_user, decrypt, encrypt, get_db, hint
from .services import data
from .services.commands import Command, execute
from .services.core import TRANSITIONS, BusinessError, Ctx, audit

log = logging.getLogger("scarflow")


@asynccontextmanager
async def lifespan(_):
    cfg = settings()  # refuses to start on an invalid configuration, with a readable message
    log.info("Shopify %s | Google sign-in %s | email %s | AI %s", "enabled" if cfg.shopify_enabled else "disabled", "on" if cfg.google_enabled else "off", "on" if cfg.smtp_enabled else "console", cfg.ai_model if cfg.ai_enabled else "built-in")
    was = transaction(lambda s: data.ensure_mode(Ctx(s, "System"), cfg.shopify_enabled))
    if was:
        log.warning("Data mode %s → live (Shopify configured)%s", was, ": demo data erased" if was == "demo" else "")
    stop = threading.Event()
    threading.Thread(target=runner.scheduler, args=(stop,), daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="SCAR FLOW API", version="1.0", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
DB = Annotated[Session, Depends(get_db)]
User = Annotated[m.User, Depends(current_user)]
app.include_router(auth_router)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    r = await call_next(request)
    r.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin"})
    if not request.url.path.startswith("/api/docs"):
        r.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data: https://cdn.shopify.com; style-src 'self' 'unsafe-inline'; font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    return r


@app.exception_handler(BusinessError)
def _business(_, e):
    return JSONResponse({"detail": str(e)}, 409)


@app.exception_handler(IntegrityError)
def _integrity(_, e):
    log.warning("constraint refused a write: %s", e.orig)
    return JSONResponse({"detail": "The database refused this operation because it would break a stock or payment rule. Nothing was changed."}, 409)


# ── read model ───────────────────────────────────────────
_cache: dict = {"v": None, "gz": b"", "db": None}
_cache_lock = threading.Lock()


def read_model(s: Session) -> dict:
    v = current_version(s)
    with _cache_lock:
        if _cache["v"] != v:
            snap = serialize.snapshot(s)
            s.commit()
            _cache.update(v=snap["version"], db=snap, gz=None)
        return _cache["db"]


@app.get("/api/state")
def state(u: User, s: DB):
    import gzip
    db = read_model(s)
    with _cache_lock:
        if _cache["gz"] is None:
            _cache["gz"] = gzip.compress(json.dumps(_cache["db"], separators=(",", ":"), ensure_ascii=False).encode(), 5)
        body = _cache["gz"]
    return Response(body, media_type="application/json", headers={"Content-Encoding": "gzip", "Cache-Control": "no-store"})


@app.get("/api/version")
def version(u: User, s: DB):
    return dict(version=current_version(s))


class Batch(BaseModel):
    key: Annotated[str, Field(min_length=8, max_length=80)]
    commands: Annotated[list[Command], Field(min_length=1, max_length=2000)]


@app.post("/api/commands")
def commands(b: Batch, u: User):
    """All commands run in one transaction. `key` makes a retried request harmless."""
    def work(s):
        if s.execute(insert(m.IdempotencyKey).values(key=b.key).on_conflict_do_nothing().returning(m.IdempotencyKey.key)).first() is None:
            raise BusinessError("This action was already recorded. Refresh to see it.")
        out = execute(Ctx(s, u.name), b.commands)
        return out, serialize.delta(s)
    results, delta = transaction(work)
    with SessionLocal() as s:
        return dict(results=results, delta=delta, version=current_version(s))


@app.get("/api/analytics/overview")
def overview(u: User, s: DB):
    db = read_model(s)
    mm = analytics.money_map(db["orders"].values())
    return dict(cash=analytics.cash_balance(db), money=mm, month=analytics.pnl(db, analytics.month_range()), carriers=analytics.carrier_stats(db), leakage=analytics.leakage(db))


@app.get("/api/analytics/forecast")
def forecast(u: User, s: DB, month: Literal["current", "next"] = "current"):
    f = analytics.forecast(read_model(s), 1 if month == "next" else 0)
    now = utcnow().astimezone(analytics.TZ)
    s.execute(insert(m.ForecastSnapshot).values(made_on=now.strftime("%Y-%m-%d"), month=analytics.month_start(now, 1 if month == "next" else 0).strftime("%Y-%m"), data=f).on_conflict_do_nothing())
    s.commit()
    return f


@app.get("/api/reference/transitions")
def transitions(u: User):
    return TRANSITIONS


# ── data ─────────────────────────────────────────────────
@app.get("/api/data/integrity")
def integrity(u: User, s: DB):
    return dict(problems=data.integrity(s))


# ── integrations: status ─────────────────────────────────
def _last(s, source):
    ok = s.scalar(select(m.SyncRun).where(m.SyncRun.source == source, m.SyncRun.ok).order_by(m.SyncRun.id.desc()).limit(1))
    last = s.scalar(select(m.SyncRun).where(m.SyncRun.source == source, m.SyncRun.ok.is_not(None)).order_by(m.SyncRun.id.desc()).limit(1))
    return dict(lastSuccess=serialize.iso(ok.finished_at) if ok else None, summary=ok.summary if ok else None, lastError=last.error if last and not last.ok else None)


def _integration(i: m.CarrierIntegration | None):
    if not i:
        return dict(configured=False, enabled=False, connector="generic_rest", config={}, secretHints={})
    return dict(configured=True, enabled=i.enabled, connector=i.connector, config=i.config, secretHints=i.secret_hints, lastTestAt=serialize.iso(i.last_test_at), lastTestOk=i.last_test_ok, lastTestMessage=i.last_test_message, lastSyncAt=serialize.iso(i.last_sync_at), lastError=i.last_error)


@app.get("/api/integrations")
def integrations(u: User, s: DB):
    cfg = settings()
    cars = s.scalars(select(m.Carrier).order_by(m.Carrier.id)).all()
    return dict(
        dataMode=get_settings(s).data_mode, autoSyncMinutes=cfg.auto_sync_minutes,
        shopify=dict(enabled=cfg.shopify_enabled, storeDomain=cfg.shopify_store_domain, apiVersion=cfg.shopify_api_version, hasClientId=bool(cfg.shopify_client_id), hasSecret=bool(cfg.shopify_client_secret), hasLegacyToken=bool(cfg.shopify_access_token), publicUrl=cfg.shopify_public_url, connected=s.get(m.ShopifyConnection, cfg.shopify_store_domain) is not None, redirectUri=shopify_oauth.redirect_uri(), appUrl=cfg.app_url, realProducts=s.scalar(select(func.count(m.Product.id)).where(m.Product.shopify_id.is_not(None))), realOrders=s.scalar(select(func.count(m.Order.id)).where(m.Order.shopify_id.is_not(None))), **_last(s, "shopify")),
        ai=dict(enabled=cfg.ai_enabled, provider=cfg.ai_provider, model=cfg.ai_model, hasKey=bool(cfg.ai_api_key)),
        delivery=[dict(carrierId=str(k.id), name=k.name, active=k.active, **_integration(s.get(m.CarrierIntegration, k.id)), **{"sync": _last(s, f"delivery:{k.id}")}) for k in cars], connectors=list(REGISTRY),
        issues=[dict(id=i.id, source=i.source, label=i.label, code=i.code, message=i.message, at=serialize.iso(i.created_at)) for i in s.scalars(select(m.ImportIssue).where(~m.ImportIssue.resolved).order_by(m.ImportIssue.id.desc()).limit(200))])


@app.post("/api/integrations/issues/{issue_id}/resolve")
def resolve_issue(issue_id: int, u: User, s: DB):
    i = s.get(m.ImportIssue, issue_id) or _404()
    i.resolved = True
    s.commit()
    return {}


def _404():
    raise HTTPException(404, "Not found")


# ── Shopify ──────────────────────────────────────────────
@app.post("/api/integrations/shopify/{action}")
def shopify_action(action: Literal["test", "sync", "public-catalog", "opening-stock", "check", "disconnect"], u: User):
    if action == "public-catalog":
        return runner.run("shopify-catalog", shopify.import_public_catalog, u.name)
    if not settings().shopify_enabled:
        raise BusinessError("Shopify is not configured on the server (.env)")
    if action == "sync":
        return runner.shopify_sync(u.name)
    if action == "opening-stock":
        return runner.run("shopify-stock", lambda c: shopify.import_opening_stock(c, ShopifyClient()), u.name)
    if action == "check":
        return runner.run("shopify-check", lambda c: shopify.compare(c, ShopifyClient()), u.name)
    if action == "disconnect":
        with SessionLocal() as s:
            s.execute(m.ShopifyConnection.__table__.delete())
            s.add(m.AuditLog(date=utcnow(), user=u.name, action="Shopify store disconnected", target=settings().shopify_store_domain))
            s.commit()
        return {}
    try:
        client = ShopifyClient()
        return {**shopify.test_connection(client), "method": client.method}
    except ShopifyError as e:
        raise BusinessError(str(e))
    except Exception as e:
        log.warning("shopify test: %s", e)
        raise BusinessError("Shopify could not be reached. Check SHOPIFY_STORE_DOMAIN and the internet connection.")


SHOPIFY_STATE = "scarflow_shopify"


@app.get("/api/integrations/shopify/connect")
def shopify_connect(u: User):
    """Starts Shopify's install/approval screen for the configured store (authorization code grant)."""
    cfg = settings()
    if not (cfg.shopify_enabled and cfg.shopify_client_id and cfg.shopify_client_secret):
        raise HTTPException(400, "Shopify is not configured on the server (.env)")
    state = secrets.token_urlsafe(24)
    r = RedirectResponse(shopify_oauth.authorize_url(state), 302)
    r.set_cookie(SHOPIFY_STATE, encrypt(dict(state=state, t=time.time())), max_age=900, httponly=True, samesite="lax", secure=cfg.cookie_secure, path="/api/integrations/shopify")
    return r


@app.get("/api/integrations/shopify/callback")
def shopify_callback(request: Request, u: User):
    params, cfg = dict(request.query_params), settings()
    back = lambda q: RedirectResponse(f"/settings?tab=integrations&shopify={q}", 302)  # noqa: E731
    try:
        saved = decrypt(request.cookies.get(SHOPIFY_STATE)) if request.cookies.get(SHOPIFY_STATE) else {}
    except HTTPException:
        saved = {}
    if not saved or not secrets.compare_digest(saved.get("state", ""), params.get("state", "")) or time.time() - saved.get("t", 0) > 900:
        return back("expired")
    if not shopify_oauth.valid_callback(params) or params["shop"] != cfg.shopify_store_domain or not params.get("code"):
        return back("invalid")
    with SessionLocal() as s:
        try:
            shopify_oauth.exchange_code(s, params["shop"], params["code"])
        except (ValueError, httpx.HTTPError) as e:
            log.warning("shopify oauth: %s", e)
            return back("refused")
        s.add(m.AuditLog(date=utcnow(), user=u.name, action="Shopify store connected", target=params["shop"]))
        s.commit()
    r = back("connected")
    r.delete_cookie(SHOPIFY_STATE, path="/api/integrations/shopify")
    return r


def _webhook_job(topic: str, resource_id: int):
    try:
        if topic.startswith("orders/"):
            runner.run("shopify-webhook", lambda c: {"order": shopify.sync_one_order(c, ShopifyClient(), resource_id)})
        elif topic.startswith("products/"):
            runner.run("shopify-webhook", lambda c: shopify.sync_products(c, ShopifyClient()))
    except BusinessError as e:
        log.warning("webhook %s: %s", topic, e)  # the periodic synchronization catches up


@app.post("/api/webhooks/shopify")
async def webhook(request: Request, bg: BackgroundTasks):
    cfg, raw = settings(), await request.body()
    if not (cfg.shopify_enabled and cfg.shopify_client_secret):
        raise HTTPException(404)
    good = base64.b64encode(hmac.new(cfg.shopify_client_secret.encode(), raw, hashlib.sha256).digest()).decode()
    if not hmac.compare_digest(good, request.headers.get("x-shopify-hmac-sha256", "")):
        raise HTTPException(401)
    wid, topic = request.headers.get("x-shopify-webhook-id", ""), request.headers.get("x-shopify-topic", "")
    with SessionLocal() as s:
        fresh = s.execute(insert(m.WebhookEvent).values(id=wid, topic=topic).on_conflict_do_nothing().returning(m.WebhookEvent.id)).first()
        s.commit()
    rid = json.loads(raw).get("id")
    if fresh and isinstance(rid, int):
        bg.add_task(_webhook_job, topic, rid)
    return {}


# ── delivery companies ───────────────────────────────────
INTERNAL = {"collected", "at_agency", "in_transit", "out_for_delivery", "delivered", "return_requested", "return_in_transit", "return_at_agency"}
CONFIG_KEYS = {"base_url", "auth_type", "auth_name", "secret_header", "test_path", "status_path", "status_field", "payout_path", "payout_list", "payout_ref", "payout_tracking", "payout_amount"}
SECRET_KEYS = {"api_key", "api_secret", "username", "password"}


class IntegrationIn(BaseModel):
    connector: str = "generic_rest"
    config: dict[str, str | dict[str, str]] = {}
    secrets: dict[str, Annotated[str, Field(max_length=4000)]] = {}  # only the ones being changed


@app.put("/api/integrations/delivery/{carrier_id}")
def save_integration(carrier_id: int, d: IntegrationIn, u: User, s: DB):
    k = s.get(m.Carrier, carrier_id) or _404()
    if d.connector not in REGISTRY or set(d.config) - CONFIG_KEYS - {"status_map"} or set(d.secrets) - SECRET_KEYS:
        raise BusinessError("Unknown setting")
    cfg = {x: v.strip() for x, v in d.config.items() if isinstance(v, str) and v.strip()}
    smap = d.config.get("status_map") or {}
    if not isinstance(smap, dict) or any(v not in INTERNAL for v in smap.values()):
        raise BusinessError("Unknown status in the mapping")
    cfg["status_map"] = {a.strip(): b for a, b in smap.items() if a.strip()}
    if cfg.get("auth_type", "bearer") not in ("bearer", "header", "query", "basic", "none"):
        raise BusinessError("Unknown authentication type")
    if cfg.get("base_url"):
        try:
            check_url(cfg["base_url"])
        except ConnectorError as e:
            raise BusinessError(str(e))
    for p in ("test_path", "status_path", "payout_path"):
        if cfg.get(p) and not cfg[p].startswith("/"):
            raise BusinessError("API paths must start with /")
    if cfg.get("status_path") and "{tracking}" not in cfg["status_path"]:
        raise BusinessError("The tracking path must contain {tracking}")
    i = s.get(m.CarrierIntegration, carrier_id)
    if not i:
        i = m.CarrierIntegration(carrier_id=carrier_id, enabled=False, secret_hints={})
        s.add(i)
    old = i.config or {}
    sec = decrypt(i.secrets)
    # A stored key must never be sent to a host it was not entered for.
    if sec and old.get("base_url") and cfg.get("base_url") != old["base_url"] and not d.secrets:
        raise BusinessError("The API address changed: enter the credentials again")
    if d.secrets and cfg.get("base_url") != old.get("base_url"):
        sec = {}
    sec.update({a: b.strip() for a, b in d.secrets.items() if b.strip()})
    i.connector, i.config, i.secrets, i.secret_hints = d.connector, cfg, encrypt(sec), {a: hint(b) for a, b in sec.items()}
    i.last_test_ok, i.last_test_message, i.last_test_at = None, None, None
    audit(Ctx(s, u.name), "Delivery API settings saved", k.name)
    s.commit()
    return _integration(i)


@app.post("/api/integrations/delivery/{carrier_id}/{action}")
def integration_action(carrier_id: int, action: Literal["test", "enable", "disable", "sync", "forget"], u: User, s: DB):
    i = s.get(m.CarrierIntegration, carrier_id) or _404()
    k = s.get(m.Carrier, carrier_id)
    if action == "sync":
        s.rollback()
        return runner.carrier_sync(carrier_id, u.name)
    if action == "test":
        try:
            i.last_test_ok, i.last_test_message = True, connector(i).test()
        except ConnectorError as e:
            i.last_test_ok, i.last_test_message = False, str(e)
        i.last_test_at = utcnow()
    elif action == "enable":
        if not i.config.get("base_url") or not (i.config.get("status_path") or i.config.get("payout_path")):
            raise BusinessError("Fill in the API address and at least the tracking or payout path before enabling")
        i.enabled = True
    elif action == "disable":
        i.enabled = False
    elif action == "forget":
        s.delete(i)
    if action != "test":
        audit(Ctx(s, u.name), f"Delivery API {action}", k.name)
    s.commit()
    return _integration(i if action != "forget" else None)


# ── AI chat ──────────────────────────────────────────────
class Ask(BaseModel):
    question: Annotated[str, Field(min_length=1, max_length=4000)]
    conversation_id: int | None = None


def _conv(s, cid, u):
    c = s.get(m.Conversation, cid)
    return c if c and c.user_id == u.id else _404()


@app.get("/api/chat")
def chats(u: User, s: DB):
    cs = s.scalars(select(m.Conversation).where(m.Conversation.user_id == u.id).order_by(m.Conversation.updated_at.desc()).limit(60))
    return dict(engine=ai_engine_name(), conversations=[dict(id=c.id, title=c.title, at=serialize.iso(c.updated_at)) for c in cs])


def ai_engine_name():
    return settings().ai_model if settings().ai_enabled else "builtin"


@app.get("/api/chat/{cid}")
def chat(cid: int, u: User, s: DB):
    _conv(s, cid, u)
    return [dict(role=x.role, text=x.text, sources=x.sources, engine=x.engine) for x in s.scalars(select(m.ChatMessage).where(m.ChatMessage.conversation_id == cid).order_by(m.ChatMessage.id))]


@app.delete("/api/chat/{cid}")
def delete_chat(cid: int, u: User, s: DB):
    c = _conv(s, cid, u)
    s.execute(m.ChatMessage.__table__.delete().where(m.ChatMessage.conversation_id == cid))
    s.delete(c)
    s.commit()
    return {}


@app.post("/api/chat")
def ask(d: Ask, u: User, s: DB):
    if d.conversation_id:
        c = _conv(s, d.conversation_id, u)
    else:
        c = m.Conversation(user_id=u.id, title=d.question[:70], context={}, updated_at=utcnow())
        s.add(c)
        s.commit()
    eng = ai_engine()
    rows = s.scalars(select(m.ChatMessage).where(m.ChatMessage.conversation_id == c.id).order_by(m.ChatMessage.id)).all()
    history = []
    if eng.name != "builtin":
        for r in rows:
            if r.payload and r.engine == settings().ai_model:
                history += r.payload
            elif r.role == "assistant" and r.text:  # written by another engine: keep the meaning, not the blocks
                q = next((x.text for x in reversed(rows[: rows.index(r)]) if x.role == "user"), "")
                history += [{"role": "user", "content": q or "…"}, {"role": "assistant", "content": r.text}]
    db, cid, ctx = read_model(s), c.id, dict(c.context)
    s.add(m.ChatMessage(conversation_id=cid, role="user", text=d.question, sources=[]))
    c.updated_at = utcnow()
    s.commit()

    def stream():
        ev = lambda e: f"data: {json.dumps(e, ensure_ascii=False)}\n\n"  # noqa: E731
        yield ev({"type": "start", "conversation": cid})
        try:
            for e in eng.reply(db, history, d.question, ctx):
                if e["type"] != "done":
                    yield ev(e)
                    continue
                with SessionLocal() as s2:
                    s2.add(m.ChatMessage(conversation_id=cid, role="assistant", text=e["text"], payload=e["payload"], engine=settings().ai_model if eng.name != "builtin" else "builtin", sources=e["sources"]))
                    s2.get(m.Conversation, cid).context = e["context"] or ctx
                    s2.commit()
                yield ev({"type": "done", "sources": e["sources"]})
        except Exception:
            log.exception("chat")
            yield ev({"type": "error", "message": "The assistant failed unexpectedly. Your data was not affected."})

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.get("/api/health")
def health(s: DB):
    s.execute(text("select 1"))
    return dict(ok=True)


# ── interface ────────────────────────────────────────────
DIST = ROOT / "frontend" / "dist"


@app.get("/{path:path}", include_in_schema=False)
def interface(path: str):
    if path.startswith("api/"):
        _404()
    f = (DIST / path).resolve()
    if path and f.is_file() and f.is_relative_to(DIST.resolve()):
        return FileResponse(f, headers={"Cache-Control": "public, max-age=31536000, immutable"} if path.startswith("assets/") else None)
    if not (DIST / "index.html").exists():
        raise HTTPException(404, "The interface is not built yet. Run start.ps1.")
    return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})
