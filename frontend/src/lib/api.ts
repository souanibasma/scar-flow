export class ApiError extends Error { status: number; constructor(status: number, message: string) { super(message); this.status = status } }
export async function api<T = unknown>(path: string, opt: { method?: string; body?: unknown } = {}): Promise<T> {
  let r: Response
  try { r = await fetch(`/api${path}`, { method: opt.method ?? (opt.body !== undefined ? 'POST' : 'GET'), headers: { 'X-ScarFlow': '1', ...(opt.body !== undefined ? { 'Content-Type': 'application/json' } : {}) }, body: opt.body !== undefined ? JSON.stringify(opt.body) : undefined, credentials: 'same-origin' }) } catch { throw new ApiError(0, 'The server cannot be reached. Nothing was saved.') }
  if (r.ok) return r.json()
  const d = await r.json().catch(() => null)
  throw new ApiError(r.status, typeof d?.detail === 'string' ? d.detail : r.status === 422 ? 'Some values are invalid. Check the form.' : r.status >= 500 ? 'The server is unavailable or had an error. Nothing was saved.' : `Request refused (${r.status})`)
}
export type ChatEvent = { type: 'start'; conversation: number } | { type: 'tool'; label: string } | { type: 'text'; text: string } | { type: 'done'; sources: string[] } | { type: 'error'; message: string }
export async function chatStream(question: string, conversation: number | null, on: (e: ChatEvent) => void, signal: AbortSignal) {
  const r = await fetch('/api/chat', { method: 'POST', headers: { 'X-ScarFlow': '1', 'Content-Type': 'application/json' }, body: JSON.stringify({ question, conversation_id: conversation }), signal, credentials: 'same-origin' })
  if (!r.ok || !r.body) throw new ApiError(r.status, 'The assistant is unavailable.')
  const rd = r.body.getReader(), dec = new TextDecoder()
  let buf = ''
  for (;;) {
    const { done, value } = await rd.read()
    if (done) break
    buf += dec.decode(value, { stream: true })
    let i
    while ((i = buf.indexOf('\n\n')) >= 0) { const line = buf.slice(0, i); buf = buf.slice(i + 2); if (line.startsWith('data: ')) on(JSON.parse(line.slice(6))) }
  }
}
