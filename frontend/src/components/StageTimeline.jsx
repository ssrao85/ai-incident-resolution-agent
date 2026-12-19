import { Check, Circle, Clock, Loader2, Minus, X } from 'lucide-react'
import { fmtDate } from './ui'

const ICONS = { completed: Check, running: Loader2, waiting: Clock, failed: X, skipped: Minus, pending: Circle }
const LABEL = { completed: 'Completed', running: 'Running', waiting: 'Waiting', failed: 'Failed', skipped: 'Skipped', pending: 'Pending' }

export function StageTimeline({ stages }) {
  if (!stages?.length) return null
  return (
    <ol className="timeline">
      {stages.map((s) => {
        const Icon = ICONS[s.status] || Circle
        return (
          <li key={s.key} className={s.status}>
            <span className="stage-icon"><Icon size={14} className={s.status === 'running' ? 'spin' : ''} /></span>
            <div>
              <div className="stage-name">{s.name} <span className="subtle">{LABEL[s.status]}</span></div>
              {s.detail && <div className="stage-detail">{s.detail}</div>}
              {(s.started_at || s.completed_at) && (
                <div className="subtle">
                  {s.started_at && `Started ${fmtDate(s.started_at)}`}{s.completed_at && ` · finished ${fmtDate(s.completed_at)}`}
                </div>
              )}
            </div>
          </li>
        )
      })}
    </ol>
  )
}

export function StageStepper({ stages }) {
  if (!stages?.length) return null
  return (
    <div className="stepper">
      {stages.map((s) => {
        const Icon = ICONS[s.status] || Circle
        return (
          <div key={s.key} className={`step-chip ${s.status}`} title={s.detail || LABEL[s.status]}>
            <Icon size={13} className={s.status === 'running' ? 'spin' : ''} /> <span>{s.name}</span>
          </div>
        )
      })}
    </div>
  )
}
