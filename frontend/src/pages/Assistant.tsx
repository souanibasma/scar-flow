import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { ArrowUp, Check, Copy, History, Plus, RotateCcw, Square, Trash2 } from 'lucide-react'
import { Button, cx } from '../components/ui'
import { api, chatStream } from '../lib/api'
import { useDb, useStore } from '../store'
import { ago } from '../lib/format'
import { toast } from 'sonner'

interface Msg { role: 'user' | 'assistant'; text: string; sources?: string[]; steps?: string[]; error?: string; live?: boolean }
interface Conv { id: number; title: string; at: string }
const STARTERS = [['Where is my money right now?', 'Cash, couriers and parcels on the way'], ['How is the business doing this month?', 'Sales, profit and what needs attention'], ['What should I restock first?', 'Based on your real sales speed'], ['Why did my profit change?', 'Cause by cause, against last month']]

export default function Assistant() {
  const me = useStore(s => s.me), mode = useDb().dataMode, [list, setList] = useState<Conv[]>([]), [engine, setEngine] = useState(''), [cid, setCid] = useState<number | null>(null), [msgs, setMsgs] = useState<Msg[]>([]), [q, setQ] = useState(''), [busy, setBusy] = useState(false), [side, setSide] = useState(false), [copied, setCopied] = useState(-1)
  const end = useRef<HTMLDivElement>(null), box = useRef<HTMLTextAreaElement>(null), stop = useRef<AbortController | null>(null), stick = useRef(true), scroller = useRef<HTMLDivElement>(null)
  const refresh = useCallback(() => api<{ engine: string; conversations: Conv[] }>('/chat').then(r => { setList(r.conversations); setEngine(r.engine) }).catch(() => null), [])
  useEffect(() => { document.title = 'AI assistant · SCAR FLOW'; void refresh(); return () => stop.current?.abort() }, [refresh])
  useEffect(() => { if (stick.current) end.current?.scrollIntoView({ block: 'end' }) }, [msgs])
  useEffect(() => { const b = box.current; if (b) { b.style.height = 'auto'; b.style.height = `${Math.min(180, b.scrollHeight)}px` } }, [q])
  const open = async (id: number) => { if (busy) return; setSide(false); try { const m = await api<Msg[]>(`/chat/${id}`); stick.current = true; setCid(id); setMsgs(m) } catch { toast.error('This conversation could not be opened') } }
  const fresh = () => { stop.current?.abort(); setCid(null); setMsgs([]); setSide(false); box.current?.focus() }
  const del = async (id: number) => { await api(`/chat/${id}`, { method: 'DELETE' }).catch(() => null); if (id === cid) fresh(); void refresh() }
  const send = async (text: string) => {
    const s = text.trim()
    if (!s || busy) return
    const patch = (f: (m: Msg) => Msg) => setMsgs(l => [...l.slice(0, -1), f(l[l.length - 1])])
    stick.current = true; setQ(''); setBusy(true); setMsgs(l => [...l, { role: 'user', text: s }, { role: 'assistant', text: '', live: true, steps: [] }])
    const ctl = new AbortController(); stop.current = ctl
    try {
      await chatStream(s, cid, e => {
        if (e.type === 'start') setCid(e.conversation)
        else if (e.type === 'tool') patch(m => ({ ...m, steps: [...new Set([...(m.steps ?? []), e.label])] }))
        else if (e.type === 'text') patch(m => ({ ...m, text: m.text + e.text }))
        else if (e.type === 'done') patch(m => ({ ...m, sources: e.sources }))
        else if (e.type === 'error') patch(m => ({ ...m, error: e.message }))
      }, ctl.signal)
    } catch { if (!ctl.signal.aborted) patch(m => ({ ...m, error: 'The connection was interrupted. Please ask again.' })) }
    if (stop.current === ctl) { patch(m => (m?.role === 'assistant' ? { ...m, live: false } : m)); stop.current = null }
    setBusy(false); void refresh()
  }
  const composer = <form className="mx-auto w-full max-w-[820px]" onSubmit={e => { e.preventDefault(); void send(q) }}><div className="flex items-end gap-2 border border-line bg-white p-2 transition-colors focus-within:border-ink"><textarea ref={box} rows={1} autoFocus value={q} onChange={e => setQ(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(q) } }} placeholder="Ask anything about your business" aria-label="Message" className="max-h-[180px] flex-1 resize-none bg-transparent px-2 py-1.5 text-[1rem] outline-none" />{busy ? <Button variant="primary" aria-label="Stop" onClick={() => stop.current?.abort()} className="!w-9 !px-0"><Square size={13} fill="currentColor" /></Button> : <Button variant="primary" type="submit" aria-label="Send" disabled={!q.trim()} className="!w-9 !px-0"><ArrowUp size={17} /></Button>}</div><p className="mt-2 text-center text-[0.82rem] text-mute">{engine === 'builtin' ? <>Built-in assistant: understands business questions and follow-ups. <Link className="underline" to="/settings?tab=integrations">Add an AI key</Link> for fully free conversation.</> : `Answers by ${engine || 'AI'} from your data. Check important figures.`}{mode === 'demo' && ' You are exploring demo data.'}</p></form>
  return <div className="flex h-[calc(100vh-3.5rem)]">
    <aside className={cx('w-[250px] shrink-0 flex-col border-e border-line bg-white', side ? 'absolute inset-y-14 z-20 flex lg:static' : 'hidden lg:flex')}><div className="p-3"><Button className="w-full !justify-start" onClick={fresh}><Plus size={15} />New chat</Button></div><div className="flex-1 overflow-y-auto px-2 pb-3">{list.map(c => <div key={c.id} className={cx('group flex items-center', c.id === cid ? 'bg-plane' : 'hover:bg-[#fafaf9]')}><button className="min-w-0 flex-1 px-2.5 py-2 text-start" onClick={() => void open(c.id)}><span className={cx('block truncate', c.id === cid && 'font-medium')}>{c.title}</span><span className="text-[0.8rem] text-mute">{ago(c.at)}</span></button><button aria-label={`Delete ${c.title}`} className="px-2 text-mute opacity-0 hover:text-bad focus:opacity-100 group-hover:opacity-100" onClick={() => void del(c.id)}><Trash2 size={14} /></button></div>)}{!list.length && <p className="px-3 py-4 text-[0.9rem] text-mute">Your conversations will appear here.</p>}</div></aside>
    <section className="flex min-w-0 flex-1 flex-col bg-white"><div className="flex items-center gap-2 border-b border-line px-4 py-2 lg:hidden"><Button size="sm" variant="ghost" onClick={() => setSide(!side)}><History size={15} />Chats</Button><Button size="sm" variant="ghost" onClick={fresh}><Plus size={15} />New</Button></div>
      {!msgs.length ? <div className="flex flex-1 flex-col justify-center overflow-y-auto px-4 py-8"><div className="rise mx-auto w-full max-w-[820px]"><h1 className="text-center text-[1.9rem] font-semibold tracking-tight">{me ? `What's on your mind, ${me.name.split(' ')[0]}?` : 'What would you like to know?'}</h1><div className="mt-7">{composer}</div><div className="mt-6 grid gap-2 sm:grid-cols-2">{STARTERS.map(([a, b]) => <button key={a} onClick={() => void send(a)} className="border border-line px-4 py-3 text-start transition-colors hover:border-ink"><b className="block font-medium">{a}</b><span className="text-[0.88rem] text-mute">{b}</span></button>)}</div></div></div>
        : <><div ref={scroller} className="flex-1 overflow-y-auto" onScroll={e => { const t = e.currentTarget; stick.current = t.scrollHeight - t.scrollTop - t.clientHeight < 90 }}><div aria-live="polite" className="mx-auto max-w-[820px] space-y-7 px-4 py-8">{msgs.map((m, i) => m.role === 'user' ? <div key={i} className="rise ms-auto w-fit max-w-[85%] whitespace-pre-wrap bg-plane px-4 py-2.5">{m.text}</div> : <div key={i} className="group">{m.live && !m.text && <p className="animate-pulse text-mute">{m.steps?.length ? `Reading ${m.steps[m.steps.length - 1].toLowerCase()}…` : 'Thinking…'}</p>}<div className="md leading-relaxed"><Markdown remarkPlugins={[remarkGfm]} disallowedElements={['img']} components={{ table: p => <div className="tbl"><table>{p.children}</table></div>, a: p => <a className="underline" href={p.href} target="_blank" rel="noreferrer noopener">{p.children}</a> }}>{m.text}</Markdown></div>{m.error && <p className="mt-2 bg-bad-bg px-3 py-2 text-bad">{m.error}</p>}{!m.live && (m.text || m.error) && <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[0.83rem] text-mute">{!!m.sources?.length && <span>Figures read from: {m.sources.join(', ')}</span>}<span className="flex gap-1 opacity-60 transition-opacity group-hover:opacity-100">{m.text && <button aria-label="Copy" title="Copy" className="p-1 hover:text-ink" onClick={() => { void navigator.clipboard.writeText(m.text); setCopied(i); setTimeout(() => setCopied(-1), 1500) }}>{copied === i ? <Check size={14} /> : <Copy size={14} />}</button>}{i === msgs.length - 1 && <button aria-label="Ask again" title="Ask again" className="p-1 hover:text-ink" onClick={() => void send(msgs[i - 1].text)}><RotateCcw size={14} /></button>}</span></div>}</div>)}<div ref={end} /></div></div><div className="px-4 pb-4 pt-2">{composer}</div></>}
    </section>
  </div>
}
