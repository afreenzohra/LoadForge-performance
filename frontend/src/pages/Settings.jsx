import { useState } from 'react'
import { api, defaultThresholds } from '../services/api'
import { useAsync, useTheme, useToast } from '../hooks/hooks'
import { ErrorBox, Loading, PageHeader, Section } from '../components/ui'

const Row = ({ k, v }) => <div className="flex justify-between border-b border-slate-100 py-2 text-sm last:border-0 dark:border-slate-800"><span className="text-slate-500">{k}</span><span className="font-medium">{v}</span></div>

export default function Settings() {
  const toast = useToast()
  const [theme, setTheme] = useTheme()
  const { data: s, error, loading } = useAsync(() => api.settings(), [])
  const [th, setTh] = useState(defaultThresholds())
  if (loading) return <Loading />
  if (error) return <ErrorBox error={error} />
  const save = () => { localStorage.setItem('lf_default_thresholds', JSON.stringify(th)); toast.push('success', 'Default thresholds saved in this browser') }
  return (
    <>
      <PageHeader title="Settings" subtitle="Server limits and security are configured through environment variables (see .env.example)" />
      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="Appearance"><div className="flex gap-2">{['light', 'dark'].map((t) => <button key={t} className={theme === t ? 'btn-primary capitalize' : 'btn-ghost capitalize'} onClick={() => setTheme(t)}>{t}</button>)}</div></Section>
        <Section title="Default thresholds for new tests" actions={<button className="btn-primary px-3 py-1" onClick={save}>Save</button>}>
          <div className="grid grid-cols-2 gap-3">{[['p95_ms', 'P95 < ms'], ['p99_ms', 'P99 < ms'], ['error_rate_pct', 'Errors < %'], ['min_check_pass_pct', 'Checks >= %']].map(([k, l]) => (
            <div key={k}><label className="label">{l}</label><input type="number" className="input" value={th[k]} onChange={(e) => setTh({ ...th, [k]: Number(e.target.value) })} /></div>))}</div>
        </Section>
        <Section title="k6 engine"><Row k="Status" v={s.k6.version ? 'Installed' : 'Not installed'} /><Row k="Version" v={s.k6.version || '-'} /><Row k="Binary" v={s.k6.binary} /></Section>
        <Section title="Execution limits"><Row k="Max virtual users" v={s.limits.max_vus} /><Row k="Max browser VUs" v={s.limits.max_browser_vus} /><Row k="Max total duration" v={`${s.limits.max_duration_seconds}s`} /><Row k="Concurrent runs" v={s.limits.max_concurrent_runs} /></Section>
        <Section title="Security"><Row k="SSRF protection (block localhost/private IPs)" v={s.security.ssrf_protection ? 'Enabled' : 'Disabled (ALLOW_PRIVATE_TARGETS=true)'} /><Row k="Authorization confirmation for external targets" v="Required" /><Row k="Secrets in logs / reports" v="Redacted" /></Section>
        <Section title="AI insights"><Row k="LLM configured" v={s.ai.configured ? `Yes (${s.ai.provider} / ${s.ai.model})` : 'No - optional'} />
          {!s.ai.configured && <p className="mt-2 text-xs text-slate-500">Set LLM_API_KEY (and optionally LLM_PROVIDER, LLM_BASE_URL, LLM_MODEL) on the server. API keys are never entered in the browser.</p>}</Section>
      </div>
    </>
  )
}
