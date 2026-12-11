import { useState, type ReactNode } from 'react'
import { Area, Bar, BarChart, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { dt0, kdt, num, pct } from '../lib/format'
import { cx } from './ui'

/** Validated palette: color-blind separation and contrast ≥ 3:1 on white. Color follows the entity, never its rank. */
export const C = { blue: '#3a5fb0', orange: '#c9622f', teal: '#178f78', grey: '#a3a39d', ink: '#030302', ramp: ['#9db4de', '#6f8fcb', '#4268b3', '#1f3d7d'] }
export interface Serie { key: string; label: string; color: string; type?: 'bar' | 'line' | 'area'; stack?: string }
type Row = Record<string, number | string | null>
const axis = { stroke: '#e3e3df', tick: { fill: '#7c7c76', fontSize: 11.5 }, tickLine: false, axisLine: false } as const

export const Legend = ({ series }: { series: { label: string; color: string; type?: string }[] }) => <div className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-[0.85rem] text-sub">{series.map(s => <span key={s.label} className="inline-flex items-center gap-1.5"><span style={{ background: s.color }} className={s.type === 'line' ? 'h-0.5 w-3.5' : 'h-2.5 w-2.5'} />{s.label}</span>)}</div>
function Tip({ active, payload, label, series, fmt }: { active?: boolean; payload?: { dataKey?: unknown; value?: unknown }[]; label?: ReactNode; series: Serie[]; fmt: (v: number) => string }) {
  if (!active || !payload?.length) return null
  return <div className="border border-line bg-white px-3 py-2 text-[0.85rem] shadow-sm"><div className="mb-1 text-mute">{label}</div>{series.map(s => { const p = payload.find(x => x.dataKey === s.key); return typeof p?.value === 'number' ? <div key={s.key} className="flex items-center gap-2"><span className="h-2 w-2" style={{ background: s.color }} /><span className="text-sub">{s.label}</span><b className="num ms-auto ps-4 font-semibold">{fmt(p.value)}</b></div> : null })}</div>
}
/** Time chart with legend, tooltip and an equivalent table view. */
export function Chart({ data, x, series, money = true, height = 240, band, yFmt }: { data: Row[]; x: string; series: Serie[]; money?: boolean; height?: number; band?: { low: string; high: string; label: string }; yFmt?: (v: number) => string }) {
  const [table, setTable] = useState(false)
  const f = yFmt ?? (money ? dt0 : num)
  const rows: object[] = band ? data.map(d => ({ ...d, __band: d[band.low] == null ? null : [d[band.low], d[band.high]] })) : data
  return <div>
    <div className="flex items-start justify-between gap-3">{series.length > 1 || band ? <Legend series={[...series, ...(band ? [{ label: band.label, color: '#dfe6f4' }] : [])]} /> : <span />}<button className="shrink-0 text-[0.82rem] text-mute underline-offset-2 hover:text-ink hover:underline" onClick={() => setTable(!table)}>{table ? 'Chart' : 'Table'}</button></div>
    {table ? <div className="overflow-auto" style={{ height }}><table className="w-full text-[0.88rem]"><thead><tr className="text-mute"><th className="text-start">Period</th>{series.map(s => <th key={s.key} className="text-end">{s.label}</th>)}</tr></thead><tbody>{data.map((d, i) => <tr key={i} className="border-t border-line"><td className="py-1">{d[x]}</td>{series.map(s => <td key={s.key} className="num py-1 text-end">{typeof d[s.key] === 'number' ? f(d[s.key] as number) : '—'}</td>)}</tr>)}</tbody></table></div> :
      <div style={{ height }}><ResponsiveContainer width="100%" height="100%" initialDimension={{ width: 500, height }}><ComposedChart data={rows} margin={{ top: 6, right: 6, left: 0, bottom: 0 }} barGap={2}>
        <CartesianGrid vertical={false} stroke="#ececE8" /><XAxis dataKey={x} {...axis} minTickGap={18} /><YAxis {...axis} width={46} tickFormatter={v => yFmt ? yFmt(v) : money ? kdt(v) : num(v)} />
        <Tooltip cursor={{ stroke: '#c9c9c4', fill: '#f4f4f2' }} content={p => <Tip {...(p as object)} series={series} fmt={f} />} />
        {band && <Area dataKey="__band" stroke="none" fill="#dfe6f4" fillOpacity={1} isAnimationActive={false} activeDot={false} />}
        {series.map(s => s.type === 'line' ? <Line key={s.key} dataKey={s.key} stroke={s.color} strokeWidth={2} dot={false} activeDot={{ r: 4, stroke: '#fff', strokeWidth: 2 }} isAnimationActive={false} /> : s.type === 'area' ? <Area key={s.key} dataKey={s.key} stroke={s.color} strokeWidth={2} fill={s.color} fillOpacity={0.1} activeDot={{ r: 4, stroke: '#fff', strokeWidth: 2 }} isAnimationActive={false} /> :
          <Bar key={s.key} dataKey={s.key} stackId={s.stack} fill={s.color} maxBarSize={24} radius={s.stack ? 0 : [3, 3, 0, 0]} stroke={s.stack ? '#fff' : undefined} strokeWidth={s.stack ? 1 : 0} isAnimationActive={false} />)}
      </ComposedChart></ResponsiveContainer></div>}
  </div>
}
/** Horizontal ranking: one hue, value at the end of the line. */
export function Rank({ rows, fmt = dt0, color = C.blue, onClick }: { rows: { id: string; label: ReactNode; value: number; note?: string; color?: string }[]; fmt?: (v: number) => string; color?: string; onClick?: (id: string) => void }) {
  const max = Math.max(1, ...rows.map(r => Math.abs(r.value)))
  return <ul className="space-y-3">{rows.map(r => <li key={r.id} className={cx(onClick && 'cursor-pointer')} onClick={onClick && (() => onClick(r.id))}><div className="mb-1 flex justify-between gap-3 text-[0.92rem]"><span className="min-w-0 truncate">{r.label}</span><span className="num shrink-0"><span className="font-medium">{fmt(r.value)}</span>{r.note && <span className="ms-2 text-mute">{r.note}</span>}</span></div><div className="h-1.5 bg-plane"><div className="h-full" style={{ width: `${(Math.abs(r.value) / max) * 100}%`, background: r.value < 0 ? '#b3261e' : r.color ?? color, transition: 'width .35s ease' }} /></div></li>)}</ul>
}
/** Parts of a whole: clickable segments, share printed when it fits. */
export function Segments({ parts, active, onPick }: { parts: { id: string; label: string; value: number; color: string }[]; active?: string; onPick?: (id: string) => void }) {
  const tot = parts.reduce((s, p) => s + p.value, 0) || 1
  return <div className="flex h-7 gap-0.5">{parts.filter(p => p.value > 0).map(p => { const s = p.value / tot; return <button key={p.id} onClick={() => onPick?.(p.id)} aria-label={`${p.label} : ${dt0(p.value)}, ${pct(s)}`} title={`${p.label} · ${dt0(p.value)} · ${pct(s)}`} style={{ flexGrow: p.value, flexBasis: 0, background: p.color, color: p.color === C.ramp[0] || p.color === C.ramp[1] ? '#030302' : '#fff' }} className={cx('min-w-1 px-2 text-start text-[0.82rem] font-medium transition-opacity', active && active !== p.id && 'opacity-35')}>{s > 0.08 && pct(s, 0)}</button> })}</div>
}
export function Spark({ data }: { data: number[] }) {
  return <div className="h-9"><ResponsiveContainer width="100%" height="100%" initialDimension={{ width: 120, height: 36 }}><BarChart data={data.map(v => ({ v }))}><Bar dataKey="v" fill={C.grey} isAnimationActive={false} /></BarChart></ResponsiveContainer></div>
}
