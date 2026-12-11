import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { Link, Navigate, Route, Routes, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { ArrowLeft, Check, CircleAlert, Eye, EyeOff, Hourglass, MailCheck } from 'lucide-react'
import { Button, cx } from '../components/ui'
import { api, ApiError } from '../lib/api'
import { useStore } from '../store'

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/
const pwProblem = (p: string) => (p.length < 10 ? 'Use at least 10 characters' : !/[A-Za-z]/.test(p) || !/[^A-Za-z]/.test(p) ? 'Mix letters with numbers or symbols' : '')
const GOOGLE_ERRORS: Record<string, string> = { google_cancelled: 'Google sign-in was cancelled.', google_expired: 'The Google sign-in took too long. Please try again.', google_failed: 'Google could not confirm your identity. Please try again.', google_mismatch: 'This email is linked to another Google account.', disabled: 'This account has been disabled by the owner.' }
const errorText = (e: unknown) => (e instanceof ApiError ? (e.status === 422 ? 'Check the highlighted fields.' : e.message) : 'Something went wrong. Please try again.')

function Shell({ title, sub, children, foot }: { title: string; sub?: ReactNode; children: ReactNode; foot?: ReactNode }) {
  useEffect(() => { document.title = `${title} · SCAR FLOW` }, [title])
  return <div className="grid min-h-screen lg:grid-cols-[1.05fr_1fr]">
    <div className="relative hidden flex-col justify-between overflow-hidden bg-ink p-12 text-white lg:flex"><div><img src="/scar-logo.png" alt="SCAR" className="h-9 invert" /><span className="mt-2 block tracking-[0.42em] text-steel">FLOW</span></div><div><p className="wide max-w-lg text-[2.4rem] leading-[1.05]">Know where your money is, where your products are, and how you win.</p><ul className="mt-8 space-y-2.5 text-[#b9b9b4]">{['Every dinar followed from the customer to your hands', 'Stock that can never be sold twice', 'Your Shopify orders, products and inventory in one place'].map(x => <li key={x} className="flex items-center gap-2.5"><Check size={15} className="text-white" />{x}</li>)}</ul></div><p className="text-[0.85rem] text-[#8f8f89]">Private business data. Access is reserved to approved accounts.</p></div>
    <div className="flex flex-col bg-white"><div className="flex items-center justify-between p-6 lg:hidden"><img src="/scar-logo.png" alt="SCAR" className="h-7" /></div><div className="grid flex-1 place-items-center px-6 pb-10"><div className="rise w-full max-w-[380px]"><h1 className="text-[1.6rem] font-semibold tracking-tight">{title}</h1>{sub && <p className="mt-1.5 text-sub">{sub}</p>}<div className="mt-7">{children}</div>{foot && <div className="mt-7 border-t border-line pt-5 text-center text-sub">{foot}</div>}</div></div></div>
  </div>
}
function Input({ label, error, type = 'text', value, onChange, autoComplete, autoFocus, right }: { label: string; error?: string; type?: string; value: string; onChange: (v: string) => void; autoComplete?: string; autoFocus?: boolean; right?: ReactNode }) {
  const id = `f-${label.replace(/\W+/g, '-').toLowerCase()}`
  return <div><div className="mb-1 flex items-baseline justify-between"><label htmlFor={id} className="text-[0.9rem] font-medium">{label}</label>{right}</div><input id={id} type={type} value={value} autoFocus={autoFocus} autoComplete={autoComplete} aria-invalid={!!error} aria-describedby={error ? `${id}-e` : undefined} onChange={e => onChange(e.target.value)} className={cx('field !h-11 !text-[1rem]', error && '!border-bad')} />{error && <p id={`${id}-e`} className="mt-1 text-[0.85rem] text-bad">{error}</p>}</div>
}
function Password({ label = 'Password', value, onChange, error, autoComplete, right, autoFocus }: { label?: string; value: string; onChange: (v: string) => void; error?: string; autoComplete: string; right?: ReactNode; autoFocus?: boolean }) {
  const [show, setShow] = useState(false), id = `f-${label.replace(/\W+/g, '-').toLowerCase()}`
  return <div><div className="mb-1 flex items-baseline justify-between"><label htmlFor={id} className="text-[0.9rem] font-medium">{label}</label>{right}</div><div className="relative"><input id={id} type={show ? 'text' : 'password'} value={value} autoFocus={autoFocus} autoComplete={autoComplete} aria-invalid={!!error} onChange={e => onChange(e.target.value)} className={cx('field !h-11 !pe-11 !text-[1rem]', error && '!border-bad')} /><button type="button" onClick={() => setShow(!show)} aria-label={show ? 'Hide password' : 'Show password'} aria-pressed={show} className="absolute end-1 top-1/2 grid h-9 w-9 -translate-y-1/2 place-items-center text-mute hover:text-ink">{show ? <EyeOff size={17} /> : <Eye size={17} />}</button></div>{error && <p className="mt-1 text-[0.85rem] text-bad">{error}</p>}</div>
}
function Strength({ value }: { value: string }) {
  const n = [value.length >= 10, /[A-Za-z]/.test(value) && /[^A-Za-z]/.test(value), value.length >= 14, /[^A-Za-z0-9]/.test(value)].filter(Boolean).length
  if (!value) return null
  return <div className="mt-2" aria-live="polite"><div className="flex gap-1">{[0, 1, 2, 3].map(i => <span key={i} className={cx('h-1 flex-1 transition-colors', i < n ? (n < 2 ? 'bg-bad' : n < 4 ? 'bg-[#d08a1d]' : 'bg-good') : 'bg-line')} />)}</div><p className="mt-1 text-[0.82rem] text-mute">{n < 2 ? 'Weak' : n < 4 ? 'Good' : 'Strong'} password</p></div>
}
const Alert = ({ tone, children }: { tone: 'bad' | 'good' | 'info'; children: ReactNode }) => <div role={tone === 'bad' ? 'alert' : 'status'} className={cx('rise mb-5 flex gap-2.5 px-3.5 py-3 text-[0.92rem]', { bad: 'bg-bad-bg text-bad', good: 'bg-good-bg text-good', info: 'bg-plane text-sub' }[tone])}>{tone === 'bad' ? <CircleAlert size={17} className="mt-0.5 shrink-0" /> : tone === 'good' ? <Check size={17} className="mt-0.5 shrink-0" /> : <Hourglass size={17} className="mt-0.5 shrink-0" />}<span>{children}</span></div>
function Google({ label, mode }: { label: string; mode: 'login' | 'signup' }) {
  const on = useStore(s => s.authInfo.google)
  return <div><a href={on ? `/api/auth/google/start?mode=${mode}` : undefined} aria-disabled={!on} title={on ? undefined : 'Google sign-in is not configured on the server yet'} className={cx('flex h-11 items-center justify-center gap-3 border border-line text-[0.97rem] font-medium transition-colors', on ? 'hover:border-ink' : 'cursor-not-allowed opacity-50')}><svg width="18" height="18" viewBox="0 0 48 48" aria-hidden><path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z" /><path fill="#FF3D00" d="M6.3 14.7l6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" /><path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z" /><path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.1-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z" /></svg>{label}</a>{!on && <p className="mt-1.5 text-center text-[0.82rem] text-mute">Available once the owner adds the Google keys on the server.</p>}<div className="my-6 flex items-center gap-3 text-[0.85rem] text-mute"><span className="h-px flex-1 bg-line" />or with your email<span className="h-px flex-1 bg-line" /></div></div>
}
const Pending = () => <Shell title="Waiting for approval" sub="Your account was created."><div className="flex gap-3 bg-plane p-4"><Hourglass size={20} className="mt-0.5 shrink-0" /><p className="text-sub">For privacy, the owner of SCAR FLOW must approve every new account. You will be able to sign in as soon as it is done.</p></div><Link to="/login" className="mt-6 inline-flex items-center gap-1.5 font-medium underline-offset-2 hover:underline"><ArrowLeft size={15} />Back to sign in</Link></Shell>

function Login() {
  const [sp] = useSearchParams(), nav = useNavigate(), loc = useLocation(), [email, setEmail] = useState(''), [pw, setPw] = useState(''), [err, setErr] = useState(GOOGLE_ERRORS[sp.get('error') ?? ''] ?? ''), [busy, setBusy] = useState(false), [touched, setTouched] = useState(false)
  if (sp.get('pending')) return <Pending />
  const go = async (e: FormEvent) => {
    e.preventDefault(); setTouched(true); setErr('')
    if (!EMAIL.test(email) || !pw) return
    setBusy(true)
    try { const r = await api<{ status: string }>('/auth/login', { body: { email, password: pw } }); if (r.status === 'pending') nav('/login?pending=1'); else await useStore.getState().boot((loc.state as { from?: string } | null)?.from) } catch (x) { setErr(errorText(x)) } finally { setBusy(false) }
  }
  return <Shell title="Sign in" sub="Welcome back to SCAR FLOW." foot={<>New here? <Link to="/signup" className="font-medium text-ink underline underline-offset-2">Create an account</Link></>}>
    {sp.get('reset') && <Alert tone="good">Your password was changed. Sign in with the new one.</Alert>}{err && <Alert tone="bad">{err}</Alert>}
    <Google label="Continue with Google" mode="login" />
    <form noValidate onSubmit={go} className="space-y-4"><Input label="Email" type="email" autoComplete="username" autoFocus value={email} onChange={setEmail} error={touched && !EMAIL.test(email) ? 'Enter a valid email address' : undefined} /><Password value={pw} onChange={setPw} autoComplete="current-password" error={touched && !pw ? 'Enter your password' : undefined} right={<Link to="/forgot-password" className="text-[0.87rem] text-sub underline-offset-2 hover:text-ink hover:underline">Forgot password?</Link>} /><Button variant="primary" type="submit" className="!h-11 w-full !text-[1rem]" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</Button></form>
  </Shell>
}
function Signup() {
  const nav = useNavigate(), first = !useStore(s => s.authInfo.hasAccounts), [f, setF] = useState({ name: '', email: '', pw: '', pw2: '' }), [err, setErr] = useState(''), [busy, setBusy] = useState(false), [touched, setTouched] = useState(false)
  const v = { name: !f.name.trim() ? 'Enter your name' : '', email: !EMAIL.test(f.email) ? 'Enter a valid email address' : '', pw: pwProblem(f.pw), pw2: f.pw2 !== f.pw ? 'The two passwords are different' : '' }
  const go = async (e: FormEvent) => {
    e.preventDefault(); setTouched(true); setErr('')
    if (Object.values(v).some(Boolean)) return
    setBusy(true)
    try { const r = await api<{ status: string }>('/auth/signup', { body: { name: f.name, email: f.email, password: f.pw } }); if (r.status === 'pending') nav('/login?pending=1'); else await useStore.getState().boot('/') } catch (x) { setErr(errorText(x)) } finally { setBusy(false) }
  }
  const up = (k: keyof typeof f) => (x: string) => setF({ ...f, [k]: x })
  return <Shell title={first ? 'Create the owner account' : 'Create an account'} sub={first ? 'This first account manages SCAR FLOW and approves the others.' : 'The owner will approve your account before you can see any data.'} foot={<>Already have an account? <Link to="/login" className="font-medium text-ink underline underline-offset-2">Sign in</Link></>}>
    {err && <Alert tone="bad">{err}</Alert>}<Google label="Sign up with Google" mode="signup" />
    <form noValidate onSubmit={go} className="space-y-4"><Input label="Full name" autoComplete="name" autoFocus value={f.name} onChange={up('name')} error={touched ? v.name : undefined} /><Input label="Email" type="email" autoComplete="email" value={f.email} onChange={up('email')} error={touched ? v.email : undefined} /><div><Password value={f.pw} onChange={up('pw')} autoComplete="new-password" error={touched ? v.pw : undefined} /><Strength value={f.pw} /></div><Password label="Confirm password" value={f.pw2} onChange={up('pw2')} autoComplete="new-password" error={touched ? v.pw2 : undefined} /><Button variant="primary" type="submit" className="!h-11 w-full !text-[1rem]" disabled={busy}>{busy ? 'Creating…' : 'Create account'}</Button><p className="text-center text-[0.82rem] text-mute">At least 10 characters, mixing letters with numbers or symbols.</p></form>
  </Shell>
}
function Forgot() {
  const [email, setEmail] = useState(''), [sent, setSent] = useState<null | boolean>(null), [err, setErr] = useState(''), [busy, setBusy] = useState(false), [touched, setTouched] = useState(false)
  const go = async (e: FormEvent) => { e.preventDefault(); setTouched(true); setErr(''); if (!EMAIL.test(email)) return; setBusy(true); try { setSent((await api<{ emailConfigured: boolean }>('/auth/forgot', { body: { email } })).emailConfigured) } catch (x) { setErr(errorText(x)) } finally { setBusy(false) } }
  if (sent !== null) return <Shell title="Check your inbox" foot={<Link to="/login" className="inline-flex items-center gap-1.5 font-medium text-ink"><ArrowLeft size={15} />Back to sign in</Link>}><div className="flex gap-3 bg-plane p-4"><MailCheck size={20} className="mt-0.5 shrink-0" /><p className="text-sub">If an account exists for <b className="text-ink">{email}</b>, a link to choose a new password has been sent. It is valid for one hour.{!sent && ' Email sending is not configured on this computer yet: the link was written in the SCAR FLOW server window.'}</p></div></Shell>
  return <Shell title="Forgot your password?" sub="Enter your email and we will send you a link to choose a new one." foot={<Link to="/login" className="inline-flex items-center gap-1.5 font-medium text-ink"><ArrowLeft size={15} />Back to sign in</Link>}>{err && <Alert tone="bad">{err}</Alert>}<form noValidate onSubmit={go} className="space-y-4"><Input label="Email" type="email" autoComplete="email" autoFocus value={email} onChange={setEmail} error={touched && !EMAIL.test(email) ? 'Enter a valid email address' : undefined} /><Button variant="primary" type="submit" className="!h-11 w-full !text-[1rem]" disabled={busy}>{busy ? 'Sending…' : 'Send the link'}</Button></form></Shell>
}
function ResetPage() {
  const [sp] = useSearchParams(), nav = useNavigate(), token = sp.get('token') ?? '', [pw, setPw] = useState(''), [pw2, setPw2] = useState(''), [err, setErr] = useState(''), [busy, setBusy] = useState(false), [touched, setTouched] = useState(false)
  const v = { pw: pwProblem(pw), pw2: pw2 !== pw ? 'The two passwords are different' : '' }
  const go = async (e: FormEvent) => { e.preventDefault(); setTouched(true); setErr(''); if (v.pw || v.pw2) return; setBusy(true); try { await api('/auth/reset', { body: { token, password: pw } }); nav('/login?reset=1') } catch (x) { setErr(errorText(x)) } finally { setBusy(false) } }
  if (!token) return <Navigate to="/forgot-password" replace />
  return <Shell title="Choose a new password" sub="You will be signed out on every other device." foot={<Link to="/login" className="inline-flex items-center gap-1.5 font-medium text-ink"><ArrowLeft size={15} />Back to sign in</Link>}>{err && <Alert tone="bad">{err} {err.includes('expired') && <Link className="underline" to="/forgot-password">Ask for a new link</Link>}</Alert>}<form noValidate onSubmit={go} className="space-y-4"><div><Password label="New password" autoFocus value={pw} onChange={setPw} autoComplete="new-password" error={touched ? v.pw : undefined} /><Strength value={pw} /></div><Password label="Confirm new password" value={pw2} onChange={setPw2} autoComplete="new-password" error={touched ? v.pw2 : undefined} /><Button variant="primary" type="submit" className="!h-11 w-full !text-[1rem]" disabled={busy}>{busy ? 'Saving…' : 'Save the new password'}</Button></form></Shell>
}
/** Routes for visitors who are not signed in. Any other address leads to sign-in, then back where they wanted to go. */
export function AuthRoutes() {
  const loc = useLocation(), hasAccounts = useStore(s => s.authInfo.hasAccounts)
  return <Routes><Route path="/login" element={<Login />} /><Route path="/signup" element={<Signup />} /><Route path="/forgot-password" element={<Forgot />} /><Route path="/reset-password" element={<ResetPage />} /><Route path="*" element={<Navigate to={hasAccounts ? '/login' : '/signup'} replace state={{ from: loc.pathname + loc.search }} />} /></Routes>
}
export { pwProblem, Password, Strength, Alert }
