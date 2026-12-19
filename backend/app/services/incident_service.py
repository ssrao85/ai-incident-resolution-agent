"""Incident and investigation persistence helpers shared by the API and the agent graph."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Incident, Investigation, utcnow
from app.services.audit import audit, incident_event
from app.services.ids import next_incident_id, next_investigation_id
from app.services.security import redact_sensitive

STAGES = [
    ("classification", "Incident Classification"),
    ("retrieval", "Knowledge Retrieval"),
    ("root_cause", "Root Cause Analysis"),
    ("recommendation", "Resolution Recommendation"),
    ("approval", "Human Approval"),
    ("verification", "Resolution Verification"),
]


# ------------------------------------------------------------------ incidents
def create_incident(db: Session, *, title: str, description: str, application: str = "Unknown",
                    environment: str = "Production", severity: str = "Medium", category: str = "Other",
                    assigned_team: str | None = None, error_codes: list[str] | None = None,
                    symptoms: list[str] | None = None, source: str = "manual", actor: str = "system") -> Incident:
    inc = Incident(
        id=next_incident_id(db), title=redact_sensitive(title)[:300], description=redact_sensitive(description),
        application=application or "Unknown", environment=environment or "Production", severity=severity,
        status="Open", category=category or "Other", assigned_team=assigned_team,
        error_codes=error_codes or [], symptoms=symptoms or [], source=source,
    )
    db.add(inc)
    db.flush()
    incident_event(db, inc.id, "created", f"Incident created via {source}", actor)
    audit(db, actor, "incident.create", "incident", inc.id, {"source": source, "severity": severity})
    return inc


def set_status(db: Session, inc: Incident, status: str, actor: str, note: str | None = None) -> None:
    if inc.status == status:
        return
    old = inc.status
    if status == "Reopened" or (old in ("Resolved", "Closed") and status in ("Open", "Investigating")):
        inc.reopened_count += 1
        inc.resolved_at = None
    if status in ("Resolved", "Closed") and inc.resolved_at is None:
        inc.resolved_at = utcnow()
    inc.status = status
    inc.updated_at = utcnow()
    incident_event(db, inc.id, "status_change", f"Status changed from {old} to {status}" + (f": {note}" if note else ""),
                   actor, {"from": old, "to": status})
    audit(db, actor, "incident.status", "incident", inc.id, {"from": old, "to": status})


def update_incident(db: Session, inc: Incident, changes: dict[str, Any], actor: str) -> Incident:
    status = changes.pop("status", None)
    for field, value in changes.items():
        if value is None or getattr(inc, field) == value:
            continue
        old = getattr(inc, field)
        setattr(inc, field, redact_sensitive(value) if isinstance(value, str) else value)
        if field == "assigned_team":
            incident_event(db, inc.id, "assignment", f"Assigned to {value}", actor, {"from": old, "to": value})
        else:
            incident_event(db, inc.id, "updated", f"{field.replace('_', ' ').capitalize()} updated", actor)
    if status:
        set_status(db, inc, status, actor)
    inc.updated_at = utcnow()
    audit(db, actor, "incident.update", "incident", inc.id, {"fields": list(changes.keys()) + (["status"] if status else [])})
    return inc


def list_incidents(db: Session, *, q: str | None = None, severity: str | None = None, status: str | None = None,
                   application: str | None = None, date_from: datetime | None = None, date_to: datetime | None = None,
                   limit: int = 100, offset: int = 0) -> tuple[list[Incident], int]:
    stmt = select(Incident)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Incident.id.ilike(like), Incident.title.ilike(like), Incident.description.ilike(like),
                              Incident.application.ilike(like), Incident.root_cause.ilike(like)))
    if severity:
        stmt = stmt.where(Incident.severity == severity)
    if status:
        stmt = stmt.where(Incident.status == status)
    if application:
        stmt = stmt.where(Incident.application == application)
    if date_from:
        stmt = stmt.where(Incident.created_at >= date_from)
    if date_to:
        stmt = stmt.where(Incident.created_at <= date_to)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(stmt.order_by(Incident.created_at.desc()).limit(limit).offset(offset)).scalars().all()
    return list(rows), total


# -------------------------------------------------------------- investigations
def create_investigation(db: Session, incident_id: str, conversation_id: str | None) -> Investigation:
    inv = Investigation(
        id=next_investigation_id(db), incident_id=incident_id, conversation_id=conversation_id, status="running",
        stages=[{"key": k, "name": n, "status": "pending", "started_at": None, "completed_at": None, "detail": None}
                for k, n in STAGES],
    )
    db.add(inv)
    db.flush()
    incident_event(db, incident_id, "investigation", f"AI investigation {inv.id} started", "ai-agent", {"investigation_id": inv.id})
    return inv


def update_stage(inv: Investigation, key: str, status: str, detail: str | None = None) -> None:
    stages = [dict(s) for s in inv.stages]
    now = utcnow().isoformat()
    for s in stages:
        if s["key"] == key:
            if status == "running" and not s.get("started_at"):
                s["started_at"] = now
            if status in ("completed", "skipped", "failed", "waiting"):
                s["started_at"] = s.get("started_at") or now
                if status != "waiting":
                    s["completed_at"] = now
            s["status"] = status
            if detail is not None:
                s["detail"] = detail
    inv.stages = stages  # reassign so SQLAlchemy detects the JSON change
    inv.updated_at = utcnow()
