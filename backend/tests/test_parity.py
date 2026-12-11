"""The browser (TypeScript) and the server (Python) must compute identical figures from the same data."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from app import analytics as A

FRONT = Path(__file__).resolve().parents[2] / "frontend"
NPX = shutil.which("node")


@pytest.mark.skipif(not NPX or not (FRONT / "node_modules/esbuild").exists(), reason="frontend tooling not installed")
def test_python_and_typescript_agree(tmp_path):
    from conftest import _clean
    from app import serialize
    from app.db import SessionLocal
    from app.services import data
    from app.services.core import Ctx
    _clean()
    with SessionLocal() as s:
        data.load_demo(Ctx(s, "t"))
        s.commit()
        db = serialize.snapshot(s)
    now = A.now_()
    (tmp_path / "db.json").write_text(json.dumps(db), encoding="utf8")
    out = FRONT / "node_modules/.tmp/parity.mjs"
    subprocess.run([NPX, FRONT / "node_modules/esbuild/bin/esbuild", FRONT / "tools/parity.ts", "--bundle", "--platform=node", "--format=esm", f"--outfile={out}", "--log-level=error"], check=True)
    r = subprocess.run([NPX, out, str(tmp_path / "db.json"), str(int(now.timestamp() * 1000))], capture_output=True, text=True, check=True, env={**os.environ, "TZ": "Africa/Tunis"})
    ts = json.loads(r.stdout)
    py = dict(cash=A.cash_balance(db, now), money=A.money_map(db["orders"].values())["amount"], months=[[p[k] for k in ("revenue", "collected", "cogs", "deliveryFees", "returnFees", "damaged", "fixed", "variable", "net", "orders")] for p in (A.pnl(db, A.month_range(i, now), now) for i in range(-5, 1))], held=[c["held"] for c in A.carrier_stats(db, now)], main=A.stock_value(db, "main"), returns=A.stock_value(db, "returns"), restock=[[v["id"], v["suggest"]] for v in A.restock_plan(db, 21, now)][:10], lost=A.leakage(db)["lost"], recovered=A.leakage(db)["recovered"],
              products=[[x["name"], x["sold"], x["revenue"], round(x["profit"])] for x in A.product_stats(db, A.month_range(0, now))][:8], forecast=[[round(A.forecast(db, off, now)[k][f]) for k in ("conservative", "expected", "optimistic") for f in ("revenue", "expenses", "profit")] for off in (0, 1)], mape=round(A.forecast(db, 0, now)["mape"], 9))
    for k in py:
        assert ts[k] == pytest.approx(py[k], abs=1) if k in ("mape",) else ts[k] == py[k], k
