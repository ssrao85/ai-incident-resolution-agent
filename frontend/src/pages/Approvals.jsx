import { useState } from 'react'
import { Link } from 'react-router-dom'
import { CheckCircle2, ShieldAlert, XCircle } from 'lucide-react'
import { api } from '../services/api'
import { useApi, useApprover } from '../hooks/useApi'
import { ApprovalBadge, Empty, ErrorNotice, Loading, Modal, Notice, RiskBadge, fmtDate, toast } from '../components/ui'

const TABS = [['pending', 'Pending'], ['approved', 'Approved'], ['rejected', 'Rejected'], ['superseded', 'Superseded']]

function DecisionModal({ approval, action, onClose, onDone }) {
  const [approver, setApprover] = useApprover()
  const [comment, setComment] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const submit = async () => {
    setBusy(true)
    setError(null)
    try {
      const res = action === 'approve' ? await api.approve(approval.id, approver, comment) : await api.reject(approval.id, approver, comment)
      toast(`${approval.id} ${action === 'approve' ? 'approved and simulated' : 'rejected (not executed)'} · incident ${res.incident.id} is ${res.incident.status}`)
      onDone(res)
    } catch (e) { setError(e) } finally { setBusy(false) }
  }
  return (
    <Modal title={`${action === 'approve' ? 'Approve' : 'Reject'} ${approval.id}`} onClose={onClose} footer={<>
      <button className="btn" onClick={onClose}>Cancel</button>
      <button className={`btn ${action === 'approve' ? 'btn-success' : 'btn-danger'}`} onClick={submit} disabled={busy || approver.trim().length < 2}>
        {busy ? 'Recording…' : action === 'approve' ? 'Approve & run simulation' : 'Reject action'}</button>
    </>}>
      <div className="stack" style={{ gap: 12 }}>
        <div><strong>{approval.action_title}</strong><div className="subtle">{approval.incident_id} · <RiskBadge value={approval.risk_level} /></div></div>
        {action === 'approve'
          ? <Notice kind="warn">Approval is recorded with your name and time. The action is then executed as a <strong>simulation only</strong> — no command runs against any system.</Notice>
          : <Notice>The action will not be executed. The incident stays open if all actions are rejected.</Notice>}
        <div className="field"><label htmlFor="approver">Approver</label><input id="approver" className="input" value={approver} onChange={(e) => setApprover(e.target.value)} /><span className="hint">Demo identity; production requires authentication and role-based access control.</span></div>
        <div className="field"><label htmlFor="comment">Comment</label><textarea id="comment" className="textarea" value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Reason for the decision (optional)" /></div>
        {error && <ErrorNotice error={error} />}
      </div>
    </Modal>
  )
}

function ApprovalCard({ a, onDecide }) {
  const [open, setOpen] = useState(a.status !== 'pending' && a.execution_status === 'simulated_success')
  const res = a.execution_result || {}
  return (
    <div className="card card-pad stack" style={{ gap: 10 }}>
      <div className="row-wrap">
        <span className="tag">{a.id}</span>
        <Link to={`/incidents/${a.incident_id}`} className="tag tag-blue">{a.incident_id}</Link>
        <Link to={`/investigations/${a.investigation_id}`} className="subtle">{a.investigation_id}</Link>
        <RiskBadge value={a.risk_level} /><ApprovalBadge value={a.status} />
        <span className="spacer" /><span className="subtle">Requested {fmtDate(a.created_at)}</span>
      </div>
      <div>
        <h3>{a.action_title}</h3>
        {a.action_description && <div className="muted">{a.action_description}</div>}
        {a.procedure_id && <div className="subtle">Linked procedure: <strong>{a.procedure_id}</strong></div>}
      </div>
      <div><div className="subtle">Reason for recommendation</div><div>{a.reason || '—'}</div></div>
      <div>
        <div className="subtle">Supporting evidence</div>
        {a.evidence.length === 0 ? <div>—</div> : (
          <div className="row-wrap" style={{ marginTop: 4 }}>{a.evidence.map((e) => (
            <span key={e.label + e.doc_id} className="tag" title={`${e.title}${e.section ? ` > ${e.section}` : ''}`}>{e.doc_id} · {Number(e.score).toFixed(2)}</span>
          ))}</div>
        )}
      </div>
      {a.status === 'pending' ? (
        <div className="row">
          <button className="btn btn-success" onClick={() => onDecide(a, 'approve')}><CheckCircle2 size={15} /> Approve</button>
          <button className="btn btn-danger" onClick={() => onDecide(a, 'reject')}><XCircle size={15} /> Reject</button>
        </div>
      ) : (
        <div className="stack" style={{ gap: 8 }}>
          <div className="subtle">Decision by <strong>{a.approver}</strong> on {fmtDate(a.decided_at)}{a.decision_comment ? ` — “${a.decision_comment}”` : ''}</div>
          {a.execution_status === 'simulated_success' && (
            <>
              <button className="toggle-link" style={{ alignSelf: 'flex-start' }} onClick={() => setOpen((o) => !o)}>{open ? 'Hide' : 'Show'} simulated execution result</button>
              {open && (
                <div className="sim-log">
{`MODE: ${res.mode}\n${res.disclaimer}\nProcedure: ${res.procedure_source}\nApproved by: ${res.approved_by}\n\n`}
{(res.steps || []).map((s) => `[${s.step}] ${s.action}\n    -> ${s.result}`).join('\n')}
{`\n\nVerification:\n`}{(res.verification_checks || []).map((c) => `  - ${c.check}\n    -> ${c.result}`).join('\n')}
{`\n\nOutcome: ${res.outcome}  (${fmtDate(a.executed_at)})`}
                </div>
              )}
            </>
          )}
          {a.status === 'rejected' && <Notice>Not executed.</Notice>}
        </div>
      )}
    </div>
  )
}

export default function Approvals() {
  const [tab, setTab] = useState('pending')
  const { data, error, loading, reload } = useApi(() => api.approvals({ status: tab }), [tab], { interval: 15000 })
  const counts = useApi(() => api.approvals({}), [tab, data?.length])
  const [decision, setDecision] = useState(null)
  const count = (s) => counts.data?.filter((a) => a.status === s).length ?? ''
  return (
    <div className="stack">
      <div className="page-header">
        <div><h1>Approval Center</h1><p>The AI recommends; people decide. Every state-changing action needs explicit approval and is executed as a safe simulation.</p></div>
      </div>
      <Notice kind="info"><ShieldAlert size={14} style={{ verticalAlign: -2 }} /> Human-in-the-loop safety: the system never executes commands against production. Destructive actions are blocked by policy and never appear here.</Notice>
      <div className="pill-tabs" role="tablist" style={{ alignSelf: 'flex-start' }}>
        {TABS.map(([k, label]) => <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? 'active' : ''} onClick={() => setTab(k)}>{label} {count(k) !== '' && <span className="subtle">({count(k)})</span>}</button>)}
      </div>
      <ErrorNotice error={error} onRetry={reload} />
      {loading && !data && <Loading />}
      {data?.length === 0 && <Empty>No {tab} approvals.{tab === 'pending' && <> Report an incident in the <Link to="/chat">AI Chat Assistant</Link> to generate recommendations.</>}</Empty>}
      <div className="stack">{data?.map((a) => <ApprovalCard key={a.id} a={a} onDecide={(ap, action) => setDecision({ ap, action })} />)}</div>
      {decision && <DecisionModal approval={decision.ap} action={decision.action} onClose={() => setDecision(null)}
        onDone={() => { setDecision(null); reload(); counts.reload() }} />}
    </div>
  )
}
