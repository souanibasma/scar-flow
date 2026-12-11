"""Real threads, real PostgreSQL transactions. The 'naive' test shows what happens WITHOUT the reservation algorithm."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import SHIP, World
from sqlalchemy import text

from app import models as m
from app.db import SessionLocal, engine, transaction
from app.services import operations as op
from app.services import orders as od
from app.services.core import BusinessError, Ctx


def race(n, f):
    barrier = threading.Barrier(n)

    def job(i):
        barrier.wait()
        try:
            return f(i)
        except BusinessError as e:
            return e

    with ThreadPoolExecutor(n) as ex:
        return list(ex.map(job, range(n)))


@pytest.mark.parametrize("stock,n", [(1, 8), (10, 25), (7, 20)])
def test_never_oversells(s, stock, n):
    w = World(s, qty=stock)

    def order(i):
        return transaction(lambda x: od.create_order(Ctx(x, "t"), customer=f"C{i}", phone="1", items=[dict(variant_id=w.m, qty=1)], carrier_id=w.car.id).reserved)

    res = race(n, order)
    assert sum(res) == stock
    assert w.inv().reserved == stock and w.inv().main == stock
    assert s.query(m.Shortage).count() == n - stock
    assert len({x for (x,) in s.query(m.Order.number)}) == n


def test_naive_check_then_write_does_oversell(s):
    """Control experiment on a scratch table: same load, no lock."""
    with engine.begin() as c:
        c.execute(text("drop table if exists naive_stock; create table naive_stock (qty int); insert into naive_stock values (10)"))
    gate = threading.Barrier(25)

    def order(_):
        with engine.connect() as c:
            q = c.execute(text("select qty from naive_stock")).scalar()
            gate.wait()  # every request has read before any writes: a traffic spike
            if q >= 1:
                c.execute(text("update naive_stock set qty = qty - 1"))
                c.commit()
                return True
            return False

    accepted = sum(race(25, order))
    with engine.begin() as c:
        left = c.execute(text("select qty from naive_stock")).scalar()
        c.execute(text("drop table naive_stock"))
    assert accepted == 25 and left == -15  # 15 sales promised without stock


def test_opposite_variant_order_does_not_deadlock(s):
    w = World(s, qty=40)
    with SessionLocal() as x:
        op.adjust_stock(Ctx(x, "t"), w.l, 35, "more")
        x.commit()

    def order(i):
        ids = [w.m, w.l] if i % 2 else [w.l, w.m]
        return transaction(lambda x: od.create_order(Ctx(x, "t"), customer="C", phone="1", items=[dict(variant_id=v, qty=1) for v in ids], carrier_id=w.car.id).reserved)

    assert all(race(20, order))
    assert w.inv().reserved == 20 and w.inv(w.l).reserved == 20


def test_double_click_on_cancel_releases_once(w):
    o = w.order(2)
    w.order(1)
    res = race(6, lambda i: transaction(lambda x: od.set_status(Ctx(x, "t"), o.id, "cancelled")))
    assert sum(isinstance(r, BusinessError) for r in res) == 5
    assert w.inv().reserved == 1


def test_return_received_once_under_concurrency(w):
    o = w.order(2)
    w.go(o, *SHIP, "return_requested", "return_in_transit", "return_at_agency")
    res = race(6, lambda i: transaction(lambda x: od.receive_return(Ctx(x, "t"), o.id, {})))
    assert sum(isinstance(r, BusinessError) for r in res) == 5
    assert (w.inv().main, w.inv().returns) == (5, 0)


def test_transfer_received_once_under_concurrency(w):
    o = w.order(1)
    w.go(o, *SHIP, "delivered")
    t = op.announce_transfer(w.c, w.car.id, [o.id])
    w.s.commit()
    res = race(6, lambda i: transaction(lambda x: op.receive_transfer(Ctx(x, "t"), t.id, {})))
    assert sum(isinstance(r, BusinessError) for r in res) == 5
    w.s.expire_all()
    assert w.s.get(m.Order, o.id).received == 51000


def test_same_order_announced_once_under_concurrency(w):
    o = w.order(1)
    w.go(o, *SHIP, "delivered")
    res = race(6, lambda i: transaction(lambda x: op.announce_transfer(Ctx(x, "t"), w.car.id, [o.id]).id))
    assert sum(isinstance(r, BusinessError) for r in res) == 5


def test_stock_removal_races_with_orders(s):
    w = World(s, qty=10)

    def job(i):
        if i % 2:
            return transaction(lambda x: op.adjust_stock(Ctx(x, "t"), w.m, -1, "count"))
        return transaction(lambda x: od.create_order(Ctx(x, "t"), customer="C", phone="1", items=[dict(variant_id=w.m, qty=1)], carrier_id=w.car.id).reserved)

    race(24, job)
    assert 0 <= w.inv().reserved <= w.inv().main
