/** Discrete-event simulation of N one-unit orders on the same variant (illustration; the proof is in backend/tests/test_concurrency.py). */
export interface SimResult { accepted: number; rejected: number; oversold: number; final: number; results: ('ok' | 'ko' | 'oversold')[] }
export function simulate(stock: number, n: number, overlap: number, seed: number): { naive: SimResult; atomic: SimResult } {
  let s = seed * 7919 + 17
  const r = () => { s = (s * 1664525 + 1013904223) % 4294967296; return s / 4294967296 }
  // Each order reads at t and writes at t + latency; overlap stretches the latency relative to arrivals.
  const reqs = Array.from({ length: n }, (_, i) => ({ i, read: i, write: i + 0.5 + r() * overlap * 8 }))
  const ev = reqs.flatMap(q => [{ t: q.read, i: q.i, w: false }, { t: q.write, i: q.i, w: true }]).sort((a, b) => a.t - b.t)
  let cur = stock
  const seen: number[] = [], naive: SimResult['results'] = Array(n).fill('ko')
  for (const e of ev) {
    if (!e.w) seen[e.i] = cur
    else if (seen[e.i] >= 1) { naive[e.i] = cur >= 1 ? 'ok' : 'oversold'; cur-- }
  }
  let left = stock
  const atomic: SimResult['results'] = reqs.map(() => (left >= 1 ? (left--, 'ok') : 'ko'))
  const sum = (x: SimResult['results'], final: number): SimResult => ({ results: x, final, accepted: x.filter(k => k !== 'ko').length, rejected: x.filter(k => k === 'ko').length, oversold: x.filter(k => k === 'oversold').length })
  return { naive: sum(naive, cur), atomic: sum(atomic, left) }
}
