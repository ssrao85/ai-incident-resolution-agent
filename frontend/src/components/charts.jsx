import { useState } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, LabelList, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Table2, BarChart3 } from 'lucide-react'

// Validated reference palette (see dataviz skill references/palette.md).
// Severity is a state, so it uses the reserved status palette and is always shown with its text label.
export const SEVERITY_COLORS = { Critical: '#dc3c3d', High: '#f18a59', Medium: '#fbb315', Low: '#0aac23' }
export const SERIES = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647']
const AXIS = { stroke: '#c2c2c2', tick: { fill: '#666666', fontSize: 12 }, tickLine: false }

/** Card wrapper with a chart/table toggle so every value is reachable without hovering. */
export function ChartCard({ title, subtitle, columns, rows, children, empty, height = 260, actions }) {
  const [table, setTable] = useState(false)
  const hasData = rows && rows.length > 0
  return (
    <div className="card">
      <div className="card-header">
        <div>
          <h2>{title}</h2>
          {subtitle && <div className="subtle">{subtitle}</div>}
        </div>
        <div className="actions">
          {actions}
          {hasData && columns && (
            <button className="toggle-link" onClick={() => setTable((t) => !t)} aria-pressed={table}
              title={table ? 'Show chart' : 'Show as table'}>
              {table ? <BarChart3 size={14} /> : <Table2 size={14} />} {table ? 'Chart' : 'Table'}
            </button>
          )}
        </div>
      </div>
      <div className="card-body">
        {!hasData ? (
          <div className="empty" style={{ minHeight: height * 0.6 }}>{empty || 'No data yet.'}</div>
        ) : table ? (
          <div className="table-wrap" style={{ maxHeight: height + 40, overflowY: 'auto' }}>
            <table className="table">
              <thead><tr>{columns.map((c) => <th key={c.key}>{c.label}</th>)}</tr></thead>
              <tbody>{rows.map((r, i) => (
                <tr key={i}>{columns.map((c) => <td key={c.key} className="tabular">{c.format ? c.format(r[c.key], r) : r[c.key]}</td>)}</tr>
              ))}</tbody>
            </table>
          </div>
        ) : children}
      </div>
    </div>
  )
}

function TooltipBox({ active, payload, label, format = (v) => v, labelKey }) {
  if (!active || !payload?.length) return null
  return (
    <div className="chart-tooltip">
      <div className="lab" style={{ marginBottom: 4 }}>{labelKey ? payload[0].payload[labelKey] : label}</div>
      {payload.filter((p) => p.value !== undefined).map((p) => (
        <div key={p.dataKey} className="row" style={{ gap: 6 }}>
          <span className="key" style={{ background: p.color || p.payload.fill }} />
          <span className="val">{format(p.value)}</span>
          {payload.length > 1 && <span className="lab">{p.name}</span>}
        </div>
      ))}
    </div>
  )
}

/** Vertical bars, one series. colorFor(row) lets severity bars use status colours. */
export function SimpleBarChart({ data, xKey, yKey, colorFor, height = 260, format, name }) {
  return (
    <div className="chart-box" style={{ height }}>
      <ResponsiveContainer>
        <BarChart data={data} margin={{ top: 22, right: 8, left: -14, bottom: 0 }} barCategoryGap="28%">
          <CartesianGrid vertical={false} stroke="#e7e7e7" />
          <XAxis dataKey={xKey} {...AXIS} interval={0} />
          <YAxis {...AXIS} axisLine={false} allowDecimals={false} />
          <Tooltip cursor={{ fill: 'rgba(37,125,224,0.06)' }} content={<TooltipBox format={format} />} />
          <Bar dataKey={yKey} name={name || yKey} radius={[4, 4, 0, 0]} fill={SERIES[0]} maxBarSize={56} isAnimationActive={false}>
            {colorFor && data.map((d, i) => <Cell key={i} fill={colorFor(d)} />)}
            <LabelList dataKey={yKey} position="top" fill="#191919" fontSize={12} formatter={format} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}

/** Horizontal bar list in plain HTML: readable long category names, value always visible. */
export function HBarList({ data, labelKey, valueKey, format = (v) => v }) {
  const max = Math.max(1, ...data.map((d) => d[valueKey]))
  return (
    <div className="bar-list">
      {data.map((d) => (
        <div className="item" key={d[labelKey]} title={`${d[labelKey]}: ${format(d[valueKey])}`}>
          <span className="name">{d[labelKey]}</span>
          <span className="track"><span className="fill" style={{ width: `${(d[valueKey] / max) * 100}%` }} /></span>
          <span className="count">{format(d[valueKey])}</span>
        </div>
      ))}
    </div>
  )
}

/** Weekly incident volume stacked by severity (2px surface gap between segments via stroke). */
export function StackedSeverityChart({ data, height = 260 }) {
  const keys = ['Critical', 'High', 'Medium', 'Low']
  return (
    <>
      <div className="chart-box" style={{ height }}>
        <ResponsiveContainer>
          <BarChart data={data} margin={{ top: 10, right: 8, left: -14, bottom: 0 }} barCategoryGap="22%">
            <CartesianGrid vertical={false} stroke="#e7e7e7" />
            <XAxis dataKey="week" {...AXIS} tickFormatter={(w) => w.slice(5)} />
            <YAxis {...AXIS} axisLine={false} allowDecimals={false} />
            <Tooltip cursor={{ fill: 'rgba(37,125,224,0.06)' }} content={<TooltipBox />} labelFormatter={(w) => `Week of ${w}`} />
            {keys.map((k, i) => (
              <Bar key={k} dataKey={k} name={k} stackId="sev" fill={SEVERITY_COLORS[k]} stroke="#ffffff" strokeWidth={2}
                radius={i === 0 ? [4, 4, 0, 0] : [0, 0, 0, 0]} maxBarSize={40} isAnimationActive={false} />
            ))}
          </BarChart>
        </ResponsiveContainer>
      </div>
      <div className="legend" aria-label="Legend">
        {keys.map((k) => <span key={k}><i style={{ background: SEVERITY_COLORS[k] }} />{k}</span>)}
      </div>
    </>
  )
}

/** Grouped bars with two named series and a legend. */
export function GroupedBarChart({ data, xKey, series, height = 240 }) {
  return (
    <>
      <div className="chart-box" style={{ height }}>
        <ResponsiveContainer>
          <BarChart data={data} margin={{ top: 10, right: 8, left: -14, bottom: 0 }} barGap={2}>
            <CartesianGrid vertical={false} stroke="#e7e7e7" />
            <XAxis dataKey={xKey} {...AXIS} />
            <YAxis {...AXIS} axisLine={false} allowDecimals={false} />
            <Tooltip cursor={{ fill: 'rgba(37,125,224,0.06)' }} content={<TooltipBox />} />
            {series.map((s, i) => (
              <Bar key={s.key} dataKey={s.key} name={s.label} fill={SERIES[i]} radius={[4, 4, 0, 0]} maxBarSize={36} isAnimationActive={false} />
            ))}
          </BarChart>
        </ResponsiveContainer>
      </div>
      <div className="legend">{series.map((s, i) => <span key={s.key}><i style={{ background: SERIES[i] }} />{s.label}</span>)}</div>
    </>
  )
}

/** Single-series line with crosshair tooltip. */
export function TrendLine({ data, xKey, yKey, format, height = 240, name }) {
  return (
    <div className="chart-box" style={{ height }}>
      <ResponsiveContainer>
        <LineChart data={data} margin={{ top: 14, right: 16, left: -10, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke="#e7e7e7" />
          <XAxis dataKey={xKey} {...AXIS} />
          <YAxis {...AXIS} axisLine={false} tickFormatter={format} />
          <Tooltip cursor={{ stroke: '#c2c2c2' }} content={<TooltipBox format={format} />} />
          <Line type="linear" dataKey={yKey} name={name || yKey} stroke={SERIES[0]} strokeWidth={2}
            dot={{ r: 4, fill: SERIES[0], stroke: '#fff', strokeWidth: 2 }} activeDot={{ r: 6 }} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}
