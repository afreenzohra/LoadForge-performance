import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, draftStore, emptyDraft, errorMessage } from '../services/api'
import { useAsync, useToast } from '../hooks/hooks'
import { ErrorBox, Loading, PageHeader, Section, Spinner } from '../components/ui'

export const APP_TYPES = [
  { id: 'rest_api', name: 'REST API', desc: 'GET/POST/PUT/PATCH/DELETE with headers, auth and JSON bodies.' },
  { id: 'website', name: 'Website', desc: 'HTTP load on pages. Optional real-browser mode (k6 browser / Chromium).' },
  { id: 'web_app', name: 'Web application', desc: 'Authenticated app endpoints or pages; HTTP or browser based.' },
  { id: 'mobile_backend', name: 'Mobile app backend', desc: 'The backend APIs used by Android/iOS apps. k6 does NOT drive native mobile UIs or devices - it exercises the HTTP endpoints your app calls.' },
  { id: 'websocket', name: 'WebSocket', desc: 'Concurrent WebSocket sessions with message round-trip timing.' },
]
const PLACEHOLDER = { websocket: 'wss://echo.example.com/socket', rest_api: 'https://api.example.com/v1/health' }

export default function NewTest() {
  const nav = useNavigate()
  const toast = useToast()
  const { data: profiles, error, loading } = useAsync(() => api.profiles(), [])
  const [d, setD] = useState(() => { const x = draftStore.get(); return x.app_name || x.target_url ? x : emptyDraft() })
  const [mode, setMode] = useState(d.endpoints?.length ? 'openapi' : 'manual')
  const [spec, setSpec] = useState({ text: '', url: '' })
  const [imported, setImported] = useState(null)
  const [selected, setSelected] = useState({})
  const [busy, setBusy] = useState(false)
  const fileRef = useRef()
  const set = (k, v) => setD((s) => ({ ...s, [k]: v }))

  const pickProfile = (id) => {
    const p = profiles[id]
    setD((s) => ({ ...s, profile: id, vus: p.vus, duration_s: p.duration_s, ramp_up_s: p.ramp_up_s, think_time_s: p.think_time_s }))
  }
  const doImport = async () => {
    setBusy(true)
    try {
      const r = await api.importOpenApi(spec.url ? { url: spec.url } : { spec: spec.text })
      setImported(r)
      setSelected(Object.fromEntries(r.endpoints.filter((e) => !e.deprecated).slice(0, 20).map((e) => [e.id, true])))
      setD((s) => ({ ...s, app_name: s.app_name || r.title, target_url: r.base_url || s.target_url, app_type: s.app_type === 'websocket' ? 'rest_api' : s.app_type }))
      toast.push('success', `Imported ${r.endpoints.length} endpoints from "${r.title}"`)
    } catch (e) { toast.push('error', errorMessage(e)) } finally { setBusy(false) }
  }
  const onFile = async (e) => { const f = e.target.files[0]; if (f) setSpec({ url: '', text: await f.text() }) }
  const chosen = imported ? imported.endpoints.filter((e) => selected[e.id]) : []

  const next = () => {
    if (!d.app_name.trim() || !d.target_url.trim()) return toast.push('error', 'Application name and target URL are required')
    let endpoints = []
    if (mode === 'openapi') {
      if (!chosen.length) return toast.push('error', 'Select at least one endpoint')
      endpoints = chosen.map((e) => ({ name: e.name, method: e.method, path: e.path, headers: e.headers || {}, body: e.body, expected_status: e.expected_status }))
    }
    draftStore.set({ ...d, endpoints })
    nav('/configure')
  }
  if (loading) return <Loading />
  if (error) return <ErrorBox error={error} />
  return (
    <>
      <PageHeader title="New Performance Test" subtitle="Pick what you are testing and a load profile. Details come next." />
      <Section title="1. What are you testing?">
        <div className="grid gap-3 md:grid-cols-3">
          {APP_TYPES.map((t) => (
            <button key={t.id} onClick={() => setD((s) => ({ ...s, app_type: t.id, method: t.id === 'websocket' ? 'GET' : s.method, browser_mode: false }))}
              className={`rounded-xl border p-4 text-left transition ${d.app_type === t.id ? 'border-brand-600 bg-brand-50 ring-2 ring-brand-500/30 dark:bg-brand-600/10' : 'border-slate-200 hover:border-slate-400 dark:border-slate-700'}`}>
              <div className="font-semibold">{t.name}</div><div className="mt-1 text-xs text-slate-500">{t.desc}</div>
            </button>
          ))}
        </div>
      </Section>
      <Section title="2. Load profile" className="mt-6">
        <div className="grid gap-3 md:grid-cols-3">
          {Object.entries(profiles).map(([id, p]) => (
            <button key={id} onClick={() => pickProfile(id)} className={`rounded-xl border p-4 text-left transition ${d.profile === id ? 'border-brand-600 bg-brand-50 ring-2 ring-brand-500/30 dark:bg-brand-600/10' : 'border-slate-200 hover:border-slate-400 dark:border-slate-700'}`}>
              <div className="font-semibold capitalize">{id === 'custom' ? 'Custom' : `${id} test`}</div>
              <div className="mt-1 text-xs text-slate-500">{p.description}</div>
              <div className="mt-2 text-xs font-mono text-slate-400">{p.vus} VUs - {p.duration_s}s hold</div>
            </button>
          ))}
        </div>
      </Section>
      <Section title="3. Target" className="mt-6">
        {d.app_type !== 'websocket' && (
          <div className="mb-4 inline-flex rounded-lg border border-slate-300 p-1 dark:border-slate-700">
            {[['manual', 'Enter manually'], ['openapi', 'Import OpenAPI / Swagger']].map(([m, l]) => (
              <button key={m} onClick={() => setMode(m)} className={`rounded-md px-3 py-1.5 text-sm ${mode === m ? 'bg-brand-600 text-white' : ''}`}>{l}</button>
            ))}
          </div>
        )}
        <div className="grid gap-4 md:grid-cols-2">
          <div><label className="label" htmlFor="name">Application name</label><input id="name" className="input" value={d.app_name} onChange={(e) => set('app_name', e.target.value)} placeholder="Checkout service" /></div>
          <div><label className="label" htmlFor="url">{mode === 'openapi' ? 'Base URL' : 'Target URL'}</label><input id="url" className="input" value={d.target_url} onChange={(e) => set('target_url', e.target.value)} placeholder={PLACEHOLDER[d.app_type] || 'https://example.com'} /></div>
        </div>
        {mode === 'openapi' && (
          <div className="mt-5 space-y-3 border-t border-slate-200 pt-5 dark:border-slate-800">
            <div className="grid gap-3 md:grid-cols-2">
              <div><label className="label">Spec URL</label><input className="input" placeholder="https://api.example.com/openapi.json" value={spec.url} onChange={(e) => setSpec({ text: '', url: e.target.value })} /></div>
              <div><label className="label">...or upload JSON / YAML file</label><input ref={fileRef} type="file" accept=".json,.yaml,.yml,application/json" onChange={onFile} className="input" /></div>
            </div>
            <textarea className="input h-24 font-mono text-xs" placeholder="...or paste the OpenAPI/Swagger JSON or YAML here" value={spec.text} onChange={(e) => setSpec({ url: '', text: e.target.value })} />
            <button className="btn-primary" disabled={busy || (!spec.url && !spec.text)} onClick={doImport}>{busy && <Spinner className="h-4 w-4" />} Read endpoints</button>
            {imported && (
              <div className="rounded-lg border border-slate-200 dark:border-slate-800">
                <div className="flex items-center justify-between border-b border-slate-200 px-3 py-2 text-sm dark:border-slate-800">
                  <span><b>{imported.title}</b> {imported.version} - {chosen.length}/{imported.endpoints.length} selected</span>
                  <span className="space-x-3"><button className="text-brand-600" onClick={() => setSelected(Object.fromEntries(imported.endpoints.map((e) => [e.id, true])))}>All</button><button className="text-brand-600" onClick={() => setSelected({})}>None</button></span>
                </div>
                <div className="max-h-80 divide-y divide-slate-100 overflow-auto dark:divide-slate-800">
                  {imported.endpoints.map((e) => (
                    <label key={e.id} className="flex cursor-pointer items-start gap-3 px-3 py-2 hover:bg-slate-50 dark:hover:bg-slate-800/50">
                      <input type="checkbox" className="mt-1" checked={!!selected[e.id]} onChange={(ev) => setSelected((s) => ({ ...s, [e.id]: ev.target.checked }))} />
                      <span className={`mt-0.5 w-14 shrink-0 rounded px-1.5 py-0.5 text-center text-[11px] font-bold ${{ GET: 'bg-emerald-100 text-emerald-700', POST: 'bg-blue-100 text-blue-700', PUT: 'bg-amber-100 text-amber-700', PATCH: 'bg-purple-100 text-purple-700', DELETE: 'bg-red-100 text-red-700' }[e.method]}`}>{e.method}</span>
                      <span className="min-w-0"><span className="font-mono text-sm">{e.template_path}</span>{e.requires_auth && <span className="ml-2 text-xs text-amber-600">auth</span>}{e.deprecated && <span className="ml-2 text-xs text-slate-400">deprecated</span>}
                        {(e.summary || e.description) && <span className="block truncate text-xs text-slate-500">{e.summary || e.description}</span>}</span>
                    </label>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </Section>
      <div className="mt-6 flex justify-end"><button className="btn-primary px-6" onClick={next}>Continue to configuration</button></div>
    </>
  )
}
