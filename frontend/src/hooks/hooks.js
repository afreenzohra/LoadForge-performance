import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'

export function useAsync(fn, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true })
  const reload = useCallback(async () => {
    setState((s) => ({ ...s, loading: true }))
    try { setState({ data: await fn(), error: null, loading: false }) }
    catch (e) { setState({ data: null, error: e, loading: false }) }
  }, deps) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { reload() }, [reload])
  return { ...state, reload }
}

/** Polls `fn` every `ms` until `stop(data)` returns true. */
export function usePolling(fn, ms, stop, deps = []) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const stopRef = useRef(stop)
  stopRef.current = stop
  useEffect(() => {
    let alive = true, timer
    const tick = async () => {
      try {
        const d = await fn()
        if (!alive) return
        setData(d); setError(null)
        if (stopRef.current?.(d)) return
      } catch (e) { if (alive) setError(e) }
      if (alive) timer = setTimeout(tick, ms)
    }
    tick()
    return () => { alive = false; clearTimeout(timer) }
  }, deps) // eslint-disable-line react-hooks/exhaustive-deps
  return { data, error }
}

export function useTheme() {
  const [theme, setTheme] = useState(() => (document.documentElement.classList.contains('dark') ? 'dark' : 'light'))
  useEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark')
    localStorage.setItem('lf_theme', theme)
  }, [theme])
  return [theme, setTheme]
}

export const ToastContext = createContext({ push: () => {} })
export const useToast = () => useContext(ToastContext)
