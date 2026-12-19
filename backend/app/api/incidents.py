"""Incident management endpoints."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Approval, Incident, Investigation
from app.schemas import (ApprovalOut, IncidentCreate, IncidentDetail, IncidentEventOut, IncidentList, IncidentOut,
                         IncidentUpdate, InvestigationSummary)
from app.services.incident_service import create_incident, list_incidents, update_incident

router = APIRouter(prefix="/api/incidents", tags=["incidents"])


def _detail(db: Session, inc: Incident) -> IncidentDetail:
    invs = db.execute(select(Investigation).where(Investigation.incident_id == inc.id)
                      .order_by(Investigation.created_at.desc())).scalars().all()
    aprs = db.execute(select(Approval).where(Approval.incident_id == inc.id).order_by(Approval.created_at.desc())).scalars().all()
    return IncidentDetail(**IncidentOut.model_validate(inc).model_dump(),
                          events=[IncidentEventOut.model_validate(e) for e in inc.events],
                          investigations=[InvestigationSummary.model_validate(v) for v in invs],
                          approvals=[ApprovalOut.model_validate(a) for a in aprs])


@router.post("", response_model=IncidentDetail, status_code=201, summary="Create an incident manually")
def create(body: IncidentCreate, db: Session = Depends(get_db)):
    inc = create_incident(db, title=body.title, description=body.description, application=body.application,
                          environment=body.environment, severity=body.severity, category=body.category,
                          assigned_team=body.assigned_team, error_codes=body.error_codes, symptoms=body.symptoms,
                          source="manual", actor="user")
    db.commit()
    if body.start_investigation:
        from app.services.chat_service import start_investigation

        start_investigation(inc.id)
        db.expire_all()
        inc = db.get(Incident, inc.id)
    return _detail(db, inc)


@router.get("", response_model=IncidentList, summary="Search and filter incidents")
def list_(q: str | None = Query(None, max_length=200), severity: str | None = None, status: str | None = None,
          application: str | None = None, date_from: datetime | None = None, date_to: datetime | None = None,
          limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    rows, total = list_incidents(db, q=q, severity=severity, status=status, application=application,
                                 date_from=date_from, date_to=date_to, limit=limit, offset=offset)
    return IncidentList(items=[IncidentOut.model_validate(r) for r in rows], total=total)


@router.get("/{incident_id}", response_model=IncidentDetail, summary="Incident details with history, investigations and approvals")
def get(incident_id: str, db: Session = Depends(get_db)):
    inc = db.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(404, f"Incident {incident_id} not found")
    return _detail(db, inc)


@router.put("/{incident_id}", response_model=IncidentDetail, summary="Update status, assignment or other fields")
def update(incident_id: str, body: IncidentUpdate, db: Session = Depends(get_db)):
    inc = db.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(404, f"Incident {incident_id} not found")
    changes = body.model_dump(exclude_unset=True)
    actor = changes.pop("actor", None) or "user"
    update_incident(db, inc, changes, actor)
    db.commit()
    return _detail(db, inc)
