import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Bot, BookOpen, CheckCircle2, ChevronDown, ChevronRight, ClipboardCheck, ExternalLink, ShieldCheck, XCircle } from 'lucide-react'
import { ApprovalBadge, ConfidenceMeter, Markdown, Notice, RiskBadge, fmtTime } from './ui'

const TYPE_LABEL = { runbook: 'Runbook', historical_incident: 'Historical incident', resolution_procedure: 'Procedure',
  application_guide: 'App guide', infrastructure_guide: 'Infra guide', vendor_reference: 'Vendor ref', other: 'Document' }

export function SourcesCard({ sources }) {
  const [open, setOpen] = useState(false)
  const [expanded, setExpanded] = useState(null)
  if (!sources?.length) return null
  const unique = sources.filter((s, i) => sources.findIndex((x) => x.chunk_id === s.chunk_id) === i)
  return (
    <div className="extra-card">
      <button className="toggle-link" style={{ padding: 0, width: '100%', textAlign: 'left' }} onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <h4 style={{ marginBottom: 0 }}>{open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}<BookOpen size={14} /> Retrieved knowledge sources ({unique.length})</h4>
      </button>
      {open && (
        <div style={{ marginTop: 8 }}>
          {unique.map((s) => (
            <div key={s.chunk_id} className="source-item" style={{ flexDirection: 'column', alignItems: 'stretch' }}>
              <div className="row" style={{ alignItems: 'flex-start' }}>
                <span className="tag tag-blue">{s.doc_id}</span>
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontWeight: 560 }}>{s.title}</div>
                  <div className="subtle">{TYPE_LABEL[s.source_type] || s.source_type}{s.section && s.source_type !== 'historical_incident' ? ` · ${s.section}` : ''}</div>
                </div>
                <span className="score" title={`hybrid score; dense ${s.dense_score ?? 'n/a'}, keyword ${s.lexical_score ?? 'n/a'}`}>relevance {Number(s.score).toFixed(2)}</span>
              </div>
              <button className="toggle-link" style={{ alignSelf: 'flex-start' }} onClick={() => setExpanded(expanded === s.chunk_id ? null : s.chunk_id)}>
                {expanded === s.chunk_id ? 'Hide excerpt' : 'Show excerpt'}
              </button>
              {expanded === s.chunk_id && <div className="chunk">{s.excerpt}</div>}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export function ApprovalActions({ approvals, liveApprovals, onDecide, busyId }) {
  if (!approvals?.length) return null
  return (
    <div className="extra-card">
      <h4><ClipboardCheck size={14} /> Human approval required</h4>
      <p className="subtle" style={{ margin: '0 0 6px' }}>Nothing runs automatically. Approved actions are executed as a <strong>simulation only</strong>.</p>
      {approvals.map((a) => {
        const live = liveApprovals?.[a.id] || a
        return (
          <div key={a.id} className="approval-row">
            <span className="tag">{a.id}</span>
            <span style={{ flex: 1, minWidth: 180 }}>{a.action_title}{a.procedure_id && <span className="subtle"> · {a.procedure_id}</span>}</span>
            <RiskBadge value={a.risk_level} />
            {live.status === 'pending' ? (
              <>
                <button className="btn btn-sm btn-success" disabled={busyId === a.id} onClick={() => onDecide(a, 'approve')}>
                  <CheckCircle2 size={14} /> Approve</button>
                <button className="btn btn-sm btn-danger" disabled={busyId === a.id} onClick={() => onDecide(a, 'reject')}>
                  <XCircle size={14} /> Reject</button>
              </>
            ) : (
              <ApprovalBadge value={live.status} />
            )}
          </div>
        )
      })}
    </div>
  )
}

export default function ChatMessage({ message, liveApprovals, onDecide, busyId }) {
  const meta = message.meta || {}
  if (message.role === 'user') {
    return (
      <div className="msg user">
        <div className="msg-body">
          <div className="msg-meta"><span>{fmtTime(message.created_at)}</span><strong>You</strong>{meta.auto && <span className="tag">auto</span>}</div>
          <div className="bubble">{message.content}</div>
        </div>
      </div>
    )
  }
  const isError = meta.type === 'error'
  return (
    <div className="msg assistant">
      <div className="msg-avatar"><Bot size={18} /></div>
      <div className="msg-body" style={{ flex: 1 }}>
        <div className="msg-meta">
          <strong>AI assistant</strong><span>{fmtTime(message.created_at)}</span>
          {meta.llm_mode === 'extractive_fallback' && <span className="tag" style={{ background: '#fff4e5', color: '#9a4b00' }}>extractive mode</span>}
          {meta.duration_seconds !== undefined && <span>· {meta.duration_seconds}s</span>}
        </div>
        <div className={`bubble ${isError ? 'error' : ''}`}><Markdown>{message.content}</Markdown></div>
        <div className="extras">
          {meta.confidence?.score !== undefined && (
            <div className="extra-card"><h4><ShieldCheck size={14} /> Evidence-based confidence</h4><ConfidenceMeter confidence={meta.confidence} /></div>
          )}
          <ApprovalActions approvals={meta.approvals} liveApprovals={liveApprovals} onDecide={onDecide} busyId={busyId} />
          <SourcesCard sources={meta.sources} />
          {(meta.warnings?.length > 0) && <Notice kind="warn">{meta.warnings.join(' ')}</Notice>}
          {meta.notes?.filter((n) => !n.startsWith('Created incident') && !n.includes('EXTRACTIVE')).map((n) => <Notice key={n}>{n}</Notice>)}
          {meta.investigation_id && meta.type !== 'answer' && (
            <div className="row-wrap">
              <Link className="btn btn-sm" to={`/investigations/${meta.investigation_id}`}><ExternalLink size={13} /> Investigation {meta.investigation_id}</Link>
              {meta.incident_id && <Link className="btn btn-sm" to={`/incidents/${meta.incident_id}`}><ExternalLink size={13} /> Incident {meta.incident_id}</Link>}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
