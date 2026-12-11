"""Runs synchronizations: one at a time per source, journaled in sync_runs, plus the automatic scheduler."""
import logging
import threading

from sqlalchemy import select, text

from .. import models as m
from ..config import settings
from ..db import SessionLocal, bump, engine, get_settings, utcnow
from ..services.core import BusinessError, Ctx
from .delivery.base import ConnectorError
from .delivery.sync import connector, sync_carrier
from .shopify import sync as shopify
from .shopify.client import ShopifyClient, ShopifyError

log = logging.getLogger("scarflow.sync")
KNOWN = (BusinessError, ConnectorError, ShopifyError)


def run(source: str, work, user="System") -> dict:
    with engine.connect() as lock:
        if not lock.execute(text("select pg_try_advisory_lock(hashtext(:k))"), {"k": source}).scalar():
            raise BusinessError("This synchronization is already running")
        try:
            with SessionLocal() as s:
                rec = m.SyncRun(source=source, started_at=utcnow(), summary={})
                s.add(rec)
                s.commit()
                rid = rec.id
            with SessionLocal() as s:
                err, out, crash = None, {}, None
                try:
                    out = work(Ctx(s, user))
                    s.commit()
                except KNOWN as e:
                    s.rollback()
                    err = str(e)
                except Exception as e:
                    s.rollback()
                    log.exception("sync %s", source)
                    err, crash = f"Unexpected error ({type(e).__name__}). Nothing from the failing step was saved.", e
            with SessionLocal() as s:
                rec = s.get(m.SyncRun, rid)
                if rec:
                    rec.finished_at, rec.ok, rec.error, rec.summary = utcnow(), err is None, err, out
                s.commit()
                bump(s)
            if err:
                raise BusinessError(err)
            return out
        finally:
            lock.execute(text("select pg_advisory_unlock(hashtext(:k))"), {"k": source})


def shopify_sync(user="System") -> dict:
    if not settings().shopify_enabled:
        raise BusinessError("Shopify is not connected: fill in .env, set SHOPIFY_ENABLED=true and restart")
    started = utcnow()

    def work(c):
        client = ShopifyClient()
        last = c.s.scalar(select(m.SyncRun.started_at).where(m.SyncRun.source == "shopify", m.SyncRun.ok).order_by(m.SyncRun.id.desc()))
        return dict(products=shopify.sync_products(c, client), orders=shopify.sync_orders(c, client, last), at=started.isoformat())

    return run("shopify", work, user)


def carrier_sync(carrier_id: int, user="System") -> dict:
    def work(c):
        i = c.s.get(m.CarrierIntegration, carrier_id)
        if not i or not i.enabled:
            raise BusinessError("This integration is disabled")
        if get_settings(c.s).data_mode == "demo":
            raise BusinessError("Demo data is loaded: real deliveries are not synchronized with fictional orders. Use Settings → Data → Start with real data.")
        out = sync_carrier(c, c.s.get(m.Carrier, carrier_id), connector(i))
        i.last_sync_at = c.now
        i.last_error = out.get("last_error")
        return out

    try:
        return run(f"delivery:{carrier_id}", work, user)
    except BusinessError as e:
        with SessionLocal() as s:
            i = s.get(m.CarrierIntegration, carrier_id)
            if i and i.enabled:
                i.last_error = str(e)
                s.commit()
        raise


def sync_all():
    with SessionLocal() as s:
        live = get_settings(s).data_mode == "live"
        s.commit()
        ids = s.scalars(select(m.CarrierIntegration.carrier_id).where(m.CarrierIntegration.enabled)).all() if live else []
    jobs = [lambda: shopify_sync()] if live and settings().shopify_enabled else []
    jobs += [lambda i=i: carrier_sync(i) for i in ids]
    for j in jobs:
        try:
            j()
        except BusinessError as e:
            log.warning("auto sync: %s", e)
        except Exception:
            log.exception("auto sync")


def scheduler(stop: threading.Event):
    minutes = settings().auto_sync_minutes
    if minutes <= 0:
        return
    while not stop.wait(minutes * 60):
        sync_all()
