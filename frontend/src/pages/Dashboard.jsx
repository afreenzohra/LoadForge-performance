import { Link } from 'react-router-dom'
import { api } from '../services/api'
import { useAsync } from '../hooks/hooks'
import { Empty, ErrorBox, fmt, fmtDate, Loading, PageHeader, Section, StatCard, StatusBadge, Verdict } from '../components/ui'
import { RpsBars, StatusPie, TrendChart } from '../charts/charts'

export default function Dashboard() {
  const { data: d, error, loading, reload } = useAsync(() => api.dashboard(), [])
  if (loading && !d) return <Loading />
  if (error) return <ErrorBox error={error} onRetry={reload} />
  const pie = { Completed: d.successful_runs, Failed: d.failed_runs, Cancelled: d.cancelled_runs }
  return (
    <>
      <PageHeader title="Dashboard" subtitle="Aggregated from real k6 executions" actions={<Link to="/new" className="btn-primary">New test</Link>} />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        <StatCard label="Total tests" value={d.total_tests} hint={d.running_runs ? `${d.running_runs} in progress` : undefined} />
        <StatCard label="Successful runs" value={d.successful_runs} tone="good" hint={`${d.thresholds_passed_runs} passed thresholds`} />
        <StatCard label="Failed runs" value={d.failed_runs} tone={d.failed_runs ? 'bad' : undefined} hint={`${d.thresholds_failed_runs} breached thresholds`} />
        <StatCard label="Avg response time" value={fmt(d.avg_response_ms, 1, ' ms')} />
        <StatCard label="P95 latency" value={fmt(d.p95_ms, 1, ' ms')} hint="avg of runs" />
        <StatCard label="P99 latency" value={fmt(d.p99_ms, 1, ' ms')} hint="avg of runs" />
        <StatCard label="Requests / sec" value={fmt(d.requests_per_second, 1)} hint="avg across runs" />
        <StatCard label="HTTP error %" value={fmt(d.error_pct, 2, '%')} tone={d.error_pct > 1 ? 'bad' : undefined} />
        <StatCard label="Total requests" value={fmt(d.total_requests, 0)} />
      </div>
      {d.trend.length === 0 ? (
        <Section title="Getting started" className="mt-6"><Empty>No completed tests yet. <Link className="text-brand-600 underline" to="/new">Run your first performance test</Link>.</Empty></Section>
      ) : (
        <div className="mt-6 grid gap-6 lg:grid-cols-3">
          <Section title="Latency per run (ms)" className="lg:col-span-2"><TrendChart data={d.trend} /></Section>
          <Section title="Run outcomes"><StatusPie codes={pie} colors={{ Completed: '#10b981', Failed: '#ef4444', Cancelled: '#f59e0b' }} /></Section>
          <Section title="Throughput per run" className="lg:col-span-3"><RpsBars data={d.trend} /></Section>
        </div>
      )}
      <Section title="Recent test executions" className="mt-6" actions={<Link to="/history" className="text-sm text-brand-600">View all</Link>}>
        {d.recent.length === 0 ? <Empty>Nothing here yet.</Empty> : (
          <div className="overflow-x-auto"><table className="w-full">
            <thead><tr><th className="th">Application</th><th className="th">Profile</th><th className="th">Status</th><th className="th">P95</th><th className="th">Errors</th><th className="th">Thresholds</th><th className="th">Started</th></tr></thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {d.recent.map((r) => (
                <tr key={r.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/50">
                  <td className="td"><Link className="font-medium text-brand-600" to={r.status === 'running' || r.status === 'pending' ? `/execution/${r.id}` : `/results/${r.id}`}>{r.app_name}</Link></td>
                  <td className="td capitalize">{r.profile}</td><td className="td"><StatusBadge status={r.status} /></td>
                  <td className="td">{fmt(r.p95_ms, 0, ' ms')}</td><td className="td">{fmt(r.error_pct, 2, '%')}</td>
                  <td className="td"><Verdict passed={r.thresholds_passed === null ? null : !!r.thresholds_passed} /></td>
                  <td className="td text-slate-500">{fmtDate(r.created_at)}</td>
                </tr>
              ))}
            </tbody></table></div>
        )}
      </Section>
    </>
  )
}
