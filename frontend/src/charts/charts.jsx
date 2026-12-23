import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ComposedChart, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

const AXIS = { stroke: '#94a3b8', fontSize: 11 }
const TIP = { contentStyle: { background: '#0f172a', border: 'none', borderRadius: 8, color: '#e2e8f0', fontSize: 12 }, labelStyle: { color: '#94a3b8' } }
export const COLORS = { avg: '#6366f1', p95: '#f59e0b', p99: '#ef4444', rps: '#10b981', vus: '#64748b', err: '#ef4444' }

export function LatencyChart({ data }) {
  return (
    <ResponsiveContainer width="100%" height={260}>
      <LineChart data={data} margin={{ left: -10, right: 8, top: 8 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#94a3b833" />
        <XAxis dataKey="t" {...AXIS} tickFormatter={(v) => `${v}s`} /><YAxis {...AXIS} unit="ms" />
        <Tooltip {...TIP} formatter={(v) => `${v} ms`} labelFormatter={(v) => `t = ${v}s`} /><Legend />
        <Line type="monotone" dataKey="avg_ms" name="Avg" stroke={COLORS.avg} dot={false} strokeWidth={2} connectNulls />
        <Line type="monotone" dataKey="p95_ms" name="P95" stroke={COLORS.p95} dot={false} strokeWidth={2} connectNulls />
      </LineChart>
    </ResponsiveContainer>
  )
}
export function ThroughputChart({ data }) {
  return (
    <ResponsiveContainer width="100%" height={260}>
      <ComposedChart data={data} margin={{ left: -10, right: 8, top: 8 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#94a3b833" />
        <XAxis dataKey="t" {...AXIS} tickFormatter={(v) => `${v}s`} />
        <YAxis yAxisId="l" {...AXIS} /><YAxis yAxisId="r" orientation="right" {...AXIS} />
        <Tooltip {...TIP} labelFormatter={(v) => `t = ${v}s`} /><Legend />
        <Area yAxisId="l" type="monotone" dataKey="rps" name="Requests/s" stroke={COLORS.rps} fill={COLORS.rps} fillOpacity={0.2} />
        <Line yAxisId="r" type="stepAfter" dataKey="vus" name="Virtual users" stroke={COLORS.vus} dot={false} strokeWidth={2} />
      </ComposedChart>
    </ResponsiveContainer>
  )
}
export function ErrorChart({ data }) {
  return (
    <ResponsiveContainer width="100%" height={200}>
      <AreaChart data={data} margin={{ left: -10, right: 8, top: 8 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#94a3b833" />
        <XAxis dataKey="t" {...AXIS} tickFormatter={(v) => `${v}s`} /><YAxis {...AXIS} unit="%" domain={[0, 'auto']} />
        <Tooltip {...TIP} formatter={(v) => `${v}%`} labelFormatter={(v) => `t = ${v}s`} />
        <Area type="monotone" dataKey="error_pct" name="Error rate" stroke={COLORS.err} fill={COLORS.err} fillOpacity={0.2} />
      </AreaChart>
    </ResponsiveContainer>
  )
}
export function StatusPie({ codes, colors }) {
  const data = Object.entries(codes || {}).map(([name, value]) => ({ name, value }))
  const color = (n) => colors?.[n] || (n.startsWith('2') ? '#10b981' : n.startsWith('3') ? '#3b82f6' : n.startsWith('4') ? '#f59e0b' : '#ef4444')
  return (
    <ResponsiveContainer width="100%" height={220}>
      <PieChart>
        <Pie data={data} dataKey="value" nameKey="name" innerRadius={50} outerRadius={80} paddingAngle={2}>
          {data.map((d) => <Cell key={d.name} fill={color(d.name)} />)}
        </Pie>
        <Tooltip {...TIP} /><Legend />
      </PieChart>
    </ResponsiveContainer>
  )
}
export function EndpointBars({ endpoints }) {
  const data = (endpoints || []).slice(0, 8).map((e) => ({ name: e.name.length > 28 ? e.name.slice(0, 27) + '...' : e.name, p95: e.p95_ms, avg: e.avg_ms }))
  return (
    <ResponsiveContainer width="100%" height={Math.max(180, data.length * 40)}>
      <BarChart data={data} layout="vertical" margin={{ left: 20, right: 12 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#94a3b833" />
        <XAxis type="number" {...AXIS} unit="ms" /><YAxis type="category" dataKey="name" width={150} {...AXIS} />
        <Tooltip {...TIP} formatter={(v) => `${v} ms`} /><Legend />
        <Bar dataKey="avg" name="Avg" fill={COLORS.avg} radius={[0, 4, 4, 0]} /><Bar dataKey="p95" name="P95" fill={COLORS.p95} radius={[0, 4, 4, 0]} />
      </BarChart>
    </ResponsiveContainer>
  )
}
export function TrendChart({ data }) {
  const rows = data.map((d, i) => ({ ...d, label: `#${i + 1}` }))
  return (
    <ResponsiveContainer width="100%" height={260}>
      <LineChart data={rows} margin={{ left: -10, right: 8, top: 8 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#94a3b833" />
        <XAxis dataKey="label" {...AXIS} /><YAxis {...AXIS} unit="ms" />
        <Tooltip {...TIP} formatter={(v) => `${v} ms`} labelFormatter={(_, p) => p?.[0]?.payload?.name || ''} /><Legend />
        <Line type="monotone" dataKey="avg_ms" name="Avg" stroke={COLORS.avg} strokeWidth={2} />
        <Line type="monotone" dataKey="p95_ms" name="P95" stroke={COLORS.p95} strokeWidth={2} />
        <Line type="monotone" dataKey="p99_ms" name="P99" stroke={COLORS.p99} strokeWidth={2} />
      </LineChart>
    </ResponsiveContainer>
  )
}
export function RpsBars({ data }) {
  const rows = data.map((d, i) => ({ ...d, label: `#${i + 1}` }))
  return (
    <ResponsiveContainer width="100%" height={260}>
      <BarChart data={rows} margin={{ left: -10, right: 8, top: 8 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#94a3b833" />
        <XAxis dataKey="label" {...AXIS} /><YAxis {...AXIS} />
        <Tooltip {...TIP} labelFormatter={(_, p) => p?.[0]?.payload?.name || ''} />
        <Bar dataKey="rps" name="Requests/s" fill={COLORS.rps} radius={[4, 4, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  )
}
