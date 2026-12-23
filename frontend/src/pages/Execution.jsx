import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, errorMessage } from '../services/api'
import { useAsync, usePolling, useToast } from '../hooks/hooks'
import { Empty, ErrorBox, fmt, fmtDur, Loading, PageHeader, ProgressBar, Section, Spinner, StatCard, StatusBadge } from '../components/ui'

const DONE = (r) => r && ['completed', 'failed', 'cancelled'].includes(r.status)

function Active() {
  const { data, loading } = useAsync(() => api.listTests({ limit: 20 }), [])
  if (loading) return <Loading />
  const active = (data || []).filter((r) => ['running', 'pending'].includes(r.status))
  return (
    <>
      <PageHeader title="Test Execution" subtitle="Live status of running tests" />
      <Section title="Active runs">
        {active.length === 0 ? <Empty>No tests are running. <Link to="/new" className="text-brand-600 underline">Start one</Link> or see <Link to="/history" className="text-brand-600 underline">history</Link>.</Empty> :
          active.map((r) => <Link key={r.id} to={`/execution/${r.id}`} className="flex items-center justify-between border-b border-slate-100 py-3 last:border-0 dark:border-slate-800"><span className="font-medium">{r.app_name}</span><StatusBadge status={r.status} /></Link>)}
      </Section>
    </>
  )
}

export default function Execution() {
  const { id } = useParams()
  return id ? <Run id={id} /> : <Active />
}

function Run({ id }) {
  const nav = useNavigate()
  const toast = useToast()
  const [cancelling, setCancelling] = useState(false)
  const [tick, setTick] = useState(0)
  const notified = useRef(false)
  const { data: run, error } = usePolling(() => api.getTest(id), 1000, DONE, [id])
  useEffect(() => { const t = setInterval(() => setTick((x) => x + 1), 1000); return () => clearInterval(t) }, [])
  useEffect(() => {
    if (!run || !DONE(run) || notified.current) return
    notified.current = true
    if (run.status === 'completed') { toast.push(run.thresholds_passed ? 'success' : 'error', run.thresholds_passed ? 'Test completed - all thresholds passed' : 'Test completed - thresholds FAILED'); setTimeout(() => nav(`/results/${id}`), 1500) }
    else if (run.status === 'failed') toast.push('error', 'Test failed to execute')
    else toast.push('info', 'Test cancelled')
  }, [run]) // eslint-disable-line react-hooks/exhaustive-deps
  if (error && !run) return <ErrorBox error={error} />
  if (!run) return <Loading />
  const started = run.started_at ? new Date(run.started_at).getTime() : null
  const end = run.finished_at ? new Date(run.finished_at).getTime() : Date.now()
  const elapsed = started ? (end - started) / 1000 : 0
  void tick
  const cancel = async () => {
    setCancelling(true)
    try { await api.cancelTest(id); toast.push('info', 'Cancelling...') } catch (e) { toast.push('error', errorMessage(e)); setCancelling(false) }
  }
  const active = ['pending', 'running'].includes(run.status)
  return (
    <>
      <PageHeader title="Test Execution" subtitle={`${run.app_name} - ${run.target_url}`} actions={active ? <button className="btn-danger" onClick={cancel} disabled={cancelling}>{cancelling && <Spinner className="h-4 w-4" />} Cancel test</button> : <Link to={`/results/${id}`} className="btn-primary">View results</Link>} />
      <Section title="Progress">
        <div className="mb-3 flex flex-wrap items-center gap-4"><StatusBadge status={run.status} />
          <span className="text-sm text-slate-500">Profile: <b className="capitalize">{run.profile}</b></span>
          <span className="text-sm text-slate-500">Elapsed: <b>{fmtDur(elapsed)}</b> / planned ~{fmtDur(run.planned_duration_s)}</span></div>
        <ProgressBar value={run.status === 'completed' ? 100 : run.progress} tone={run.status === 'completed' ? 'good' : 'brand'} />
        <div className="mt-2 text-right text-xs text-slate-500">{run.status === 'pending' ? 'Waiting for a free execution slot...' : `${Math.round(run.status === 'completed' ? 100 : run.progress)}%`}</div>
        {run.status === 'running' && !run.live && <p className="mt-3 text-sm text-slate-500">k6 is starting up and generating real traffic...</p>}
        {run.status === 'failed' && <div className="mt-4"><ErrorBox error={run.error_message || 'The run failed'} /></div>}
        {run.status === 'cancelled' && <p className="mt-3 text-sm text-amber-600">This run was cancelled. {run.analysis ? 'Partial results were saved.' : ''}</p>}
      </Section>
      {run.live && active && (
        <Section title="Live metrics (from k6, refreshed every ~2s)" className="mt-6">
          <div className="grid gap-4 sm:grid-cols-3 lg:grid-cols-6">
            <StatCard label="Requests" value={fmt(run.live.requests, 0)} /><StatCard label="Requests / sec" value={fmt(run.live.rps, 1)} />
            <StatCard label="Active VUs" value={run.live.vus} /><StatCard label="Avg" value={fmt(run.live.avg_ms, 1, ' ms')} />
            <StatCard label="P95" value={fmt(run.live.p95_ms, 1, ' ms')} /><StatCard label="Error rate" value={fmt(run.live.error_pct, 2, '%')} tone={run.live.error_pct > 0 ? 'bad' : undefined} />
          </div>
          <p className="mt-2 text-xs text-slate-500">Latency covers all samples so far (percentiles within 1%); the final report is exact.</p>
        </Section>
      )}
      {run.log_tail && <Section title="k6 output" className="mt-6"><pre className="max-h-72 overflow-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-300">{run.log_tail}</pre></Section>}
    </>
  )
}
