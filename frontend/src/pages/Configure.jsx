import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, draftStore, errorMessage, isLocalHost } from '../services/api'
import { useAsync, useToast } from '../hooks/hooks'
import { Loading, PageHeader, Section, Spinner } from '../components/ui'

const METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS']
const num = (v) => (v === '' ? '' : Number(v))

function Num({ label, value, onChange, min = 0, max, step = 1, hint, id }) {
  return (
    <div><label htmlFor={id} className="label">{label}</label>
      <input id={id} type="number" className="input" min={min} max={max} step={step} value={value} onChange={(e) => onChange(num(e.target.value))} />
      {hint && <div className="mt-1 text-[11px] text-slate-500">{hint}</div>}</div>
  )
}

export default function Configure() {
  const nav = useNavigate()
  const toast = useToast()
  const [d, setD] = useState(() => ({ ...draftStore.get(), auth: { ...draftStore.get().auth } }))
  const { data: server } = useAsync(() => api.settings(), [])
  const [headers, setHeaders] = useState(() => Object.entries(d.headers || {}).map(([k, v]) => ({ k, v })))
  const [script, setScript] = useState(null)
  const [scriptErr, setScriptErr] = useState(null)
  const [busy, setBusy] = useState(false)
  const [showScript, setShowScript] = useState(false)
  const set = (k, v) => setD((s) => ({ ...s, [k]: v }))
  const setAuth = (k, v) => setD((s) => ({ ...s, auth: { ...s.auth, [k]: v } }))
  const setTh = (k, v) => setD((s) => ({ ...s, thresholds: { ...s.thresholds, [k]: v } }))

  useEffect(() => { draftStore.set(d) }, [d])
  const local = isLocalHost(d.target_url)
  const isWs = d.app_type === 'websocket'
  const browserOk = ['website', 'web_app'].includes(d.app_type)
  const maxVus = server ? (d.browser_mode ? server.limits.max_browser_vus : server.limits.max_vus) : 1000

  const payload = useMemo(() => {
    const h = {}
    headers.forEach(({ k, v }) => { if (k.trim()) h[k.trim()] = v })
    const a = { ...d.auth }
    if (a.type === 'none') { delete a.token; delete a.username; delete a.password }
    return {
      ...d, headers: h, auth: a, body: d.body || null,
      ws_messages: (d.ws_messages || []).filter(Boolean),
      authorization_confirmed: local ? true : d.authorization_confirmed,
    }
  }, [d, headers, local])

  const bodyError = useMemo(() => {
    if (!d.body) return null
    const ct = headers.find((h) => h.k.toLowerCase() === 'content-type')?.v || ''
    if (!ct.includes('json')) return null
    try { JSON.parse(d.body); return null } catch (e) { return `Invalid JSON: ${e.message}` }
  }, [d.body, headers])

  const preview = async () => {
    setScriptErr(null); setBusy(true)
    try { setScript(await api.previewScript(payload)); setShowScript(true) } catch (e) { setScriptErr(errorMessage(e)); setShowScript(true) } finally { setBusy(false) }
  }
  const run = async () => {
    if (!d.app_name || !d.target_url) return toast.push('error', 'Application name and target URL are required - go back to New Test')
    if (bodyError) return toast.push('error', bodyError)
    setBusy(true)
    try {
      const r = await api.startTest(payload)
      toast.push('success', `Test "${r.app_name}" started`)
      nav(`/execution/${r.id}`)
    } catch (e) { toast.push('error', errorMessage(e)) } finally { setBusy(false) }
  }
  if (!d.app_name && !d.target_url) {
    return <><PageHeader title="Test Configuration" /><div className="card p-10 text-center text-slate-500">No test is being configured. <Link to="/new" className="text-brand-600 underline">Start a new performance test</Link>.</div></>
  }
  if (!server) return <Loading />
  return (
    <>
      <PageHeader title="Test Configuration" subtitle={`${d.app_name} - ${d.target_url}`}
        actions={<><Link to="/new" className="btn-ghost">Back</Link><button className="btn-ghost" onClick={preview} disabled={busy}>Preview k6 script</button><button className="btn-primary" onClick={run} disabled={busy}>{busy && <Spinner className="h-4 w-4" />} Run test</button></>} />
      <div className="grid gap-6 xl:grid-cols-3">
        <div className="space-y-6 xl:col-span-2">
          <Section title="Request">
            <div className="grid gap-4 md:grid-cols-4">
              <div className="md:col-span-1"><label className="label" htmlFor="m">HTTP method</label>
                <select id="m" className="input" value={d.method} disabled={isWs || d.endpoints.length > 0} onChange={(e) => set('method', e.target.value)}>{METHODS.map((m) => <option key={m}>{m}</option>)}</select></div>
              <div className="md:col-span-3"><label className="label" htmlFor="u">Target URL</label><input id="u" className="input" value={d.target_url} onChange={(e) => set('target_url', e.target.value)} /></div>
            </div>
            {d.endpoints.length > 0 && <p className="mt-3 rounded-lg bg-brand-50 p-3 text-sm dark:bg-brand-600/10">{d.endpoints.length} imported endpoints will be called in sequence on every iteration: {d.endpoints.slice(0, 4).map((e) => e.name).join(', ')}{d.endpoints.length > 4 ? '...' : ''}</p>}
            <div className="mt-4">
              <div className="mb-1 flex items-center justify-between"><span className="label mb-0">Request headers</span><button className="text-sm text-brand-600" onClick={() => setHeaders([...headers, { k: '', v: '' }])}>+ Add header</button></div>
              {headers.length === 0 && <div className="text-xs text-slate-500">No custom headers. Add <code>Content-Type: application/json</code> for JSON bodies.</div>}
              {headers.map((h, i) => (
                <div key={i} className="mb-2 flex gap-2">
                  <input className="input" placeholder="Header name" aria-label="Header name" value={h.k} onChange={(e) => setHeaders(headers.map((x, j) => (j === i ? { ...x, k: e.target.value } : x)))} />
                  <input className="input" placeholder="Value" aria-label="Header value" value={h.v} onChange={(e) => setHeaders(headers.map((x, j) => (j === i ? { ...x, v: e.target.value } : x)))} />
                  <button className="btn-ghost px-3" aria-label="Remove header" onClick={() => setHeaders(headers.filter((_, j) => j !== i))}>x</button>
                </div>
              ))}
            </div>
            {!isWs && d.endpoints.length === 0 && !['GET', 'HEAD', 'OPTIONS'].includes(d.method) && (
              <div className="mt-4"><label className="label" htmlFor="body">Request body</label>
                <textarea id="body" className="input h-32 font-mono text-xs" placeholder='{"example": true}' value={d.body || ''} onChange={(e) => set('body', e.target.value)} />
                {bodyError && <div className="mt-1 text-xs text-red-600">{bodyError}</div>}</div>
            )}
            {!isWs && !d.browser_mode && (
              <div className="mt-4"><label className="label" htmlFor="bmc">Response must contain (optional)</label>
                <input id="bmc" className="input" placeholder='e.g. "outcome":"success" - catches errors returned with HTTP 200' value={d.body_must_contain || ''} onChange={(e) => set('body_must_contain', e.target.value)} /></div>
            )}
            {isWs && (
              <div className="mt-4"><label className="label" htmlFor="wsm">WebSocket messages (one per line, sent in order)</label>
                <textarea id="wsm" className="input h-24 font-mono text-xs" placeholder={'{"type":"ping"}'} value={(d.ws_messages || []).join('\n')} onChange={(e) => set('ws_messages', e.target.value.split('\n'))} /></div>
            )}
          </Section>
          <Section title="Authentication">
            <div className="grid gap-4 md:grid-cols-3">
              <div><label className="label" htmlFor="at">Type</label>
                <select id="at" className="input" value={d.auth.type} onChange={(e) => setAuth('type', e.target.value)}>
                  <option value="none">None</option><option value="bearer">Bearer token</option><option value="basic">Basic</option><option value="api_key">API key header</option></select></div>
              {(d.auth.type === 'bearer' || d.auth.type === 'api_key') && <div className="md:col-span-2"><label className="label" htmlFor="tok">Token / key</label><input id="tok" type="password" autoComplete="off" className="input" value={d.auth.token || ''} onChange={(e) => setAuth('token', e.target.value)} /></div>}
              {d.auth.type === 'api_key' && <div><label className="label">Header name</label><input className="input" value={d.auth.header_name || ''} onChange={(e) => setAuth('header_name', e.target.value)} /></div>}
              {d.auth.type === 'basic' && <><div><label className="label">Username</label><input className="input" autoComplete="off" value={d.auth.username || ''} onChange={(e) => setAuth('username', e.target.value)} /></div>
                <div><label className="label">Password</label><input type="password" autoComplete="off" className="input" value={d.auth.password || ''} onChange={(e) => setAuth('password', e.target.value)} /></div></>}
            </div>
            <p className="mt-3 text-xs text-slate-500">Credentials are passed to k6 through environment variables. They are never written to the script, database, logs or reports (they are not remembered if you reload this page).</p>
          </Section>
          <Section title="Load">
            <div className="mb-4"><label className="label" htmlFor="pr">Profile</label>
              <select id="pr" className="input md:w-64" value={d.profile} onChange={(e) => set('profile', e.target.value)}>
                {['smoke', 'load', 'stress', 'spike', 'soak', 'custom'].map((p) => <option key={p} value={p}>{p[0].toUpperCase() + p.slice(1)}</option>)}</select></div>
            <div className="grid gap-4 md:grid-cols-3">
              <Num id="vus" label={d.profile === 'smoke' ? 'Virtual users' : 'Peak virtual users'} value={d.vus} min={1} max={maxVus} onChange={(v) => set('vus', v)} hint={`Server maximum: ${maxVus}`} />
              <Num id="dur" label="Test duration (s)" value={d.duration_s} min={1} onChange={(v) => set('duration_s', v)} hint={d.profile === 'stress' ? 'Split across 4 load steps' : 'Time at peak load'} />
              <Num id="ramp" label="Ramp-up (s)" value={d.ramp_up_s} onChange={(v) => set('ramp_up_s', v)} hint={`Total limit: ${server.limits.max_duration_seconds}s`} />
              <Num id="think" label="Think time (s)" value={d.think_time_s} step={0.1} max={60} onChange={(v) => set('think_time_s', v)} hint="Pause between requests per VU" />
              <Num id="to" label="Request timeout (s)" value={d.timeout_s} min={1} max={300} onChange={(v) => set('timeout_s', v)} />
            </div>
            {browserOk && <label className="mt-4 flex items-center gap-2 text-sm"><input type="checkbox" checked={d.browser_mode} onChange={(e) => { set('browser_mode', e.target.checked); if (e.target.checked) set('vus', Math.min(d.vus, server.limits.max_browser_vus)) }} /> Use real browser (k6 browser / Chromium - needs Chrome installed, max {server.limits.max_browser_vus} VUs)</label>}
          </Section>
          <Section title="Pass / fail thresholds">
            <div className="grid gap-4 md:grid-cols-4">
              <Num label="P95 < (ms)" value={d.thresholds.p95_ms} min={1} onChange={(v) => setTh('p95_ms', v)} />
              <Num label="P99 < (ms)" value={d.thresholds.p99_ms} min={1} onChange={(v) => setTh('p99_ms', v)} />
              <Num label="Error rate < (%)" value={d.thresholds.error_rate_pct} step={0.1} onChange={(v) => setTh('error_rate_pct', v)} />
              <Num label="Checks pass >= (%)" value={d.thresholds.min_check_pass_pct} max={100} onChange={(v) => setTh('min_check_pass_pct', v)} />
            </div>
          </Section>
          <Section title="Authorization">
            {local ? <p className="text-sm text-slate-500">This target is on a local/private network address. {server.security.allow_private_targets ? 'Private targets are enabled on this server.' : 'Private targets are blocked on this server (SSRF protection) - the run will be rejected unless the server sets ALLOW_PRIVATE_TARGETS=true.'}</p> : (
              <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={d.authorization_confirmed} onChange={(e) => set('authorization_confirmed', e.target.checked)} />
                <span>I confirm that I own this system or have explicit written permission to run load tests against it. Load testing third-party systems without authorization may be illegal and can cause outages.</span></label>)}
          </Section>
        </div>
        <div className="xl:col-span-1">
          <Section title="Generated k6 script" actions={<button className="text-sm text-brand-600" onClick={preview} disabled={busy}>{script ? 'Refresh' : 'Generate'}</button>} className="sticky top-4">
            {scriptErr && <div className="mb-2 rounded bg-red-50 p-2 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-300">{scriptErr}</div>}
            {showScript && script ? <pre className="max-h-[70vh] overflow-auto rounded-lg bg-slate-900 p-3 text-[11px] leading-relaxed text-slate-200">{script}</pre>
              : <p className="text-sm text-slate-500">LoadForge writes the k6 script for you from this form. Click <b>Generate</b> to inspect it. Headers, body and credentials are never embedded - they are injected via environment variables at run time.</p>}
          </Section>
        </div>
      </div>
    </>
  )
}
