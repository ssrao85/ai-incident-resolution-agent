"""Seed the application database with the synthetic demo incidents (idempotent)."""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Incident, IncidentEvent

logger = logging.getLogger(__name__)


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))["incidents"]


def seed_incidents(db: Session) -> int:
    sample = get_settings().sample_data_dir
    records = _load(sample / "historical_incidents" / "historical_incidents.json") + \
        _load(sample / "current_incidents" / "current_incidents.json")
    created = 0
    for r in records:
        if db.get(Incident, r["incident_id"]) is not None:
            continue
        created_at = _dt(r["created_at"])
        resolved_at = _dt(r.get("resolved_at"))
        inc = Incident(
            id=r["incident_id"], title=r["title"], description=r["description"],
            application=r.get("application", "Unknown"), environment=r.get("environment", "Production"),
            severity=r.get("severity", "Medium"), status=r.get("status", "Open"), category=r.get("category", "Other"),
            assigned_team=r.get("assigned_team"), root_cause=r.get("root_cause"),
            root_cause_category=r.get("root_cause_category"), resolution=r.get("resolution"),
            error_codes=r.get("error_codes", []), symptoms=r.get("symptoms", []), source="seed", is_synthetic=True,
            reopened_count=r.get("reopened_count", 0), created_at=created_at, updated_at=resolved_at or created_at,
            resolved_at=resolved_at,
        )
        db.add(inc)
        db.add(IncidentEvent(incident_id=inc.id, event_type="created", message="Incident created (synthetic seed data)",
                             actor="seed", created_at=created_at))
        if r.get("reopened_count"):
            db.add(IncidentEvent(incident_id=inc.id, event_type="reopened", message="Incident reopened after recurrence",
                                 actor="seed", created_at=created_at))
        if resolved_at:
            db.add(IncidentEvent(incident_id=inc.id, event_type="resolved", message=f"Incident {inc.status.lower()}",
                                 actor="seed", created_at=resolved_at))
        created += 1
    db.commit()
    if created:
        logger.info("seeded %d synthetic incidents", created)
    return created
