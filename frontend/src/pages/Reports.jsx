import { Link } from 'react-router-dom'
import { api, errorMessage } from '../services/api'
import { useAsync, useToast } from '../hooks/hooks'
import { Empty, ErrorBox, fmt, fmtDate, Loading, PageHeader, Section, StatusBadge, Verdict } from '../components/ui'

export default function Reports() {
  const toast = useToast()
  const { data, error, loading, reload } = useAsync(async () => (await api.listTests({ limit: 200 })).filter((r) => !['pending', 'running'].includes(r.status)), [])
  const dl = (id, f) => api.downloadReport(id, f).then(() => toast.push('success', `${f.toUpperCase()} report downloaded`)).catch((e) => toast.push('error', errorMessage(e)))
  return (
    <>
      <PageHeader title="Reports" subtitle="PDF, CSV and JSON reports include configuration, metrics, error analysis, thresholds and recommendations. Credentials are always redacted." />
      <Section title="Finished tests">
        {loading ? <Loading /> : error ? <ErrorBox error={error} onRetry={reload} /> : data.length === 0 ? <Empty>No finished tests yet. <Link to="/new" className="text-brand-600 underline">Run one</Link>.</Empty> : (
          <div className="overflow-x-auto"><table className="w-full"><thead><tr>{['Application', 'Status', 'P95', 'Errors', 'Thresholds', 'Date', 'Download'].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">{data.map((r) => (
              <tr key={r.id}><td className="td"><Link className="font-medium text-brand-600" to={`/results/${r.id}`}>{r.app_name}</Link></td><td className="td"><StatusBadge status={r.status} /></td>
                <td className="td">{fmt(r.p95_ms, 0, ' ms')}</td><td className="td">{fmt(r.error_pct, 2, '%')}</td><td className="td"><Verdict passed={r.thresholds_passed === null ? null : !!r.thresholds_passed} /></td>
                <td className="td text-xs text-slate-500">{fmtDate(r.created_at)}</td>
                <td className="td space-x-2">{['pdf', 'csv', 'json'].map((f) => <button key={f} className="btn-ghost px-2 py-1 text-xs uppercase" onClick={() => dl(r.id, f)}>{f}</button>)}</td></tr>))}</tbody></table></div>)}
      </Section>
    </>
  )
}
