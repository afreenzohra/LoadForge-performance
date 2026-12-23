import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, draftStore, emptyDraft, errorMessage } from '../services/api'
import { useAsync, useToast } from '../hooks/hooks'
import { Empty, ErrorBox, fmt, fmtDate, Loading, PageHeader, Section, StatusBadge, Verdict } from '../components/ui'

export function rerun(run, nav) {
  const c = run.config || {}
  const clean = (h) => Object.fromEntries(Object.entries(h || {}).filter(([, v]) => v !== '***'))
  const auth = { ...emptyDraft().auth, ...(c.auth || {}), token: undefined, password: undefined }
  draftStore.set({ ...emptyDraft(), ...c, headers: clean(c.headers), auth, endpoints: (c.endpoints || []).map((e) => ({ ...e, headers: clean(e.headers) })), authorization_confirmed: false })
  nav('/configure')
}

export default function History() {
  const nav = useNavigate()
  const toast = useToast()
  const [status, setStatus] = useState('')
  const [q, setQ] = useState('')
  const { data, error, loading, reload } = useAsync(() => api.listTests({ status: status || undefined, q: q || undefined, limit: 200 }), [status, q])
  const del = async (r) => {
    if (!window.confirm(`Delete test "${r.app_name}" and its results?`)) return
    try { await api.deleteTest(r.id); toast.push('success', 'Deleted'); reload() } catch (e) { toast.push('error', errorMessage(e)) }
  }
  const redo = async (r) => { try { rerun(await api.getTest(r.id), nav) } catch (e) { toast.push('error', errorMessage(e)) } }
  return (
    <>
      <PageHeader title="Test History" subtitle="Every execution is stored locally in SQLite" />
      <Section title="Executions" actions={<div className="flex gap-2">
        <input className="input w-48" placeholder="Search name / URL" aria-label="Search" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="input w-36" aria-label="Status filter" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All statuses</option>{['pending', 'running', 'completed', 'failed', 'cancelled'].map((s) => <option key={s}>{s}</option>)}</select></div>}>
        {loading && !data ? <Loading /> : error ? <ErrorBox error={error} onRetry={reload} /> : data.length === 0 ? <Empty>No tests match.</Empty> : (
          <div className="overflow-x-auto"><table className="w-full">
            <thead><tr>{['Application', 'Type', 'Profile', 'Status', 'Requests', 'Avg', 'P95', 'P99', 'Errors', 'Thresholds', 'Date', ''].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">{data.map((r) => (
              <tr key={r.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/50">
                <td className="td"><Link className="font-medium text-brand-600" to={['running', 'pending'].includes(r.status) ? `/execution/${r.id}` : `/results/${r.id}`}>{r.app_name}</Link><div className="max-w-[220px] truncate text-xs text-slate-400">{r.target_url}</div></td>
                <td className="td text-xs">{r.app_type}</td><td className="td capitalize">{r.profile}</td><td className="td"><StatusBadge status={r.status} /></td>
                <td className="td">{fmt(r.total_requests, 0)}</td><td className="td">{fmt(r.avg_ms, 0)}</td><td className="td">{fmt(r.p95_ms, 0)}</td><td className="td">{fmt(r.p99_ms, 0)}</td><td className="td">{fmt(r.error_pct, 2, '%')}</td>
                <td className="td"><Verdict passed={r.thresholds_passed === null ? null : !!r.thresholds_passed} /></td><td className="td whitespace-nowrap text-xs text-slate-500">{fmtDate(r.created_at)}</td>
                <td className="td whitespace-nowrap"><button className="text-brand-600" onClick={() => redo(r)}>Re-run</button>{!['running', 'pending'].includes(r.status) && <button className="ml-3 text-red-600" onClick={() => del(r)}>Delete</button>}</td></tr>))}</tbody></table></div>)}
      </Section>
    </>
  )
}
