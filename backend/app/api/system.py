"""Health, dashboard, analytics, evaluation report, settings and audit endpoints."""
from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import PROJECT_DIR, effective_runtime_settings, get_settings
from app.database import get_db
from app.models import AuditLog
from app.schemas import SettingsUpdate
from app.services import analytics as analytics_service
from app.services.settings_service import save_overrides, system_status

router = APIRouter(tags=["system"])


@router.get("/health", summary="Liveness and dependency status")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("select 1"))
        db_ok = True
    except Exception:  # noqa: BLE001
        db_ok = False
    status = system_status(db) if db_ok else {}
    return {"status": "ok" if db_ok else "degraded", "database": db_ok, "app": get_settings().app_name, **status}


@router.get("/api/dashboard", tags=["analytics"], summary="Dashboard KPIs, charts and recent activity (filterable)")
def dashboard(date_from: datetime | None = None, date_to: datetime | None = None, severity: str | None = None,
              application: str | None = None, status: str | None = None, db: Session = Depends(get_db)):
    return analytics_service.dashboard(db, date_from, date_to, severity, application, status)


@router.get("/api/analytics", tags=["analytics"], summary="Incident and AI quality analytics from application data")
def analytics(db: Session = Depends(get_db)):
    return analytics_service.analytics(db)


@router.get("/api/evaluation", tags=["analytics"], summary="Latest RAG / agent evaluation report")
def evaluation():
    path = PROJECT_DIR / "sample_data" / "evaluation" / "evaluation_report.json"
    if not path.exists():
        raise HTTPException(404, "No evaluation report yet. Run: python -m scripts.run_evaluation (from backend/)")
    return json.loads(path.read_text())


@router.get("/api/settings", tags=["settings"], summary="Effective configuration and system status")
def get_settings_endpoint(db: Session = Depends(get_db)):
    s = get_settings()
    return {"runtime": effective_runtime_settings(),
            "static": {"ollama_base_url": s.ollama_base_url, "llm_timeout_seconds": s.llm_timeout_seconds,
                       "llm_num_ctx": s.llm_num_ctx, "upload_max_mb": s.upload_max_mb, "app_env": s.app_env,
                       "default_approver": s.default_approver},
            "status": system_status(db)}


@router.put("/api/settings", tags=["settings"], summary="Update runtime settings (persisted in SQLite)")
def update_settings(body: SettingsUpdate, db: Session = Depends(get_db)):
    try:
        runtime = save_overrides(db, body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {"runtime": runtime, "status": system_status(db),
            "reindex_required": any(k in body.model_dump(exclude_none=True) for k in ("chunk_size", "chunk_overlap", "embedding_model"))}


@router.get("/api/audit", tags=["settings"], summary="Audit log (most recent first)")
def audit_log(limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)):
    rows = db.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)).scalars().all()
    return [{"id": r.id, "actor": r.actor, "action": r.action, "entity_type": r.entity_type, "entity_id": r.entity_id,
             "details": r.details, "created_at": r.created_at.isoformat()} for r in rows]
