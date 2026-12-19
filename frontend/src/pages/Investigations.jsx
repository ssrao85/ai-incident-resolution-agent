import { Link, useNavigate, useParams } from 'react-router-dom'
import { MessagesSquare, Microscope } from 'lucide-react'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import { StageStepper, StageTimeline } from '../components/StageTimeline'
import { ApprovalBadge, ConfidenceMeter, Empty, ErrorNotice, Loading, Notice, RiskBadge, SeverityBadge, StatusBadge, fmtDate } from '../components/ui'

const STATUS_LABEL = { running: 'Running', awaiting_approval: 'Awaiting approval', completed: 'Completed', needs_info: 'Needs information',
  rejected: 'Actions rejected', failed: 'Failed', superseded: 'Superseded' }

function SourceTable({ rows, empty }) {
  if (!rows?.length) return <div className="subtle">{empty}</div>
  return (
    <div className="table-wrap">
      <table className="table">
        <thead><tr><th>Label</th><th>Document</th><th>Section</th><th>Type</th><th>Relevance</th><th>Dense</th><th>Keyword</th></tr></thead>
        <tbody>{rows.map((s) => (
          <tr key={s.chunk_id}>
            <td className="mono">{s.label}</td>
            <td><span className="tag tag-blue">{s.doc_id}</span> {s.title}{s.retrieved_for && <span className="subtle"> · retrieved for top hypothesis</span>}</td>
            <td className="subtle">{s.source_type === 'historical_incident' ? '—' : s.section}</td>
            <td>{s.source_type.replace('_', ' ')}</td>
            <td className="tabular"><strong>{s.score.toFixed(2)}</strong></td>
            <td className="tabular subtle">{s.dense_score?.toFixed(2) ?? '—'}</td>
            <td className="tabular subtle">{s.lexical_score?.toFixed(2) ?? '—'}</td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  )
}

function Detail({ id }) {
  const { data: inv, error, loading } = useApi(() => api.investigation(id), [id], { interval: 8000 })
  if (loading && !inv) return <Loading />
  if (error) return <ErrorNotice error={error} />
  const inc = inv.incident
  const rc = inv.root_cause || {}
  const conf = inv.confidence_breakdown || {}
  return (
    <div className="stack">
      <div className="card card-pad stack" style={{ gap: 12 }}>
        <div className="row-wrap">
          <span className="tag tag-blue">{inv.id}</span><span className="badge st-Investigating">{STATUS_LABEL[inv.status] || inv.status}</span>
          {inv.llm_mode === 'extractive_fallback' && <span className="tag" style={{ background: '#fff4e5', color: '#9a4b00' }}>extractive fallback (LLM unavailable)</span>}
          {inv.retrieval_mode && <span className="tag">{inv.retrieval_mode}</span>}
          <span className="spacer" />
          {inv.conversation_id && <Link className="btn btn-sm" to={`/chat/${inv.conversation_id}`}><MessagesSquare size={14} /> Open in chat</Link>}
        </div>
        {inc && (
          <div className="row-wrap" style={{ alignItems: 'baseline' }}>
            <Link to={`/incidents/${inc.id}`}><h2>{inc.id}: {inc.title}</h2></Link>
            <SeverityBadge value={inc.severity} /><StatusBadge value={inc.status} /><span className="subtle">{inc.application} · {inc.environment}</span>
          </div>
        )}
        <StageStepper stages={inv.stages} />
        <div className="subtle">Started {fmtDate(inv.created_at)} · updated {fmtDate(inv.updated_at)}{inv.completed_at ? ` · completed ${fmtDate(inv.completed_at)}` : ''}</div>
        {inv.error && <Notice kind="danger">{inv.error}</Notice>}
      </div>

      <div className="grid grid-3">
        <div className="card card-pad">
          <h3 style={{ marginBottom: 10 }}>Workflow stages</h3>
          <StageTimeline stages={inv.stages} />
        </div>
        <div className="card card-pad span-2 stack" style={{ gap: 12 }}>
          <h3>AI findings</h3>
          <dl className="kv">
            <dt>Classification</dt><dd>{inv.classification.category} · provisional severity {inv.classification.severity} <span className="subtle">({inv.classification.method})</span></dd>
            <dt>Severity rationale</dt><dd>{inv.classification.severity_rationale || '—'}</dd>
            <dt>Application</dt><dd>{inv.entities.application || '—'}</dd>
            <dt>Error codes</dt><dd>{inv.entities.error_codes?.join(', ') || '—'}</dd>
            <dt>Symptoms</dt><dd>{inv.entities.symptoms?.join('; ') || '—'}</dd>
          </dl>
          <div>
            <div className="subtle">Likely root cause</div>
            <div style={{ fontWeight: 560 }}>{rc.summary || 'Not determined.'}</div>
          </div>
          {rc.hypotheses?.length > 0 && (
            <table className="table">
              <thead><tr><th>#</th><th>Hypothesis</th><th>Category</th><th>Likelihood</th><th>Evidence</th></tr></thead>
              <tbody>{rc.hypotheses.map((h, i) => (
                <tr key={i}><td>{i + 1}</td><td>{h.cause}<div className="subtle">{h.reasoning}</div></td><td>{h.category}</td>
                  <td>{h.likelihood}</td><td className="nowrap">{h.evidence_doc_ids.join(', ')}</td></tr>
              ))}</tbody>
            </table>
          )}
          {rc.invalid_citations_removed > 0 && <Notice kind="warn">{rc.invalid_citations_removed} unsupported citation(s)/hypothesis(es) from the model were removed by the grounding check.</Notice>}
          {rc.information_needed?.length > 0 && (
            <div><div className="subtle">Information that would confirm the root cause</div><ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>{rc.information_needed.map((x) => <li key={x}>{x}</li>)}</ul></div>
          )}
        </div>
      </div>

      <div className="grid grid-3">
        <div className="card card-pad stack" style={{ gap: 10 }}>
          <h3>Confidence score</h3>
          {inv.confidence === null ? <div className="subtle">Not computed for this investigation.</div> : (
            <>
              <ConfidenceMeter confidence={conf} />
              <table className="table">
                <thead><tr><th>Component</th><th>Value</th><th>Weight</th></tr></thead>
                <tbody>{Object.entries(conf.components || {}).map(([k, v]) => (
                  <tr key={k}><td>{k}</td><td className="tabular">{v.toFixed(2)}</td><td className="tabular">{conf.weights?.[k]}</td></tr>
                ))}
                {conf.penalty > 0 && <tr><td>penalty</td><td className="tabular">−{conf.penalty.toFixed(2)}</td><td /></tr>}</tbody>
              </table>
              <div className="subtle">{conf.method}. The score is computed from the evidence, not self-reported by the LLM.</div>
            </>
          )}
        </div>
        <div className="card card-pad span-2 stack" style={{ gap: 10 }}>
          <h3>Recommended troubleshooting steps</h3>
          {inv.recommendations.length === 0 ? <div className="subtle">No recommendations.</div> : (
            <ol style={{ margin: 0, paddingLeft: 20 }} className="stack">
              {inv.recommendations.map((r) => (
                <li key={r.step}>
                  <div className="row-wrap"><strong>{r.title}</strong><span className="tag">{r.type}</span>
                    {r.safety && <span className={`badge ${r.safety.decision === 'blocked' ? 'risk-Critical' : r.safety.decision === 'requires_approval' ? 'risk-Medium' : r.safety.decision === 'conditional' ? 'ap-superseded' : 'risk-Low'}`}>{r.safety.decision.replace('_', ' ')}</span>}
                    {r.procedure_id && <span className="tag tag-blue">{r.procedure_id}</span>}</div>
                  {r.details && <div>{r.details}</div>}
                  {r.safety?.decision === 'conditional' && <div className="subtle">⏸ {r.safety.reason}</div>}
                  {r.command && <div>Command (read-only, run by an engineer): <code>{r.command}</code></div>}
                  <div className="subtle">Why: {r.rationale || '—'} · Source: {r.evidence_doc_ids?.join(', ') || 'none (general practice)'}</div>
                </li>
              ))}
            </ol>
          )}
          {inv.safety_review?.policy && <div className="subtle">Safety review: {inv.safety_review.policy}; auto-execution {inv.safety_review.auto_execution}.</div>}
        </div>
      </div>

      <div className="card card-pad stack" style={{ gap: 10 }}>
        <h3>Retrieved documents</h3>
        <SourceTable rows={inv.retrieved_docs} empty="No documents above the relevance threshold." />
        <h3 style={{ marginTop: 8 }}>Relevant historical incidents</h3>
        <SourceTable rows={inv.historical_incidents} empty="No similar historical incidents above the relevance threshold." />
      </div>

      {(inv.approvals.length > 0 || inv.verification?.status) && (
        <div className="card card-pad stack" style={{ gap: 10 }}>
          <h3>Human approval & verification</h3>
          {inv.approvals.map((a) => (
            <div key={a.id} className="approval-row">
              <span className="tag">{a.id}</span><span style={{ flex: 1 }}>{a.action_title}</span><RiskBadge value={a.risk_level} /><ApprovalBadge value={a.status} />
              <span className="subtle">{a.approver ? `${a.approver} · ${fmtDate(a.decided_at)}` : ''}</span>
              <span className="subtle">{a.execution_status.replace('_', ' ')}</span>
            </div>
          ))}
          {inv.verification?.message && <Notice kind={inv.verification.status === 'resolved_simulated' ? 'success' : 'info'}>{inv.verification.message}</Notice>}
          <Link to="/approvals" className="subtle">Open Approval Center →</Link>
        </div>
      )}
    </div>
  )
}

export default function Investigations() {
  const { investigationId } = useParams()
  const navigate = useNavigate()
  const { data, error, loading } = useApi(() => api.investigations({ limit: 100 }), [investigationId], { interval: 15000 })
  return (
    <div className="stack">
      <div className="page-header">
        <div><h1>AI Investigation</h1><p>Workflow stages, findings, evidence and confidence for each investigation run by the LangGraph agent.</p></div>
        {investigationId && <button className="btn" onClick={() => navigate('/investigations')}>All investigations</button>}
      </div>
      {investigationId ? <Detail id={investigationId} /> : (
        <div className="card"><div className="card-body">
          <ErrorNotice error={error} />
          {loading && !data && <Loading />}
          {data?.length === 0 && <Empty><Microscope size={24} /><div>No investigations yet. Report an incident in the <Link to="/chat">AI Chat Assistant</Link> or run one from an incident.</div></Empty>}
          {data?.length > 0 && (
            <table className="table">
              <thead><tr><th>ID</th><th>Incident</th><th>Status</th><th>Confidence</th><th>LLM mode</th><th>Retrieval</th><th>Started</th></tr></thead>
              <tbody>{data.map((v) => (
                <tr key={v.id} className="clickable" onClick={() => navigate(`/investigations/${v.id}`)}>
                  <td className="mono">{v.id}</td><td className="mono">{v.incident_id}</td><td>{STATUS_LABEL[v.status] || v.status}</td>
                  <td className="tabular">{v.confidence !== null ? `${Math.round(v.confidence * 100)}%` : '—'}</td>
                  <td>{v.llm_mode || '—'}</td><td className="subtle">{v.retrieval_mode || '—'}</td><td className="subtle">{fmtDate(v.created_at)}</td>
                </tr>
              ))}</tbody>
            </table>
          )}
        </div></div>
      )}
    </div>
  )
}
