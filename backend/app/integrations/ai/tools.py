"""Read-only business tools. Both engines (Claude and the built-in one) get every figure from here.
Amounts returned are in TND. Customer phone numbers and addresses are never included."""
from datetime import datetime, timedelta

from ... import analytics as A

D = lambda x: round(x / 1000, 3)  # noqa: E731
P = lambda x: round(x * 100, 1)  # noqa: E731


def _range(period: str | None, start=None, end=None):
    now = A.now_()
    if start:
        a = datetime.fromisoformat(start).replace(tzinfo=A.TZ)
        b = datetime.fromisoformat(end).replace(tzinfo=A.TZ) + timedelta(days=1) if end else now
        return a, b
    today = now.astimezone(A.TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return {"today": (today, now), "yesterday": (today - timedelta(days=1), today), "last_7_days": (today - timedelta(days=6), now), "last_30_days": (now - timedelta(days=30), now), "last_90_days": (now - timedelta(days=90), now),
            "this_month": (A.month_start(now), now), "last_month": A.month_range(-1), "all": (A.EPOCH, now)}[period or "this_month"]


def money_overview(db):
    mm = A.money_map(db["orders"].values())
    a, n = mm["amount"], mm["count"]
    stage = lambda k: dict(amount=D(a[k]), orders=n[k])  # noqa: E731
    return dict(cash_available=D(A.cash_balance(db)), held_by_couriers_total=D(a["delivered_unpaid"] + a["transfer_pending"]), stages=dict(to_ship=stage("to_ship"), with_courier_not_delivered=stage("with_courier"), delivered_waiting_for_payment=stage("delivered_unpaid"), transfer_announced_not_received=stage("transfer_pending"), received_all_time=stage("received")), in_return_not_expected=stage("returning"), note="Stage amounts are net of courier fees and mutually exclusive.")


def delivery_companies(db):
    return [dict(company=c["carrier"]["name"], owes_now=D(c["held"]), overdue=D(c["late_amount"]), overdue_orders=c["late"], payment_delay_agreed_days=c["carrier"]["payDays"], average_payment_days=round(c["avg_pay_days"], 1), with_courier_not_delivered=D(c["money"]["amount"]["with_courier"]), received_all_time=D(c["money"]["amount"]["received"]), average_delivery_days=round(c["avg_delivery_days"], 1), delivery_success_pct=P(c["delivery_rate"]), return_rate_pct=P(c["return_rate"])) for c in A.carrier_stats(db)]


def _o(db, o):
    return dict(number=o["number"], customer=o["customer"], city=o["city"], created=o["createdAt"][:10], delivery_status=o["status"], payment_status=o["finance"], company=db["carriers"][o["carrierId"]]["name"], cod=D(A.revenue_of(o)), still_owed=D(A.outstanding(o)), days_since_delivery=int(A.age_days(o["deliveredAt"], A.now_())) if o.get("deliveredAt") else None, items=[f"{i['qty']} x {A.variant_name(db, i['variantId'])}" for i in o["items"]])


def search_orders(db, status=None, payment=None, company=None, customer=None, city=None, product=None, unpaid_only=False, overdue_only=False, blocked_only=False, period=None, limit=15):
    late = {o["id"] for o, _, _ in A.late_payments(db)}
    r = _range(period or "all")
    res = []
    for o in db["orders"].values():
        if (status and o["status"] != status) or (payment and o["finance"] != payment) or (company and company.lower() not in db["carriers"][o["carrierId"]]["name"].lower()) or (customer and customer.lower() not in o["customer"].lower()) or (city and city.lower() not in o["city"].lower()):
            continue
        if (unpaid_only and not A.outstanding(o)) or (overdue_only and o["id"] not in late) or (blocked_only and not (o["status"] == "new" and not o["reserved"])) or not A.within(o["createdAt"], r):
            continue
        if product and not any(product.lower() in A.variant_name(db, i["variantId"]).lower() for i in o["items"]):
            continue
        res.append(o)
    res.sort(key=lambda o: o.get("deliveredAt") or o["createdAt"], reverse=not (unpaid_only or overdue_only))
    return dict(total_matching=len(res), total_cod=D(sum(map(A.revenue_of, res))), total_still_owed=D(sum(map(A.outstanding, res))), orders=[_o(db, o) for o in res[:max(1, min(int(limit), 40))]])


def order_details(db, number):
    o = next((o for o in db["orders"].values() if o["number"].lower().lstrip("#") == number.strip().lower().lstrip("#")), None)
    if not o:
        return dict(error=f"No order {number}")
    return {**_o(db, o), "net_due": D(A.net_due(o)), "received": D(o["received"]), "stock_reserved": o["reserved"], "history": [f"{h['date'][:16]} {h['kind']}: {h['value']}" for h in o["history"]]}


def profit_and_loss(db, period="this_month", start=None, end=None, compare_previous=False):
    r = _range(period, start, end)
    fmt = lambda p: {**{k: D(p[k]) for k in ("revenue", "collected", "cogs", "gross", "deliveryFees", "returnFees", "damaged", "gaps", "fixed", "variable", "totalExpenses", "net", "aov", "costPerOrder", "purchases")}, "delivered_orders": p["orders"], "return_rate_pct": P(p["returnRate"]), "net_margin_pct": P(p["netMargin"]), "expenses_by_category": {k: D(v) for k, v in p["byCategory"].items()}}  # noqa: E731
    out = dict(**{"from": r[0].date().isoformat(), "to": r[1].date().isoformat()}, result=fmt(A.pnl(db, r)), definitions="revenue is counted at delivery; collected is cash actually received; purchases affect cash only; net = gross - delivery - returns - damage - gaps - fixed - variable")
    if compare_previous:
        prev = (A.month_start(r[0], -1), min(A.month_start(r[0]), A.month_start(r[0], -1) + (r[1] - r[0]))) if period == "this_month" and not start else (r[0] - (r[1] - r[0]), r[0])
        out["previous"] = {"from": prev[0].date().isoformat(), "to": prev[1].date().isoformat(), **fmt(A.pnl(db, prev))}
    return out


def monthly_trend(db, months=6):
    out = []
    for i in range(-max(1, min(int(months), 24)) + 1, 1):
        r = A.month_range(i)
        p = A.pnl(db, r)
        out.append(dict(month=r[0].strftime("%B %Y"), revenue=D(p["revenue"]), cash_collected=D(p["collected"]), expenses=D(p["totalExpenses"]), net_profit=D(p["net"]), delivered=p["orders"], return_rate_pct=P(p["returnRate"])))
    return out


def product_performance(db, period="last_30_days", sort_by="revenue", limit=10):
    rows = A.product_stats(db, _range(period))
    if sort_by == "return_rate":
        rows = [x for x in rows if x["shipped"] >= 5]
    key = dict(revenue="revenue", profit="profit", units="sold", return_rate="return_rate", worst_profit="profit")[sort_by]
    rows.sort(key=lambda x: x[key], reverse=sort_by != "worst_profit")
    return [dict(product=x["name"], units_sold=x["sold"], revenue=D(x["revenue"]), profit=D(x["profit"]), returned_units=x["returned"], return_rate_pct=P(x["return_rate"])) for x in rows[: int(limit)]]


def inventory(db, search=None, state=None, limit=15):
    rows = A.stock_rows(db)
    q = [r for r in rows if (not search or all(w in f"{r['name']} {r['sku']}".lower() for w in search.lower().split())) and (not state or r["state"] == state)]
    return dict(totals=dict(main_units=sum(r["main"] for r in rows), reserved=sum(r["reserved"] for r in rows), available=sum(r["available"] for r in rows), return_stock_units=sum(r["returns"] for r in rows), damaged=sum(r["damaged"] for r in rows), main_value_at_cost=D(A.stock_value(db, "main")), return_value_at_cost=D(A.stock_value(db, "returns")), out_of_stock_variants=sum(r["state"] == "out" for r in rows), low_stock_variants=sum(r["state"] == "low" for r in rows)), matching=len(q), variants=[dict(variant=r["name"], main=r["main"], reserved=r["reserved"], available=r["available"], return_stock=r["returns"], state=r["state"]) for r in q[: int(limit)]])


def restock_recommendations(db, cover_days=21, limit=10):
    plan = A.restock_plan(db, int(cover_days))
    return dict(variants_to_restock=len(plan), total_budget=D(sum(v["suggest"] * v["cost"] for v in plan)), method=f"sales per day over 30 days x {cover_days} days - available - return stock", lines=[dict(variant=v["name"], available=v["available"], sales_per_day=round(v["speed"], 2), suggested_qty=v["suggest"], budget=D(v["suggest"] * v["cost"])) for v in plan[: int(limit)]])


def stock_shortages(db, period="last_90_days"):
    x = A.leakage(db, _range(period))
    return dict(orders_hit=x["count"], still_blocked=x["open"], blocked_value=D(x["open_value"]), recovered=D(x["recovered"]), lost=D(x["lost"]), recovery_rate_pct=P(x["recovery_rate"]), worst_variants=[dict(variant=v["name"], shortages=v["events"], missing_units=v["missing"], value=D(v["value"])) for v in x["by_variant"][:8]])


def forecast(db, month="this_month"):
    f = A.forecast(db, 1 if month == "next_month" else 0)
    sc = lambda s: {k: D(v) for k, v in s.items()}  # noqa: E731
    return dict(month=f["month"], realized_revenue=D(f["realized"]), conservative=sc(f["conservative"]), expected=sc(f["expected"]), optimistic=sc(f["optimistic"]), confidence=f["confidence"], average_past_error_pct=P(f["mape"]) if f["mape"] is not None else None, history_days=f["history_days"], remaining_days=f["remaining_days"], warning="Statistical estimate, not guaranteed. Promotions are not anticipated.")


def expenses(db, period="this_month", category=None):
    rows = [x for x in A.expense_occurrences(db, _range(period)) if not category or category.lower() in x["e"]["category"].lower()]
    by = {}
    for x in rows:
        by[x["e"]["category"]] = by.get(x["e"]["category"], 0) + x["amount"]
    return dict(total=D(sum(x["amount"] for x in rows)), by_category={k: D(v) for k, v in sorted(by.items(), key=lambda i: -i[1])}, largest=[dict(name=x["e"]["name"], date=x["date"].date().isoformat(), amount=D(x["amount"])) for x in sorted(rows, key=lambda x: -x["amount"])[:8]])


def activity(db, period="today"):
    r = _range(period)
    os = db["orders"].values()
    cnt = lambda f: sum(A.within(o.get(f), r) for o in os)  # noqa: E731
    p = A.pnl(db, r)
    return dict(orders_created=cnt("createdAt"), handed_to_courier=cnt("collectedAt"), delivered=p["orders"], returns_started=cnt("returnAt"), revenue=D(p["revenue"]), cash_collected=D(p["collected"]), net_profit=D(p["net"]), shortages=sum(A.within(s["date"], r) for s in db["shortages"].values()))


def attention_points(db):
    now = A.now_()
    late = A.late_payments(db)
    stuck = [o for o in db["orders"].values() if o["status"] in A.WITH_CARRIER and A.age_days(o["collectedAt"], now) > db["settings"]["transitAlertDays"]]
    ret = [o for o in db["orders"].values() if o["status"] == "return_at_agency"]
    lk = A.leakage(db)
    low = [r for r in A.stock_rows(db) if r["state"] != "ok"]
    return dict(overdue_payments=dict(orders=len(late), amount=D(sum(A.outstanding(o) for o, _, _ in late))), blocked_orders=dict(orders=lk["open"], value=D(lk["open_value"])), parcels_in_transit_too_long=len(stuck), returns_to_receive=len(ret), low_or_out_variants=len(low))


_period = {"type": "string", "enum": ["today", "yesterday", "last_7_days", "last_30_days", "last_90_days", "this_month", "last_month", "all"]}
_s, _i, _b = {"type": "string"}, {"type": "integer", "minimum": 1, "maximum": 100}, {"type": "boolean"}
STATUS = ["new", "confirmed", "preparing", "ready", "collected", "at_agency", "in_transit", "out_for_delivery", "delivered", "return_requested", "return_in_transit", "return_at_agency", "returned", "cancelled"]


def _t(fn, label, desc, required=(), **props):
    return dict(fn=fn, label=label, schema=dict(name=fn.__name__, description=desc, input_schema=dict(type="object", properties=props, required=list(required), additionalProperties=False)))


TOOLS = {t["schema"]["name"]: t for t in [
    _t(money_overview, "Money map", "Where the business's money is right now: cash available and the amount at every stage until it is received."),
    _t(delivery_companies, "Delivery companies", "For each delivery company: money owed, overdue amounts, payment delay, delivery delay, success and return rates."),
    _t(search_orders, "Orders", "Find and total orders by any combination of filters. Use for unpaid, overdue, blocked orders, or a customer, city or product.", status=dict(type="string", enum=STATUS), payment=dict(type="string", enum=["expected", "held", "transfer_pending", "partial", "received", "reconciled", "adjusted"]), company=_s, customer=_s, city=_s, product=_s, unpaid_only=_b, overdue_only=_b, blocked_only=_b, period=_period, limit=_i),
    _t(order_details, "Order", "Everything about one order, including its full history.", ["number"], number=_s),
    _t(profit_and_loss, "Profit and loss", "Revenue, cash collected, every cost line, gross and net profit for a period. Set compare_previous to explain a change. Use start/end (YYYY-MM-DD) for a custom period.", period=_period, start=_s, end=_s, compare_previous=_b),
    _t(monthly_trend, "Monthly trend", "Month by month revenue, cash, expenses, profit, deliveries and return rate.", months=_i),
    _t(product_performance, "Products", "Product ranking by revenue, profit, units or return rate.", period=_period, sort_by=dict(type="string", enum=["revenue", "profit", "units", "return_rate", "worst_profit"]), limit=_i),
    _t(inventory, "Inventory", "Stock totals and variants; search by product, color, size or SKU words; state: ok, low or out.", search=_s, state=dict(type="string", enum=["ok", "low", "out"]), limit=_i),
    _t(restock_recommendations, "Restock plan", "What to reorder and how much, from actual sales speed.", cover_days=_i, limit=_i),
    _t(stock_shortages, "Stock shortages", "Orders hit by missing stock, sales lost and recovered, worst variants.", period=_period),
    _t(forecast, "Forecast", "End-of-month revenue, expense and profit scenarios with measured reliability.", month=dict(type="string", enum=["this_month", "next_month"])),
    _t(expenses, "Expenses", "Expenses by category and the largest ones.", period=_period, category=_s),
    _t(activity, "Activity", "Operational summary of a period: orders, deliveries, returns, revenue, cash.", period=_period),
    _t(attention_points, "Alerts", "Everything that needs attention now."),
]}


def call(db, name: str, args: dict):
    t = TOOLS.get(name)
    if not t:
        raise ValueError(f"Unknown tool {name}")
    props = t["schema"]["input_schema"]["properties"]
    for k, v in args.items():
        if k not in props:
            raise ValueError(f"Unknown argument {k}")
        sp = props[k]
        kind = {"string": str, "integer": int, "boolean": bool}[sp["type"]]
        if not isinstance(v, kind) or (kind is int and (isinstance(v, bool) or not 1 <= v <= 100)) or ("enum" in sp and v not in sp["enum"]):
            raise ValueError(f"Invalid value for {k}")
    missing = [k for k in t["schema"]["input_schema"]["required"] if k not in args]
    if missing:
        raise ValueError(f"Missing argument {missing[0]}")
    return t["fn"](db, **args)
