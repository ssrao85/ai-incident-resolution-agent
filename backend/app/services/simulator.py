"""Safe remediation SIMULATOR.

This module never executes commands, opens network connections to target systems, or
changes infrastructure. Given an APPROVED action, it produces a simulated execution
transcript from the linked resolution procedure (its "Procedure" and "Verification"
sections in the knowledge base) and records it. The result is clearly marked as a
simulation everywhere it is shown.
"""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Approval, KnowledgeChunk, utcnow


class ApprovalRequiredError(PermissionError):
    pass


def _procedure_steps(db: Session, procedure_id: str | None, section: str) -> list[str]:
    if not procedure_id:
        return []
    rows = db.execute(select(KnowledgeChunk).where(KnowledgeChunk.doc_id == procedure_id)
                      .order_by(KnowledgeChunk.chunk_index)).scalars().all()
    steps: list[str] = []
    for r in rows:
        if str(r.meta.get("section", "")).lower().startswith(section.lower()):
            steps += [m.group(1).strip() for m in re.finditer(r"^\s*\d+\.\s+(.+)$", r.text, re.M)]
    return steps


def simulate(db: Session, approval: Approval) -> dict[str, Any]:
    # Enforcement point: the simulator itself refuses anything that is not approved.
    if approval.status != "approved":
        raise ApprovalRequiredError(f"{approval.id} is '{approval.status}'; only approved actions can be simulated")

    steps = _procedure_steps(db, approval.procedure_id, "Procedure") or [approval.action_title]
    checks = _procedure_steps(db, approval.procedure_id, "Verification") or [
        "Confirm the incident symptoms are no longer observed (manual verification required)"]
    started = utcnow()
    transcript = [{"step": i + 1, "action": s, "result": "SIMULATED - not executed"} for i, s in enumerate(steps)]
    verification = [{"check": c, "result": "SIMULATED PASS - confirm on the real system"} for c in checks]
    result = {
        "mode": "SIMULATION",
        "disclaimer": "No commands were executed against any system. This is a simulated run for demonstration.",
        "procedure_id": approval.procedure_id,
        "procedure_source": approval.procedure_id or "no linked procedure (action text only)",
        "approved_by": approval.approver,
        "steps": transcript,
        "verification_checks": verification,
        "outcome": "simulated_success",
        "started_at": started.isoformat(),
        "finished_at": utcnow().isoformat(),
    }
    approval.execution_status = "simulated_success"
    approval.execution_result = result
    approval.executed_at = utcnow()
    return result
