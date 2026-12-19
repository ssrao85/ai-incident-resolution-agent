"""Audit trail and incident history helpers."""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog, IncidentEvent

logger = logging.getLogger("audit")


def audit(db: Session, actor: str, action: str, entity_type: str, entity_id: str, details: dict[str, Any] | None = None) -> None:
    db.add(AuditLog(actor=actor, action=action, entity_type=entity_type, entity_id=entity_id, details=details or {}))
    # Only identifiers go to the log, never free text that may contain sensitive data.
    logger.info("audit actor=%s action=%s %s=%s", actor, action, entity_type, entity_id)


def incident_event(db: Session, incident_id: str, event_type: str, message: str, actor: str = "system",
                   data: dict[str, Any] | None = None) -> None:
    db.add(IncidentEvent(incident_id=incident_id, event_type=event_type, message=message, actor=actor, data=data or {}))
