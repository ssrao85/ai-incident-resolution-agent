"""Investigation endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Approval, Incident, Investigation
from app.schemas import ApprovalOut, IncidentOut, InvestigationCreate, InvestigationOut, InvestigationSummary
from app.services.chat_service import start_investigation

router = APIRouter(prefix="/api/investigations", tags=["investigations"])


def _out(db: Session, inv: Investigation) -> InvestigationOut:
    inc = db.get(Incident, inv.incident_id)
    aprs = db.execute(select(Approval).where(Approval.investigation_id == inv.id).order_by(Approval.id)).scalars().all()
    base = InvestigationOut.model_validate(inv, from_attributes=True).model_dump(exclude={"incident", "approvals"})
    return InvestigationOut(**base, incident=IncidentOut.model_validate(inc) if inc else None,
                            approvals=[ApprovalOut.model_validate(a) for a in aprs])


@router.post("", response_model=InvestigationOut, status_code=201,
             summary="Run the AI investigation for an existing incident",
             description="Runs the LangGraph workflow synchronously (can take a minute with a local LLM). "
                         "A chat conversation is created so the investigation can be continued in the AI Chat Assistant.")
def create(body: InvestigationCreate, db: Session = Depends(get_db)):
    if db.get(Incident, body.incident_id) is None:
        raise HTTPException(404, f"Incident {body.incident_id} not found")
    try:
        result = start_investigation(body.incident_id)
    except LookupError:
        raise HTTPException(404, f"Incident {body.incident_id} not found")
    inv_id = result.get("assistant_message", {}).get("meta", {}).get("investigation_id")
    db.expire_all()
    inv = db.get(Investigation, inv_id) if inv_id else None
    if inv is None:
        raise HTTPException(500, "Investigation did not start: " + result.get("assistant_message", {}).get("content", "")[:300])
    return _out(db, inv)


@router.get("", response_model=list[InvestigationSummary], summary="List investigations")
def list_(incident_id: str | None = None, limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)):
    stmt = select(Investigation).order_by(Investigation.created_at.desc()).limit(limit)
    if incident_id:
        stmt = stmt.where(Investigation.incident_id == incident_id)
    return [InvestigationSummary.model_validate(v) for v in db.execute(stmt).scalars().all()]


@router.get("/{investigation_id}", response_model=InvestigationOut, summary="Investigation details and stage timeline")
def get(investigation_id: str, db: Session = Depends(get_db)):
    inv = db.get(Investigation, investigation_id)
    if inv is None:
        raise HTTPException(404, f"Investigation {investigation_id} not found")
    return _out(db, inv)
