import { NavLink, Route, Routes, Navigate } from 'react-router-dom'
import { useEffect, useState } from 'react'
import { api } from './services/api'
import { useAsync, useTheme } from './hooks/hooks'
import { Toasts } from './components/ui'
import Dashboard from './pages/Dashboard'
import NewTest from './pages/NewTest'
import Configure from './pages/Configure'
import Execution from './pages/Execution'
import Results from './pages/Results'
import History from './pages/History'
import Reports from './pages/Reports'
import Settings from './pages/Settings'

const NAV = [
  ['/', 'Dashboard', 'M3 12l9-9 9 9M5 10v10h14V10'],
  ['/new', 'New Performance Test', 'M12 5v14M5 12h14'],
  ['/configure', 'Test Configuration', 'M4 6h16M4 12h16M4 18h16'],
  ['/execution', 'Test Execution', 'M5 3l14 9-14 9V3z'],
  ['/results', 'Results & Analytics', 'M3 3v18h18M7 14l4-4 3 3 5-6'],
  ['/history', 'Test History', 'M12 8v5l3 2M3 12a9 9 0 109-9 9 9 0 00-6.4 2.6L3 8'],
  ['/reports', 'Reports', 'M7 3h8l4 4v14H7zM14 3v5h5'],
  ['/settings', 'Settings', 'M12 15a3 3 0 100-6 3 3 0 000 6zM19 12l2-1-2-4-2 1-2-1-1-2h-4l-1 2-2 1-2-1-2 4 2 1v2l-2 1 2 4 2-1 2 1 1 2h4l1-2 2-1 2 1 2-4-2-1z'],
]

function Icon({ d }) {
  return <svg className="h-4 w-4 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d={d} /></svg>
}

export default function App() {
  const [theme, setTheme] = useTheme()
  const [open, setOpen] = useState(false)
  const { data: health } = useAsync(() => api.health(), [])
  const [locked, setLocked] = useState(false)
  const [tok, setTok] = useState('')
  useEffect(() => {
    const f = () => setLocked(true)
    window.addEventListener('lf-auth', f)
    return () => window.removeEventListener('lf-auth', f)
  }, [])
  const gate = locked || (health?.auth_required && !localStorage.getItem('lf_token'))
  if (gate) {
    return (
      <div className="grid min-h-screen place-items-center p-4">
        <form className="card w-full max-w-sm space-y-4 p-6" onSubmit={(e) => { e.preventDefault(); localStorage.setItem('lf_token', tok); location.reload() }}>
          <h1 className="text-xl font-bold">LoadForge access</h1>
          <p className="text-sm text-slate-500">This server requires an access token (ACCESS_TOKEN).</p>
          <input className="input" type="password" autoComplete="off" autoFocus placeholder="Access token" aria-label="Access token" value={tok} onChange={(e) => setTok(e.target.value)} />
          <button className="btn-primary w-full" disabled={!tok}>Unlock</button>
        </form>
      </div>
    )
  }
  return (
    <Toasts>
      <div className="flex min-h-screen">
        <aside className={`fixed inset-y-0 left-0 z-40 w-64 transform border-r border-slate-200 bg-white p-4 transition dark:border-slate-800 dark:bg-slate-900 md:static md:translate-x-0 ${open ? '' : '-translate-x-full'}`}>
          <div className="mb-6 flex items-center gap-2 px-2">
            <span className="grid h-8 w-8 place-items-center rounded-lg bg-brand-600 text-white"><Icon d="M4 18l5-7 4 4 7-10" /></span>
            <div><div className="font-bold leading-tight">LoadForge</div><div className="text-[11px] text-slate-500">Powered by Grafana k6</div></div>
          </div>
          <nav className="space-y-1" onClick={() => setOpen(false)}>
            {NAV.map(([to, label, icon]) => (
              <NavLink key={to} to={to} end={to === '/'} className={({ isActive }) => `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition ${isActive ? 'bg-brand-50 text-brand-700 dark:bg-brand-600/20 dark:text-brand-100' : 'text-slate-600 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800'}`}>
                <Icon d={icon} />{label}
              </NavLink>
            ))}
          </nav>
          <div className="absolute inset-x-4 bottom-4 space-y-2 text-xs">
            <div className={`rounded-lg px-3 py-2 ${health?.k6_installed ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300' : 'bg-red-50 text-red-700 dark:bg-red-950/50 dark:text-red-300'}`}>
              {health ? (health.k6_installed ? `k6 ready - ${health.k6_version?.split(' ')[1] || ''}` : 'k6 NOT installed') : 'Checking k6...'}
            </div>
            <button className="btn-ghost w-full" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}>{theme === 'dark' ? 'Light theme' : 'Dark theme'}</button>
          </div>
        </aside>
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="flex items-center gap-3 border-b border-slate-200 bg-white px-4 py-3 dark:border-slate-800 dark:bg-slate-900 md:hidden">
            <button className="btn-ghost px-2 py-1" aria-label="Menu" onClick={() => setOpen(!open)}>Menu</button><b>LoadForge</b>
          </header>
          <main className="mx-auto w-full max-w-7xl flex-1 p-4 md:p-8">
            {health && !health.k6_installed && (
              <div className="mb-6 rounded-lg border border-red-300 bg-red-50 p-4 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
                <b>k6 is not installed on the server.</b> LoadForge needs the k6 binary on PATH to run tests - see the README (k6 installation).
              </div>
            )}
            <Routes>
              <Route path="/" element={<Dashboard />} />
              <Route path="/new" element={<NewTest />} />
              <Route path="/configure" element={<Configure />} />
              <Route path="/execution" element={<Execution />} />
              <Route path="/execution/:id" element={<Execution />} />
              <Route path="/results" element={<Results />} />
              <Route path="/results/:id" element={<Results />} />
              <Route path="/history" element={<History />} />
              <Route path="/reports" element={<Reports />} />
              <Route path="/settings" element={<Settings />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </main>
        </div>
      </div>
    </Toasts>
  )
}
