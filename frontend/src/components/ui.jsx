import { useEffect, useState } from 'react'
import { ToastContext } from '../hooks/hooks'

export const fmt = (v, d = 1, unit = '') => (v === null || v === undefined ? '-' : `${Number(v).toLocaleString(undefined, { maximumFractionDigits: d })}${unit}`)
export const fmtDate = (s) => (s ? new Date(s).toLocaleString() : '-')
export const fmtDur = (s) => { s = Math.round(s || 0); return s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s}s` }

export function Spinner({ className = 'h-5 w-5' }) {
  return <span className={`inline-block animate-spin rounded-full border-2 border-current border-t-transparent ${className}`} role="status" aria-label="Loading" />
}
export function Loading({ text = 'Loading...' }) {
  return <div className="flex items-center justify-center gap-3 p-16 text-slate-500"><Spinner /> {text}</div>
}
export function ErrorBox({ error, onRetry }) {
  const msg = typeof error === 'string' ? error : (error?.response?.data?.detail || error?.message || 'Something went wrong')
  return (
    <div className="rounded-lg border border-red-300 bg-red-50 p-4 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
      {typeof msg === 'string' ? msg : JSON.stringify(msg)}
      {onRetry && <button className="ml-3 underline" onClick={onRetry}>Retry</button>}
    </div>
  )
}

const STATUS = {
  pending: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300',
  running: 'bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300',
  completed: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300',
  failed: 'bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300',
  cancelled: 'bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300',
}
export function StatusBadge({ status }) {
  return <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold capitalize ${STATUS[status] || STATUS.pending}`}>
    {status === 'running' && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-current" />}{status}</span>
}
export function Verdict({ passed }) {
  if (passed === null || passed === undefined) return <span className="text-slate-400">-</span>
  return <span className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${passed ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300' : 'bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300'}`}>{passed ? 'PASS' : 'FAIL'}</span>
}

export function StatCard({ label, value, hint, tone }) {
  const color = tone === 'bad' ? 'text-red-600 dark:text-red-400' : tone === 'good' ? 'text-emerald-600 dark:text-emerald-400' : ''
  return (
    <div className="card p-4">
      <div className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">{label}</div>
      <div className={`mt-1 text-2xl font-bold ${color}`}>{value}</div>
      {hint && <div className="mt-0.5 text-xs text-slate-500">{hint}</div>}
    </div>
  )
}
export function Section({ title, actions, children, className = '' }) {
  return (
    <section className={`card ${className}`}>
      <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3 dark:border-slate-800">
        <h2 className="text-sm font-semibold">{title}</h2>{actions}
      </div>
      <div className="p-4">{children}</div>
    </section>
  )
}
export function PageHeader({ title, subtitle, actions }) {
  return (
    <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
      <div><h1 className="text-2xl font-bold">{title}</h1>{subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}</div>
      <div className="flex gap-2">{actions}</div>
    </div>
  )
}
export function ProgressBar({ value, tone = 'brand' }) {
  return (
    <div className="h-3 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800" role="progressbar" aria-valuenow={Math.round(value)} aria-valuemin={0} aria-valuemax={100}>
      <div className={`h-full rounded-full transition-all duration-500 ${tone === 'brand' ? 'bg-brand-600' : 'bg-emerald-500'}`} style={{ width: `${Math.min(value, 100)}%` }} />
    </div>
  )
}
export function Empty({ children }) { return <div className="p-10 text-center text-sm text-slate-500">{children}</div> }

export function Toasts({ children }) {
  const [items, setItems] = useState([])
  const push = (type, message) => {
    const id = Math.random()
    setItems((s) => [...s, { id, type, message }])
    setTimeout(() => setItems((s) => s.filter((i) => i.id !== id)), type === 'error' ? 8000 : 4000)
  }
  useEffect(() => {}, [])
  const tone = { success: 'bg-emerald-600', error: 'bg-red-600', info: 'bg-slate-800' }
  return (
    <ToastContext.Provider value={{ push }}>
      {children}
      <div className="fixed bottom-4 right-4 z-50 flex w-80 flex-col gap-2" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={`rounded-lg px-4 py-3 text-sm text-white shadow-lg ${tone[t.type] || tone.info}`}>{t.message}</div>
        ))}
      </div>
    </ToastContext.Provider>
  )
}
