from datetime import datetime, timedelta, timezone

import pytest
from conftest import SHIP, World
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import analytics as A
from app import models as m
from app import serialize
from app.services import operations as op
from app.services import orders as od
from app.services.core import BusinessError, net_due, outstanding


# ── stock & reservation ──────────────────────────────────
def test_reserve_cancel_consume(w):
    a = w.order(2)
    assert (w.inv().main, w.inv().reserved) == (5, 2)
    w.go(a, "cancelled")
    assert w.inv().reserved == 0
    b = w.order(2)
    w.go(b, "confirmed", "preparing", "ready", "collected")
    assert (w.inv().main, w.inv().reserved) == (3, 0)


def test_spec_example_shortage_blocks_and_reserves_nothing(s):
    w = World(s, qty=1)
    o = w.order(2, [dict(variant_id=w.l, qty=1)])
    assert not o.reserved and w.inv(w.l).reserved == 0
    assert od.open_shortage(w.c, o.id).lines[0].missing == 1
    with pytest.raises(BusinessError, match="not guaranteed"):
        od.set_status(w.c, o.id, "confirmed")
    s.rollback()
    od.fulfill_partially(w.c, o.id)
    s.commit()
    assert sorted(i.qty for i in o.items) == [1, 1] and o.reserved
    sh = s.query(m.Shortage).one()
    assert sh.resolution == "partial" and sh.lost_value == 50000


def test_same_variant_on_two_lines_is_summed(w):
    assert not w.order(3, [dict(variant_id=w.m, qty=3)]).reserved


def test_restock_then_retry(s):
    w = World(s, qty=1)
    o = w.order(2)
    with pytest.raises(BusinessError):
        od.retry_reservation(w.c, o.id)
    s.rollback()
    op.adjust_stock(w.c, w.m, 5, "restock", purchase=True)
    od.retry_reservation(w.c, o.id)
    s.commit()
    assert o.reserved and s.query(m.Shortage).one().resolution == "restocked"


def test_substitute_releases_blockage(s):
    w = World(s, qty=1)
    o = w.order(2)
    od.substitute(w.c, o.id, w.m, w.l)
    s.commit()
    assert o.reserved and w.inv(w.l).reserved == 2


def test_cannot_remove_reserved_units(w):
    w.order(4)
    with pytest.raises(BusinessError, match="reserved"):
        op.adjust_stock(w.c, w.m, -2, "x")
    w.s.rollback()
    assert w.inv().main == 5


def test_database_itself_refuses_overselling(w):
    with pytest.raises(IntegrityError):
        w.s.execute(text("update inventory set reserved = main + 1"))
    w.s.rollback()


@pytest.mark.parametrize("bad", ["delivered", "ready", "returned"])
def test_illegal_transitions(w, bad):
    with pytest.raises(BusinessError):
        od.set_status(w.c, w.order().id, bad)
    w.s.rollback()


# ── returns ──────────────────────────────────────────────
def returned(w, q=2):
    o = w.order(q)
    w.go(o, *SHIP, "return_requested", "return_in_transit", "return_at_agency")
    return o


def test_return_goes_through_return_stock_once(w):
    o = returned(w)
    assert (w.inv().main, w.inv().returns) == (3, 2)
    od.receive_return(w.c, o.id, {})
    w.s.commit()
    assert (w.inv().main, w.inv().returns) == (5, 0)
    with pytest.raises(BusinessError, match="already"):
        od.receive_return(w.c, o.id, {})
    w.s.rollback()


def test_damaged_item_is_not_sellable_again(w):
    o = returned(w)
    od.receive_return(w.c, o.id, {0: 1})
    w.s.commit()
    assert (w.inv().main, w.inv().damaged) == (4, 1)


def test_manual_transfer_cannot_bypass_reception(w):
    returned(w)
    with pytest.raises(BusinessError, match="identified returns"):
        op.transfer_returns_to_main(w.c, w.m, 1, "x")
    w.s.rollback()
    op.add_return_stock(w.c, w.m, 1, "found at agency")
    op.transfer_returns_to_main(w.c, w.m, 1, "x")
    w.s.commit()
    assert (w.inv().main, w.inv().returns) == (4, 2)


def test_database_refuses_duplicate_return_movement(w):
    o = returned(w)
    w.s.add(m.Movement(date=w.c.now, variant_id=w.m, qty=2, from_loc="external", to_loc="returns", type="return_to_agency", order_id=o.id, user="x", main_after=0, returns_after=0))
    with pytest.raises(IntegrityError):
        w.s.flush()
    w.s.rollback()


# ── payments ─────────────────────────────────────────────
def delivered(w, q=1):
    o = w.order(q)
    w.go(o, *SHIP, "delivered")
    return o


def test_delivered_is_not_paid_partial_then_settled_never_twice(w):
    o = delivered(w)
    assert (o.received, outstanding(o), o.finance) == (0, 51000, "held")
    t = op.announce_transfer(w.c, w.car.id, [o.id, o.id])
    w.s.commit()
    assert len(t.lines) == 1
    with pytest.raises(BusinessError, match="already in a pending"):
        op.announce_transfer(w.c, w.car.id, [o.id])
    w.s.rollback()
    op.receive_transfer(w.c, t.id, {o.id: 41000})
    w.s.commit()
    assert o.finance == "partial"
    with pytest.raises(BusinessError, match="already been received"):
        op.receive_transfer(w.c, t.id, {})
    w.s.rollback()
    op.reconcile_transfer(w.c, t.id)
    t2 = op.announce_transfer(w.c, w.car.id, [o.id])
    assert t2.lines[0].expected == 10000
    op.receive_transfer(w.c, t2.id, {})
    op.reconcile_transfer(w.c, t2.id)
    w.s.commit()
    assert o.finance == "reconciled"
    assert w.s.scalar(text("select sum(amount) from financial_transactions")) == net_due(o)


def test_cannot_receive_more_than_expected(w):
    o = delivered(w)
    t = op.announce_transfer(w.c, w.car.id, [o.id])
    with pytest.raises(BusinessError):
        op.receive_transfer(w.c, t.id, {o.id: 99999})
    w.s.rollback()


def test_accepted_gap_closes_the_order(w):
    o = delivered(w)
    t = op.announce_transfer(w.c, w.car.id, [o.id])
    op.receive_transfer(w.c, t.id, {o.id: 50000})
    op.reconcile_transfer(w.c, t.id, accept_gaps=True)
    w.s.commit()
    assert o.gap_accepted == 1000 and outstanding(o) == 0 and o.finance == "reconciled"


def test_return_after_payment_books_a_refund_and_waits_for_pending_transfer(w):
    o = delivered(w)
    t = op.announce_transfer(w.c, w.car.id, [o.id])
    w.s.commit()
    with pytest.raises(BusinessError, match="announced transfer"):
        od.set_status(w.c, o.id, "return_requested")
    w.s.rollback()
    op.receive_transfer(w.c, t.id, {})
    w.go(o, "return_requested", "return_in_transit")
    assert o.refund_amount == 51000
    assert w.s.scalar(text("select sum(amount) from financial_transactions")) == -4000


def test_transfer_rejects_another_companys_order(w):
    other = op.save_carrier(w.c, name="Other", fee=1, return_fee=1, pay_days=1)
    with pytest.raises(BusinessError, match="does not belong"):
        op.announce_transfer(w.c, other.id, [delivered(w).id])
    w.s.rollback()


# ── calculations ─────────────────────────────────────────
def snap(s):
    s.expire_all()
    return serialize.snapshot(s)


def test_profit_and_money_map(w):
    delivered(w)
    w.order()
    op.save_expense(w.c, name="Ads", category="Advertising", amount=5000, date=datetime.now(timezone.utc) - timedelta(minutes=1), kind="variable")
    op.save_expense(w.c, name="Fabric", category="Stock purchase", amount=9000, date=datetime.now(timezone.utc) - timedelta(minutes=1), kind="variable")
    w.s.commit()
    db = snap(w.s)
    now = datetime.now(timezone.utc) + timedelta(seconds=1)
    p = A.pnl(db, (A.EPOCH, now), now)
    assert (p["revenue"], p["gross"], p["net"], p["collected"], p["purchases"]) == (58000, 38000, 26000, 0, 9000)
    mm = A.money_map(db["orders"].values())
    assert mm["amount"]["delivered_unpaid"] == 51000 and mm["amount"]["to_ship"] == 51000
    assert A.cash_balance(db, now) == -14000


def test_order_adjustment_keeps_cod_exact(w):
    o = od.create_order(w.c, customer="X", phone="1", items=[dict(variant_id=w.m, qty=3, price=33333)], carrier_id=w.car.id, adjustment=-999, shipping_charged=0)
    w.s.commit()
    assert A.revenue_of(snap(w.s)["orders"][str(o.id)]) == 99000


def test_monthly_expense_on_31st_does_not_skip_february(w):
    op.save_expense(w.c, name="Rent", category="Rent", amount=1, date=datetime(2026, 1, 31, 12, tzinfo=timezone.utc), kind="fixed", recurrence="monthly")
    w.s.commit()
    occ = A.expense_occurrences(snap(w.s), (datetime(2026, 1, 1, tzinfo=A.TZ), datetime(2026, 4, 1, tzinfo=A.TZ)))
    assert [x["date"].day for x in occ] == [31, 28, 31]


def test_forecast_is_ordered_and_flat_history_is_predicted_exactly():
    base = datetime(2026, 11, 16, 12, tzinfo=A.TZ)
    daily = {(base - timedelta(days=i)).date(): 1000 for i in range(1, 120)}
    mo = A.forecast_model(daily, base.date())
    assert round(mo["at"](base.date())) == 1000 and round(mo["sigma"]) == 0
    assert max(A.backtest(daily, base)) < 1e-9


def test_forecast_ignores_future_data():
    base = datetime(2026, 11, 16, tzinfo=A.TZ).date()
    past = {base - timedelta(days=i): 1000 for i in range(1, 60)}
    a, b = A.forecast_model(past, base), A.forecast_model({**past, base + timedelta(days=1): 10**9}, base)
    assert a["at"](base) == b["at"](base)


# ── catalog ──────────────────────────────────────────────
def test_product_with_history_cannot_be_deleted_and_sku_is_unique(w):
    pid = w.s.query(m.Product).one().id
    with pytest.raises(BusinessError, match="archive"):
        op.delete_product(w.c, pid)
    w.s.rollback()
    with pytest.raises(BusinessError, match="SKU already used"):
        op.save_product(w.c, name="B", category="x", gender="Men", image="", cost=0, price=1, variants=[dict(color="a", size="b", sku="T-M")])
    w.s.rollback()


def test_unused_product_can_be_deleted(w):
    p = op.save_product(w.c, name="B", category="x", gender="Men", image="", cost=0, price=1, variants=[dict(color="a", size="b", sku="B-1")])
    w.s.commit()
    op.delete_product(w.c, p.id)
    w.s.commit()
    assert w.s.query(m.Product).count() == 1


def test_carrier_change_only_before_shipping(w):
    b = op.save_carrier(w.c, name="B", fee=9000, return_fee=1, pay_days=3)
    o = w.order()
    d = dict(customer="X", phone="1", address="", city="", tracking="")
    od.update_details(w.c, o.id, carrier_id=b.id, **d)
    w.s.commit()
    assert o.shipment.fee == 9000
    w.go(o, "confirmed", "preparing", "ready", "collected")
    with pytest.raises(BusinessError):
        od.update_details(w.c, o.id, carrier_id=w.car.id, **d)
    w.s.rollback()
