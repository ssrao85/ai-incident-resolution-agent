import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Bot, Microscope, Plus, Search } from 'lucide-react'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import { ApprovalBadge, Drawer, ErrorNotice, Loading, Modal, RiskBadge, SeverityBadge, StatusBadge, fmtDate, toast } from '../components/ui'

const SEVERITIES = ['Critical', 'High', 'Medium', 'Low']
const STATUSES = ['Open', 'Investigating', 'Awaiting Approval', 'Resolved', 'Closed', 'Reopened']
const CATEGORIES = ['Database', 'Application', 'Infrastructure', 'Network', 'Batch', 'Security', 'Other']
const TEAMS = ['Database Operations', 'Network Operations', 'Application Support', 'Payments Support', 'Batch Operations', 'Identity and Access']

export function CreateIncidentModal({ onClose, onCreated }) {
  const [form, setForm] = useState({ title: '', description: '', application: '', environment: 'Production', severity: 'Medium',
    category: 'Other', assigned_team: '', error_codes: '', start_investigation: false })
  const [error, setError] = useState(null)
  const [saving, setSaving] = useState(false)
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }))
  const submit = async (e) => {
    e.preventDefault()
    setSaving(true)
    setError(null)
    try {
      const body = { ...form, application: form.application || 'Unknown', assigned_team: form.assigned_team || null,
        error_codes: form.error_codes.split(',').map((s) => s.trim()).filter(Boolean) }
      const inc = await api.createIncident(body)
      toast(`Created ${inc.id}${form.start_investigation ? ' and ran the AI investigation' : ''}`)
      onCreated(inc)
    } catch (err) {
      setError(err)
    } finally {
      setSaving(false)
    }
  }
  return (
    <Modal title="Create incident" onClose={onClose} footer={<>
      <button className="btn" onClick={onClose} type="button">Cancel</button>
      <button className="btn btn-primary" form="create-incident" type="submit" disabled={saving}>{saving ? (form.start_investigation ? 'Creating and investigating…' : 'Creating…') : 'Create incident'}</button>
    </>}>
      <form id="create-incident" className="form-grid" onSubmit={submit}>
        <div className="field full"><label htmlFor="ci-title">Title</label><input id="ci-title" className="input" required minLength={5} value={form.title} onChange={set('title')} /></div>
        <div className="field full"><label htmlFor="ci-desc">Description</label><textarea id="ci-desc" className="textarea" required minLength={10} value={form.description} onChange={set('description')} /></div>
        <div className="field"><label htmlFor="ci-app">Application</label><input id="ci-app" className="input" value={form.application} onChange={set('application')} placeholder="e.g. Payment Processing" /></div>
        <div className="field"><label htmlFor="ci-env">Environment</label><select id="ci-env" className="select" value={form.environment} onChange={set('environment')}>{['Production', 'Staging', 'Development'].map((x) => <option key={x}>{x}</option>)}</select></div>
        <div className="field"><label htmlFor="ci-sev">Severity</label><select id="ci-sev" className="select" value={form.severity} onChange={set('severity')}>{SEVERITIES.map((x) => <option key={x}>{x}</option>)}</select></div>
        <div className="field"><label htmlFor="ci-cat">Category</label><select id="ci-cat" className="select" value={form.category} onChange={set('category')}>{CATEGORIES.map((x) => <option key={x}>{x}</option>)}</select></div>
        <div className="field"><label htmlFor="ci-team">Assigned team</label><select id="ci-team" className="select" value={form.assigned_team} onChange={set('assigned_team')}><option value="">Unassigned</option>{TEAMS.map((x) => <option key={x}>{x}</option>)}</select></div>
        <div className="field"><label htmlFor="ci-codes">Error codes</label><input id="ci-codes" className="input" value={form.error_codes} onChange={set('error_codes')} placeholder="ORA-12170, HTTP-504" /></div>
        <label className="row full" style={{ fontSize: 13 }}><input type="checkbox" checked={form.start_investigation} onChange={set('start_investigation')} /> Run the AI investigation immediately (takes up to a minute with a local LLM)</label>
        {error && <div className="full"><ErrorNotice error={error} /></div>}
      </form>
    </Modal>
  )
}

function IncidentDetail({ id, onClose, onChanged }) {
  const { data: inc, error, loading, reload } = useApi(() => api.incident(id), [id])
  const [busy, setBusy] = useState(false)
  const navigate = useNavigate()
  const update = async (body) => {
    setBusy(true)
    try {
      await api.updateIncident(id, { ...body, actor: localStorage.getItem('incident-agent.approver') || 'user' })
      await reload(true)
      onChanged()
    } catch (e) { toast(e.message, 'error') } finally { setBusy(false) }
  }
  const investigate = async () => {
    setBusy(true)
    try {
      const inv = await api.startInvestigation(id)
      toast(`Investigation ${inv.id} completed`)
      navigate(`/investigations/${inv.id}`)
    } catch (e) { toast(e.message, 'error') } finally { setBusy(false) }
  }
  const latestInv = inc?.investigations?.[0]
  return (
    <Drawer onClose={onClose} header={inc ? (
      <div className="stack" style={{ gap: 6 }}>
        <div className="row-wrap"><span className="tag tag-blue">{inc.id}</span><SeverityBadge value={inc.severity} /><StatusBadge value={inc.status} />
          {inc.is_synthetic && <span className="tag tag-synthetic">synthetic</span>}<span className="tag">source: {inc.source}</span></div>
        <h2>{inc.title}</h2>
      </div>) : <h2>{id}</h2>}>
      {loading && !inc && <Loading />}
      <ErrorNotice error={error} />
      {inc && (
        <>
          <div className="card card-pad stack" style={{ gap: 12 }}>
            <div className="row-wrap">
              <label className="field" style={{ minWidth: 170 }}><span className="subtle">Status</span>
                <select className="select" value={inc.status} disabled={busy} onChange={(e) => update({ status: e.target.value })} aria-label="Update status">
                  {STATUSES.map((s) => <option key={s}>{s}</option>)}</select></label>
              <label className="field" style={{ minWidth: 200 }}><span className="subtle">Assigned team</span>
                <select className="select" value={inc.assigned_team || ''} disabled={busy} onChange={(e) => update({ assigned_team: e.target.value })} aria-label="Assign team">
                  <option value="" disabled>Unassigned</option>{TEAMS.map((s) => <option key={s}>{s}</option>)}</select></label>
              <label className="field" style={{ minWidth: 140 }}><span className="subtle">Severity</span>
                <select className="select" value={inc.severity} disabled={busy} onChange={(e) => update({ severity: e.target.value })} aria-label="Update severity">
                  {SEVERITIES.map((s) => <option key={s}>{s}</option>)}</select></label>
              <div className="spacer" />
              <button className="btn btn-primary" onClick={investigate} disabled={busy}><Microscope size={15} /> {busy ? 'Working…' : 'Run AI investigation'}</button>
            </div>
            <dl className="kv">
              <dt>Application</dt><dd>{inc.application}</dd>
              <dt>Environment</dt><dd>{inc.environment}</dd>
              <dt>Category</dt><dd>{inc.category}</dd>
              <dt>Error codes</dt><dd>{inc.error_codes.join(', ') || '—'}</dd>
              <dt>Symptoms</dt><dd>{inc.symptoms.join('; ') || '—'}</dd>
              <dt>Created</dt><dd>{fmtDate(inc.created_at)}</dd>
              <dt>Resolved</dt><dd>{fmtDate(inc.resolved_at)}</dd>
              <dt>Reopened</dt><dd>{inc.reopened_count} time(s)</dd>
            </dl>
          </div>
          <div className="card card-pad"><h3 style={{ marginBottom: 6 }}>Description</h3><div style={{ whiteSpace: 'pre-wrap' }}>{inc.description}</div></div>
          <div className="card card-pad stack" style={{ gap: 8 }}>
            <h3>Root cause & resolution</h3>
            <div><span className="subtle">Root cause{inc.root_cause_category ? ` · ${inc.root_cause_category}` : ''}</span><div>{inc.root_cause || 'Not determined yet.'}</div></div>
            <div><span className="subtle">Resolution</span><div>{inc.resolution || 'Not resolved yet.'}</div></div>
          </div>
          {latestInv && <RecommendedResolutions investigationId={latestInv.id} />}
          <div className="card card-pad">
            <h3 style={{ marginBottom: 8 }}>Investigation history</h3>
            {inc.investigations.length === 0 ? <div className="subtle">No AI investigations yet.</div> : (
              <table className="table"><thead><tr><th>ID</th><th>Status</th><th>Confidence</th><th>Mode</th><th>Started</th><th /></tr></thead>
                <tbody>{inc.investigations.map((v) => (
                  <tr key={v.id}><td className="mono">{v.id}</td><td>{v.status.replace('_', ' ')}</td>
                    <td className="tabular">{v.confidence !== null ? `${Math.round(v.confidence * 100)}%` : '—'}</td><td>{v.llm_mode || '—'}</td>
                    <td className="subtle">{fmtDate(v.created_at)}</td>
                    <td className="nowrap"><Link to={`/investigations/${v.id}`}>Details</Link>{v.conversation_id && <> · <Link to={`/chat/${v.conversation_id}`}>Chat</Link></>}</td></tr>
                ))}</tbody></table>
            )}
          </div>
          {inc.approvals.length > 0 && (
            <div className="card card-pad"><h3 style={{ marginBottom: 8 }}>Approvals</h3>
              {inc.approvals.map((a) => (
                <div key={a.id} className="approval-row"><span className="tag">{a.id}</span><span style={{ flex: 1 }}>{a.action_title}</span>
                  <RiskBadge value={a.risk_level} /><ApprovalBadge value={a.status} /></div>
              ))}
            </div>
          )}
          <div className="card card-pad">
            <h3 style={{ marginBottom: 8 }}>Activity history</h3>
            <ul className="events">{[...inc.events].reverse().map((e) => (
              <li key={e.id}><time>{fmtDate(e.created_at)}</time><span><strong>{e.actor}</strong> · {e.message}</span></li>
            ))}</ul>
          </div>
        </>
      )}
    </Drawer>
  )
}

function RecommendedResolutions({ investigationId }) {
  const { data } = useApi(() => api.investigation(investigationId), [investigationId])
  if (!data?.recommendations?.length) return null
  return (
    <div className="card card-pad">
      <h3 style={{ marginBottom: 8 }}>Recommended resolution ({data.id})</h3>
      <ol style={{ margin: 0, paddingLeft: 20 }}>
        {data.recommendations.map((r) => (
          <li key={r.step} style={{ marginBottom: 6 }}><strong>{r.title}</strong> <span className="subtle">({r.type}{r.evidence_doc_ids?.length ? ` · ${r.evidence_doc_ids.join(', ')}` : ''})</span>
            {r.rationale && <div className="subtle">{r.rationale}</div>}</li>
        ))}
      </ol>
    </div>
  )
}

export default function Incidents() {
  const { incidentId } = useParams()
  const navigate = useNavigate()
  const [q, setQ] = useState('')
  const [debounced, setDebounced] = useState('')
  const [filters, setFilters] = useState({ severity: '', status: '', application: '' })
  const [creating, setCreating] = useState(false)
  useEffect(() => { const t = setTimeout(() => setDebounced(q), 250); return () => clearTimeout(t) }, [q])
  const { data, error, loading, reload } = useApi(() => api.incidents({ q: debounced, ...filters, limit: 200 }), [debounced, JSON.stringify(filters)])
  const apps = useApi(() => api.dashboard({}), [])
  const set = (k) => (e) => setFilters((f) => ({ ...f, [k]: e.target.value }))

  return (
    <div className="stack">
      <div className="page-header">
        <div><h1>Incidents</h1><p>Search, filter and manage incidents. Incidents reported in the AI chat appear here automatically.</p></div>
        <div className="row">
          <Link to="/chat" className="btn"><Bot size={15} /> Report via AI chat</Link>
          <button className="btn btn-primary" onClick={() => setCreating(true)}><Plus size={15} /> Create incident</button>
        </div>
      </div>
      <div className="card">
        <div className="card-body">
          <div className="filters" style={{ marginBottom: 12 }}>
            <div className="ask-box" style={{ boxShadow: 'none', padding: '6px 10px', maxWidth: 360 }}>
              <Search size={14} color="#8a94ab" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search ID, title, description, root cause" aria-label="Search incidents" />
            </div>
            <select className="select" value={filters.severity} onChange={set('severity')} aria-label="Filter severity"><option value="">All severities</option>{SEVERITIES.map((s) => <option key={s}>{s}</option>)}</select>
            <select className="select" value={filters.status} onChange={set('status')} aria-label="Filter status"><option value="">All statuses</option>{STATUSES.map((s) => <option key={s}>{s}</option>)}</select>
            <select className="select" value={filters.application} onChange={set('application')} aria-label="Filter application"><option value="">All applications</option>{apps.data?.filter_options.applications.map((s) => <option key={s}>{s}</option>)}</select>
            <span className="spacer" /><span className="subtle">{data ? `${data.total} incident(s)` : ''}</span>
          </div>
          <ErrorNotice error={error} onRetry={reload} />
          {loading && !data && <Loading />}
          {data && (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Incident ID</th><th>Title / Description</th><th>Application</th><th>Env</th><th>Severity</th><th>Status</th><th>Created</th><th>Assigned team</th><th>Root cause</th><th>Resolution</th></tr></thead>
                <tbody>
                  {data.items.map((i) => (
                    <tr key={i.id} className="clickable" onClick={() => navigate(`/incidents/${i.id}`)}>
                      <td className="mono nowrap">{i.id}</td>
                      <td><div className="title-cell">{i.title}</div><div className="desc">{i.description}</div></td>
                      <td>{i.application}</td><td>{i.environment}</td>
                      <td><SeverityBadge value={i.severity} /></td><td><StatusBadge value={i.status} /></td>
                      <td className="nowrap subtle">{fmtDate(i.created_at, false)}</td>
                      <td>{i.assigned_team || <span className="subtle">Unassigned</span>}</td>
                      <td><div className="desc" title={i.root_cause || ''}>{i.root_cause_category || i.root_cause || '—'}</div></td>
                      <td><div className="desc" title={i.resolution || ''}>{i.resolution || '—'}</div></td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {data.items.length === 0 && <div className="empty">No incidents match your search.</div>}
            </div>
          )}
        </div>
      </div>
      {creating && <CreateIncidentModal onClose={() => setCreating(false)} onCreated={(inc) => { setCreating(false); reload(); navigate(`/incidents/${inc.id}`) }} />}
      {incidentId && <IncidentDetail id={incidentId} onClose={() => navigate('/incidents')} onChanged={() => reload(true)} />}
    </div>
  )
}

