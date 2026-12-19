"""Human-readable sequential identifiers (INC-1006, INV-0001, APR-0001) and conversation ids."""
from __future__ import annotations

import re
import threading
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Approval, Incident, Investigation

_lock = threading.Lock()


def _next(db: Session, model, prefix: str, width: int, minimum: int) -> str:
    ids = db.execute(select(model.id)).scalars().all()
    nums = [int(m.group(1)) for i in ids if (m := re.match(rf"^{prefix}-(\d+)$", i))]
    n = max([minimum - 1, *nums]) + 1
    return f"{prefix}-{n:0{width}d}"


def next_incident_id(db: Session) -> str:
    with _lock:
        return _next(db, Incident, "INC", 4, 1001)


def next_investigation_id(db: Session) -> str:
    with _lock:
        return _next(db, Investigation, "INV", 4, 1)


def next_approval_id(db: Session) -> str:
    with _lock:
        return _next(db, Approval, "APR", 4, 1)


def new_conversation_id() -> str:
    return f"CONV-{uuid.uuid4().hex[:10].upper()}"
