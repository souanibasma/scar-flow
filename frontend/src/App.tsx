import { lazy, Suspense, useEffect, useState } from 'react'
import { BrowserRouter, Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import * as Dialog from '@radix-ui/react-dialog'
import * as Tooltip from '@radix-ui/react-tooltip'
import { Toaster } from 'sonner'
import { ArrowRight, Bell, Boxes, Calculator, FileBarChart, LayoutDashboard, LogOut, Menu, MessageSquareText, Package, Plus, Search, Settings, ShieldAlert, TrendingUp, Users, Wallet, X } from 'lucide-react'
import { Badge, Button, cx, Empty } from './components/ui'
import { OrderDrawer, NewOrderModal } from './components/OrderDrawer'
import { AuthRoutes } from './pages/Auth'
import { openOrder, useCalc, useDb, useStore } from './store'
import { alerts, openShortages, orders, pendingReturns } from './domain/analytics'
import { STATUS } from './domain/labels'
import { dt0 } from './lib/format'
import { getDir, getLang, t } from './lib/i18n'

const Dashboard = lazy(() => import('./pages/Dashboard')), Finance = lazy(() => import('./pages/Finance')), Orders = lazy(() => import('./pages/Orders')), Customers = lazy(() => import('./pages/Customers')), Stock = lazy(() => import('./pages/Stock')), Leakage = lazy(() => import('./pages/Leakage')), Accounting = lazy(() => import('./pages/Accounting')), Forecast = lazy(() => import('./pages/Forecast')), Assistant = lazy(() => import('./pages/Assistant')), Reports = lazy(() => import('./pages/Reports')), SettingsPage = lazy(() => import('./pages/Settings'))

const NAV = [
  { g: 'Overview', items: [['/', 'Dashboard', LayoutDashboard], ['/finance', 'Financial tracking', Wallet], ['/assistant', 'AI assistant', MessageSquareText]] },
  { g: 'Operations', items: [['/orders', 'Orders', Package], ['/customers', 'Customers', Users], ['/inventory', 'Inventory', Boxes], ['/loss-prevention', 'Loss prevention', ShieldAlert]] },
  { g: 'Analysis', items: [['/accounting', 'Accounting', Calculator], ['/forecast', 'Forecast', TrendingUp], ['/reports', 'Reports', FileBarChart]] },
] as const

function Side({ onNav }: { onNav?: () => void }) {
  const me = useStore(s => s.me)
  const badge = useCalc(db => ({ '/loss-prevention': openShortages(db).length, '/inventory': pendingReturns(db).length, '/orders': Object.values(db.orders).filter(o => o.status === 'new' && o.reserved).length }) as Record<string, number>)
  const item = (to: string, label: string, I: typeof Bell) => <NavLink key={to} to={to} end={to === '/'} onClick={onNav} className={({ isActive }) => cx('flex h-9 items-center gap-3 px-3 text-[0.95rem] transition-colors', isActive ? 'bg-white font-semibold text-ink' : 'text-[#b9b9b4] hover:bg-white/10 hover:text-white')}><I size={16} strokeWidth={1.75} /><span className="flex-1 whitespace-nowrap">{t(label)}</span>{badge[to] > 0 && <span className="num bg-[#3c3c39] px-1.5 text-[0.78rem] text-white">{badge[to]}</span>}</NavLink>
  const out = () => void useStore.getState().signOut()
  return <div className="flex h-full flex-col bg-ink px-3 pb-4 text-white">
    <Link to="/" onClick={onNav} className="block px-3 pb-7 pt-6"><img src="/scar-logo.png" alt="SCAR" className="h-7 w-auto invert" /><span className="mt-2 block text-[0.87rem] tracking-[0.42em] text-steel">FLOW</span></Link>
    <nav className="flex-1 space-y-5 overflow-y-auto">{NAV.map(g => <div key={g.g}><div className="mb-1 px-3 text-[0.8rem] text-[#8f8f89]">{t(g.g)}</div>{g.items.map(([a, b, I]) => item(a, b, I))}</div>)}</nav>
    <div className="border-t border-white/15 pt-3">{item('/settings', 'Settings', Settings)}<button onClick={out} className="flex h-9 w-full items-center gap-3 px-3 text-[0.95rem] text-[#b9b9b4] hover:bg-white/10 hover:text-white"><LogOut size={16} strokeWidth={1.75} /><span className="min-w-0 flex-1 truncate text-start">Sign out{me && <span className="text-[#8f8f89]"> · {me.name}</span>}</span></button></div>
  </div>
}
function SearchAll() {
  const db = useDb(), [q, setQ] = useState(''), [open, setOpen] = useState(false), s = q.trim().toLowerCase()
  const res = s.length < 2 ? [] : orders(db).filter(o => `${o.number} ${o.customer} ${o.phone} ${o.phone.replace(/\s/g, '')} ${o.tracking ?? ''}`.toLowerCase().includes(s)).slice(0, 7)
  return <div className="relative max-w-md flex-1" onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false) }}>
    <Search size={15} className="absolute start-2.5 top-1/2 -translate-y-1/2 text-mute" /><input value={q} onFocus={() => setOpen(true)} onChange={e => { setQ(e.target.value); setOpen(true) }} className="field !ps-8" placeholder="Order, customer, phone, tracking…" aria-label="Search everything" />
    {open && s.length > 1 && <div className="rise absolute inset-x-0 top-full z-30 mt-1 border border-line bg-white shadow-lg">{res.map(o => <button key={o.id} className="flex w-full items-center gap-3 px-3 py-2 text-start hover:bg-plane" onClick={() => { openOrder(o.id); setOpen(false); setQ('') }}><b className="num font-medium">{o.number}</b><span className="flex-1 truncate text-sub">{o.customer}</span><Badge tone={STATUS[o.status].tone}>{STATUS[o.status].label}</Badge></button>)}{!res.length && <Empty>No order found</Empty>}</div>}
  </div>
}
function Bells() {
  const list = useCalc(db => alerts(db, dt0)), nav = useNavigate(), [open, setOpen] = useState(false)
  return <div className="relative" onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false) }}>
    <button aria-label={`Alerts (${list.length})`} aria-expanded={open} onClick={() => setOpen(!open)} className="relative grid h-9 w-9 place-items-center border border-line bg-white hover:border-ink"><Bell size={16} />{list.length > 0 && <span className="num absolute -end-1 -top-1 bg-ink px-1 text-[0.7rem] text-white">{list.length}</span>}</button>
    {open && <div tabIndex={-1} className="rise absolute end-0 top-full z-30 mt-1 max-h-[70vh] w-[min(380px,calc(100vw-2rem))] overflow-auto border border-line bg-white shadow-lg">{list.map(a => <button key={a.id} onClick={() => { nav(a.to); setOpen(false) }} className="flex w-full gap-3 border-b border-line px-4 py-3 text-start last:border-0 hover:bg-plane"><span className={cx('mt-1.5 h-2 w-2 shrink-0', { bad: 'bg-bad', warn: 'bg-[#d08a1d]', info: 'bg-blue' }[a.level])} /><span className="flex-1"><b className="block font-medium">{a.title}</b><span className="text-[0.88rem] text-mute">{a.detail}</span></span><ArrowRight size={14} className="mt-1 text-mute" /></button>)}{!list.length && <Empty>Nothing needs your attention</Empty>}</div>}
  </div>
}
function Layout() {
  const [menu, setMenu] = useState(false), loc = useLocation(), busy = useStore(s => s.busy)
  useEffect(() => { window.scrollTo(0, 0) }, [loc.pathname])
  return <div className="min-h-screen lg:ps-[248px]">
    <aside className="fixed inset-y-0 start-0 z-20 hidden w-[248px] lg:block"><Side /></aside>
    <Dialog.Root open={menu} onOpenChange={setMenu}><Dialog.Portal><Dialog.Overlay className="overlay fixed inset-0 z-40 bg-ink/40" /><Dialog.Content aria-describedby={undefined} className="fixed inset-y-0 start-0 z-50 w-[270px]"><Dialog.Title className="sr-only">Menu</Dialog.Title><Dialog.Close aria-label="Close menu" className="absolute end-3 top-3 z-10 text-white"><X size={18} /></Dialog.Close><Side onNav={() => setMenu(false)} /></Dialog.Content></Dialog.Portal></Dialog.Root>
    <div className="sticky top-0 z-10 flex h-14 items-center gap-3 border-b border-line bg-white px-4 sm:px-6 lg:px-8">
      {busy && <div className="absolute inset-x-0 -bottom-px h-0.5 animate-pulse bg-ink" />}
      <button aria-label="Menu" className="lg:hidden" onClick={() => setMenu(true)}><Menu size={20} /></button>
      <SearchAll /><div className="ms-auto flex items-center gap-2"><Bells /><Button variant="primary" aria-label="New order" onClick={() => useStore.getState().set({ newOrder: true })}><Plus size={16} /><span className="hidden sm:inline">Order</span></Button></div>
    </div>
    <main key={loc.pathname}><Suspense fallback={<div className="min-h-[60vh]" />}><Routes>
      <Route path="/" element={<Dashboard />} /><Route path="/login" element={<Navigate to="/" replace />} /><Route path="/signup" element={<Navigate to="/" replace />} /><Route path="/finance" element={<Finance />} /><Route path="/orders" element={<Orders />} /><Route path="/customers" element={<Customers />} /><Route path="/inventory" element={<Stock />} /><Route path="/loss-prevention" element={<Leakage />} /><Route path="/accounting" element={<Accounting />} /><Route path="/forecast" element={<Forecast />} /><Route path="/assistant" element={<Assistant />} /><Route path="/reports" element={<Reports />} /><Route path="/settings" element={<SettingsPage />} />
      <Route path="*" element={<Empty>This page does not exist. <Link className="underline" to="/">Back to the dashboard</Link></Empty>} />
    </Routes></Suspense></main>
    <OrderDrawer /><NewOrderModal />
  </div>
}
export default function App() {
  const { auth, ready, boot, poll } = useStore()
  useEffect(() => { document.documentElement.lang = getLang(); document.documentElement.dir = getDir(); void boot() }, [boot])
  useEffect(() => { const i = setInterval(() => void poll(), 10000); return () => clearInterval(i) }, [poll])
  useEffect(() => { if (auth !== 'offline') return; const i = setInterval(() => void boot(), 3000); return () => clearInterval(i) }, [auth, boot])
  return <Tooltip.Provider skipDelayDuration={100}><BrowserRouter>
    {auth === 'in' && ready ? <Layout /> : auth === 'out' ? <AuthRoutes /> : <div className="grid min-h-screen place-items-center bg-ink text-center text-[#b9b9b4]"><div><img src="/scar-logo.png" alt="SCAR" className="mx-auto h-9 invert" /><p className="mt-4">{auth === 'offline' ? 'The server is not running yet. Retrying…' : 'Loading…'}</p></div></div>}
    <Toaster position="bottom-right" toastOptions={{ style: { borderRadius: 2, fontFamily: 'inherit', border: '1px solid #e3e3df' } }} />
  </BrowserRouter></Tooltip.Provider>
}
