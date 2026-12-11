import { Link } from 'react-router-dom'
import { ArrowRight } from 'lucide-react'
import { Badge, Card, cx, Hint, Page, Stat, StatGrid, Thumb } from '../components/ui'
import { C, Chart, Rank, Segments } from '../components/charts'
import * as A from '../domain/analytics'
import { STATUS } from '../domain/labels'
import { RETURNING, WITH_CARRIER, PRE_SHIP } from '../domain/commands'
import { openOrder, useCalc } from '../store'
import { ago, cap, dayShort, dt0, isoDay, monthName, monthShort, num, pct } from '../lib/format'
import { STAGES } from './Finance'

const more = (to: string, l = 'Details') => <Link to={to} className="inline-flex items-center gap-1 text-[0.88rem] text-sub hover:text-ink">{l}<ArrowRight size={13} /></Link>
export default function Dashboard() {
  const d = useCalc(db => {
    const now = new Date(), r = A.monthRange(0), prev = A.monthRange(-1), same = { from: prev.from, to: new Date(Math.min(+prev.to, +prev.from + (+now - +r.from))) }
    const all = A.orders(db), m = A.moneyMap(all), p = A.pnl(db, r), pp = A.pnl(db, same), rows = A.stockRows(db), open = A.openShortages(db)
    const daysBack = Array.from({ length: 30 }, (_, i) => new Date(now.getFullYear(), now.getMonth(), now.getDate() - 29 + i))
    const rev = new Map<string, number>(); for (const o of all) if (o.status === 'delivered') { const k = isoDay(new Date(o.deliveredAt!)); rev.set(k, (rev.get(k) ?? 0) + A.revenueOf(o)) }
    const led = A.ledger(db), months = A.monthly(db)
    const moves = Array.from({ length: 8 }, (_, i) => { const to = new Date(+now - (7 - i) * 7 * 864e5), from = new Date(+to - 7 * 864e5), x = db.movements.filter(k => A.within(k.date, { from, to })); return { s: dayShort(from), in: A.sum(x.filter(k => k.from === 'external' && k.to === 'main'), k => k.qty), out: A.sum(x.filter(k => k.type === 'shipment'), k => k.qty), back: A.sum(x.filter(k => k.type === 'return_received'), k => k.qty) } })
    const mo = all.filter(o => A.within(o.createdAt, r))
    const st = (f: (o: (typeof mo)[0]) => boolean) => mo.filter(f).length
    return {
      m, p, pp, open, cash: A.cashBalance(db), held: A.heldByCarriers(m), moves, month: mo.length, delivered: p.orders, in_transit: all.filter(o => WITH_CARRIER.includes(o.status)).length,
      vm: A.stockValue(db, 'main'), vd: A.stockValue(db, 'returns'), units: A.sum(rows, x => x.main), dep: A.sum(rows, x => x.returns), low: rows.filter(x => x.state === 'low').length, out: rows.filter(x => x.state === 'out').length,
      blocked: A.sum(open, s => s.orderValue), revenue: daysBack.map(x => ({ d: dayShort(x), v: rev.get(isoDay(x)) ?? 0 })),
      cashflow: months.map(x => ({ m: cap(monthShort(x.r.from)), in: A.sum(led.filter(l => l.amount > 0 && A.within(l.date, x.r)), l => l.amount), out: -A.sum(led.filter(l => l.amount < 0 && A.within(l.date, x.r)), l => l.amount) })),
      returns: months.map(x => ({ m: cap(monthShort(x.r.from)), v: x.returnRate })),
      status: [['Delivered', st(o => o.status === 'delivered'), C.teal], ['With courier', st(o => WITH_CARRIER.includes(o.status)), C.blue], ['To ship', st(o => PRE_SHIP.includes(o.status)), C.grey], ['Returns', st(o => RETURNING.includes(o.status) || o.status === 'returned'), C.orange], ['Cancelled', st(o => o.status === 'cancelled'), '#55554f']] as [string, number, string][],
      prod: A.productStats(db, { from: new Date(+now - 30 * 864e5), to: now }).sort((a, b) => b.profit - a.profit).slice(0, 6), alerts: A.alerts(db, dt0).slice(0, 5),
      activity: all.filter(o => o.history.length).map(o => ({ o, h: o.history[o.history.length - 1] })).sort((a, b) => (a.h.date < b.h.date ? 1 : -1)).slice(0, 7),
    }
  })
  const ch = (a: number, b: number) => (b ? a / b - 1 : null)
  const out = A.sum(STAGES, s => d.m.amount[s.id])
  return <Page title="Dashboard" sub={`${cap(monthName(new Date()))}: where your money, products and losses are.`}>
    <section className="grid border border-line bg-white lg:grid-cols-[minmax(250px,1fr)_2.2fr]">
      <div className="flex flex-col justify-center bg-ink px-6 py-6 text-white"><div className="text-[#b9b9b4]"><Hint k="cash">Cash available today</Hint></div><div className="mt-2 text-[2.9rem] font-semibold leading-none tracking-tight">{dt0(d.cash)}</div><div className="mt-3 text-[0.9rem] text-[#b9b9b4]">{dt0(d.held)} more is held by delivery companies</div></div>
      <div className="px-6 py-5"><div className="mb-4 flex flex-wrap items-baseline justify-between gap-2"><h2 className="text-[1.02rem] font-semibold">{dt0(out)} still outside your hands</h2>{more('/finance', 'Where is my money')}</div>
        <Segments parts={STAGES.map(s => ({ ...s, value: d.m.amount[s.id] }))} />
        <div className="mt-4 grid grid-cols-2 gap-4 xl:grid-cols-4">{STAGES.map(s => <Link key={s.id} to={`/finance?stage=${s.id}`} className="group"><div className="flex items-center gap-2 text-[0.87rem] text-sub"><span className="h-2.5 w-2.5 shrink-0" style={{ background: s.color }} />{s.label}</div><div className="mt-1 text-[1.2rem] font-semibold group-hover:underline">{dt0(d.m.amount[s.id])}</div><div className="num text-[0.83rem] text-mute">{num(d.m.count[s.id])} orders</div></Link>)}</div></div>
    </section>
    <StatGrid>
      <Stat label="Revenue this month" info="revenue" value={dt0(d.p.revenue)} delta={ch(d.p.revenue, d.pp.revenue)} hint="vs same point last month" to="/accounting" />
      <Stat label="Cash received this month" info="collected" value={dt0(d.p.collected)} delta={ch(d.p.collected, d.pp.collected)} hint="vs same point last month" to="/finance?tab=transfers" />
      <Stat label="Held by couriers" info="held" value={dt0(d.held)} hint={`${dt0(d.m.amount.transfer_pending)} already announced`} to="/finance" />
      <Stat label="Net profit this month" info="net" value={dt0(d.p.net)} delta={ch(d.p.net, d.pp.net)} hint={`${pct(d.p.netMargin)} margin`} to="/accounting" />
      <Stat label="Orders this month" value={num(d.month)} hint={`${num(d.delivered)} delivered · ${num(d.in_transit)} on the way`} to="/orders" />
      <Stat label="Return rate" info="returnRate" value={pct(d.p.returnRate)} delta={d.p.returnRate - d.pp.returnRate} invert hint="points vs last month" to="/reports" />
      <Stat label="Main Stock value" info="mainStock" value={dt0(d.vm)} hint={`${num(d.units)} units · Return Stock ${dt0(d.vd)}`} to="/inventory" />
      <Stat label="Blocked orders" info="shortage" value={num(d.open.length)} hint={`${dt0(d.blocked)} at stake · ${d.low} low, ${d.out} out of stock`} tone={d.open.length ? 'bad' : undefined} to="/loss-prevention" />
    </StatGrid>
    <div className="grid gap-5 xl:grid-cols-[2fr_1fr]">
      <Card title="Revenue" info="revenue" sub="Last 30 days, by delivery date"><Chart height={310} data={d.revenue} x="d" series={[{ key: 'v', label: 'Revenue', color: C.blue, type: 'area' }]} /></Card>
      <Card title="Needs your attention" sub="Found in your data right now" action={more('/assistant', 'Ask the assistant')} pad={false}>{d.alerts.map(a => <Link key={a.id} to={a.to} className="flex gap-3 border-t border-line px-5 py-3 hover:bg-[#fafaf9]"><span className={cx('mt-1.5 h-2 w-2 shrink-0', { bad: 'bg-bad', warn: 'bg-[#d08a1d]', info: 'bg-blue' }[a.level])} /><span><b className="block font-medium leading-snug">{a.title}</b><span className="text-[0.88rem] text-mute">{a.detail}</span></span></Link>)}</Card>
    </div>
    <div className="grid gap-5 lg:grid-cols-2 xl:grid-cols-3">
      <Card title="Cash flow" sub="Money in and out, 6 months"><Chart height={210} data={d.cashflow} x="m" series={[{ key: 'in', label: 'In', color: C.blue }, { key: 'out', label: 'Out', color: C.orange }]} /></Card>
      <Card title="Stock movements" info="movement" sub="Units per week"><Chart money={false} height={210} data={d.moves} x="s" series={[{ key: 'in', label: 'Restocked', color: C.blue }, { key: 'out', label: 'Shipped', color: C.orange }, { key: 'back', label: 'Returns received', color: C.teal }]} /></Card>
      <Card title="This month's orders" sub={`${num(d.month)} created`}><Rank fmt={num} rows={d.status.map(([label, value, color]) => ({ id: label, label, value, color, note: pct(value / (d.month || 1), 0) }))} /></Card>
      <Card title="Return rate" info="returnRate" sub="Share of finished parcels that came back"><Chart height={210} yFmt={v => pct(v, 0)} data={d.returns} x="m" series={[{ key: 'v', label: 'Return rate', color: C.orange, type: 'line' }]} /></Card>
      <Card title="Most profitable products" info="margin" sub="Last 30 days" action={more('/reports')}><Rank rows={d.prod.map(x => ({ id: x.id, label: <span className="inline-flex items-center gap-2"><Thumb src={x.p.image} size={22} />{x.p.name}</span>, value: x.profit }))} /></Card>
      <Card title="Recent activity" pad={false}>{d.activity.map(({ o, h }) => <button key={o.id} onClick={() => openOrder(o.id)} className="flex w-full items-center gap-3 border-t border-line px-5 py-2.5 text-start hover:bg-[#fafaf9]"><span className="min-w-0 flex-1"><b className="num font-medium">{o.number}</b> <span className="text-sub">{o.customer}</span><span className="block text-[0.83rem] text-mute">{ago(h.date)} · {h.user}</span></span><Badge tone={STATUS[o.status].tone}>{STATUS[o.status].label}</Badge></button>)}</Card>
    </div>
  </Page>
}
