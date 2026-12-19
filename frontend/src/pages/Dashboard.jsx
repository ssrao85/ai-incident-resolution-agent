import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Activity, AlertOctagon, CheckCircle2, Clock, FolderOpen, Gauge, Microscope, RefreshCw } from 'lucide-react'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import { ChartCard, HBarList, SEVERITY_COLORS, SimpleBarChart } from '../components/charts'
import { ErrorNotice, Loading, SeverityBadge, StatusBadge, fmtDate, fmtHours, fmtPct } from '../components/ui'

function Kpi({ icon: Icon, label, value, sub, title }) {
  return (
    <div className="card kpi" title={title}>
      <div className="kpi-label"><span className="kpi-icon"><Icon size={16} /></span>{label}</div>
      <div className="kpi-value">{value}</div>
      {sub && <div className="kpi-sub">{sub}</div>}
    </div>
  )
}

export default function Dashboard() {
  const [filters, setFilters] = useState({ date_from: '', date_to: '', severity: '', application: '', status: '' })
  const { data, error, loading, reload } = useApi(() => api.dashboard(filters), [JSON.stringify(filters)], { interval: 30000 })
  const navigate = useNavigate()
  const set = (k) => (e) => setFilters((f) => ({ ...f, [k]: e.target.value }))
  const k = data?.kpis
  const opts = data?.filter_options

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1>Incident overview</h1>
          <p>Live view of incidents, AI investigations and resolution performance from the application database.</p>
        </div>
        <div className="filters" role="group" aria-label="Dashboard filters">
          <input type="date" className="input" value={filters.date_from} onChange={set('date_from')} aria-label="From date" />
          <input type="date" className="input" value={filters.date_to} onChange={set('date_to')} aria-label="To date" />
          <select className="select" value={filters.severity} onChange={set('severity')} aria-label="Severity">
            <option value="">All severities</option>{opts?.severities.map((s) => <option key={s}>{s}</option>)}
          </select>
          <select className="select" value={filters.application} onChange={set('application')} aria-label="Application">
            <option value="">All applications</option>{opts?.applications.map((s) => <option key={s}>{s}</option>)}
          </select>
          <select className="select" value={filters.status} onChange={set('status')} aria-label="Status">
            <option value="">All statuses</option>{opts?.statuses.map((s) => <option key={s}>{s}</option>)}
          </select>
          <button className="icon-btn" onClick={() => reload()} aria-label="Refresh"><RefreshCw size={15} /></button>
        </div>
      </div>

      <ErrorNotice error={error} onRetry={reload} />
      {loading && !data && <Loading />}
      {data && (
        <>
          <div className="grid grid-kpi">
            <Kpi icon={FolderOpen} label="Total incidents" value={k.total_incidents} sub="in current filter" />
            <Kpi icon={Activity} label="Open incidents" value={k.open_incidents} sub="not resolved or closed" />
            <Kpi icon={AlertOctagon} label="Critical incidents" value={k.critical_incidents} sub={`${k.critical_open} still open`} />
            <Kpi icon={CheckCircle2} label="Resolved incidents" value={k.resolved_incidents} sub="resolved or closed" />
            <Kpi icon={Clock} label="Avg resolution time" value={fmtHours(k.avg_resolution_hours)} sub="created → resolved"
              title={data.kpi_definitions.avg_resolution_hours} />
            <Kpi icon={Gauge} label="Resolution success" value={fmtPct(k.resolution_success_rate)} sub="resolved without reopening"
              title={data.kpi_definitions.resolution_success_rate} />
          </div>

          <div className="grid grid-3">
            <ChartCard title="Incidents by severity" subtitle="Count per severity level" rows={data.by_severity}
              columns={[{ key: 'severity', label: 'Severity' }, { key: 'count', label: 'Incidents' }]}>
              <SimpleBarChart data={data.by_severity} xKey="severity" yKey="count" name="Incidents"
                colorFor={(d) => SEVERITY_COLORS[d.severity]} height={230} />
            </ChartCard>
            <ChartCard title="Status distribution" subtitle="Current status of incidents" rows={data.status_distribution}
              columns={[{ key: 'status', label: 'Status' }, { key: 'count', label: 'Incidents' }]}>
              <HBarList data={data.status_distribution} labelKey="status" valueKey="count" />
            </ChartCard>
            <ChartCard title="Top root causes" subtitle="Root-cause category of analysed incidents" rows={data.top_root_causes}
              columns={[{ key: 'root_cause', label: 'Root cause' }, { key: 'count', label: 'Incidents' }]}
              empty="No root causes recorded in this filter.">
              <HBarList data={data.top_root_causes} labelKey="root_cause" valueKey="count" />
            </ChartCard>
          </div>

          <div className="grid grid-3">
            <div className="card span-2">
              <div className="card-header"><h2>Recent incidents</h2><Link to="/incidents" className="subtle">View all →</Link></div>
              <div className="card-body table-wrap">
                <table className="table">
                  <thead><tr><th>ID</th><th>Title</th><th>Application</th><th>Severity</th><th>Status</th><th>Created</th></tr></thead>
                  <tbody>
                    {data.recent_incidents.map((i) => (
                      <tr key={i.id} className="clickable" onClick={() => navigate(`/incidents/${i.id}`)}>
                        <td className="mono nowrap">{i.id}</td>
                        <td className="title-cell">{i.title}{i.source === 'chat' && <span className="tag tag-blue" style={{ marginLeft: 6 }}>via chat</span>}</td>
                        <td>{i.application}</td><td><SeverityBadge value={i.severity} /></td>
                        <td><StatusBadge value={i.status} /></td><td className="nowrap subtle">{fmtDate(i.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {data.recent_incidents.length === 0 && <div className="empty">No incidents match the filters.</div>}
              </div>
            </div>
            <div className="card">
              <div className="card-header"><h2>Recent AI investigations</h2><Link to="/investigations" className="subtle">All →</Link></div>
              <div className="card-body stack" style={{ gap: 8 }}>
                {data.recent_investigations.length === 0 && (
                  <div className="empty"><Microscope size={22} /><div>No investigations yet. Report an incident in the <Link to="/chat">AI Chat Assistant</Link>.</div></div>
                )}
                {data.recent_investigations.map((v) => (
                  <Link key={v.id} to={`/investigations/${v.id}`} className="conv-item" style={{ color: 'inherit', textDecoration: 'none' }}>
                    <span className="row" style={{ justifyContent: 'space-between' }}>
                      <span className="t">{v.incident_id} · {v.incident_title}</span>
                    </span>
                    <span className="subtle">{v.id} · {v.status.replace('_', ' ')} · {v.confidence !== null ? `confidence ${Math.round(v.confidence * 100)}%` : 'no score'}
                      {v.root_cause_category ? ` · ${v.root_cause_category}` : ''}{v.llm_mode === 'extractive_fallback' ? ' · extractive' : ''}</span>
                  </Link>
                ))}
              </div>
            </div>
          </div>
          <p className="subtle">{data.data_notice}</p>
        </>
      )}
    </div>
  )
}
