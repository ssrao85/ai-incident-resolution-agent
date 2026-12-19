import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Bot, Check, Eraser, Loader2, MessageSquarePlus, Search, Send, Trash2 } from 'lucide-react'
import { api, streamChat } from '../services/api'
import { useApprover } from '../hooks/useApi'
import ChatMessage from '../components/ChatMessage'
import { ErrorNotice, SeverityBadge, StatusBadge, fmtDate, toast } from '../components/ui'

const SUGGESTIONS = [
  'Our payment application is unable to connect to the Oracle database. Users are receiving ORA-12170 connection timeout errors. Please investigate.',
  'Customer Portal containers are at 95% memory with constant full GC and some pods were OOMKilled.',
  'The nightly settlement batch job failed with ORA-01555 snapshot too old.',
  'How do I check whether the Oracle listener is running?',
]

export default function Chat() {
  const { conversationId } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const navigate = useNavigate()
  const [approver] = useApprover()
  const [conversations, setConversations] = useState([])
  const [filter, setFilter] = useState('')
  const [messages, setMessages] = useState([])
  const [conversation, setConversation] = useState(null)
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [progress, setProgress] = useState([])
  const [error, setError] = useState(null)
  const [liveApprovals, setLiveApprovals] = useState({})
  const [busyId, setBusyId] = useState(null)
  const [context, setContext] = useState({ incident: null, investigation: null })
  const skipLoad = useRef(null)
  const endRef = useRef(null)
  const sentQuery = useRef(false)

  const loadHistory = useCallback(() => api.chatHistory().then(setConversations).catch(() => {}), [])
  useEffect(() => { loadHistory() }, [loadHistory])

  // Load the selected conversation (skipped right after we created it mid-stream).
  useEffect(() => {
    if (!conversationId) { setMessages([]); setConversation(null); return }
    if (skipLoad.current === conversationId) { skipLoad.current = null; return }
    api.conversation(conversationId)
      .then((c) => { setConversation(c); setMessages(c.messages) })
      .catch((e) => { setError(e); navigate('/chat', { replace: true }) })
  }, [conversationId, navigate])

  useEffect(() => {
    // Scroll only the message list, never the window (scrollIntoView would shift the whole page).
    const el = endRef.current?.parentElement
    if (!el) return
    if (typeof el.scrollTo === 'function') el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
    else el.scrollTop = el.scrollHeight
  }, [messages, progress])

  // Context panel: active incident and its latest investigation; approval statuses for buttons.
  const incidentId = [...messages].reverse().find((m) => m.meta?.incident_id)?.meta.incident_id || conversation?.incident_id
  const refreshContext = useCallback(async () => {
    if (!incidentId) { setContext({ incident: null, investigation: null }); setLiveApprovals({}); return }
    try {
      const inc = await api.incident(incidentId)
      const latest = inc.investigations?.[0]
      const inv = latest ? await api.investigation(latest.id) : null
      setContext({ incident: inc, investigation: inv })
      setLiveApprovals(Object.fromEntries((inc.approvals || []).map((a) => [a.id, a])))
    } catch { /* context is optional */ }
  }, [incidentId])
  useEffect(() => { refreshContext() }, [refreshContext, messages.length])

  const send = useCallback(async (text) => {
    const msg = (text ?? input).trim()
    if (!msg || sending) return
    setInput('')
    setError(null)
    setSending(true)
    setProgress([])
    const tempId = `tmp-${Date.now()}`
    setMessages((m) => [...m, { id: tempId, role: 'user', content: msg, created_at: new Date().toISOString().slice(0, -1), meta: {} }])
    let activeId = conversationId
    try {
      await streamChat({
        message: msg,
        conversationId,
        onEvent: (event, data) => {
          if (event === 'conversation' && !conversationId) {
            activeId = data.conversation_id
            skipLoad.current = data.conversation_id
            navigate(`/chat/${data.conversation_id}`, { replace: true })
          } else if (event === 'user_message') {
            setMessages((m) => m.map((x) => (x.id === tempId ? data : x)))
          } else if (event === 'progress') {
            setProgress((p) => [...p, data])
          } else if (event === 'assistant_message') {
            setMessages((m) => [...m, data])
          } else if (event === 'error') {
            setError(new Error(data.detail || 'Streaming failed'))
          }
        },
      })
    } catch (e) {
      setError(e)
      setMessages((m) => m.filter((x) => x.id !== tempId))
      setInput(msg)
    } finally {
      setSending(false)
      setProgress([])
      loadHistory()
      if (activeId) api.conversation(activeId).then(setConversation).catch(() => {})
    }
  }, [input, sending, conversationId, navigate, loadHistory])

  // Prefill from the top bar "Ask AI assistant" box.
  useEffect(() => {
    const q = searchParams.get('q')
    if (q && !sentQuery.current && !conversationId) {
      sentQuery.current = true
      setSearchParams({}, { replace: true })
      send(q)
    }
  }, [searchParams, conversationId, send, setSearchParams])

  const decide = async (approval, action) => {
    setBusyId(approval.id)
    try {
      const res = action === 'approve'
        ? await api.approve(approval.id, approver, 'Approved from chat')
        : await api.reject(approval.id, approver, 'Rejected from chat')
      if (res.assistant_message) setMessages((m) => [...m, res.assistant_message])
      toast(`${approval.id} ${action === 'approve' ? 'approved — simulated' : 'rejected — not executed'}. Incident is ${res.incident.status}.`)
      refreshContext()
    } catch (e) {
      toast(e.message, 'error')
      refreshContext()
    } finally {
      setBusyId(null)
    }
  }

  const clear = async () => {
    if (!conversationId || !window.confirm('Clear all messages in this conversation? Incidents and approvals are kept.')) return
    await api.clearConversation(conversationId)
    setMessages([])
    loadHistory()
  }
  const remove = async () => {
    if (!conversationId || !window.confirm('Delete this conversation? Incidents and approvals are kept.')) return
    await api.deleteConversation(conversationId)
    loadHistory()
    navigate('/chat')
  }
  const onKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() }
  }

  const shown = conversations.filter((c) => !filter || c.title.toLowerCase().includes(filter.toLowerCase()) || (c.incident_id || '').includes(filter.toUpperCase()))
  const inc = context.incident
  const inv = context.investigation

  return (
    <div className="chat-layout">
      {/* ------------------------------------------------------ history */}
      <section className="card chat-sidebar" aria-label="Chat history">
        <div style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
          <button className="btn btn-primary" onClick={() => navigate('/chat')}><MessageSquarePlus size={16} /> New conversation</button>
          <div className="ask-box" style={{ boxShadow: 'none', padding: '6px 10px' }}>
            <Search size={14} color="#8a94ab" /><input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Search history" aria-label="Search history" />
          </div>
        </div>
        <div className="list">
          {shown.length === 0 && <div className="empty" style={{ padding: 16 }}>No conversations yet.</div>}
          {shown.map((c) => (
            <div key={c.id} className={`conv-item ${c.id === conversationId ? 'active' : ''}`} onClick={() => navigate(`/chat/${c.id}`)}
              role="button" tabIndex={0} onKeyDown={(e) => e.key === 'Enter' && navigate(`/chat/${c.id}`)}>
              <span className="t">{c.title}</span>
              <span className="subtle">{fmtDate(c.updated_at)} · {c.message_count} msgs</span>
            </div>
          ))}
        </div>
      </section>

      {/* ------------------------------------------------- conversation */}
      <section className="card chat-main" aria-label="Conversation">
        <div className="chat-toolbar">
          <div className="pill-tabs"><button className="active"><Bot size={14} style={{ verticalAlign: -2 }} /> AI assistant</button>
            <button onClick={() => navigate('/incidents')}>Incidents</button></div>
          <div style={{ minWidth: 0, flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontWeight: 560, paddingLeft: 6 }}>
            {conversation?.title && conversationId ? conversation.title : 'New conversation'}
          </div>
          <button className="btn btn-sm" onClick={clear} disabled={!conversationId || sending}><Eraser size={14} /> Clear</button>
          <button className="btn btn-sm btn-ghost" onClick={remove} disabled={!conversationId || sending} aria-label="Delete conversation"><Trash2 size={14} /></button>
        </div>

        <div className="messages" aria-live="polite">
          {messages.length === 0 && !sending && (
            <div className="empty-chat">
              <div className="hero-icon"><Bot size={28} /></div>
              <h1 style={{ marginBottom: 8 }}>How can I help with your incident?</h1>
              <p className="muted">Describe the problem in plain language: the application, exact error messages, symptoms and when it started.
                I'll classify it, search runbooks and past incidents, propose a root cause with sources, and send any
                state-changing fix to human approval.</p>
              <div className="suggestions" style={{ justifyContent: 'center' }}>
                {SUGGESTIONS.map((s) => <button key={s} className="suggestion" onClick={() => send(s)}>{s.length > 70 ? `${s.slice(0, 70)}…` : s}</button>)}
              </div>
            </div>
          )}
          {messages.map((m) => <ChatMessage key={m.id} message={m} liveApprovals={liveApprovals} onDecide={decide} busyId={busyId} />)}
          {sending && (
            <div className="msg assistant">
              <div className="msg-avatar"><Bot size={18} /></div>
              <div className="msg-body" style={{ flex: 1 }}>
                <div className="msg-meta"><strong>AI assistant</strong><span>investigating…</span></div>
                <div className="bubble">
                  <div className="typing" aria-label="AI is working"><span /><span /><span /></div>
                  <ul className="progress-list">
                    {progress.map((p, i) => (
                      <li key={i} className="done"><Check size={14} color="#12804a" /> {p.label} <span className="subtle">{p.elapsed}s</span>
                        {p.llm_mode === 'extractive_fallback' && <span className="tag">LLM unavailable</span>}</li>
                    ))}
                    <li><Loader2 size={14} className="spin" /> Working…</li>
                  </ul>
                </div>
              </div>
            </div>
          )}
          <div ref={endRef} />
        </div>

        <div className="composer">
          {error && <div style={{ marginBottom: 8 }}><ErrorNotice error={error} /></div>}
          <div className="composer-box">
            <textarea rows={Math.min(6, Math.max(1, input.split('\n').length))} value={input} onChange={(e) => setInput(e.target.value)}
              onKeyDown={onKeyDown} placeholder="Describe an incident or ask a question… (Enter to send, Shift+Enter for a new line)"
              aria-label="Message" disabled={sending} maxLength={8000} />
            <button className="send-btn" onClick={() => send()} disabled={sending || !input.trim()} aria-label="Send message">
              {sending ? <Loader2 size={18} className="spin" /> : <Send size={18} />}
            </button>
          </div>
          <div className="subtle" style={{ marginTop: 6 }}>Answers are grounded in the knowledge base and cite sources. The assistant never executes commands; remediation requires approval and is simulated.</div>
        </div>
      </section>

      {/* ------------------------------------------------- context panel */}
      <aside className="chat-context stack" aria-label="Incident context">
        {!inc ? (
          <div className="card card-pad">
            <h2>Incident context</h2>
            <p className="muted" style={{ fontSize: 13 }}>When you report an incident, its details, investigation stages and pending approvals appear here.</p>
          </div>
        ) : (
          <>
            <div className="card card-pad stack" style={{ gap: 10 }}>
              <div className="row" style={{ justifyContent: 'space-between' }}>
                <Link to={`/incidents/${inc.id}`} className="tag tag-blue">{inc.id}</Link>
                <StatusBadge value={inc.status} />
              </div>
              <h3>{inc.title}</h3>
              <dl className="kv" style={{ gridTemplateColumns: '92px 1fr', fontSize: 13 }}>
                <dt>Application</dt><dd>{inc.application}</dd>
                <dt>Severity</dt><dd><SeverityBadge value={inc.severity} /></dd>
                <dt>Errors</dt><dd>{inc.error_codes?.join(', ') || '—'}</dd>
                <dt>Team</dt><dd>{inc.assigned_team || 'Unassigned'}</dd>
              </dl>
            </div>
            {inv && (
              <div className="card card-pad stack" style={{ gap: 10 }}>
                <div className="row" style={{ justifyContent: 'space-between' }}>
                  <h3>Investigation</h3><Link to={`/investigations/${inv.id}`} className="subtle">{inv.id} →</Link>
                </div>
                <div className="stack" style={{ gap: 6 }}>
                  {inv.stages.map((s) => (
                    <div key={s.key} className="row" style={{ fontSize: 12.5, justifyContent: 'space-between' }}>
                      <span>{s.name}</span><span className={`badge ${s.status === 'completed' ? 'ap-approved' : s.status === 'waiting' ? 'ap-pending' : s.status === 'failed' ? 'ap-rejected' : 'st-Closed'}`}>{s.status}</span>
                    </div>
                  ))}
                </div>
                {inv.confidence !== null && <div className="subtle">Confidence {Math.round(inv.confidence * 100)}% ({inv.confidence_breakdown?.level})</div>}
              </div>
            )}
            {inc.approvals?.length > 0 && (
              <div className="card card-pad stack" style={{ gap: 8 }}>
                <h3>Approvals</h3>
                {inc.approvals.map((a) => (
                  <div key={a.id} className="ctx-approval">
                    <div className="row" style={{ justifyContent: 'space-between' }}>
                      <span className="tag">{a.id} · Risk {a.risk_level}</span>
                      <span className={`badge ap-${a.status}`}>{a.status}</span>
                    </div>
                    <div>{a.action_title}</div>
                  </div>
                ))}
                <Link to="/approvals" className="subtle">Open Approval Center →</Link>
              </div>
            )}
          </>
        )}
      </aside>
    </div>
  )
}
