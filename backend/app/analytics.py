"""Business calculations over the read model (dict produced by serialize.snapshot).

These are the same definitions as frontend/src/domain/analytics.ts; tests/test_parity.py checks both
implementations return identical figures. Used by the API, the forecasts and the AI assistant.
"""
import calendar
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .config import settings
from .services.core import PRE_SHIP, RETURNING, WITH_CARRIER

TZ = ZoneInfo(settings().timezone)
BUCKETS = ["to_ship", "with_courier", "delivered_unpaid", "transfer_pending", "received", "gap_accepted", "returning"]
EPOCH = datetime(2000, 1, 1, tzinfo=timezone.utc)


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def now_():
    return datetime.now(timezone.utc)


def month_start(d, off=0):
    d = d.astimezone(TZ)
    k = d.year * 12 + d.month - 1 + off
    return datetime(k // 12, k % 12 + 1, 1, tzinfo=TZ)


def month_range(off=0, now=None):
    now = now or now_()
    return month_start(now, off), month_start(now, off + 1)


def within(s, r):
    return bool(s) and r[0] <= ts(s) < r[1]


def age_days(s, now):
    return (now - ts(s)).total_seconds() / 86400


def items_total(o):
    return sum(i["price"] * i["qty"] for i in o["items"])


def revenue_of(o):
    return items_total(o) + o["shippingCharged"] + o.get("adjustment", 0)


def cogs_of(o):
    return sum(i["cost"] * i["qty"] for i in o["items"])


def net_due(o):
    return revenue_of(o) - o["carrierFee"]


def outstanding(o):
    return max(0, net_due(o) - o["received"] - o.get("gapAccepted", 0)) if o["status"] == "delivered" else 0


def variant_name(db, vid):
    v = db["variants"].get(vid)
    return f"{db['products'][v['productId']]['name']} — {v['color']} / {v['size']}" if v else "?"


def buckets_of(o):
    n, st = net_due(o), o["status"]
    if st in PRE_SHIP:
        return [("to_ship", n)]
    if st in WITH_CARRIER:
        return [("with_courier", n)]
    if st in RETURNING:
        return [("returning", n)]
    if st != "delivered":
        return []
    out = []
    if o["received"]:
        out.append(("received", o["received"]))
    if o.get("gapAccepted"):
        out.append(("gap_accepted", o["gapAccepted"]))
    if outstanding(o):
        out.append(("transfer_pending" if o["finance"] == "transfer_pending" else "delivered_unpaid", outstanding(o)))
    return out


def money_map(orders):
    amount, count = dict.fromkeys(BUCKETS, 0), dict.fromkeys(BUCKETS, 0)
    for o in orders:
        for b, a in buckets_of(o):
            amount[b] += a
            count[b] += 1
    return dict(amount=amount, count=count)


def carrier_stats(db, now=None):
    now, out = now or now_(), []
    for c in db["carriers"].values():
        if c.get("placeholder"):
            continue
        os = [o for o in db["orders"].values() if o["carrierId"] == c["id"]]
        mm = money_map(os)
        shipped = [o for o in os if o.get("collectedAt")]
        deliv = [o for o in shipped if o["status"] == "delivered"]
        ret = [o for o in shipped if o["status"] in RETURNING or o["status"] == "returned"]
        late = [o for o in os if outstanding(o) > 0 and age_days(o["deliveredAt"], now) > c["payDays"]]
        paid = [o for o in deliv if o.get("paidAt")]
        avg = lambda a: sum(a) / len(a) if a else 0  # noqa: E731
        done = len(deliv) + len(ret)
        out.append(dict(carrier=c, money=mm, held=mm["amount"]["delivered_unpaid"] + mm["amount"]["transfer_pending"], shipped=len(shipped), delivered=len(deliv), returned=len(ret), delivery_rate=len(deliv) / done if done else 0, return_rate=len(ret) / done if done else 0, avg_delivery_days=avg([(ts(o["deliveredAt"]) - ts(o["collectedAt"])).total_seconds() / 86400 for o in deliv]), avg_pay_days=avg([(ts(o["paidAt"]) - ts(o["deliveredAt"])).total_seconds() / 86400 for o in paid]), late=len(late), late_amount=sum(map(outstanding, late))))
    return out


def expense_occurrences(db, r):
    out = []
    for e in db["expenses"].values():
        d0 = ts(e["date"]).astimezone(TZ)
        end = ts(e["endDate"]) if e.get("endDate") else None
        for k in range(600):
            if e["recurrence"] == "weekly":
                d = d0 + timedelta(days=7 * k)
            elif e["recurrence"] in ("monthly", "yearly"):
                n = d0.year * 12 + d0.month - 1 + k * (12 if e["recurrence"] == "yearly" else 1)
                y, mo = n // 12, n % 12 + 1
                d = d0.replace(year=y, month=mo, day=min(d0.day, calendar.monthrange(y, mo)[1]), second=0, microsecond=0)
            else:
                d = d0
            if d >= r[1] or (end and d > end):
                break
            if d >= r[0]:
                out.append(dict(e=e, date=d, amount=e["amount"]))
            if e["recurrence"] == "none":
                break
    return out


def ledger(db, now=None):
    now, out = now or now_(), []
    for t in db["transfers"].values():
        if t.get("receivedAt"):
            out.append(dict(date=ts(t["receivedAt"]), type="transfer", amount=sum(x["received"] for x in t["lines"])))
    for x in expense_occurrences(db, (EPOCH, now)):
        out.append(dict(date=x["date"], type="expense", amount=-x["amount"]))
    for o in db["orders"].values():
        if o.get("returnFee") and o.get("returnAt"):
            out.append(dict(date=ts(o["returnAt"]), type="return_fee", amount=-o["returnFee"]))
        if o.get("refund"):
            out.append(dict(date=ts(o["refund"]["date"]), type="refund", amount=-o["refund"]["amount"]))
    return out


def cash_balance(db, now=None):
    return db["settings"]["openingCash"] + sum(x["amount"] for x in ledger(db, now))


def pnl(db, r, now=None):
    now = now or now_()
    os = list(db["orders"].values())
    deliv = [o for o in os if o["status"] == "delivered" and within(o.get("deliveredAt"), r)]
    revenue, cogs, fees = sum(map(revenue_of, deliv)), sum(map(cogs_of, deliv)), sum(o["carrierFee"] for o in deliv)
    ret = [o for o in os if within(o.get("returnAt"), r)]
    return_fees = sum(o.get("returnFee", 0) for o in ret)
    cost = lambda vid: db["variants"][vid].get("cost", db["products"][db["variants"][vid]["productId"]]["cost"])  # noqa: E731
    damaged = sum(x["qty"] * cost(x["variantId"]) for x in db["movements"] if x["to"] == "damaged" and within(x["date"], r))
    gaps = sum(o.get("gapAccepted", 0) for o in deliv)
    by, fixed, variable, purchases = defaultdict(int), 0, 0, 0
    for x in expense_occurrences(db, (r[0], min(r[1], now))):
        if x["e"]["category"] == "Stock purchase":
            purchases += x["amount"]
            continue
        by[x["e"]["category"]] += x["amount"]
        if x["e"]["kind"] == "fixed":
            fixed += x["amount"]
        else:
            variable += x["amount"]
    collected = sum(x["amount"] for x in ledger(db, now) if x["type"] in ("transfer", "refund") and r[0] <= x["date"] < r[1])
    total = cogs + fees + return_fees + damaged + gaps + fixed + variable
    n = len(deliv)
    return dict(revenue=revenue, collected=collected, cogs=cogs, gross=revenue - cogs, deliveryFees=fees, returnFees=return_fees, damaged=damaged, gaps=gaps, fixed=fixed, variable=variable, byCategory=dict(by), purchases=purchases, totalExpenses=total, net=revenue - total, orders=n, aov=revenue / n if n else 0, costPerOrder=total / n if n else 0, returnRate=len(ret) / (n + len(ret)) if n + len(ret) else 0, netMargin=(revenue - total) / revenue if revenue else 0)


def product_stats(db, r):
    st = {}
    for o in db["orders"].values():
        is_ret = o["status"] in RETURNING or o["status"] == "returned"
        ref = o.get("deliveredAt") if o["status"] == "delivered" else (o.get("returnAt") or o.get("collectedAt")) if is_ret else None
        if not within(ref, r):
            continue
        tot = items_total(o) or 1
        for i in o["items"]:
            pid = db["variants"][i["variantId"]]["productId"]
            x = st.setdefault(pid, dict(name=db["products"][pid]["name"], sold=0, revenue=0, profit=0.0, returned=0, shipped=0))
            x["shipped"] += i["qty"]
            if is_ret:
                x["returned"] += i["qty"]
                continue
            g = i["price"] * i["qty"]
            x["sold"] += i["qty"]
            x["revenue"] += g
            x["profit"] += g - i["cost"] * i["qty"] + (o["shippingCharged"] + o.get("adjustment", 0) - o["carrierFee"]) * g / tot
    for x in st.values():
        x["return_rate"] = x["returned"] / x["shipped"] if x["shipped"] else 0
    return sorted(st.values(), key=lambda x: -x["revenue"])


def stock_rows(db):
    out = []
    for v in db["variants"].values():
        p = db["products"][v["productId"]]
        if v["archived"] or p["archived"]:
            continue
        s = db["stock"][v["id"]]
        a = s["main"] - s["reserved"]
        out.append(dict(id=v["id"], name=variant_name(db, v["id"]), product=p["name"], sku=v["sku"], **s, available=a, min=v["minStock"], cost=v.get("cost", p["cost"]), price=v.get("price", p["price"]), state="out" if a <= 0 else "low" if a <= v["minStock"] else "ok"))
    return out


def stock_value(db, loc):
    return sum(db["stock"][v["id"]][loc] * v.get("cost", db["products"][v["productId"]]["cost"]) for v in db["variants"].values())


def restock_plan(db, cover=21, now=None):
    now = now or now_()
    d = defaultdict(int)
    for o in db["orders"].values():
        if age_days(o["createdAt"], now) <= 30:
            for i in o["items"]:
                d[i["variantId"]] += i["qty"]
    for s in db["shortages"].values():
        if age_days(s["date"], now) <= 30 and s["resolution"] not in ("open", "restocked"):
            ids = {i["variantId"] for i in db["orders"][s["orderId"]]["items"]}
            for x in s["lines"]:
                if x["variantId"] not in ids:
                    d[x["variantId"]] += x["missing"]
    out = []
    for v in stock_rows(db):
        sp = d[v["id"]] / 30
        q = max(0, math.ceil(sp * cover - v["available"] - v["returns"]))
        if q:
            out.append({**v, "speed": sp, "suggest": q})
    return sorted(out, key=lambda v: -v["suggest"] * v["price"])


def leakage(db, r=None):
    ls = [s for s in db["shortages"].values() if r is None or within(s["date"], r)]
    op = [s for s in ls if s["resolution"] == "open"]
    cl = [s for s in ls if s["resolution"] != "open"]
    by = {}
    for s in ls:
        for x in s["lines"]:
            k = by.setdefault(x["variantId"], dict(name=variant_name(db, x["variantId"]), events=0, missing=0, value=0))
            k["events"] += 1
            k["missing"] += x["missing"]
            k["value"] += x["missing"] * x["price"]
    rec, lost = sum(max(0, s["orderValue"] - s["lostValue"]) for s in cl), sum(s["lostValue"] for s in cl)
    return dict(count=len(ls), open=len(op), open_value=sum(s["orderValue"] for s in op), recovered=rec, lost=lost, recovery_rate=rec / (rec + lost) if rec + lost else 0, by_variant=sorted(by.values(), key=lambda x: -x["value"]), open_orders=[s["orderId"] for s in op])


def late_payments(db, now=None):
    now = now or now_()
    rows = [(o, int(age_days(o["deliveredAt"], now)), db["carriers"][o["carrierId"]]["payDays"]) for o in db["orders"].values() if outstanding(o) > 0]
    return sorted([x for x in rows if x[1] > x[2]], key=lambda x: -x[1])


# ── forecasting (see docs/TECHNICAL.md §Forecasting) ─────
def _mean(a):
    return sum(a) / len(a) if a else 0


def daily_revenue(db):
    d = defaultdict(int)
    for o in db["orders"].values():
        if o["status"] == "delivered" and o.get("deliveredAt"):
            d[ts(o["deliveredAt"]).astimezone(TZ).date()] += revenue_of(o)
    return d


def forecast_model(daily, today):
    avail = (today - min(daily)).days if daily else 0
    avail = max(0, avail)
    n = min(28, avail)
    series = lambda k: [(today - timedelta(days=k - i), daily.get(today - timedelta(days=k - i), 0)) for i in range(k)]  # noqa: E731
    s = [v for _, v in series(n)]
    ma7, my = _mean(s[-7:]), _mean(s)
    wma = sum(v * (i + 1) for i, v in enumerate(s)) / (len(s) * (len(s) + 1) / 2) if s else 0
    mx = (len(s) - 1) / 2
    den = sum((i - mx) ** 2 for i in range(len(s)))
    slope = sum((i - mx) * (v - my) for i, v in enumerate(s)) / den if den else 0
    seasonal = avail >= 56
    hist = series(min(avail, 84))
    g = _mean([v for _, v in hist]) or 1
    idx = [_mean([v for d, v in hist if d.weekday() == k]) / g if seasonal else 1 for k in range(7)]

    def at(d):
        h = (d - today).days + 1
        trend = max(0, my + slope * (len(s) - 1 - mx + min(h, 14)))
        return max(0, (0.45 * ma7 + 0.3 * wma + 0.25 * trend) * idx[d.weekday()])

    sigma = math.sqrt(_mean([(v - my * idx[(today - timedelta(days=len(s) - i)).weekday()]) ** 2 for i, v in enumerate(s)]))
    return dict(at=at, sigma=sigma, ma7=ma7, wma=wma, slope=slope, seasonal=seasonal, history=avail)


def _days(a, b):
    while a < b:
        yield a
        a += timedelta(days=1)


def backtest(daily, now):
    out = []
    for off in (-3, -2, -1):
        a, b = (x.date() for x in (month_start(now, off), month_start(now, off + 1)))
        for day in (10, 15, 20, 25):
            cut = a.replace(day=day)
            past = {k: v for k, v in daily.items() if k < cut}
            mo = forecast_model(past, cut)
            if mo["history"] < 14:
                continue
            real = sum(daily.get(d, 0) for d in _days(a, b))
            pred = sum(daily.get(d, 0) if d < cut else mo["at"](d) for d in _days(a, b))
            if real:
                out.append(abs(pred - real) / real)
    return out


def forecast(db, off=0, now=None):
    now = now or now_()
    daily, today = daily_revenue(db), now.astimezone(TZ).date()
    a, b = month_start(now, off), month_start(now, off + 1)
    mo = forecast_model(daily, today)
    exp, k = 0, 0
    for d in _days(a.date(), b.date()):
        if d < today:
            exp += daily.get(d, 0)
        else:
            exp += max(daily.get(d, 0) if d == today else 0, mo["at"](d))
            k += 1
    act = pnl(db, (a, b), now) if off == 0 else None
    realized = act["revenue"] if act else 0
    band = 1.28 * mo["sigma"] * math.sqrt(k)
    w = pnl(db, (now - timedelta(days=60), now), now)
    ratio = (w["cogs"] + w["deliveryFees"] + w["returnFees"] + w["damaged"] + w["variable"]) / w["revenue"] if w["revenue"] else 0
    fixed = sum(x["amount"] for x in expense_occurrences(db, (a, b)) if x["e"]["kind"] == "fixed")
    act_var = sum(act[x] for x in ("cogs", "deliveryFees", "returnFees", "damaged", "gaps", "variable")) if act else 0

    def sc(rev):
        e = fixed + act_var + max(0, rev - realized) * ratio
        return dict(revenue=rev, expenses=e, profit=rev - e)

    bt = backtest(daily, now)
    mape = _mean(bt)
    return dict(month=a.strftime("%B %Y"), realized=realized, conservative=sc(max(realized, exp - band)), expected=sc(max(realized, exp)), optimistic=sc(max(realized, exp + band)), mape=mape if bt else None, confidence="Not enough data" if not bt else "High" if mape < 0.1 else "Medium" if mape < 0.2 else "Low", backtests=len(bt), history_days=mo["history"], remaining_days=k)
