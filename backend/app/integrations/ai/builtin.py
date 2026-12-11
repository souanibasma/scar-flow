"""Built-in conversational engine used when no AI key is configured. Deterministic: recognizes the topic, period,
company and follow-ups, reads the same tools as Claude, and writes the answer from those figures only.
It is not a language model and says so when it does not understand."""
import re

from .base import AiEngine
from .tools import TOOLS, call

PERIODS = [(r"\btoday\b|this morning", "today"), (r"yesterday", "yesterday"), (r"last month|previous month", "last_month"), (r"(this|last|past) week|7 days", "last_7_days"), (r"30 days", "last_30_days"), (r"90 days|quarter|3 months|three months", "last_90_days"), (r"this month|month", "this_month"), (r"all time|ever|since the beginning", "all")]
LABEL = dict(today="today", yesterday="yesterday", last_month="last month", last_7_days="over the last 7 days", last_30_days="over the last 30 days", last_90_days="over the last 90 days", this_month="this month", all="since the beginning")
TOPICS = [
    ("order", r"\b[a-z]{2,4}-\d{3,}|#\d{3,}"), ("forecast", r"forecast|predict|expect to|end of (the )?month|will i (make|earn)|next month|going to (make|earn)"),
    ("why", r"\bwhy\b|what (caused|happened to)|profit.*(drop|decreas|chang|fall|lower|down)|(drop|decreas|fall).*profit"),
    ("unpaid", r"unpaid|not (yet )?paid|overdue|late payment|waiting for payment|delivered but"), ("companies", r"compan|courier|carrier|who owes|owes? me|deliver(y|ies) (perform|compar)"),
    ("restock", r"restock|reorder|should i (buy|order)|replenish|run(ning)? out"), ("shortage", r"shortage|out of stock|blocked|missing stock|lost sales|leak"),
    ("returns", r"\breturn"), ("expenses", r"expens|spend|spent|cost me|advertis|rent|salar"), ("profit", r"profit|margin|revenue|turnover|sales\b|earn|\bmake\b"),
    ("best", r"best|top|popular|worst|product"), ("stock", r"stock|inventory|how many .* (left|have)|units"), ("attention", r"attention|alert|problem|urgent|priorit|focus|should i do|advice|recommend|improve"),
    ("summary", r"summar|overview|how.*(business|doing|going)|report|recap"), ("money", r"money|cash|balance|funds|where"), ("orders", r"order|customer|parcel"),
]
FOLLOW = r"^(and|what about|how about|same|also|ok and|then|which( ones?)?|show|list|details?|more|why|really|compare|for)\b"
HELLO = r"^(hi|hello|hey|salam|good (morning|evening|afternoon)|thanks?|thank you|bonjour)\b"


def dt(x):
    return f"{x:,.0f} DT".replace(",", " ")


def table(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "|".join(["---"] + ["---:"] * (len(head) - 1)) + "|", *("| " + " | ".join(str(c).replace("|", "/") for c in r) + " |" for r in rows)])


class BuiltinEngine(AiEngine):
    name = "builtin"

    def reply(self, db, history, question, context):
        q = question.lower().strip()
        used = []

        def get(name, **a):
            if TOOLS[name]["label"] not in used:
                used.append(TOOLS[name]["label"])
            return call(db, name, a)

        period = next((p for rx, p in PERIODS if re.search(rx, q)), None)
        company = next((c["name"] for c in db["carriers"].values() if c["name"].lower() in q), None)
        topic = next((t for t, rx in TOPICS if re.search(rx, q)), None)
        follow = bool(re.search(FOLLOW, q)) or len(q.split()) <= 4
        ctx = dict(context)
        if re.match(HELLO, q) and not topic:
            text = "Hello! Ask me anything about your money, orders, stock, products, profit or forecasts. For example: *where is my money right now?*" if not q.startswith("thank") else "You're welcome. Anything else you'd like to check?"
            yield {"type": "text", "text": text}
            yield {"type": "done", "text": text, "payload": None, "sources": [], "context": ctx}
            return
        if q in ("which ones?", "which ones", "which", "show them", "list them", "details") and ctx.get("topic"):
            topic = {"companies": "unpaid", "money": "unpaid", "attention": "unpaid", "shortage": "blocked", "unpaid": "unpaid", "summary": "orders"}.get(ctx["topic"], ctx["topic"])
        elif topic in (None, "why", "orders", "best") and follow and ctx.get("topic") and (topic is None or (topic == "why" and ctx["topic"] in ("profit", "why"))):
            topic = ctx["topic"] if topic is None else "why"
        company = company or (ctx.get("company") if follow and re.search(r"\b(it|they|them|their|that (company|one))\b", q) else None)
        if topic is None and company:
            topic = "companies"
        if topic is None:
            text = "I didn't understand that question, and I'd rather not invent an answer.\n\nI can talk about **money and cash**, **delivery companies**, **unpaid or blocked orders**, **stock and restocking**, **products and returns**, **profit and expenses**, and **forecasts**. Try rephrasing it around one of those.\n\n*The full conversational AI becomes available once an AI key is added.*"
            yield {"type": "text", "text": text}
            yield {"type": "done", "text": text, "payload": None, "sources": [], "context": ctx}
            return
        text = getattr(self, "_" + topic)(get, q, period, company, db)
        ctx.update(topic=topic, company=company or ctx.get("company"))
        for label in used:
            yield {"type": "tool", "label": label}
        for part in re.findall(r"\S+\s*", text):
            yield {"type": "text", "text": part}
        yield {"type": "done", "text": text, "payload": None, "sources": used, "context": ctx}

    def _money(self, get, q, period, company, db):
        if company:
            return self._companies(get, q, period, company, db)
        m, s = get("money_overview"), None
        s = m["stages"]
        rows = [("**Cash you can use now**", dt(m["cash_available"]), ""), ("Delivered, courier holds the cash", dt(s["delivered_waiting_for_payment"]["amount"]), s["delivered_waiting_for_payment"]["orders"]), ("Transfer announced, not arrived", dt(s["transfer_announced_not_received"]["amount"]), s["transfer_announced_not_received"]["orders"]), ("Parcels on the way to customers", dt(s["with_courier_not_delivered"]["amount"]), s["with_courier_not_delivered"]["orders"]), ("Orders not shipped yet", dt(s["to_ship"]["amount"]), s["to_ship"]["orders"])]
        c = sorted(get("delivery_companies"), key=lambda x: -x["overdue"])
        tip = f"\n\n**What I'd do first:** contact **{c[0]['company']}**. {dt(c[0]['overdue'])} on {c[0]['overdue_orders']} order(s) is past its agreed {c[0]['payment_delay_agreed_days']}-day delay." if c and c[0]["overdue"] else ""
        return f"You have **{dt(m['cash_available'])}** available. On top of that, delivery companies hold **{dt(m['held_by_couriers_total'])}** that customers have already paid.\n\n" + table(["Where", "Amount", "Orders"], rows) + "\n\nOnly the first two groups after your cash are certain sales. Parcels still on the way can come back as returns." + tip

    def _companies(self, get, q, period, company, db):
        c = sorted(get("delivery_companies"), key=lambda x: -x["owes_now"])
        if not c:
            return "No delivery company is set up yet. You can add one in **Settings → Delivery companies**."
        if company:
            x = next(k for k in c if k["company"] == company)
            return f"**{company}** currently owes you **{dt(x['owes_now'])}**, of which **{dt(x['overdue'])}** is overdue ({x['overdue_orders']} orders).\n\nIt pays on average {x['average_payment_days']} days after delivery (agreed: {x['payment_delay_agreed_days']}), delivers in {x['average_delivery_days']} days, and succeeds on {x['delivery_success_pct']}% of parcels. Another {dt(x['with_courier_not_delivered'])} is in parcels it has not delivered yet."
        a = c[0]
        best = max(c, key=lambda x: x["delivery_success_pct"])
        lead = f"**{a['company']}** owes you the most: **{dt(a['owes_now'])}**" + (f", including {dt(a['overdue'])} overdue." if a["overdue"] else ", none of it overdue.") if a["owes_now"] else "No delivery company owes you money right now."
        return lead + "\n\n" + table(["Company", "Owes now", "Overdue", "Pays in (days)", "Delivers in (days)", "Success"], [(x["company"], dt(x["owes_now"]), dt(x["overdue"]), x["average_payment_days"], x["average_delivery_days"], f"{x['delivery_success_pct']}%") for x in c]) + (f"\n\n{best['company']} has the best delivery success rate, at {best['delivery_success_pct']}%." if len(c) > 1 else "")

    def _unpaid(self, get, q, period, company, db):
        over = bool(re.search(r"overdue|late", q))
        r = get("search_orders", unpaid_only=True, **({"overdue_only": True} if over else {}), **({"company": company} if company else {}), limit=12)
        if not r["total_matching"]:
            return "Good news: no delivered order is " + ("overdue." if over else "waiting for payment.")
        return f"**{r['total_matching']} delivered orders** are {'overdue' if over else 'not fully paid yet'}" + (f" at {company}" if company else "") + f", for **{dt(r['total_still_owed'])}**. The oldest first:\n\n" + table(["Order", "Company", "Days since delivery", "Still owed"], [(o["number"], o["company"], o["days_since_delivery"], dt(o["still_owed"])) for o in r["orders"]]) + "\n\nYou can record a payment in **Financial tracking → Transfers**."

    def _blocked(self, get, q, period, company, db):
        r = get("search_orders", blocked_only=True, limit=12)
        return "No order is blocked by missing stock." if not r["total_matching"] else f"{r['total_matching']} orders are waiting for stock:\n\n" + table(["Order", "Customer", "Items", "Value"], [(o["number"], o["customer"], "; ".join(o["items"]), dt(o["cod"])) for o in r["orders"]])

    def _orders(self, get, q, period, company, db):
        r = get("search_orders", **({"period": period} if period else {}), **({"company": company} if company else {}), limit=10)
        return f"I found **{r['total_matching']} orders** {LABEL[period or 'all']}, worth {dt(r['total_cod'])} in total. Most recent:\n\n" + table(["Order", "Customer", "Delivery", "Payment", "COD"], [(o["number"], o["customer"], o["delivery_status"].replace("_", " "), o["payment_status"].replace("_", " "), dt(o["cod"])) for o in r["orders"]])

    def _order(self, get, q, period, company, db):
        n = re.search(r"[a-z]{2,4}-\d{3,}|#\d{3,}", q).group(0)
        o = get("order_details", number=n)
        if "error" in o:
            return f"I can't find order **{n.upper()}**. Check the number on the Orders page."
        return f"**{o['number']}** for {o['customer']} ({o['city']}) is **{o['delivery_status'].replace('_', ' ')}**, payment **{o['payment_status'].replace('_', ' ')}**.\n\n" + "\n".join(f"- {i}" for i in o["items"]) + f"\n\nThe customer pays {dt(o['cod'])}; {dt(o['net_due'])} is due to SCAR after the {o['company']} fee. Received so far: {dt(o['received'])}. Still owed: **{dt(o['still_owed'])}**."

    def _profit(self, get, q, period, company, db):
        r = get("profit_and_loss", period=period or "this_month", compare_previous=(period or "this_month") == "this_month")
        p = r["result"]
        t = f"{LABEL[period or 'this_month'].capitalize()}, you {'made' if p['net'] >= 0 else 'lost'} **{dt(abs(p['net']))}** net on {dt(p['revenue'])} of delivered sales ({p['delivered_orders']} orders, {p['net_margin_pct']}% net margin).\n\n" + table(["Line", "Amount"], [("Revenue (delivered)", dt(p["revenue"])), ("Cost of items sold", "− " + dt(p["cogs"])), ("**Gross profit**", f"**{dt(p['gross'])}**"), ("Delivery and returns", "− " + dt(p["deliveryFees"] + p["returnFees"])), ("Damaged items and accepted gaps", "− " + dt(p["damaged"] + p["gaps"])), ("Fixed expenses", "− " + dt(p["fixed"])), ("Variable expenses", "− " + dt(p["variable"])), ("**Net profit**", f"**{dt(p['net'])}**")]) + f"\n\nCash actually received in that period: {dt(p['collected'])}. It differs from revenue because couriers pay later."
        if "previous" in r:
            d = p["net"] - r["previous"]["net"]
            t += f"\n\nThat is {dt(abs(d))} {'more' if d >= 0 else 'less'} than at the same point last month. Ask me *why* for the breakdown."
        return t

    def _why(self, get, q, period, company, db):
        r = get("profit_and_loss", period="this_month", compare_previous=True)
        a, b = r["result"], r["previous"]
        eff = [("Sales", a["revenue"] - b["revenue"]), ("Cost of items sold", b["cogs"] - a["cogs"]), ("Delivery fees", b["deliveryFees"] - a["deliveryFees"]), ("Returns and damage", b["returnFees"] + b["damaged"] - a["returnFees"] - a["damaged"]), ("Accepted payment gaps", b["gaps"] - a["gaps"]), ("Fixed expenses", b["fixed"] - a["fixed"]), ("Advertising and other variable", b["variable"] - a["variable"])]
        d, w = a["net"] - b["net"], min(eff, key=lambda x: x[1])
        return f"Net profit is **{dt(abs(d))} {'higher' if d >= 0 else 'lower'}** than at the same point last month ({dt(a['net'])} against {dt(b['net'])}). Here is what moved it:\n\n" + table(["Cause", "Effect on profit"], [(k, f"{'+' if v >= 0 else '−'} {dt(abs(v))}") for k, v in sorted(eff, key=lambda x: x[1])]) + (f"\n\nThe biggest negative factor is **{w[0].lower()}** ({dt(abs(w[1]))}). " if w[1] < 0 else "\n\nNothing weighed negatively. ") + f"The return rate went from {b['return_rate_pct']}% to {a['return_rate_pct']}%."

    def _expenses(self, get, q, period, company, db):
        cat = next((c for k, c in (("advertis", "Advertising"), ("rent", "Rent"), ("salar", "Salaries"), ("packag", "Packaging")) if re.search(rf"\b{k}", q)), None)
        e = get("expenses", period=period or "this_month", **({"category": cat} if cat else {}))
        return f"You spent **{dt(e['total'])}**" + (f" on {cat.lower()}" if cat else "") + f" {LABEL[period or 'this_month']}.\n\n" + table(["Category", "Amount"], [(k, dt(v)) for k, v in e["by_category"].items()] or [("None", "0 DT")]) + ("" if cat else "\n\nStock purchases reduce your cash, but they count in profit only when the items are sold.")

    def _restock(self, get, q, period, company, db):
        r = get("restock_recommendations")
        if not r["lines"]:
            return "Nothing to restock: every variant covers 21 days of sales at the current pace."
        return f"**{r['variants_to_restock']} variants** won't last 21 days at the current pace. Covering all of them would cost about **{dt(r['total_budget'])}**. Start with these:\n\n" + table(["Variant", "Available", "Sales/day", "Order", "Budget"], [(x["variant"], x["available"], x["sales_per_day"], x["suggested_qty"], dt(x["budget"])) for x in r["lines"]]) + "\n\nThey are ranked by the sales they protect. Skip anything you plan to discontinue."

    def _shortage(self, get, q, period, company, db):
        x = get("stock_shortages", period=period or "last_90_days")
        return f"{LABEL[period or 'last_90_days'].capitalize()}, **{x['orders_hit']} orders** were hit by missing stock and {x['still_blocked']} are still blocked ({dt(x['blocked_value'])}). You recovered {dt(x['recovered'])} and lost **{dt(x['lost'])}** in sales.\n\n" + table(["Variant", "Shortages", "Units missing", "Sales at risk"], [(v["variant"], v["shortages"], v["missing_units"], dt(v["value"])) for v in x["worst_variants"]]) + "\n\nYou can unblock orders in **Loss prevention**."

    def _returns(self, get, q, period, company, db):
        p = get("product_performance", period=period or "last_90_days", sort_by="return_rate", limit=8)
        c = get("delivery_companies")
        t = f"Products with the highest return rate {LABEL[period or 'last_90_days']} (at least 5 units finished):\n\n" + table(["Product", "Return rate", "Returned", "Sold"], [(x["product"], f"{x['return_rate_pct']}%", x["returned_units"], x["units_sold"]) for x in p])
        if len(c) > 1:
            w = max(c, key=lambda k: k["return_rate_pct"])
            t += f"\n\nThe delivery company matters too: **{w['company']}** has the highest return rate, {w['return_rate_pct']}%."
        return t

    def _best(self, get, q, period, company, db):
        by = "worst_profit" if "worst" in q else "profit" if re.search("profit|margin", q) else "units" if "unit" in q else "revenue"
        p = get("product_performance", period=period or "last_30_days", sort_by=by, limit=8)
        if not p:
            return "No product was delivered in that period."
        return f"{'Least profitable' if by == 'worst_profit' else 'Best'} products {LABEL[period or 'last_30_days']}: **{p[0]['product']}** comes first.\n\n" + table(["Product", "Units", "Revenue", "Profit", "Returns"], [(x["product"], x["units_sold"], dt(x["revenue"]), dt(x["profit"]), f"{x['return_rate_pct']}%") for x in p])

    def _stock(self, get, q, period, company, db):
        words = {w.lower() for p in db["products"].values() for w in re.findall(r"[a-zA-Z]{4,}", p["name"])} - {"shirt", "stock"}
        hit = " ".join(w for w in re.findall(r"[a-z]{4,}", q) if w in words)
        i = get("inventory", **({"search": hit} if hit else {"state": "out"} if "out" in q else {"state": "low"}), limit=12)
        t = i["totals"]
        head = f"You have **{t['main_units']} units** in Main Stock ({dt(t['main_value_at_cost'])} at cost): {t['reserved']} reserved for orders, **{t['available']} available to sell**. {t['return_stock_units']} more are in Return Stock, still at the couriers.\n\n"
        rows = [(v["variant"], v["main"], v["reserved"], v["available"]) for v in i["variants"]]
        return head + (table(["Variant", "Main", "Reserved", "Available"], rows) if rows else "") + f"\n\n{t['out_of_stock_variants']} variants are out of stock and {t['low_stock_variants']} are low."

    def _forecast(self, get, q, period, company, db):
        f = get("forecast", month="next_month" if "next month" in q else "this_month")
        e = f["expected"]
        rel = f"On past months this method was off by {f['average_past_error_pct']}% on average (confidence: {f['confidence'].lower()})." if f["average_past_error_pct"] is not None else "There is not enough history yet to measure its reliability."
        return f"For **{f['month']}**, the most likely outcome is **{dt(e['revenue'])}** in revenue and **{dt(e['profit'])}** in profit.\n\n" + table(["Scenario", "Revenue", "Expenses", "Profit"], [(k.capitalize(), dt(f[k]["revenue"]), dt(f[k]["expenses"]), dt(f[k]["profit"])) for k in ("conservative", "expected", "optimistic")]) + f"\n\n{rel} It is an estimate, not a guarantee, and does not anticipate promotions."

    def _attention(self, get, q, period, company, db):
        a = get("attention_points")
        pts = []
        if a["overdue_payments"]["orders"]:
            pts.append(f"**Chase overdue payments**: {a['overdue_payments']['orders']} orders, {dt(a['overdue_payments']['amount'])}. (Financial tracking → Unpaid)")
        if a["blocked_orders"]["orders"]:
            pts.append(f"**Unblock orders waiting for stock**: {a['blocked_orders']['orders']} orders, {dt(a['blocked_orders']['value'])}. (Loss prevention)")
        if a["returns_to_receive"]:
            pts.append(f"**Collect returns**: {a['returns_to_receive']} parcels wait at the agency; their items can be sold again once received. (Inventory → Returns)")
        if a["parcels_in_transit_too_long"]:
            pts.append(f"**Ask about slow parcels**: {a['parcels_in_transit_too_long']} have been in transit too long. (Orders)")
        if a["low_or_out_variants"]:
            pts.append(f"**Plan a restock**: {a['low_or_out_variants']} variants are low or out. (Inventory → Restock)")
        return "Here is what I would handle, in this order:\n\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(pts, 1)) if pts else "Nothing urgent right now: no overdue payment, blocked order or pending return."

    def _summary(self, get, q, period, company, db):
        p = period or ("last_7_days" if "week" in q else "today" if "dail" in q else "this_month")
        a, m = get("activity", period=p), get("money_overview")
        return f"Summary {LABEL[p]}:\n\n" + table(["Indicator", "Value"], [("Orders received", a["orders_created"]), ("Orders delivered", a["delivered"]), ("Delivered revenue", dt(a["revenue"])), ("Cash received", dt(a["cash_collected"])), ("Net profit", dt(a["net_profit"])), ("Returns started", a["returns_started"]), ("Stock shortages", a["shortages"])]) + f"\n\nYou have {dt(m['cash_available'])} available and couriers hold {dt(m['held_by_couriers_total'])}.\n\n" + self._attention(get, q, period, company, db)
