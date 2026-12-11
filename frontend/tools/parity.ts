import { readFileSync } from 'node:fs'
import * as A from '../src/domain/analytics'
import { forecast } from '../src/domain/forecast'
import type { Db } from '../src/domain/types'

const db = JSON.parse(readFileSync(process.argv[2], 'utf8')) as Db, now = Number(process.argv[3])
Date.now = () => now
const f = [0, 1].map(o => forecast(db, o as 0 | 1, new Date(now)))
console.log(JSON.stringify({
  cash: A.cashBalance(db), money: A.moneyMap(Object.values(db.orders)).amount, held: A.carrierStats(db).map(c => c.held), main: A.stockValue(db, 'main'), returns: A.stockValue(db, 'returns'),
  months: [-5, -4, -3, -2, -1, 0].map(i => { const p = A.pnl(db, A.monthRange(i, now), now); return [p.revenue, p.collected, p.cogs, p.deliveryFees, p.returnFees, p.damaged, p.fixed, p.variable, p.net, p.orders] }),
  restock: A.restockPlan(db, 21).slice(0, 10).map(v => [v.id, v.suggest]), lost: A.leakage(db).lost, recovered: A.leakage(db).recovered,
  products: A.productStats(db, A.monthRange(0, now)).slice(0, 8).map(x => [x.p.name, x.sold, x.revenue, Math.round(x.profit)]),
  forecast: f.map(x => x.scenarios.flatMap(s => [Math.round(s.revenue), Math.round(s.expenses), Math.round(s.profit)])), mape: Number(f[0].mape.toFixed(9)),
}))
