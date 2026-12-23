import { useState } from 'react'
import { Link, Navigate, useParams } from 'react-router-dom'
import { api, errorMessage } from '../services/api'
import { useAsync, useToast } from '../hooks/hooks'
import { Empty, ErrorBox, fmt, fmtDate, Loading, PageHeader, Section, Spinner, StatCard, StatusBadge, Verdict } from '../components/ui'
import { EndpointBars, ErrorChart, LatencyChart, StatusPie, ThroughputChart } from '../charts/charts'

const SEV = { high: 'bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300', medium: 'bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300', low: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300' }

export default function Results() {
  const { id } = useParams()
  const { data: latest, loading } = useAsync(async () => (id ? null : (await api.listTests({ limit: 1 }))[0] || false), [id])
  if (!id) {
    if (loading) return <Loading />
    if (latest) return <Navigate to={`/results/${latest.id}`} replace />
    return <><PageHeader title="Results & Analytics" /><Empty>No test results yet. <Link to="/new" className="text-brand-600 underline">Run a test</Link>.</Empty></>
  }
  return <Detail id={id} />
}

function Detail({ id }) {
  const toast = useToast()
  const { data: r, error, loading, reload } = useAsync(() => api.getTest(id), [id])
  const [ai, setAi] = useState({ busy: false })
  const [script, setScript] = useState(null)
  if (loading && !r) return <Loading />
  if (error) return <ErrorBox error={error} onRetry={reload} />
  const a = r.analysis
  const s = a?.summary
  const insights = ai.data || r.ai_insights
  const runAi = async () => {
    setAi({ busy: true })
    try { setAi({ busy: false, data: await api.insights(id) }) } catch (e) { setAi({ busy: false, error: errorMessage(e) }); toast.push('error', errorMessage(e)) }
  }
  const dl = (f) => api.downloadReport(id, f).catch((e) => toast.push('error', errorMessage(e)))
  const active = ['pending', 'running'].includes(r.status)
  return (
    <>
      <PageHeader title={r.app_name} subtitle={`${r.target_url} - ${r.profile} test - ${fmtDate(r.started_at || r.created_at)}`}
        actions={<>{active ? <Link to={`/execution/${id}`} className="btn-primary">Watch live</Link> : ['pdf', 'csv', 'json'].map((f) => <button key={f} className="btn-ghost uppercase" onClick={() => dl(f)}>{f}</button>)}</>} />
      <div className="mb-6 flex flex-wrap items-center gap-3"><StatusBadge status={r.status} />{a && <><span className="text-sm text-slate-500">Thresholds:</span><Verdict passed={a.thresholds_passed} /></>}
        {r.status === 'cancelled' && a && <span className="text-sm text-amber-600">Partial results (run was cancelled)</span>}</div>
      {r.error_message && r.status !== 'completed' && <div className="mb-6"><ErrorBox error={r.error_message} /></div>}
      {!a ? <Empty>No performance data was collected for this run.</Empty> : <>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-6">
          <StatCard label="Total requests" value={fmt(s.total_requests, 0)} hint={`${fmt(s.total_iterations, 0)} iterations`} />
          <StatCard label="Requests / sec" value={fmt(s.rps, 1)} hint={`peak ${s.peak_vus} VUs`} />
          <StatCard label="Avg" value={fmt(s.avg_ms, 1, ' ms')} hint={`median ${fmt(s.median_ms, 1)} ms`} />
          <StatCard label="P95" value={fmt(s.p95_ms, 1, ' ms')} hint={`P90 ${fmt(s.p90_ms, 1)} ms`} />
          <StatCard label="P99" value={fmt(s.p99_ms, 1, ' ms')} hint={`max ${fmt(s.max_ms, 0)} ms`} />
          <StatCard label="Error rate" value={fmt(s.error_pct, 2, '%')} tone={s.error_pct > 0 ? 'bad' : 'good'} hint={`${s.failed_requests} failed`} />
        </div>
        <Section title="Threshold results" className="mt-6">
          <table className="w-full"><thead><tr><th className="th">Threshold</th><th className="th">Observed</th><th className="th">Required</th><th className="th">Result</th></tr></thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">{a.thresholds.map((t) => (
              <tr key={t.key}><td className="td font-medium">{t.name}</td><td className="td">{t.observed === null ? 'no data' : `${t.observed} ${t.unit}`}</td><td className="td">{t.operator} {t.limit} {t.unit}</td><td className="td"><Verdict passed={t.passed} /></td></tr>))}</tbody></table>
        </Section>
        <div className="mt-6 grid gap-6 lg:grid-cols-2">
          <Section title="Response time over time"><LatencyChart data={a.timeseries} /></Section>
          <Section title="Throughput & virtual users"><ThroughputChart data={a.timeseries} /></Section>
          <Section title="Error rate over time"><ErrorChart data={a.timeseries} /></Section>
          <Section title="HTTP status codes">{Object.keys(a.status_codes).length ? <StatusPie codes={a.status_codes} /> : <Empty>No HTTP responses (WebSocket run)</Empty>}</Section>
        </div>
        {a.endpoints.length > 0 && (
          <Section title="Endpoints" className="mt-6">
            {a.endpoints.length > 1 && <div className="mb-4"><EndpointBars endpoints={a.endpoints} /></div>}
            <div className="overflow-x-auto"><table className="w-full"><thead><tr>{['Endpoint', 'Requests', 'Avg', 'P95', 'P99', 'Max', 'Errors', 'Status codes'].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">{a.endpoints.map((e) => (
                <tr key={e.name}><td className="td font-mono text-xs">{e.name}</td><td className="td">{fmt(e.requests, 0)}</td><td className="td">{fmt(e.avg_ms)}</td><td className="td">{fmt(e.p95_ms)}</td><td className="td">{fmt(e.p99_ms)}</td><td className="td">{fmt(e.max_ms, 0)}</td>
                  <td className={`td ${e.error_pct > 0 ? 'text-red-600' : ''}`}>{e.error_pct}%</td><td className="td text-xs">{Object.entries(e.status_counts).map(([c, n]) => `${c}: ${n}`).join('  ')}</td></tr>))}</tbody></table></div>
          </Section>)}
        {a.websocket && (
          <Section title="WebSocket" className="mt-6"><div className="grid gap-4 sm:grid-cols-4">
            <StatCard label="Sessions" value={a.websocket.sessions} /><StatCard label="Msgs sent / received" value={`${a.websocket.messages_sent} / ${a.websocket.messages_received}`} />
            <StatCard label="Connect P95" value={fmt(a.websocket.connect_ms.p95_ms, 1, ' ms')} /><StatCard label="Message RTT P95" value={fmt(a.websocket.message_rtt_ms.p95_ms, 1, ' ms')} /></div></Section>)}
        {a.web_vitals && (
          <Section title="Browser web vitals" className="mt-6"><div className="grid gap-4 sm:grid-cols-4">{Object.entries(a.web_vitals).map(([k, v]) => <StatCard key={k} label={k.toUpperCase()} value={fmt(v.p95_ms, 2)} hint="p95" />)}</div></Section>)}
        <div className="mt-6 grid gap-6 lg:grid-cols-2">
          <Section title="Findings">{a.findings.length === 0 ? <p className="text-sm text-emerald-600">No issues detected.</p> : a.findings.map((f, i) => (
            <div key={i} className="mb-3 last:mb-0"><span className={`mr-2 rounded px-1.5 py-0.5 text-[11px] font-bold uppercase ${SEV[f.severity]}`}>{f.severity}</span><b className="text-sm">{f.title}</b><p className="mt-1 text-sm text-slate-500">{f.detail}</p></div>))}</Section>
          <Section title="Recommendations">{a.recommendations.map((x, i) => <div key={i} className="mb-3 last:mb-0"><b className="text-sm">{x.title}</b><p className="mt-1 text-sm text-slate-500">{x.detail}</p></div>)}</Section>
        </div>
        <Section title="Check results" className="mt-6">
          {a.checks.length === 0 ? <Empty>No checks recorded</Empty> : <table className="w-full"><thead><tr><th className="th">Check</th><th className="th">Passes</th><th className="th">Fails</th><th className="th">Pass %</th></tr></thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">{a.checks.map((c) => <tr key={c.name}><td className="td">{c.name}</td><td className="td">{c.passes}</td><td className="td">{c.fails}</td><td className="td">{c.pass_pct}%</td></tr>)}</tbody></table>}
        </Section>
        <Section title="AI performance insights (optional)" className="mt-6" actions={<button className="btn-ghost" onClick={runAi} disabled={ai.busy}>{ai.busy && <Spinner className="h-4 w-4" />}{insights ? 'Regenerate' : 'Analyse with AI'}</button>}>
          {ai.error && <ErrorBox error={ai.error} />}
          {!insights && !ai.error && <p className="text-sm text-slate-500">Optional. Sends only measured metrics (never credentials) to your configured LLM and keeps only insights that cite real evidence. The findings above work without it.</p>}
          {insights && <div className="space-y-3"><p className="text-sm">{insights.summary}</p>
            {insights.insights.map((i, k) => <div key={k} className="rounded-lg border border-slate-200 p-3 dark:border-slate-800"><b className="text-sm">{i.title}</b><p className="text-sm text-slate-500">{i.explanation}</p><p className="text-sm"><b>Suggestion:</b> {i.suggestion}</p>
              <p className="mt-1 text-xs text-slate-400">Evidence: {Object.entries(i.evidence_values).map(([k2, v]) => `${k2} = ${typeof v === 'object' ? JSON.stringify(v) : v}`).join('; ')}</p></div>)}
            {insights.dropped_unsupported > 0 && <p className="text-xs text-slate-400">{insights.dropped_unsupported} AI suggestion(s) were discarded because they had no supporting evidence.</p>}</div>}
        </Section>
      </>}
      <Section title="Generated k6 script" className="mt-6" actions={<button className="text-sm text-brand-600" onClick={async () => setScript(script === null ? await api.getScript(id).catch((e) => errorMessage(e)) : null)}>{script === null ? 'Show' : 'Hide'}</button>}>
        {script !== null ? <pre className="max-h-96 overflow-auto rounded-lg bg-slate-900 p-3 text-[11px] text-slate-200">{script}</pre> : <p className="text-sm text-slate-500">The exact script k6 executed for this run.</p>}
      </Section>
    </>
  )
}
