import axios from 'axios'

export const http = axios.create({ baseURL: '/api', timeout: 60000 })

http.interceptors.request.use((c) => {
  const t = localStorage.getItem('lf_token')
  if (t) c.headers['X-LoadForge-Token'] = t
  return c
})
http.interceptors.response.use((r) => r, (e) => {
  if (e?.response?.status === 401) window.dispatchEvent(new Event('lf-auth'))
  return Promise.reject(e)
})

export function errorMessage(err) {
  const d = err?.response?.data?.detail
  if (Array.isArray(d)) return d.map((e) => `${(e.loc || []).slice(1).join('.')}: ${e.msg}`).join('; ')
  if (typeof d === 'string') return d
  if (err?.code === 'ERR_NETWORK') return 'Cannot reach the LoadForge backend. Is it running on port 8000?'
  return err?.message || 'Unexpected error'
}

export const api = {
  health: () => http.get('/health').then((r) => r.data),
  settings: () => http.get('/settings').then((r) => r.data),
  profiles: () => http.get('/profiles').then((r) => r.data),
  dashboard: () => http.get('/dashboard').then((r) => r.data),
  previewScript: (cfg) => http.post('/scripts/preview', cfg).then((r) => r.data.script),
  startTest: (cfg) => http.post('/tests', cfg).then((r) => r.data),
  listTests: (params) => http.get('/tests', { params }).then((r) => r.data),
  getTest: (id) => http.get(`/tests/${id}`).then((r) => r.data),
  getScript: (id) => http.get(`/tests/${id}/script`, { responseType: 'text', transformResponse: (d) => d }).then((r) => r.data),
  cancelTest: (id) => http.post(`/tests/${id}/cancel`).then((r) => r.data),
  deleteTest: (id) => http.delete(`/tests/${id}`),
  insights: (id) => http.post(`/tests/${id}/insights`, null, { timeout: 120000 }).then((r) => r.data),
  importOpenApi: (payload) => http.post('/openapi/import', payload).then((r) => r.data),
  async downloadReport(id, format) {
    const r = await http.get(`/tests/${id}/report`, { params: { format }, responseType: 'blob' })
    const url = URL.createObjectURL(r.data)
    const a = document.createElement('a')
    a.href = url
    a.download = `loadforge_${id}.${format}`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  },
}

// ---- draft (config being built across New Test -> Configure) ----
const KEY = 'lf_draft'
export const defaultThresholds = () => {
  try { return { p95_ms: 800, p99_ms: 1500, error_rate_pct: 1, min_check_pass_pct: 95, ...JSON.parse(localStorage.getItem('lf_default_thresholds') || '{}') } }
  catch { return { p95_ms: 800, p99_ms: 1500, error_rate_pct: 1, min_check_pass_pct: 95 } }
}
export const emptyDraft = () => ({
  app_name: '', target_url: '', app_type: 'rest_api', method: 'GET', headers: {}, auth: { type: 'none', header_name: 'X-API-Key' },
  body: '', endpoints: [], profile: 'load', vus: 20, duration_s: 120, ramp_up_s: 30, think_time_s: 1, timeout_s: 30,
  thresholds: defaultThresholds(), browser_mode: false, ws_messages: [], authorization_confirmed: false,
})
export const draftStore = {
  get() { try { return { ...emptyDraft(), ...JSON.parse(sessionStorage.getItem(KEY) || '{}') } } catch { return emptyDraft() } },
  set(d) { sessionStorage.setItem(KEY, JSON.stringify({ ...d, auth: { ...d.auth, token: undefined, password: undefined } })) },
  clear() { sessionStorage.removeItem(KEY) },
}
export const isLocalHost = (url) => { try { const h = new URL(url).hostname; return h === 'localhost' || h === '127.0.0.1' || h === '[::1]' || /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(h) } catch { return false } }
