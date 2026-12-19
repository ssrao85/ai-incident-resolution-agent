"""Dashboard KPIs and analytics, computed from the SQLite records on every request."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SEVERITIES, STATUSES, Approval, Incident, Investigation

RESOLVED = ("Resolved", "Closed")


def _hours(inc: Incident) -> float | None:
    if inc.resolved_at and inc.created_at:
        return (inc.resolved_at - inc.created_at).total_seconds() / 3600
    return None


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def _filtered(db: Session, date_from: datetime | None, date_to: datetime | None, severity: str | None,
              application: str | None, status: str | None) -> list[Incident]:
    stmt = select(Incident)
    if date_from:
        stmt = stmt.where(Incident.created_at >= date_from)
    if date_to:
        stmt = stmt.where(Incident.created_at < date_to + timedelta(days=1))
    if severity:
        stmt = stmt.where(Incident.severity == severity)
    if application:
        stmt = stmt.where(Incident.application == application)
    if status:
        stmt = stmt.where(Incident.status == status)
    return list(db.execute(stmt.order_by(Incident.created_at.desc())).scalars().all())


def _incident_row(i: Incident) -> dict[str, Any]:
    return {"id": i.id, "title": i.title, "application": i.application, "severity": i.severity, "status": i.status,
            "assigned_team": i.assigned_team, "created_at": i.created_at.isoformat(), "source": i.source}


def dashboard(db: Session, date_from=None, date_to=None, severity=None, application=None, status=None) -> dict[str, Any]:
    incs = _filtered(db, date_from, date_to, severity, application, status)
    resolved = [i for i in incs if i.status in RESOLVED]
    open_ = [i for i in incs if i.status not in RESOLVED]
    durations = [h for i in resolved if (h := _hours(i)) is not None]
    not_reopened = [i for i in resolved if i.reopened_count == 0]
    ids = {i.id for i in incs}

    invs = db.execute(select(Investigation).order_by(Investigation.created_at.desc()).limit(50)).scalars().all()
    invs = [v for v in invs if v.incident_id in ids][:8]
    titles = {i.id: i.title for i in incs}
    apps = sorted({a for a in db.execute(select(Incident.application)).scalars().all() if a})

    return {
        "kpis": {
            "total_incidents": len(incs),
            "open_incidents": len(open_),
            "critical_incidents": sum(1 for i in incs if i.severity == "Critical"),
            "critical_open": sum(1 for i in open_ if i.severity == "Critical"),
            "resolved_incidents": len(resolved),
            "avg_resolution_hours": round(sum(durations) / len(durations), 2) if durations else None,
            "resolution_success_rate": _rate(len(not_reopened), len(resolved)),
        },
        "kpi_definitions": {
            "avg_resolution_hours": "Mean of (resolved_at - created_at) over Resolved/Closed incidents in the filter.",
            "resolution_success_rate": "Resolved/Closed incidents that were never reopened, divided by all Resolved/Closed incidents.",
        },
        "by_severity": [{"severity": s, "count": sum(1 for i in incs if i.severity == s)} for s in SEVERITIES],
        "status_distribution": [{"status": s, "count": c} for s in STATUSES if (c := sum(1 for i in incs if i.status == s))],
        "top_root_causes": [{"root_cause": k, "count": v} for k, v in
                            Counter(i.root_cause_category for i in incs if i.root_cause_category).most_common(6)],
        "recent_incidents": [_incident_row(i) for i in incs[:8]],
        "recent_investigations": [{
            "id": v.id, "incident_id": v.incident_id, "incident_title": titles.get(v.incident_id, ""), "status": v.status,
            "confidence": v.confidence, "root_cause_category": (v.root_cause or {}).get("category"),
            "llm_mode": v.llm_mode, "created_at": v.created_at.isoformat()} for v in invs],
        "filter_options": {"applications": apps, "severities": SEVERITIES, "statuses": STATUSES},
        "data_notice": "Incidents with source 'seed' are synthetic demonstration data.",
    }


def analytics(db: Session) -> dict[str, Any]:
    incs = list(db.execute(select(Incident)).scalars().all())
    approvals = list(db.execute(select(Approval)).scalars().all())
    invs = list(db.execute(select(Investigation)).scalars().all())

    # volume per ISO week
    weekly: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, **{s: 0 for s in SEVERITIES}})
    for i in incs:
        start = (i.created_at - timedelta(days=i.created_at.weekday())).date().isoformat()
        weekly[start]["total"] += 1
        weekly[start][i.severity] = weekly[start].get(i.severity, 0) + 1
    volume = [{"week": k, **v} for k, v in sorted(weekly.items())]

    resolved = [i for i in incs if i.status in RESOLVED]
    durations_by_sev: dict[str, list[float]] = defaultdict(list)
    for i in resolved:
        if (h := _hours(i)) is not None:
            durations_by_sev[i.severity].append(h)
    all_durations = [h for v in durations_by_sev.values() for h in v]

    monthly: dict[str, list[float]] = defaultdict(list)
    for i in resolved:
        if (h := _hours(i)) is not None:
            monthly[i.resolved_at.strftime("%Y-%m")].append(h)

    decided = [a for a in approvals if a.status in ("approved", "rejected")]
    approved = [a for a in decided if a.status == "approved"]
    ever_resolved = [i for i in incs if i.status in RESOLVED or i.reopened_count > 0]
    reopened = [i for i in ever_resolved if i.reopened_count > 0]
    error_codes = Counter(c for i in incs for c in (i.error_codes or []))

    conf_by_level: dict[str, int] = Counter()
    for v in invs:
        if v.confidence is not None:
            conf_by_level["High" if v.confidence >= 0.7 else "Medium" if v.confidence >= 0.45 else "Low"] += 1

    return {
        "totals": {"incidents": len(incs), "resolved": len(resolved), "investigations": len(invs),
                   "approvals_decided": len(decided), "approvals_pending": sum(1 for a in approvals if a.status == "pending")},
        "volume_over_time": volume,
        "by_severity": [{"severity": s, "count": sum(1 for i in incs if i.severity == s)} for s in SEVERITIES],
        "top_recurring_issues": [{"category": k, "count": v} for k, v in Counter(i.category for i in incs).most_common(8)],
        "top_error_codes": [{"error_code": k, "count": v} for k, v in error_codes.most_common(8)],
        "root_cause_distribution": [{"root_cause": k, "count": v} for k, v in
                                    Counter(i.root_cause_category for i in incs if i.root_cause_category).most_common()],
        "avg_resolution_hours": round(sum(all_durations) / len(all_durations), 2) if all_durations else None,
        "avg_resolution_by_severity": [{"severity": s, "hours": round(sum(v) / len(v), 2), "count": len(v)}
                                       for s in SEVERITIES if (v := durations_by_sev.get(s))],
        "resolution_time_trend": [{"month": k, "hours": round(sum(v) / len(v), 2), "count": len(v)} for k, v in sorted(monthly.items())],
        "resolution_success_rate": _rate(sum(1 for i in resolved if i.reopened_count == 0), len(resolved)),
        "ai_acceptance_rate": _rate(len(approved), len(decided)),
        "ai_acceptance_detail": {"approved": len(approved), "rejected": len(decided) - len(approved),
                                 "by_risk": [{"risk": r, "approved": sum(1 for a in approved if a.risk_level == r),
                                              "rejected": sum(1 for a in decided if a.risk_level == r and a.status == "rejected")}
                                             for r in ("Low", "Medium", "High")]},
        "reopening_rate": _rate(len(reopened), len(ever_resolved)),
        "investigations": {"by_status": dict(Counter(v.status for v in invs)), "by_llm_mode": dict(Counter(v.llm_mode or "n/a" for v in invs)),
                           "confidence_levels": dict(conf_by_level),
                           "avg_confidence": round(sum(v.confidence for v in invs if v.confidence is not None) /
                                                   max(1, sum(1 for v in invs if v.confidence is not None)), 3) if invs else None},
        "definitions": {
            "ai_acceptance_rate": "Approved / (approved + rejected) AI-proposed remediation actions. Pending ones are excluded.",
            "reopening_rate": "Incidents reopened at least once / incidents that have ever been resolved.",
            "resolution_success_rate": "Resolved/Closed incidents never reopened / all Resolved/Closed incidents.",
        },
    }
