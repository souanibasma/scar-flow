"""Manual stock entry (adjust, physical count, locations) and the return-to-stock workflow."""
import pytest
from conftest import SHIP, World
from sqlalchemy import func, select

from app import models as m
from app.services import operations as op
from app.services import orders as od
from app.services.core import BusinessError


def avail(i):
    return i.main - i.reserved


# ── manual entry ─────────────────────────────────────────
def test_add_and_remove_main_stock_updates_available(w):
    w.order(2)  # reserves 2 of the 5 units
    op.adjust_stock(w.c, w.m, 10, "Delivery from workshop", purchase=True)
    op.adjust_stock(w.c, w.m, -1, "Counting error")
    w.s.commit()
    i = w.inv()
    assert (i.main, i.reserved, avail(i)) == (14, 2, 12)
    kinds = w.s.scalars(select(m.Movement.type).where(m.Movement.variant_id == w.m).order_by(m.Movement.id)).all()
    assert kinds[-2:] == ["purchase", "adjustment"]


def test_set_count_records_the_difference(w):
    op.set_stock_count(w.c, w.m, 12, "Inventory count")
    w.s.commit()
    mv = w.s.scalars(select(m.Movement).where(m.Movement.variant_id == w.m).order_by(m.Movement.id.desc())).first()
    assert w.inv().main == 12 and (mv.qty, mv.from_loc, mv.to_loc, mv.main_after) == (7, "external", "main", 12)
    op.set_stock_count(w.c, w.m, 4, "Inventory count")
    w.s.commit()
    assert w.inv().main == 4
    n = w.s.scalar(select(func.count()).select_from(m.Movement).where(m.Movement.variant_id == w.m))
    op.set_stock_count(w.c, w.m, 4, "Same count again")  # nothing changes, no movement
    w.s.commit()
    assert w.s.scalar(select(func.count()).select_from(m.Movement).where(m.Movement.variant_id == w.m)) == n


def test_count_cannot_go_below_reserved(w):
    w.order(3)
    with pytest.raises(BusinessError, match="reserved"):
        op.set_stock_count(w.c, w.m, 2, "count")
    w.s.rollback()
    assert w.inv().main == 5
    op.set_stock_count(w.c, w.m, 3, "count")
    w.s.commit()
    assert avail(w.inv()) == 0


def test_negative_count_refused(w):
    with pytest.raises(BusinessError):
        op.set_stock_count(w.c, w.m, -1, "count")
    w.s.rollback()


def test_manual_return_stock_is_separate_from_main(w):
    op.adjust_stock(w.c, w.m, 3, "Parcel found at courier", location="returns")
    w.s.commit()
    i = w.inv()
    assert (i.main, i.returns, avail(i)) == (5, 3, 5)  # not sellable before reception
    op.set_stock_count(w.c, w.m, 1, "Courier count", location="returns")
    w.s.commit()
    assert w.inv().returns == 1


def test_identified_returns_cannot_be_removed_by_hand(w):
    o = w.order(2)
    w.go(o, *SHIP, "return_requested", "return_in_transit", "return_at_agency")
    with pytest.raises(BusinessError, match="identified returns"):
        op.adjust_stock(w.c, w.m, -1, "x", location="returns")
    w.s.rollback()
    with pytest.raises(BusinessError, match="identified returns"):
        op.set_stock_count(w.c, w.m, 0, "x", location="returns")
    w.s.rollback()
    assert w.inv().returns == 2


# ── automatic returns ────────────────────────────────────
def test_return_reaches_main_only_after_reception(w):
    o = w.order(2)
    w.go(o, *SHIP, "delivered", "return_requested")
    assert (w.inv().main, w.inv().returns) == (3, 0)  # customer returned it, still on the road
    w.go(o, "return_in_transit")
    assert (w.inv().main, w.inv().returns) == (3, 0)
    w.go(o, "return_at_agency")  # the courier reports it at the agency
    i = w.inv()
    assert (i.main, i.returns, avail(i)) == (3, 2, 3)
    od.receive_return(w.c, o.id, {0: 1})  # SCAR confirms reception: 1 good, 1 damaged
    w.s.commit()
    i = w.inv()
    assert (i.main, i.returns, i.damaged, avail(i)) == (4, 0, 1, 4)


def test_return_synchronized_twice_restores_stock_once(w):
    o = w.order(2)
    w.go(o, *SHIP, "return_requested", "return_in_transit", "return_at_agency")
    with pytest.raises(BusinessError):  # the courier reports the same return again
        od.set_status(w.c, o.id, "return_at_agency")
    w.s.rollback()
    assert w.inv().returns == 2
    od.receive_return(w.c, o.id, {})
    w.s.commit()
    with pytest.raises(BusinessError, match="already"):
        od.receive_return(w.c, o.id, {})
    w.s.rollback()
    i = w.inv()
    assert (i.main, i.returns) == (5, 0)
    moved = w.s.scalars(select(m.Movement.type).where(m.Movement.order_id == o.id)).all()
    assert sorted(moved) == ["return_received", "return_to_agency", "shipment"]


# ── API: several variants at once, all or nothing ────────
def test_bulk_entry_through_api_is_atomic(s, api):
    w = World(s)
    s.commit()
    cmd = lambda **k: dict(type="setStockCount", note="Count", **k)  # noqa: E731
    r = api.post("/api/commands", json=dict(key="bulk-entry-1", commands=[
        cmd(variantId=w.m, counted=9), dict(type="adjustStock", variantId=w.l, delta=4, note="Restock", purchase=True), cmd(variantId=w.l, counted=1, location="returns")]))
    assert r.status_code == 200, r.text
    assert (w.inv(w.m).main, w.inv(w.l).main, w.inv(w.l).returns) == (9, 9, 1)
    bad = api.post("/api/commands", json=dict(key="bulk-entry-2", commands=[cmd(variantId=w.m, counted=20), cmd(variantId=w.l, counted=-3)]))
    assert bad.status_code == 422
    assert w.inv(w.m).main == 9  # the first line was not applied either
    wrong = api.post("/api/commands", json=dict(key="bulk-entry-3", commands=[dict(type="adjustStock", variantId=w.m, delta=1, note="x", location="damaged")]))
    assert wrong.status_code == 422
