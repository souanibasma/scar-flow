/** Client state = a live copy of the PostgreSQL data. Every change goes through the server, which answers with the changed records. */
import { useMemo } from 'react'
import { create } from 'zustand'
import { toast } from 'sonner'
import type { Db } from './domain/types'
import { BusinessError, type Recorder } from './domain/commands'
import { api, ApiError } from './lib/api'

export interface Me { id: number; name: string; email: string; role: 'owner' | 'member'; hasPassword: boolean; google: boolean }
export interface AuthInfo { hasAccounts: boolean; google: boolean; email: boolean }
type Delta = Partial<Pick<Db, 'products' | 'variants' | 'stock' | 'orders' | 'carriers' | 'transfers' | 'expenses' | 'shortages' | 'movements' | 'audit' | 'settings'>> & { deleted: Record<string, string[]> }
interface S {
  db: Db; ready: boolean; auth: 'loading' | 'out' | 'in' | 'offline'; me: Me | null; authInfo: AuthInfo; busy: boolean; order: string | null; newOrder: boolean
  set: (p: Partial<S>) => void; boot: (to?: string) => Promise<void>; signOut: () => Promise<void>; reload: () => Promise<void>; poll: () => Promise<void>
  act: (f: (db: Db, c: Recorder) => void, ok?: string) => Promise<(string | null)[] | null>
}
const KEYED = ['products', 'variants', 'stock', 'orders', 'carriers', 'transfers', 'expenses', 'shortages'] as const
export const merge = (db: Db, d: Delta): Db => {
  const n = { ...db }
  for (const k of KEYED) {
    if (!d[k] && !d.deleted[k]) continue
    const t: Record<string, unknown> = { ...db[k], ...d[k] }
    for (const id of d.deleted[k] ?? []) delete t[id]
    ;(n as Record<string, unknown>)[k] = t
  }
  if (d.movements) n.movements = [...db.movements, ...d.movements]
  if (d.audit) n.audit = [...db.audit, ...d.audit]
  if (d.settings) n.settings = d.settings
  return n
}
export const useStore = create<S>((set, get) => ({
  db: null as unknown as Db, ready: false, auth: 'loading', me: null, authInfo: { hasAccounts: true, google: false, email: false }, busy: false, order: null, newOrder: false,
  set: p => set(p),
  boot: async to => {
    try {
      const s = await api<{ user: Me | null; hasAccounts: boolean; google: boolean; email: boolean }>('/auth/status')
      set({ authInfo: { hasAccounts: s.hasAccounts, google: s.google, email: s.email } })
      if (!s.user) return set({ auth: 'out', me: null, ready: false })
      await get().reload()
      set({ me: s.user, auth: 'in' })
      if (to !== undefined) window.history.replaceState(null, '', to.startsWith('/') && !to.startsWith('//') ? to : '/')
    } catch { set({ auth: 'offline' }) }
  },
  signOut: async () => { await api('/auth/logout', { body: {} }).catch(() => null); set({ auth: 'out', ready: false, me: null, order: null, newOrder: false }); window.history.replaceState(null, '', '/login') },
  reload: async () => {
    try { const db = await api<Db>('/state'); set(s => ({ db, ready: true, order: s.order && db.orders[s.order] ? s.order : null })) } catch (e) { if (e instanceof ApiError && e.status === 401) set({ auth: 'out', ready: false }); else throw e }
  },
  poll: async () => {
    const { auth, ready, busy, db } = get()
    if (auth !== 'in' || !ready || busy || document.hidden) return
    try { const { version } = await api<{ version: number }>('/version'); if (version !== get().db.version && db === get().db && !get().busy) await get().reload() } catch (e) { if (e instanceof ApiError && e.status === 401) set({ auth: 'out', ready: false }) }
  },
  act: async (f, ok) => {
    if (get().busy) return null
    const c: Recorder = { commands: [] }
    try {
      f(get().db, c)
      if (!c.commands.length) return []
      set({ busy: true })
      const r = await api<{ results: (string | null)[]; delta: Delta; version: number }>('/commands', { body: { key: crypto.randomUUID?.() ?? `${Date.now()}-${Math.random()}`, commands: c.commands } })
      const before = get().db
      set({ db: { ...merge(before, r.delta), version: r.version }, busy: false })
      if (r.version !== before.version + 1) void get().reload() // someone else changed data meanwhile
      if (ok) toast.success(ok)
      return r.results
    } catch (e) {
      set({ busy: false })
      if (e instanceof ApiError && e.status === 401) set({ auth: 'out', ready: false })
      else toast.error(e instanceof BusinessError || e instanceof ApiError ? e.message : 'Unexpected error. Nothing was saved.')
      if (!(e instanceof BusinessError || e instanceof ApiError)) console.error(e)
      return null
    }
  },
}))
export const useDb = () => useStore(s => s.db)
export const useAct = () => useStore(s => s.act)
/** Memoized calculation over the current data. */
export function useCalc<T>(f: (db: Db) => T, deps: unknown[] = []): T {
  const db = useDb()
  // eslint-disable-next-line react-hooks/exhaustive-deps
  return useMemo(() => f(db), [db, ...deps])
}
export const openOrder = (id: string) => useStore.getState().set({ order: id })
/** Runs a non-command API call with the usual error toast. */
export async function attempt<T>(f: () => Promise<T>, ok?: string): Promise<T | null> {
  try { const r = await f(); if (ok) toast.success(ok); return r } catch (e) { toast.error(e instanceof ApiError ? e.message : 'Unexpected error'); return null }
}
