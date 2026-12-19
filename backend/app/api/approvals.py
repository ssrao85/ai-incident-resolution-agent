"""Approval Center endpoints (human-in-the-loop)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Approval
from app.schemas import ApprovalDecision, ApprovalDecisionResult, ApprovalOut, IncidentOut, MessageOut
from app.services.approval_service import ApprovalAlreadyDecided, ApprovalNotFound, decide

router = APIRouter(prefix="/api/approvals", tags=["approvals"])


@router.get("", response_model=list[ApprovalOut], summary="List approvals (filter by status or incident)")
def list_(status: str | None = Query(None, pattern="^(pending|approved|rejected|superseded)$"), incident_id: str | None = None,
          db: Session = Depends(get_db)):
    stmt = select(Approval).order_by(Approval.created_at.desc())
    if status:
        stmt = stmt.where(Approval.status == status)
    if incident_id:
        stmt = stmt.where(Approval.incident_id == incident_id)
    return [ApprovalOut.model_validate(a) for a in db.execute(stmt).scalars().all()]


@router.get("/{approval_id}", response_model=ApprovalOut)
def get(approval_id: str, db: Session = Depends(get_db)):
    apr = db.get(Approval, approval_id)
    if apr is None:
        raise HTTPException(404, f"Approval {approval_id} not found")
    return ApprovalOut.model_validate(apr)


def _decide(approval_id: str, decision: str, body: ApprovalDecision) -> ApprovalDecisionResult:
    try:
        apr, inc, msg, error = decide(approval_id, decision, body.approver, body.comment)
    except ApprovalNotFound:
        raise HTTPException(404, f"Approval {approval_id} not found")
    except ApprovalAlreadyDecided as exc:
        raise HTTPException(409, str(exc))
    if error:
        raise HTTPException(500, error)
    return ApprovalDecisionResult(approval=ApprovalOut.model_validate(apr), incident=IncidentOut.model_validate(inc),
                                  assistant_message=MessageOut.model_validate(msg) if msg else None)


@router.post("/{approval_id}/approve", response_model=ApprovalDecisionResult,
             summary="Approve an action; it is then executed as a SIMULATION only")
def approve(approval_id: str, body: ApprovalDecision):
    return _decide(approval_id, "approved", body)


@router.post("/{approval_id}/reject", response_model=ApprovalDecisionResult,
             summary="Reject an action; it is never executed")
def reject(approval_id: str, body: ApprovalDecision):
    return _decide(approval_id, "rejected", body)
