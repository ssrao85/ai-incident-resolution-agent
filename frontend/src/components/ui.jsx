import { useEffect, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { AlertTriangle, CheckCircle2, Info, Loader2, X, XCircle } from 'lucide-react'

// Backend timestamps are naive UTC.
export function toDate(value) {
  if (!value) return null
  const s = typeof value === 'string' && !/[zZ]|[+-]\d\d:\d\d$/.test(value) ? `${value}Z` : value
  const d = new Date(s)
  return Number.isNaN(d.getTime()) ? null : d
}

export function fmtDate(value, withTime = true) {
  const d = toDate(value)
  if (!d) return '—'
  return d.toLocaleString(undefined, withTime
    ? { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }
    : { year: 'numeric', month: 'short', day: 'numeric' })
}

export function fmtTime(value) {
  const d = toDate(value)
  return d ? d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' }) : ''
}

export function fmtPct(v, digits = 0) {
  return v === null || v === undefined ? '—' : `${(v * 100).toFixed(digits)}%`
}

export function fmtHours(h) {
  if (h === null || h === undefined) return '—'
  if (h < 1) return `${Math.round(h * 60)}m`
  if (h < 48) return `${h.toFixed(1)}h`
  return `${(h / 24).toFixed(1)}d`
}

const SEV_DOT = { Critical: 'var(--critical)', High: 'var(--serious)', Medium: 'var(--warning)', Low: 'var(--good)' }

export function SeverityBadge({ value }) {
  return <span className={`badge sev-${value}`}><span className="dot" style={{ background: SEV_DOT[value] }} />{value}</span>
}

export function StatusBadge({ value }) {
  return <span className={`badge st-${String(value).replace(/\s+/g, '-')}`}>{value}</span>
}

export function ApprovalBadge({ value }) {
  const icon = value === 'approved' ? <CheckCircle2 size={12} /> : value === 'rejected' ? <XCircle size={12} /> : null
  return <span className={`badge ap-${value}`}>{icon}{value}</span>
}

export function RiskBadge({ value }) {
  return <span className={`badge risk-${value}`}>Risk: {value}</span>
}

export function Markdown({ children }) {
  return (
    <div className="markdown">
      <ReactMarkdown remarkPlugins={[remarkGfm]}
        components={{ a: ({ node, ...props }) => <a {...props} target="_blank" rel="noreferrer noopener" /> }}>
        {children || ''}
      </ReactMarkdown>
    </div>
  )
}

export function Loading({ label = 'Loading…' }) {
  return <div className="loading"><Loader2 size={16} className="spin" /> {label}</div>
}

export function ErrorNotice({ error, onRetry }) {
  if (!error) return null
  return (
    <div className="notice notice-danger" role="alert">
      <AlertTriangle size={16} />
      <div style={{ flex: 1 }}>{error.message || String(error)}</div>
      {onRetry && <button className="btn btn-sm" onClick={onRetry}>Retry</button>}
    </div>
  )
}

export function Notice({ kind = 'info', children }) {
  const Icon = kind === 'warn' ? AlertTriangle : kind === 'success' ? CheckCircle2 : kind === 'danger' ? XCircle : Info
  return <div className={`notice notice-${kind}`}><Icon size={16} style={{ flex: 'none', marginTop: 1 }} /><div>{children}</div></div>
}

export function Empty({ children }) {
  return <div className="empty">{children}</div>
}

export function Modal({ title, onClose, children, footer }) {
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="overlay center" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-header"><h2>{title}</h2><button className="icon-btn" onClick={onClose} aria-label="Close"><X size={16} /></button></div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-footer">{footer}</div>}
      </div>
    </div>
  )
}

export function Drawer({ onClose, header, children }) {
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <aside className="drawer" role="dialog" aria-modal="true">
        <div className="drawer-header">
          <div style={{ flex: 1, minWidth: 0 }}>{header}</div>
          <button className="icon-btn" onClick={onClose} aria-label="Close"><X size={16} /></button>
        </div>
        <div className="drawer-body">{children}</div>
      </aside>
    </div>
  )
}

let toastSetter = null
export function toast(message, kind = 'info') {
  toastSetter?.({ message, kind, id: Date.now() })
}
export function ToastHost() {
  const [t, setT] = useState(null)
  useEffect(() => { toastSetter = setT; return () => { toastSetter = null } }, [])
  useEffect(() => {
    if (!t) return undefined
    const h = setTimeout(() => setT(null), 4500)
    return () => clearTimeout(h)
  }, [t])
  if (!t) return null
  return <div className={`toast ${t.kind === 'error' ? 'error' : ''}`} role="status">{t.message}</div>
}

export function ConfidenceMeter({ confidence }) {
  if (!confidence || confidence.score === undefined) return null
  const pct = Math.round(confidence.score * 100)
  return (
    <div>
      <div className="row" style={{ justifyContent: 'space-between', marginBottom: 6 }}>
        <strong>{confidence.level} confidence</strong>
        <span className="tabular">{pct}%</span>
      </div>
      <div className="meter" role="meter" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label="Confidence">
        <span style={{ width: `${pct}%` }} />
      </div>
      {confidence.explanation && <p className="subtle" style={{ marginTop: 6 }}>{confidence.explanation}</p>}
    </div>
  )
}
