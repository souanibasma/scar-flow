import { useEffect, useMemo, useState, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import * as Dialog from '@radix-ui/react-dialog'
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Download, Info, Search, X } from 'lucide-react'
import * as Tooltip from '@radix-ui/react-tooltip'
import type { Tone } from '../domain/labels'
import { G, type Term } from '../domain/glossary'
import { downloadCSV, num, pct, type Cell } from '../lib/format'
import { t } from '../lib/i18n'

export const cx = (...a: (string | false | null | undefined)[]) => a.filter(Boolean).join(' ')

export function Button({ variant = 'outline', size = 'md', className, ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'outline' | 'ghost' | 'danger'; size?: 'sm' | 'md' }) {
  return <button type="button" {...p} className={cx('inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap border font-medium transition-colors disabled:opacity-40', size === 'sm' ? 'h-8 px-2.5 text-[0.87rem]' : 'h-9 px-3.5 text-[0.93rem]',
    { primary: 'border-ink bg-ink text-white enabled:hover:bg-[#333330]', outline: 'border-line bg-white enabled:hover:border-ink', ghost: 'border-transparent enabled:hover:bg-plane', danger: 'border-bad bg-white text-bad enabled:hover:bg-bad-bg' }[variant], className)} />
}
const TONES: Record<Tone, string> = { neutral: 'bg-plane text-sub', ink: 'bg-ink text-white', info: 'bg-blue-bg text-[#2b4a8f]', good: 'bg-good-bg text-good', warn: 'bg-warn-bg text-warn', bad: 'bg-bad-bg text-bad' }
export const Badge = ({ tone = 'neutral', children }: { tone?: Tone; children: ReactNode }) => <span className={cx('inline-flex items-center gap-1 whitespace-nowrap px-1.5 py-0.5 text-[0.8rem] font-medium', TONES[tone])}>{children}</span>

export function Page({ title, sub, actions, children }: { title: string; sub?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  useEffect(() => { document.title = `${t(title)} · SCAR FLOW` }, [title])
  return <div className="page mx-auto max-w-[1480px] px-4 py-6 sm:px-6 lg:px-8">
    <header className="mb-6 flex flex-wrap items-end justify-between gap-x-6 gap-y-3"><div><h1 className="wide text-[1.75rem] leading-tight">{t(title)}</h1>{sub && <p className="mt-1 max-w-2xl text-sub">{sub}</p>}</div>{actions && <div className="flex flex-wrap gap-2">{actions}</div>}</header>
    <div className="space-y-5">{children}</div>
  </div>
}
/** Explains a term on hover, keyboard focus or tap. `children` is the label; without it only the icon shows. */
export function Hint({ k, text, children }: { k?: Term; text?: string; children?: ReactNode }) {
  const [open, setOpen] = useState(false), body = text ?? (k ? G[k] : '')
  return <Tooltip.Root open={open} onOpenChange={setOpen} delayDuration={150}><Tooltip.Trigger asChild><span tabIndex={0} aria-label={children ? undefined : body} onClick={e => { e.preventDefault(); e.stopPropagation(); setOpen(true) }} className="inline-flex cursor-help items-center gap-1">{children && <span className="underline decoration-steel/60 decoration-dotted underline-offset-[3px]">{children}</span>}<Info size={12} className="shrink-0 text-steel" aria-hidden /></span></Tooltip.Trigger><Tooltip.Portal><Tooltip.Content sideOffset={6} collisionPadding={12} className="tip z-[60] max-w-[290px] bg-ink px-3 py-2 text-start text-[0.87rem] font-normal leading-snug text-white">{body}<Tooltip.Arrow className="fill-ink" /></Tooltip.Content></Tooltip.Portal></Tooltip.Root>
}
const L = ({ info, children }: { info?: Term; children: ReactNode }) => (info ? <Hint k={info}>{children}</Hint> : <>{children}</>)
export function Card({ title, info, sub, action, children, className, pad = true }: { title?: ReactNode; info?: Term; sub?: ReactNode; action?: ReactNode; children: ReactNode; className?: string; pad?: boolean }) {
  return <section className={cx('min-w-0 border border-line bg-white', className)}>
    {title && <div className="flex flex-wrap items-start justify-between gap-3 px-5 pt-4"><div className="min-w-0"><h2 className="text-[1.02rem] font-semibold"><L info={info}>{title}</L></h2>{sub && <p className="mt-0.5 text-[0.87rem] text-mute">{sub}</p>}</div>{action}</div>}
    <div className={pad ? 'px-5 pb-5 pt-4' : title ? 'pt-3' : ''}>{children}</div>
  </section>
}
export function Stat({ label, info, value, hint, delta, invert, to, tone }: { label: string; info?: Term; value: ReactNode; hint?: ReactNode; delta?: number | null; invert?: boolean; to?: string; tone?: 'bad' }) {
  const good = delta != null && (invert ? delta <= 0 : delta >= 0)
  const body = <><div className="text-[0.87rem] text-sub"><L info={info}>{label}</L></div><div className={cx('mt-1.5 text-[1.55rem] font-semibold leading-none tracking-tight', tone === 'bad' && 'text-bad')}>{value}</div>
    <div className="mt-2 flex flex-wrap items-center gap-x-2 text-[0.83rem] text-mute">{delta != null && Number.isFinite(delta) && <span className={cx('inline-flex items-center gap-0.5 font-medium', good ? 'text-good' : 'text-bad')}>{delta >= 0 ? <ArrowUp size={12} /> : <ArrowDown size={12} />}{pct(Math.abs(delta))}</span>}{hint}</div></>
  return to ? <Link to={to} className="block bg-white px-5 py-4 transition-colors hover:bg-[#fafaf9]">{body}</Link> : <div className="bg-white px-5 py-4">{body}</div>
}
export const StatGrid = ({ children, cols = 4 }: { children: ReactNode; cols?: 3 | 4 | 5 }) => <div className={cx('grid gap-px border border-line bg-line sm:grid-cols-2', { 3: 'lg:grid-cols-3 sm:max-lg:[&>:last-child]:col-span-2', 4: 'lg:grid-cols-4', 5: 'lg:grid-cols-3 xl:grid-cols-5 sm:max-lg:[&>:last-child]:col-span-2 lg:max-xl:[&>:last-child]:col-span-2' }[cols])}>{children}</div>
export const Empty = ({ children }: { children: ReactNode }) => <div className="px-5 py-10 text-center text-mute">{children}</div>
export const ErrorNote = ({ children }: { children: ReactNode }) => <div className="border border-bad/30 bg-bad-bg px-3 py-2 text-[0.9rem] text-bad">{children}</div>
export const Note = ({ children }: { children: ReactNode }) => <div className="border-s-2 border-steel bg-plane px-3.5 py-2.5 text-[0.9rem] leading-relaxed text-sub">{children}</div>

export function Tabs<T extends string>({ value, onChange, items }: { value: T; onChange: (v: T) => void; items: { id: T; label: string; count?: number }[] }) {
  return <div role="tablist" className="flex overflow-x-auto overflow-y-hidden border-b border-line [scrollbar-width:none]">{items.map(i => <button key={i.id} role="tab" aria-selected={value === i.id} onClick={() => onChange(i.id)} className={cx('whitespace-nowrap border-b-2 px-3.5 py-2.5 text-[0.95rem] transition-colors', value === i.id ? 'border-ink font-semibold' : 'border-transparent text-sub hover:text-ink')}>{i.label}{i.count != null && i.count > 0 && <span className="num ms-2 bg-plane px-1.5 py-0.5 text-[0.78rem] font-medium text-sub">{i.count}</span>}</button>)}</div>
}
export function Segmented<T extends string | number>({ value, onChange, items, label }: { value: T; onChange: (v: T) => void; items: { id: T; label: string }[]; label: string }) {
  return <div role="group" aria-label={label} className="inline-flex border border-line bg-white">{items.map(i => <button key={i.id} aria-pressed={value === i.id} onClick={() => onChange(i.id)} className={cx('h-8 whitespace-nowrap px-3 text-[0.87rem]', value === i.id ? 'bg-ink font-medium text-white' : 'text-sub hover:text-ink')}>{i.label}</button>)}</div>
}
export const Field = ({ label, info, children, hint }: { label: string; info?: Term; children: ReactNode; hint?: string }) => <label className="block"><span className="mb-1 block text-[0.87rem] font-medium"><L info={info}>{label}</L></span>{children}{hint && <span className="mt-1 block text-[0.82rem] text-mute">{hint}</span>}</label>
export const Select = ({ value, onChange, options, label, className }: { value: string; onChange: (v: string) => void; options: [string, string][]; label: string; className?: string }) =>
  <select aria-label={label} value={value} onChange={e => onChange(e.target.value)} className={cx('field', className)}>{options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
export const SearchBox = ({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) =>
  <div className="relative min-w-[200px] flex-1"><Search size={15} className="pointer-events-none absolute start-2.5 top-1/2 -translate-y-1/2 text-mute" /><input className="field !ps-8" value={value} onChange={e => onChange(e.target.value)} placeholder={placeholder} aria-label={placeholder} /></div>

function Shell({ open, onClose, title, sub, children, footer, side, size = 'md' }: { open: boolean; onClose: () => void; title: ReactNode; sub?: ReactNode; children: ReactNode; footer?: ReactNode; side?: boolean; size?: 'md' | 'lg' }) {
  return <Dialog.Root open={open} onOpenChange={o => !o && onClose()}><Dialog.Portal>
    <Dialog.Overlay className="overlay fixed inset-0 z-40 bg-ink/40" />
    <Dialog.Content aria-describedby={undefined} className={cx('fixed z-50 flex flex-col bg-white', side ? 'drawer inset-y-0 end-0 w-full max-w-[660px] border-s border-line' : cx('modal left-1/2 top-1/2 max-h-[92vh] w-[calc(100%-2rem)] -translate-x-1/2 -translate-y-1/2', size === 'lg' ? 'max-w-[860px]' : 'max-w-[540px]'))}>
      <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-4"><div className="min-w-0"><Dialog.Title className="text-[1.15rem] font-semibold">{title}</Dialog.Title>{sub && <div className="mt-0.5 text-[0.9rem] text-mute">{sub}</div>}</div><Dialog.Close aria-label="Close" className="p-1 text-mute hover:text-ink"><X size={18} /></Dialog.Close></div>
      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-5">{children}</div>
      {footer && <div className="flex flex-wrap justify-end gap-2 border-t border-line px-5 py-3.5">{footer}</div>}
    </Dialog.Content></Dialog.Portal></Dialog.Root>
}
type ShellProps = Omit<Parameters<typeof Shell>[0], 'side'>
export const Modal = (p: ShellProps) => <Shell {...p} />
export const Drawer = (p: ShellProps) => <Shell {...p} side />

export interface Col<T> { key: string; head: string; cell: (r: T) => ReactNode; sort?: (r: T) => string | number; csv?: (r: T) => Cell; end?: boolean; info?: Term }
export function Table<T>({ rows, cols, id, onRow, page = 12, exportName, empty = 'Nothing here yet', select, initialSort }: { rows: T[]; cols: Col<T>[]; id: (r: T) => string; onRow?: (r: T) => void; page?: number; exportName?: string; empty?: string; select?: { value: Set<string>; onChange: (s: Set<string>) => void }; initialSort?: { key: string; desc: boolean } }) {
  const [p, setP] = useState(0), [s, setS] = useState<{ key: string; desc: boolean } | null>(initialSort ?? null)
  const sorted = useMemo(() => {
    const c = cols.find(x => x.key === s?.key)
    if (!s || !c?.sort) return rows
    const f = c.sort, k = s.desc ? -1 : 1
    return [...rows].sort((a, b) => { const x = f(a), y = f(b); return (typeof x === 'string' ? x.localeCompare(y as string) : x - (y as number)) * k })
  }, [rows, s, cols])
  const pages = Math.max(1, Math.ceil(rows.length / page)), cur = Math.min(p, pages - 1)
  const view = sorted.slice(cur * page, cur * page + page), allSel = !!select && rows.length > 0 && rows.every(r => select.value.has(id(r)))
  return <div>
    <div className="overflow-x-auto"><table className="w-full border-collapse text-[0.92rem]">
      <thead><tr className="border-y border-line bg-[#fafaf9] text-start text-[0.83rem] text-mute">
        {select && <th className="w-10 ps-5"><input type="checkbox" aria-label="Select all" className="accent-ink" checked={allSel} onChange={() => select.onChange(allSel ? new Set() : new Set(rows.map(id)))} /></th>}
        {cols.map(c => <th key={c.key} aria-sort={s?.key === c.key ? (s.desc ? 'descending' : 'ascending') : undefined} className={cx('whitespace-nowrap px-3 py-2 first:ps-5 last:pe-5', c.end ? 'text-end' : 'text-start')}><span className="inline-flex items-center gap-1">{c.sort ? <button className="inline-flex items-center gap-1 hover:text-ink" onClick={() => setS({ key: c.key, desc: s?.key === c.key ? !s.desc : true })}>{c.head}{s?.key === c.key && (s.desc ? <ArrowDown size={11} /> : <ArrowUp size={11} />)}</button> : c.info ? null : c.head}{c.info && (c.sort ? <Hint k={c.info} /> : <Hint k={c.info}>{c.head}</Hint>)}</span></th>)}
      </tr></thead>
      <tbody>{view.map(r => <tr key={id(r)} onClick={onRow ? () => onRow(r) : undefined} tabIndex={onRow ? 0 : undefined} onKeyDown={onRow ? e => { if (e.key === 'Enter' && e.target === e.currentTarget) onRow(r) } : undefined} className={cx('border-b border-line last:border-0', onRow && 'cursor-pointer hover:bg-[#fafaf9]')}>
        {select && <td className="ps-5" onClick={e => e.stopPropagation()}><input type="checkbox" aria-label="Select" className="accent-ink" checked={select.value.has(id(r))} onChange={() => { const n = new Set(select.value); if (!n.delete(id(r))) n.add(id(r)); select.onChange(n) }} /></td>}
        {cols.map(c => <td key={c.key} className={cx('px-3 py-2.5 first:ps-5 last:pe-5', c.end && 'num whitespace-nowrap text-end')}>{c.cell(r)}</td>)}
      </tr>)}</tbody>
    </table></div>
    {!rows.length && <Empty>{empty}</Empty>}
    {(pages > 1 || exportName) && rows.length > 0 && <div className="flex items-center justify-between gap-3 border-t border-line px-5 py-2 text-[0.85rem] text-mute">
      <span className="num">{num(cur * page + 1)}–{num(Math.min(rows.length, (cur + 1) * page))} of {num(rows.length)}</span>
      <div className="flex items-center gap-1">{exportName && <Button size="sm" variant="ghost" onClick={() => downloadCSV(exportName, cols.filter(c => c.csv).map(c => c.head), sorted.map(r => cols.filter(c => c.csv).map(c => c.csv!(r))))}><Download size={14} />CSV</Button>}
        {pages > 1 && <><Button size="sm" variant="ghost" aria-label="Previous page" disabled={!cur} onClick={() => setP(cur - 1)}><ChevronLeft size={15} /></Button><Button size="sm" variant="ghost" aria-label="Next page" disabled={cur >= pages - 1} onClick={() => setP(cur + 1)}><ChevronRight size={15} /></Button></>}</div>
    </div>}
  </div>
}
export const Thumb = ({ src, size = 36 }: { src?: string; size?: number }) => {
  const [bad, setBad] = useState(false)
  const u = src?.startsWith('https://cdn.shopify.com') && !src.includes('width=') ? `${src}${src.includes('?') ? '&' : '?'}width=240` : src
  return u && !bad ? <img src={u} alt="" width={size} height={size} loading="lazy" onError={() => setBad(true)} className="shrink-0 bg-plane object-cover" style={{ width: size, height: size }} /> : <span className="shrink-0 bg-plane" style={{ width: size, height: size }} />
}
export const Bar = ({ value, tone = 'blue' }: { value: number; tone?: 'blue' | 'ink' | 'bad' | 'good' }) => <div className="h-1.5 w-full overflow-hidden bg-line"><div className={{ blue: 'bg-blue', ink: 'bg-ink', bad: 'bg-bad', good: 'bg-good' }[tone]} style={{ width: `${Math.max(0, Math.min(1, value || 0)) * 100}%`, height: '100%', transition: 'width .35s ease' }} /></div>
export const KV = ({ k, v, strong, info }: { k: ReactNode; v: ReactNode; strong?: boolean; info?: Term }) => <div className={cx('flex items-baseline justify-between gap-4 py-1.5', strong && 'border-t border-line pt-2.5 font-semibold')}><span className={strong ? '' : 'text-sub'}><L info={info}>{k}</L></span><span className="num text-end">{v}</span></div>
