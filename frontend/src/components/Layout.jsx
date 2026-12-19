import { useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import {
  BarChart3, BookOpen, Bot, ChevronsLeft, ChevronsRight, ClipboardCheck, LayoutDashboard, Microscope,
  Settings as SettingsIcon, Siren, Sparkles,
} from 'lucide-react'
import { api } from '../services/api'
import { useApi, useApprover } from '../hooks/useApi'
import { ToastHost } from './ui'

const NAV = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/chat', label: 'AI Chat Assistant', icon: Bot },
  { to: '/incidents', label: 'Incidents', icon: Siren },
  { to: '/investigations', label: 'Investigation', icon: Microscope },
  { to: '/knowledge', label: 'Knowledge Base', icon: BookOpen },
  { to: '/approvals', label: 'Approval Center', icon: ClipboardCheck, badge: 'approvals' },
  { to: '/analytics', label: 'Analytics', icon: BarChart3 },
  { to: '/settings', label: 'Settings', icon: SettingsIcon },
]

function StatusDot({ ok, warn }) {
  const color = ok ? '#22c55e' : warn ? '#f59e0b' : '#ef4444'
  return <span style={{ width: 8, height: 8, borderRadius: '50%', background: color, display: 'inline-block', flex: 'none' }} />
}

export default function Layout() {
  const [collapsed, setCollapsed] = useState(false)
  const pending = useApi(() => api.approvals({ status: 'pending' }), [], { interval: 15000 })
  const health = useApi(() => api.health(), [], { interval: 30000 })
  const [approver] = useApprover()
  const [ask, setAsk] = useState('')
  const navigate = useNavigate()
  const pendingCount = pending.data?.length || 0
  const h = health.data

  const submitAsk = (e) => {
    e.preventDefault()
    if (!ask.trim()) return
    navigate(`/chat?q=${encodeURIComponent(ask.trim())}`)
    setAsk('')
  }

  return (
    <div className={`app ${collapsed ? 'collapsed' : ''}`}>
      <nav className="sidebar" aria-label="Main navigation">
        <div className="brand">
          <div className="brand-mark"><Sparkles size={18} color="#fff" /></div>
          <div className="brand-text">IncidentIQ<small>AI Resolution Agent</small></div>
        </div>
        {NAV.map(({ to, label, icon: Icon, end, badge }) => (
          <NavLink key={to} to={to} end={end} className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`} title={label}>
            <Icon size={18} />
            <span className="nav-label">{label}</span>
            {badge === 'approvals' && pendingCount > 0 && <span className="nav-badge" aria-label={`${pendingCount} pending approvals`}>{pendingCount}</span>}
          </NavLink>
        ))}
        <div className="sidebar-footer">
          <div className="sys-status" title={h ? `${h.ollama?.llm_detail} | ${h.vector_index?.detail}` : 'Checking backend'}>
            {!h && !health.error && <div className="row"><StatusDot warn /><span className="sys-status-text">Checking backend…</span></div>}
            {health.error && <div className="row"><StatusDot /><span className="sys-status-text">Backend offline</span></div>}
            {h && (
              <>
                <div className="row"><StatusDot ok={h.ollama?.llm_available} warn={!h.ollama?.llm_available} />
                  <span className="sys-status-text">LLM: {h.ollama?.llm_available ? 'Ollama online' : 'fallback mode'}</span></div>
                <div className="row" style={{ marginTop: 4 }}><StatusDot ok={h.vector_index?.usable} warn={!h.vector_index?.usable} />
                  <span className="sys-status-text">RAG: {h.mode?.retrieval}</span></div>
              </>
            )}
          </div>
          <button className="collapse-btn" onClick={() => setCollapsed((c) => !c)} aria-label="Toggle sidebar">
            {collapsed ? <ChevronsRight size={18} /> : <ChevronsLeft size={18} />}<span className="nav-label">Collapse</span>
          </button>
        </div>
      </nav>
      <div className="main">
        <header className="topbar">
          <form className="ask-box" onSubmit={submitAsk} role="search">
            <Bot size={17} color="#5b6782" />
            <input value={ask} onChange={(e) => setAsk(e.target.value)} placeholder="Ask the AI assistant or describe an incident…" aria-label="Ask AI assistant" />
            <span className="kbd">Enter</span>
          </form>
          <div className="topbar-right">
            <span className="tag tag-synthetic" title="Seeded incidents and documents are synthetic demonstration data">Demo data: synthetic</span>
            <div className="avatar" title={`Signed in as ${approver} (demo identity)`}>{approver.slice(0, 2).toUpperCase()}</div>
          </div>
        </header>
        <main className="content"><Outlet /></main>
      </div>
      <ToastHost />
    </div>
  )
}
