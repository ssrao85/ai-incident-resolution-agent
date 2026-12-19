"""Human-in-the-loop approval decisions.

The decision (who, when, why) is written to SQLite and the audit log BEFORE the agent graph
is resumed, so the record exists even if the simulation step fails. Only the simulator
executes anything, it only simulates, and it re-checks that the approval is recorded as
approved.
"""
from __future__ import annotations

import logging

from app.database import SessionLocal
from app.models import Approval, Incident, Investigation, Message, utcnow
from app.services.audit import audit, incident_event
from app.services.chat_service import resume_after_decision

logger = logging.getLogger(__name__)


class ApprovalNotFound(LookupError):
    pass


class ApprovalAlreadyDecided(ValueError):
    pass


def decide(approval_id: str, decision: str, approver: str, comment: str | None) -> tuple[Approval, Incident, Message | None, str | None]:
    assert decision in ("approved", "rejected")
    db = SessionLocal()
    try:
        apr = db.get(Approval, approval_id)
        if apr is None:
            raise ApprovalNotFound(approval_id)
        if apr.status != "pending":
            raise ApprovalAlreadyDecided(f"{approval_id} was already {apr.status} by {apr.approver}")
        apr.status = decision
        apr.approver = approver.strip()
        apr.decision_comment = (comment or "").strip() or None
        apr.decided_at = utcnow()
        audit(db, apr.approver, f"approval.{decision[:-1] if decision.endswith('d') else decision}", "approval", apr.id,
              {"incident_id": apr.incident_id, "risk": apr.risk_level})
        incident_event(db, apr.incident_id, "approval", f"{apr.id} {decision} by {apr.approver}: {apr.action_title}",
                       apr.approver, {"approval_id": apr.id, "decision": decision})
        inv = db.get(Investigation, apr.investigation_id)
        conversation_id = inv.conversation_id if inv else None
        db.commit()
    finally:
        db.close()

    message, error = None, None
    if conversation_id:
        try:
            message = resume_after_decision(conversation_id, approval_id, decision)
        except Exception as exc:  # noqa: BLE001
            logger.exception("resuming agent after decision failed")
            error = f"Decision recorded, but the follow-up step failed: {type(exc).__name__}: {exc}"

    db = SessionLocal()
    try:
        apr = db.get(Approval, approval_id)
        inc = db.get(Incident, apr.incident_id)
        return apr, inc, message, error
    finally:
        db.close()
