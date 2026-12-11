"""Tests run on a real PostgreSQL database named scarflow_test: never on the application database."""
import os
from pathlib import Path

import psycopg
import pytest
from dotenv import dotenv_values

_env = dotenv_values(Path(__file__).resolve().parents[2] / ".env")
_url = os.environ.get("DATABASE_URL") or _env["DATABASE_URL"]
TEST_URL = _url.rsplit("/", 1)[0] + "/scarflow_test"
os.environ.update(DATABASE_URL=TEST_URL, APP_SECRET_KEY="t" * 40, SHOPIFY_ENABLED="false", SHOPIFY_CLIENT_ID="", SHOPIFY_CLIENT_SECRET="", SHOPIFY_ACCESS_TOKEN="", AI_ENABLED="false", AUTO_SYNC_MINUTES="0", DELIVERY_ALLOWED_PRIVATE_HOSTS="courier.test,evil.test",
                  GOOGLE_CLIENT_ID="gid.apps.googleusercontent.com", GOOGLE_CLIENT_SECRET="gsecret", SMTP_HOST="", APP_URL="http://testserver")

with psycopg.connect(_url.replace("+psycopg", ""), autocommit=True) as c:
    if not c.execute("select 1 from pg_database where datname='scarflow_test'").fetchone():
        c.execute("create database scarflow_test")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import models as m  # noqa: E402
from app.db import SessionLocal, engine, get_settings  # noqa: E402
from app.main import app  # noqa: E402
from app.services import data  # noqa: E402
from app.services import operations as op  # noqa: E402
from app.services import orders as od  # noqa: E402
from app.services.core import Ctx  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def schema():
    assert engine.url.database == "scarflow_test"
    with engine.begin() as c:
        c.execute(text("drop schema public cascade; create schema public"))
    from alembic import command
    from alembic.config import Config
    root = Path(__file__).resolve().parents[1]
    cfg = Config(root / "alembic.ini")
    cfg.set_main_option("script_location", str(root / "alembic"))
    command.upgrade(cfg, "head")
    yield
    engine.dispose()


class World:
    """Small helper: one shirt in two variants, one courier."""
    def __init__(self, s, qty=5):
        self.s, self.c = s, Ctx(s, "test")
        self.car = op.save_carrier(self.c, name="Courier", fee=7000, return_fee=4000, pay_days=7)
        p = op.save_product(self.c, name="T-shirt", category="T-shirts", gender="Unisex", image="", cost=20000, price=50000, variants=[dict(color="Black", size="M", sku="T-M", initial=qty), dict(color="White", size="L", sku="T-L", initial=5)])
        self.m, self.l = [v.id for v in s.query(m.Variant).filter_by(product_id=p.id).order_by(m.Variant.id)]
        s.commit()

    def order(self, q=1, extra=()):
        o = od.create_order(self.c, customer="X", phone="1", items=[dict(variant_id=self.m, qty=q), *extra], carrier_id=self.car.id)
        self.s.commit()
        return o

    def go(self, o, *steps):
        for x in steps:
            od.set_status(self.c, o.id, x)
        self.s.commit()

    def inv(self, v=None):
        self.s.expire_all()
        return self.s.get(m.Inventory, v or self.m)


SHIP = ("confirmed", "preparing", "ready", "collected", "at_agency", "in_transit", "out_for_delivery")


def _clean():
    with SessionLocal() as s:
        s.execute(text(f"truncate {data.WIPE}, delivery_integrations, delivery_companies, user_sessions, password_resets, users, app_settings, idempotency_keys, shopify_connection restart identity cascade"))
        get_settings(s)
        s.commit()


@pytest.fixture
def s():
    _clean()
    with SessionLocal() as s:
        yield s
        s.rollback()
        assert data.integrity(s) == []  # every test must leave coherent balances


@pytest.fixture
def w(s):
    return World(s)


@pytest.fixture
def api():
    _clean()
    import app.security as sec
    sec._fails.clear()
    with TestClient(app, headers={"x-scarflow": "1"}) as c:
        assert c.post("/api/auth/signup", json=dict(name="Owner", email="owner@example.test", password="correct-horse-1")).json()["status"] == "active"
        yield c
