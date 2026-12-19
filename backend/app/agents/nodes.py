"""LangGraph node functions.

Each node receives the current AgentState and returns a partial update. Nodes persist their
results to SQLite (incident, investigation stages, approvals) as they go so the Investigation
screen reflects progress even while the graph is still running.

LLM failure handling: the first LLMUnavailableError/LLMTimeoutError in a turn switches the turn
to ``llm_mode = "extractive_fallback"`` (if allowed by configuration). Later nodes then skip
the LLM and build results directly from retrieved documents, and every response says so.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy import select

from app.agents import prompts
from app.agents.state import AgentState
from app.config import cfg
from app.database import SessionLocal
from app.models import (CATEGORIES, ROOT_CAUSE_CATEGORIES, SEVERITIES, Approval, Conversation, Incident,
                        Investigation, utcnow)
from app.rag.retriever import extract_identifiers, get_retriever
from app.services.audit import audit, incident_event
from app.services.confidence import compute_confidence
from app.services.ids import next_approval_id
from app.services.incident_service import create_incident, create_investigation, set_status, update_stage
from app.services.llm import LLMError, LLMOutputError, LLMTimeoutError, LLMUnavailableError, get_llm_client
from app.services.safety import assess_step
from app.services.security import redact_sensitive
from app.services.simulator import simulate

logger = logging.getLogger(__name__)

KNOWLEDGE_TYPES = ["runbook", "resolution_procedure", "application_guide", "infrastructure_guide", "vendor_reference", "other"]


class AgentConfigurationError(RuntimeError):
    """Raised when the LLM is down and the extractive fallback is disabled."""


# =============================================================================== helpers
def _llm_json(state: AgentState, system: str, user: str) -> tuple[dict | None, dict]:
    """Call the LLM for JSON. Returns (data, state_update). data is None in fallback mode."""
    if state.get("llm_mode") == "extractive_fallback":
        return None, {}
    try:
        return get_llm_client().complete_json(system, user), {}
    except (LLMUnavailableError, LLMTimeoutError) as exc:
        return None, _fallback_update(state, exc)
    except LLMOutputError as exc:
        logger.warning("unparsable LLM output: %s", exc)
        notes = list(state.get("notes", [])) + ["The model returned malformed output for one step; that step used extractive results."]
        return None, {"notes": notes}


def _llm_text(state: AgentState, system: str, messages: list[dict[str, str]]) -> tuple[str | None, dict]:
    if state.get("llm_mode") == "extractive_fallback":
        return None, {}
    try:
        return get_llm_client().complete_text(system, messages), {}
    except (LLMUnavailableError, LLMTimeoutError) as exc:
        return None, _fallback_update(state, exc)
    except LLMError as exc:
        return None, {"notes": list(state.get("notes", [])) + [f"LLM error: {exc}"]}


def _fallback_update(state: AgentState, exc: Exception) -> dict:
    if not cfg("allow_extractive_fallback"):
        raise AgentConfigurationError(f"AI model unavailable and extractive fallback is disabled: {exc}")
    kind = "timed out" if isinstance(exc, LLMTimeoutError) else "is unavailable"
    note = (f"The language model {kind} ({exc}). Results below are EXTRACTIVE: copied from the most relevant "
            f"knowledge-base documents, not AI-generated analysis.")
    logger.warning("switching to extractive fallback: %s", exc)
    return {"llm_mode": "extractive_fallback", "notes": list(state.get("notes", [])) + [note]}


def _merge(*updates: dict) -> dict:
    out: dict = {}
    for u in updates:
        out.update(u)
    return out


def _history_text(state: AgentState, limit: int = 6) -> str:
    lines = []
    for m in (state.get("history") or [])[-limit:]:
        lines.append(f"{m['role']}: {m['content'][:500]}")
    return "\n".join(lines) or "(no previous messages)"


def _with_investigation(state: AgentState, fn) -> None:
    inv_id = state.get("active_investigation_id")
    if not inv_id:
        return
    db = SessionLocal()
    try:
        inv = db.get(Investigation, inv_id)
        if inv is not None:
            fn(db, inv)
            db.commit()
    finally:
        db.close()


def _pick(value: Any, allowed: list[str], default: str) -> str:
    if isinstance(value, str):
        for a in allowed:
            if value.strip().lower() == a.lower():
                return a
    return default


# ---- rule-based helpers (used for fallback and as a cross-check on LLM output)
ERROR_CODE_RE = re.compile(
    r"\b(?:ORA|TNS|UCP|RMAN|SAML)-\d{2,5}\b|\bHTTP[ -]?[45]\d{2}\b|\b(?:[45]\d{2})(?= (?:gateway|error|status|bad|service))"
    r"|\b[A-Z][A-Za-z]+(?:Exception|Error)\b|\bE(?:TIMEDOUT|CONNREFUSED|CONNRESET|HOSTUNREACH)\b|\bOOMKilled\b"
)
INCIDENT_WORDS = re.compile(r"\b(fail\w*|error\w*|down|outage|timeout\w*|timed out|unable|cannot|can't|slow\w*|crash\w*|"
                            r"alert\w*|exception|unavailable|not working|broken|degraded|latency|exhaust\w*|full|"
                            r"high memory|high cpu|oom\w*|401|50[234])\b", re.I)
CATEGORY_RULES = [
    ("Database", r"\bora-|oracle|database|\bdb\b|listener|tns|sql|connection pool|ucp"),
    ("Network", r"network|firewall|routing|\broute\b|dns|subnet|packet|etimedout|unreachable"),
    ("Security", r"login|auth|sso|saml|401|certificate|password|token"),
    ("Batch", r"batch|job|scheduler|cron|nightly"),
    ("Infrastructure", r"memory|cpu|disk|filesystem|heap|oom|container|host|server|storage"),
    ("Application", r"api|latency|response time|slow|http|service|application|gateway|50[234]"),
]
KNOWN_APPS = ["Payment Processing", "Customer Portal", "Order Management", "Inventory Service", "Reporting Service",
              "Finance Settlement Batch"]


def rule_category(text: str) -> str:
    for cat, pattern in CATEGORY_RULES:
        if re.search(pattern, text, re.I):
            return cat
    return "Other"


def rule_severity(text: str) -> tuple[str, str]:
    t = text.lower()
    if re.search(r"all users|complete outage|entire|everyone|site down|security breach|data loss", t):
        return "Critical", "Report indicates impact on all users or a full outage."
    if re.search(r"payment|checkout|revenue|unable|cannot|can't|failing|production down|users are receiving", t):
        return "High", "A business-critical function is failing for users."
    if re.search(r"slow|latency|degraded|intermittent|some users", t):
        return "Medium", "Service is degraded rather than down."
    return "Medium", "Default provisional severity pending more information."


def rule_application(text: str) -> str | None:
    t = text.lower()
    for app in KNOWN_APPS:
        if app.lower() in t or app.split()[0].lower() in t:
            return app
    return None


def regex_error_codes(text: str) -> list[str]:
    codes = []
    for m in ERROR_CODE_RE.finditer(text):
        c = m.group(0)
        c = re.sub(r"^HTTP[ ]?", "HTTP-", c, flags=re.I) if c.upper().startswith("HTTP") else c
        if re.fullmatch(r"[45]\d{2}", c):
            c = f"HTTP-{c}"
        c = c.upper() if re.match(r"^(ORA|TNS|UCP|RMAN|SAML|HTTP|E[A-Z])", c, re.I) and "Exception" not in c else c
        if c not in codes:
            codes.append(c)
    return codes


def _source_label_map(state: AgentState) -> dict[str, dict]:
    return {s["label"]: s for s in (state.get("knowledge") or []) + (state.get("historical") or [])}


def _format_sources(sources: list[dict]) -> str:
    blocks = []
    for s in sources:
        blocks.append(f"[{s['label']}] ({s['source_type']}) {s['doc_id']} - {s['title']}"
                      f"{' > ' + s['section'] if s.get('section') and s['source_type'] != 'historical_incident' else ''}"
                      f" (relevance {s['score']:.2f})\n{s['text'][:1200]}")
    return "<sources>\n" + "\n\n".join(blocks) + "\n</sources>"


def _valid_labels(labels: Any, label_map: dict[str, dict]) -> tuple[list[str], int]:
    if not isinstance(labels, list):
        labels = [labels] if labels else []
    valid, invalid = [], 0
    for lab in labels:
        lab = str(lab).strip().strip("[]")
        if lab in label_map and lab not in valid:
            valid.append(lab)
        else:
            invalid += 1
    return valid, invalid


def labels_to_doc_ids(text: str, label_map: dict[str, dict]) -> tuple[str, int]:
    """Replace [S1] style labels with [RB-001]; drop labels that do not exist. Returns (text, invalid_count)."""
    invalid = 0

    def repl(m: re.Match) -> str:
        nonlocal invalid
        parts = [p.strip() for p in m.group(1).split(",")]
        ids = []
        for p in parts:
            if p in label_map:
                if label_map[p]["doc_id"] not in ids:
                    ids.append(label_map[p]["doc_id"])
            else:
                invalid += 1
        return f"[{', '.join(ids)}]" if ids else ""

    out = re.sub(r"\[((?:S\d+)(?:\s*,\s*S\d+)*)\]", repl, text)
    return out, invalid


def _incident_text(state: AgentState) -> str:
    if state.get("findings_base"):
        return f"{state['findings_base']}\nNew findings from the engineer: {state.get('user_message', '')}"
    if state.get("awaiting_info") and state.get("pending_description"):
        return f"{state['pending_description']}\nAdditional details: {state.get('user_message', '')}"
    return state.get("user_message", "")


# ============================================================================== nodes
def classify_incident(state: AgentState) -> dict:
    text = state.get("user_message", "")
    if state.get("existing_incident_id"):
        db = SessionLocal()
        try:
            inc = db.get(Incident, state["existing_incident_id"])
            return {"intent": "new_incident", "classification": {
                "intent": "new_incident", "category": inc.category, "severity": inc.severity,
                "severity_rationale": "Severity taken from the existing incident record.", "method": "incident record"}}
        finally:
            db.close()

    active = state.get("active_incident_id")
    user = (f"Conversation so far:\n{_history_text(state)}\n\n"
            f"Assistant is waiting for missing incident details: {bool(state.get('awaiting_info'))}\n"
            f"Incident currently being discussed: {active or 'none'}\n\n"
            f"<user_report>\n{text}\n</user_report>")
    data, upd = _llm_json(state, prompts.CLASSIFY_SYSTEM, user)

    # Rule-based classification (fallback and sanity check)
    looks_like_incident = bool(INCIDENT_WORDS.search(text) or regex_error_codes(text)) and len(text) > 20
    if state.get("awaiting_info"):
        rule_intent = "provide_info"
    elif looks_like_incident and not text.strip().endswith("?"):
        rule_intent = "new_incident"
    elif active and (text.strip().endswith("?") or len(text) < 200):
        rule_intent = "follow_up"
    elif text.strip().endswith("?") or len(text.split()) > 4:
        rule_intent = "general_question"
    else:
        rule_intent = "chitchat"
    r_sev, r_rat = rule_severity(text)

    if data:
        intent = _pick(data.get("intent"), ["new_incident", "provide_info", "follow_up", "general_question", "chitchat"], rule_intent)
        classification = {
            "intent": intent,
            "category": _pick(data.get("category"), CATEGORIES, rule_category(text)),
            "severity": _pick(data.get("severity"), SEVERITIES, r_sev),
            "severity_rationale": str(data.get("severity_rationale") or r_rat)[:400],
            "reasoning": str(data.get("reasoning") or "")[:400],
            "method": "llm",
        }
    else:
        intent = rule_intent
        classification = {"intent": intent, "category": rule_category(text), "severity": r_sev,
                          "severity_rationale": r_rat, "reasoning": "Keyword rules (LLM not used).", "method": "rules"}

    # Guard rails on intent
    extra: dict = {}
    if intent == "provide_info" and not state.get("awaiting_info"):
        if active:
            # New findings about the active incident: re-investigate it with the added evidence.
            db = SessionLocal()
            try:
                inc = db.get(Incident, active)
                if inc is not None:
                    extra = {"existing_incident_id": inc.id, "findings_base": inc.description}
                    classification.update(category=inc.category, severity=inc.severity,
                                          severity_rationale="Severity kept from the incident record.")
                    classification["reinvestigation"] = True
                else:
                    intent = "follow_up"
            finally:
                db.close()
        else:
            intent = "new_incident" if looks_like_incident else "general_question"
    if intent == "follow_up" and not active:
        intent = "general_question"
    if state.get("awaiting_info") and intent not in ("provide_info", "new_incident"):
        # The user moved on instead of answering; drop the pending clarification.
        upd = {**upd, "awaiting_info": False, "pending_description": ""}
    classification["intent"] = intent
    return _merge(upd, extra, {"intent": intent, "classification": classification})


def extract_incident_entities(state: AgentState) -> dict:
    text = _incident_text(state)
    data, upd = _llm_json(state, prompts.EXTRACT_SYSTEM, f"<user_report>\n{text}\n</user_report>")
    st = {**state, **upd}

    regex_codes = regex_error_codes(text)
    entities: dict[str, Any] = {
        "title": None, "application": rule_application(text), "environment": None, "database": None,
        "error_codes": regex_codes, "symptoms": [], "affected_components": [], "user_impact": None, "start_time": None,
    }
    if state.get("existing_incident_id"):
        db = SessionLocal()
        try:
            inc = db.get(Incident, state["existing_incident_id"])
            entities.update(title=inc.title, application=inc.application, environment=inc.environment,
                            error_codes=list(dict.fromkeys(list(inc.error_codes or []) + regex_codes)),
                            symptoms=list(inc.symptoms or []))
        finally:
            db.close()
    if data:
        for key in ("title", "application", "environment", "database", "user_impact", "start_time"):
            val = data.get(key)
            if isinstance(val, str) and val.strip() and val.strip().lower() not in ("null", "none", "unknown", "n/a"):
                if key == "application" and entities["application"]:
                    continue  # keep the canonical known application name (consistent analytics)
                entities[key] = val.strip()[:200]
        for key in ("error_codes", "symptoms", "affected_components"):
            vals = data.get(key) or []
            if isinstance(vals, list):
                merged = list(entities[key])
                for v in vals:
                    v = str(v).strip()[:200]
                    if v and v not in merged:
                        # error codes must literally appear in the report (no invented codes)
                        if key == "error_codes" and v.lower().replace("http-", "") not in text.lower():
                            continue
                        merged.append(v)
                entities[key] = merged[:15]
    if not entities["symptoms"]:
        # Extractive symptom fallback: sentences that contain problem words
        sentences = re.split(r"(?<=[.!?])\s+", text)
        entities["symptoms"] = [s.strip()[:200] for s in sentences if INCIDENT_WORDS.search(s)][:5]
    if not entities.get("title"):
        first = re.split(r"(?<=[.!?])\s+", text.strip())[0]
        entities["title"] = first[:90]
    if not entities.get("environment"):
        entities["environment"] = "Production" if re.search(r"prod|production|users|customers", text, re.I) else None

    missing = []
    has_signal = bool(entities["error_codes"] or entities["symptoms"])
    if not has_signal:
        missing.append("the exact error message or observable symptoms")
    if not entities.get("application"):
        missing.append("the affected application or service")
    if not re.search(r"\b(since|started|began|ago|today|yesterday|morning|night|at \d|after)\b", text, re.I):
        missing.append("when the problem started and any recent changes (deployments, maintenance)")

    # Ask at most once; on the second round continue with what we have.
    needs_info = (not has_signal or (not entities.get("application") and not entities["error_codes"])) \
        and not state.get("awaiting_info") and not state.get("existing_incident_id")
    out = {"entities": entities, "missing_info": missing}
    if needs_info:
        out.update(route="needs_info", awaiting_info=True, pending_description=text)
    else:
        out.update(awaiting_info=False, pending_description="")
    return _merge(upd, out)


def register_incident(state: AgentState) -> dict:
    db = SessionLocal()
    try:
        ent = state.get("entities") or {}
        cls = state.get("classification") or {}
        if state.get("existing_incident_id"):
            inc = db.get(Incident, state["existing_incident_id"])
            created = False
            if state.get("findings_base"):
                finding = redact_sensitive(state.get("user_message", ""))[:2000]
                inc.description = f"{inc.description}\n\nEngineer findings: {finding}"
                incident_event(db, inc.id, "findings", "New findings added; re-investigating", "user")
        else:
            text = _incident_text(state)
            inc = create_incident(
                db, title=ent.get("title") or text[:90], description=text, application=ent.get("application") or "Unknown",
                environment=ent.get("environment") or "Production", severity=cls.get("severity", "Medium"),
                category=cls.get("category", "Other"), error_codes=ent.get("error_codes", []),
                symptoms=ent.get("symptoms", []), source="chat", actor="ai-agent")
            created = True
        superseded = db.execute(select(Approval).where(Approval.incident_id == inc.id, Approval.status == "pending")).scalars().all()
        for old in superseded:
            old.status = "superseded"
            old.decided_at = utcnow()
            old.approver = "system"
            old.decision_comment = "Superseded by a new investigation of this incident; never executed."
            audit(db, "ai-agent", "approval.supersede", "approval", old.id, {"incident_id": inc.id})
        if superseded:
            incident_event(db, inc.id, "approval", f"{len(superseded)} pending approval(s) superseded by the new investigation", "ai-agent")
            for prev in db.execute(select(Investigation).where(Investigation.incident_id == inc.id,
                                                              Investigation.status == "awaiting_approval")).scalars().all():
                prev.status = "superseded"
                update_stage(prev, "approval", "skipped", "Superseded by a newer investigation.")
        set_status(db, inc, "Investigating", "ai-agent", "AI investigation started")
        inv = create_investigation(db, inc.id, state.get("conversation_id"))
        inv.classification = cls
        inv.entities = ent
        update_stage(inv, "classification", "completed",
                     f"{cls.get('category', 'Other')} incident, provisional severity {cls.get('severity', 'Medium')} "
                     f"({cls.get('method', 'llm')})")
        update_stage(inv, "retrieval", "running")
        conv = db.get(Conversation, state.get("conversation_id")) if state.get("conversation_id") else None
        if conv is not None:
            conv.incident_id = inc.id
            if conv.title in ("New conversation", "") or conv.title.startswith("New "):
                conv.title = f"{inc.id}: {inc.title}"[:200]
        db.commit()
        return {"active_incident_id": inc.id, "active_investigation_id": inv.id, "awaiting_info": False,
                "pending_description": "", "notes": list(state.get("notes", [])) +
                ([f"Created incident {inc.id}."] if created else [])}
    finally:
        db.close()


def _build_query(state: AgentState) -> str:
    ent = state.get("entities") or {}
    parts = [_incident_text(state)[:1500]]
    if ent.get("error_codes"):
        parts.append("Errors: " + ", ".join(ent["error_codes"]))
    if ent.get("symptoms"):
        parts.append("Symptoms: " + "; ".join(ent["symptoms"][:5]))
    return "\n".join(parts)


def _hits_to_sources(hits) -> list[dict]:
    return [h.to_dict() for h in hits]


def retrieve_knowledge(state: AgentState) -> dict:
    res = get_retriever().search(_build_query(state), source_types=KNOWLEDGE_TYPES)
    return {"knowledge": _hits_to_sources(res.hits), "retrieval_mode": res.mode, "retrieval_warnings": res.warnings}


def retrieve_historical_incidents(state: AgentState) -> dict:
    exclude = {state["active_incident_id"]} if state.get("active_incident_id") else set()
    res = get_retriever().search(_build_query(state), top_k=3, source_types=["historical_incident"], exclude_doc_ids=exclude)
    knowledge = [dict(s) for s in state.get("knowledge") or []]
    historical = _hits_to_sources(res.hits)
    for i, s in enumerate(knowledge + historical, start=1):
        s["label"] = f"S{i}"
    warnings = list(dict.fromkeys((state.get("retrieval_warnings") or []) + res.warnings))
    route = "no_knowledge" if not knowledge and not historical else ""

    def persist(db, inv):
        inv.retrieved_docs = knowledge
        inv.historical_incidents = historical
        inv.retrieval_mode = state.get("retrieval_mode") or res.mode
        detail = (f"{len({k['doc_id'] for k in knowledge})} knowledge document(s) and {len(historical)} historical "
                  f"incident(s) above relevance threshold {res.threshold:.2f} ({inv.retrieval_mode})")
        update_stage(inv, "retrieval", "completed" if not route else "failed",
                     detail if not route else "No relevant knowledge found above the relevance threshold.")
        if route:
            for key in ("root_cause", "recommendation", "approval", "verification"):
                update_stage(inv, key, "skipped", "Skipped: no relevant knowledge.")
            inv.status = "needs_info"
        else:
            update_stage(inv, "root_cause", "running")

    _with_investigation(state, persist)
    return {"knowledge": knowledge, "historical": historical, "retrieval_warnings": warnings, "route": route}


def _extract_section(text: str, heading: str) -> str:
    m = re.search(rf"##\s*{heading}\s*\n(.+?)(?:\n##\s|\Z)", text, re.S | re.I)
    return m.group(1).strip() if m else ""


def analyze_root_cause(state: AgentState) -> dict:
    label_map = _source_label_map(state)
    sources = list(label_map.values())
    ent = state.get("entities") or {}
    user = (f"<user_report>\n{_incident_text(state)}\n</user_report>\n"
            f"Extracted facts: application={ent.get('application')}, error_codes={ent.get('error_codes')}, "
            f"symptoms={ent.get('symptoms')}\n\n{_format_sources(sources)}")
    data, upd = _llm_json(state, prompts.ROOT_CAUSE_SYSTEM, user)

    invalid_total = 0
    hypotheses: list[dict] = []
    insufficient = False
    info_needed: list[str] = []
    summary = ""
    method = "llm"
    if data:
        order = {"high": 0, "medium": 1, "low": 2}
        for h in (data.get("hypotheses") or [])[:3]:
            if not isinstance(h, dict) or not h.get("cause"):
                continue
            valid, invalid = _valid_labels(h.get("evidence"), label_map)
            invalid_total += invalid
            if not valid:
                invalid_total += 0 if invalid else 1  # uncited hypothesis is treated like an invented citation
                continue  # unsupported hypotheses are dropped, not shown
            cause, inv1 = labels_to_doc_ids(str(h["cause"]), label_map)
            reasoning, inv2 = labels_to_doc_ids(str(h.get("reasoning", "")), label_map)
            invalid_total += inv1 + inv2
            hypotheses.append({
                "cause": cause[:600], "category": _pick(h.get("category"), ROOT_CAUSE_CATEGORIES, "Unknown"),
                "likelihood": _pick(h.get("likelihood"), ["high", "medium", "low"], "medium"),
                "reasoning": reasoning[:800], "evidence": valid,
                "evidence_doc_ids": list(dict.fromkeys(label_map[v]["doc_id"] for v in valid)),
            })
        hypotheses.sort(key=lambda x: order.get(x["likelihood"], 1))
        insufficient = data.get("evidence_sufficient") is False
        info_needed = [str(x)[:300] for x in (data.get("information_needed") or []) if str(x).strip()][:5]
        summary, inv3 = labels_to_doc_ids(str(data.get("summary") or ""), label_map)
        invalid_total += inv3
    else:
        method = "extractive"
        for s in state.get("historical") or []:
            rc = _extract_section(s["text"], "Root Cause")
            if rc:
                hypotheses.append({
                    "cause": rc[:600], "category": s["metadata"].get("root_cause_category") or "Unknown",
                    "likelihood": "medium" if not hypotheses else "low",
                    "reasoning": f"Root cause recorded for the most similar resolved incident {s['doc_id']} "
                                 f"(relevance {s['score']:.2f}). Not verified for the current incident.",
                    "evidence": [s["label"]], "evidence_doc_ids": [s["doc_id"]],
                })
        if hypotheses:
            summary = (f"Extractive result: the most similar resolved incident, {hypotheses[0]['evidence_doc_ids'][0]}, "
                       f"was caused by: {hypotheses[0]['cause']}")
        info_needed = list(state.get("missing_info") or [])

    top = hypotheses[0] if hypotheses else None
    cited = [label_map[l] for l in (top["evidence"] if top else [])]
    # supporting runbooks cited by other hypotheses also count for retrieval strength
    confidence = compute_confidence(cited, sources, ent, invalid_citations=invalid_total,
                                    model_says_insufficient=insufficient, no_hypothesis=not hypotheses)
    if not hypotheses:
        summary = summary or "A reliable root cause could not be determined from the available knowledge."
    root_cause = {"summary": summary, "hypotheses": hypotheses, "evidence_sufficient": not insufficient and bool(hypotheses),
                  "information_needed": info_needed, "invalid_citations_removed": invalid_total, "method": method,
                  "category": top["category"] if top else "Unknown"}
    reliable = bool(hypotheses) and confidence["score"] >= float(cfg("min_confidence_for_remediation"))

    def persist(db, inv):
        inv.root_cause = root_cause
        inv.confidence = confidence["score"]
        inv.confidence_breakdown = confidence
        inv.llm_mode = state.get("llm_mode") if not upd.get("llm_mode") else upd["llm_mode"]
        update_stage(inv, "root_cause", "completed",
                     f"{confidence['level']} confidence ({confidence['score']:.0%}): "
                     f"{(top['category'] if top else 'undetermined')}" + ("" if reliable else " - below the reliability threshold"))
        update_stage(inv, "recommendation", "running")

    _with_investigation({**state, **upd}, persist)
    return _merge(upd, {"root_cause": root_cause, "confidence": confidence, "route": "" if reliable else "low_confidence"})


def _documents_text(doc_ids: set[str]) -> str:
    if not doc_ids:
        return ""
    from app.models import KnowledgeChunk

    db = SessionLocal()
    try:
        rows = db.execute(select(KnowledgeChunk.text).where(KnowledgeChunk.doc_id.in_(doc_ids))).scalars().all()
        return "\n".join(rows)
    finally:
        db.close()


def _clean_steps(raw_steps: Any, label_map: dict[str, dict]) -> tuple[list[dict], int]:
    steps, invalid_total = [], 0
    procedures = {s["doc_id"]: s for s in label_map.values() if s["source_type"] == "resolution_procedure"}
    for raw in (raw_steps or [])[:8]:
        if not isinstance(raw, dict) or not raw.get("title"):
            continue
        valid, invalid = _valid_labels(raw.get("evidence"), label_map)
        invalid_total += invalid
        details, i1 = labels_to_doc_ids(str(raw.get("details", "")), label_map)
        rationale, i2 = labels_to_doc_ids(str(raw.get("rationale", "")), label_map)
        invalid_total += i1 + i2
        proc = str(raw.get("procedure_id") or "").strip().upper() or None
        if proc and proc not in procedures:
            proc = None  # the model referenced a procedure that was not retrieved
        if not proc:  # a cited procedure counts as the linked procedure
            proc = next((label_map[v]["doc_id"] for v in valid if label_map[v]["source_type"] == "resolution_procedure"), None)
        command = raw.get("command")
        if command:
            command = str(command).strip().strip("`")
            doc_text = _documents_text({label_map[v]["doc_id"] for v in valid})
            if not command or command not in doc_text:
                command = None  # only commands quoted verbatim from the cited documents are shown
        try:
            hypothesis = int(str(raw.get("hypothesis") or 1).strip().lstrip("Hh"))
        except ValueError:
            hypothesis = 1
        steps.append({
            "title": str(raw["title"])[:200], "details": details[:800], "hypothesis": max(1, hypothesis),
            "type": "remediation" if str(raw.get("type", "")).lower() == "remediation" else "diagnostic",
            "rationale": rationale[:600], "evidence": valid,
            "evidence_doc_ids": list(dict.fromkeys(label_map[v]["doc_id"] for v in valid)),
            "command": command, "procedure_id": proc, "unsupported": not valid,
        })
    # diagnostics first
    steps.sort(key=lambda s: 0 if s["type"] == "diagnostic" else 1)
    return steps, invalid_total


def _extractive_steps(state: AgentState, diagnostic_only: bool) -> list[dict]:
    steps: list[dict] = []
    knowledge = state.get("knowledge") or []
    top_runbook = next((s for s in knowledge if s["source_type"] in ("runbook", "infrastructure_guide")), None)
    if top_runbook:
        # Use the "Diagnosis Steps" section of the most relevant runbook, even if that particular
        # chunk was not among the retrieved ones (same document, so the citation stays valid).
        from app.models import KnowledgeChunk

        db = SessionLocal()
        try:
            rows = db.execute(select(KnowledgeChunk).where(KnowledgeChunk.doc_id == top_runbook["doc_id"])
                              .order_by(KnowledgeChunk.chunk_index)).scalars().all()
        finally:
            db.close()
        for row in rows:
            if "diagnos" not in str(row.meta.get("section", "")).lower():
                continue
            for m in re.finditer(r"^\s*\d+\.\s+(.+?)(?=\n\s*\d+\.\s|\Z)", row.text, re.M | re.S):
                item = " ".join(m.group(1).split())
                title = re.split(r"(?<=\.)\s", item, maxsplit=1)[0][:200]
                cmd = re.search(r"`([^`]+)`", item)
                steps.append({"title": title.rstrip("."), "details": item[:600], "type": "diagnostic",
                              "rationale": f"Listed in the diagnosis steps of {top_runbook['doc_id']} ({top_runbook['title']}).",
                              "evidence": [top_runbook["label"]], "evidence_doc_ids": [top_runbook["doc_id"]],
                              "command": cmd.group(1) if cmd else None, "procedure_id": None, "unsupported": False})
            break
        steps = steps[:5]
    if not steps:
        best = next((s for s in knowledge if s["source_type"] != "resolution_procedure"), None)
        if best:
            steps.append({"title": f"Follow {best['doc_id']}: {best['title']}", "details": best["text"][:400],
                          "type": "diagnostic", "rationale": f"Most relevant document (relevance {best['score']:.2f}).",
                          "evidence": [best["label"]], "evidence_doc_ids": [best["doc_id"]], "command": None,
                          "procedure_id": None, "unsupported": False})
    if not diagnostic_only:
        proc = next((s for s in knowledge if s["source_type"] == "resolution_procedure"), None)
        if proc:
            steps.append({"title": f"Apply procedure {proc['doc_id']}", "details": proc["title"], "type": "remediation",
                          "rationale": f"Most relevant resolution procedure (relevance {proc['score']:.2f}).",
                          "evidence": [proc["label"]], "evidence_doc_ids": [proc["doc_id"]], "command": None,
                          "procedure_id": proc["doc_id"], "unsupported": False})
    return steps[:7]


def _retrieve_procedures(state: AgentState) -> list[dict]:
    """Targeted retrieval of resolution procedures for the most likely hypothesis.

    The first retrieval pass uses the incident description; the right procedure often only
    becomes findable once the root cause is known (e.g. a firewall restoration procedure).
    New sources get the next free S-labels so citations stay valid."""
    rc = state.get("root_cause") or {}
    top = (rc.get("hypotheses") or [None])[0]
    knowledge = [dict(s) for s in state.get("knowledge") or []]
    if not top:
        return knowledge
    have = {s["doc_id"] for s in knowledge + (state.get("historical") or [])}
    n = len(knowledge) + len(state.get("historical") or [])
    res = get_retriever().search(f"{top['cause']} {top['category']}", top_k=2, source_types=["resolution_procedure"])
    for h in res.hits:
        if h.doc_id in have:
            for s in knowledge:  # already retrieved: still record that it matches the top hypothesis
                if s["doc_id"] == h.doc_id:
                    s["retrieved_for"] = "top hypothesis"
            continue
        n += 1
        src = h.to_dict()
        src["label"] = f"S{n}"
        src["retrieved_for"] = "top hypothesis"
        knowledge.append(src)
        have.add(h.doc_id)
    return knowledge


def _generate_steps(state: AgentState, diagnostic_only: bool) -> dict:
    added: dict = {}
    if not diagnostic_only:
        knowledge = _retrieve_procedures(state)
        if len(knowledge) != len(state.get("knowledge") or []):
            added["knowledge"] = knowledge
            state = {**state, "knowledge": knowledge}

            def persist(db, inv):
                inv.retrieved_docs = knowledge
            _with_investigation(state, persist)
    label_map = _source_label_map(state)
    rc = state.get("root_cause") or {}
    hyp = "\n".join(f"H{i}. {h['cause']} (likelihood {h['likelihood']}, evidence {', '.join(h['evidence'])})"
                    for i, h in enumerate(rc.get("hypotheses", []), start=1)) or "H1. undetermined"
    extra = ("\nThe root cause is NOT yet reliable. Propose ONLY diagnostic steps that would confirm or rule out the "
             "hypotheses. Do not propose remediation." if diagnostic_only else "")
    top_procs = list(dict.fromkeys(f"{v['label']} ({v['doc_id']}: {v['title']})" for v in label_map.values()
                                   if v.get("retrieved_for") == "top hypothesis"))
    if top_procs and not diagnostic_only:
        extra += "\nResolution procedures retrieved for H1: " + "; ".join(top_procs) + ". Use one of these for the H1 remediation if it fits."
    user = (f"<user_report>\n{_incident_text(state)}\n</user_report>\nRoot cause hypotheses:\n{hyp}{extra}\n\n"
            f"{_format_sources(list(label_map.values()))}")
    data, upd = _llm_json(state, prompts.RESOLUTION_SYSTEM, user)
    invalid = 0
    if data:
        steps, invalid = _clean_steps(data.get("steps"), label_map)
        method = "llm"
    else:
        steps, method = [], "extractive"
    if not steps:
        steps, method = _extractive_steps({**state, **upd}, diagnostic_only), "extractive"
    if diagnostic_only:
        steps = [s for s in steps if s["type"] == "diagnostic"]
    else:
        _reassign_remediation_hypotheses(steps, state)
    for i, s in enumerate(steps, start=1):
        s["step"] = i
    return _merge(added, upd, {"recommendations": steps, "_rec_meta": {"method": method, "invalid_citations_removed": invalid}})


def _reassign_remediation_hypotheses(steps: list[dict], state: AgentState) -> None:
    """Do not trust the model's claim that a remediation addresses H1.

    A remediation whose linked procedure is evidence for a lower-ranked hypothesis, but is
    neither cited by H1 nor returned by the targeted procedure search for H1, belongs to that
    lower hypothesis (e.g. "restart the listener" when H1 is a firewall change). safety_review
    then shows it as conditional instead of queueing it for approval."""
    hyps = (state.get("root_cause") or {}).get("hypotheses") or []
    if len(hyps) < 2:
        return
    top_ids = set(hyps[0].get("evidence_doc_ids") or []) | {
        s["doc_id"] for s in state.get("knowledge") or [] if s.get("retrieved_for") == "top hypothesis"}
    for step in steps:
        proc = step.get("procedure_id")
        if step["type"] != "remediation" or not proc or step.get("hypothesis", 1) != 1 or proc in top_ids:
            continue
        for k, h in enumerate(hyps[1:], start=2):
            if proc in (h.get("evidence_doc_ids") or []):
                step["hypothesis"] = k
                step["hypothesis_reassigned"] = True
                break


def generate_resolution(state: AgentState) -> dict:
    out = _generate_steps(state, diagnostic_only=False)
    out.pop("_rec_meta", None)
    return out


def generate_diagnostic_plan(state: AgentState) -> dict:
    """Low-confidence branch: diagnostics only, no remediation, no approvals."""
    out = _generate_steps(state, diagnostic_only=True)
    out.pop("_rec_meta", None)
    recs = out["recommendations"]

    def persist(db, inv):
        inv.recommendations = recs
        inv.status = "needs_info"
        update_stage(inv, "recommendation", "completed", f"{len(recs)} diagnostic step(s); remediation withheld (low confidence)")
        update_stage(inv, "approval", "skipped", "No remediation proposed because the root cause is not reliable yet.")
        update_stage(inv, "verification", "skipped", "Not applicable.")
        inc = db.get(Incident, inv.incident_id)
        incident_event(db, inv.incident_id, "investigation",
                       f"Investigation {inv.id}: root cause not reliable yet; diagnostic plan provided", "ai-agent")
        inc.updated_at = utcnow()

    _with_investigation({**state, **out}, persist)
    return {**out, "route": "low_confidence"}


def safety_review(state: AgentState) -> dict:
    label_map = _source_label_map(state)
    reviewed, approvable, blocked = [], [], []
    for step in state.get("recommendations") or []:
        proc_risk = None
        if step.get("procedure_id"):
            src = next((s for s in label_map.values() if s["doc_id"] == step["procedure_id"]), None)
            proc_risk = src["metadata"].get("risk_level") if src else None
        verdict = assess_step(step, proc_risk)
        if verdict["decision"] == "requires_approval" and step.get("hypothesis", 1) > 1:
            # Remediation for a less likely hypothesis: shown, but not queued for approval. Changing a
            # system to fix an unconfirmed cause is exactly what the human-in-the-loop should prevent.
            verdict = {"decision": "conditional", "risk_level": verdict["risk_level"],
                       "reason": f"Fixes hypothesis H{step['hypothesis']}, which is not the most likely cause. Not queued "
                                 "for approval; if diagnostics confirm it, report the findings and the agent will "
                                 "re-investigate."}
        s = {**step, "safety": verdict}
        reviewed.append(s)
        if verdict["decision"] == "requires_approval":
            approvable.append(s["step"])
        elif verdict["decision"] == "blocked":
            blocked.append(s["step"])
    safety = {"policy": "deterministic rules (app/services/safety.py)", "requires_approval": approvable,
              "blocked": blocked,
              "conditional": [s["step"] for s in reviewed if s["safety"]["decision"] == "conditional"],
              "informational": [s["step"] for s in reviewed if s["safety"]["decision"] == "informational"],
              "auto_execution": "disabled - the system never executes commands"}

    def persist(db, inv):
        inv.recommendations = reviewed
        inv.safety_review = safety
        update_stage(inv, "recommendation", "completed",
                     f"{len(reviewed)} step(s): {len(safety['informational'])} diagnostic, {len(approvable)} need approval, "
                     f"{len(blocked)} blocked")
        if not approvable:
            inv.status = "completed"
            inv.completed_at = utcnow()
            update_stage(inv, "approval", "skipped", "No state-changing actions proposed.")
            update_stage(inv, "verification", "skipped", "No remediation to verify; follow the diagnostic steps.")

    _with_investigation(state, persist)
    return {"recommendations": reviewed, "safety": safety, "route": "" if approvable else "no_remediation"}


def request_human_approval(state: AgentState) -> dict:
    label_map = _source_label_map(state)
    rc = state.get("root_cause") or {}
    created: list[str] = []
    db = SessionLocal()
    try:
        inv = db.get(Investigation, state["active_investigation_id"])
        inc = db.get(Incident, state["active_incident_id"])
        for step in state.get("recommendations") or []:
            if step.get("safety", {}).get("decision") != "requires_approval":
                continue
            evidence = [{"label": l, "doc_id": label_map[l]["doc_id"], "title": label_map[l]["title"],
                         "section": label_map[l].get("section"), "score": label_map[l]["score"],
                         "source_type": label_map[l]["source_type"]} for l in step.get("evidence", []) if l in label_map]
            apr = Approval(
                id=next_approval_id(db), investigation_id=inv.id, incident_id=inc.id, action_title=step["title"],
                action_description=step.get("details", ""), procedure_id=step.get("procedure_id"),
                risk_level=step["safety"]["risk_level"],
                reason=(step.get("rationale") or "") + (f" Likely root cause: {rc.get('hypotheses', [{}])[0].get('cause', '')}"
                                                        if rc.get("hypotheses") else ""),
                evidence=evidence, status="pending",
            )
            db.add(apr)
            db.flush()
            created.append(apr.id)
            audit(db, "ai-agent", "approval.request", "approval", apr.id, {"incident_id": inc.id, "risk": apr.risk_level})
        set_status(db, inc, "Awaiting Approval", "ai-agent", f"{len(created)} remediation action(s) awaiting approval")
        inv.status = "awaiting_approval"
        update_stage(inv, "approval", "waiting", f"{len(created)} action(s) pending in the Approval Center: {', '.join(created)}")
        db.commit()
    finally:
        db.close()
    return {"approval_ids": created, "route": "awaiting_approval"}


# ----------------------------------------------------------------- decision path
def simulate_remediation(state: AgentState) -> dict:
    decision = state.get("decision") or {}
    db = SessionLocal()
    try:
        apr = db.get(Approval, decision["approval_id"])
        result = simulate(db, apr)  # raises unless the approval is recorded as approved
        incident_event(db, apr.incident_id, "remediation",
                       f"Simulated execution of approved action {apr.id}: {apr.action_title}", "simulator",
                       {"approval_id": apr.id, "outcome": result["outcome"]})
        audit(db, "simulator", "remediation.simulate", "approval", apr.id, {"outcome": result["outcome"]})
        db.commit()
        return {"remediation": {"approval_id": apr.id, "action": apr.action_title, "decision": "approved",
                                "approver": apr.approver, "result": result},
                "active_investigation_id": apr.investigation_id, "active_incident_id": apr.incident_id}
    finally:
        db.close()


def process_rejection(state: AgentState) -> dict:
    decision = state.get("decision") or {}
    db = SessionLocal()
    try:
        apr = db.get(Approval, decision["approval_id"])
        apr.execution_status = "not_executed"
        incident_event(db, apr.incident_id, "remediation", f"Action {apr.id} rejected by {apr.approver}; not executed",
                       apr.approver or "unknown", {"approval_id": apr.id})
        db.commit()
        return {"remediation": {"approval_id": apr.id, "action": apr.action_title, "decision": "rejected",
                                "approver": apr.approver, "comment": apr.decision_comment},
                "active_investigation_id": apr.investigation_id, "active_incident_id": apr.incident_id}
    finally:
        db.close()


def verify_resolution(state: AgentState) -> dict:
    db = SessionLocal()
    try:
        apr = db.get(Approval, state["remediation"]["approval_id"])
        inv = db.get(Investigation, apr.investigation_id)
        inc = db.get(Incident, apr.incident_id)
        approvals = db.execute(select(Approval).where(Approval.investigation_id == inv.id)).scalars().all()
        pending = [a for a in approvals if a.status == "pending"]
        succeeded = [a for a in approvals if a.execution_status == "simulated_success"]
        rejected = [a for a in approvals if a.status == "rejected"]
        if pending:
            verification = {"status": "pending", "message": f"{len(pending)} action(s) still awaiting a decision.",
                            "pending": [a.id for a in pending]}
            update_stage(inv, "approval", "waiting",
                         f"{len(approvals) - len(pending)} decided, {len(pending)} pending ({', '.join(a.id for a in pending)})")
        elif succeeded:
            checks = [c for a in succeeded for c in a.execution_result.get("verification_checks", [])]
            verification = {"status": "resolved_simulated", "checks": checks,
                            "message": "All decisions recorded. Approved actions were simulated and their verification "
                                       "checks passed in simulation. Confirm on the real system before closing."}
            update_stage(inv, "approval", "completed",
                         f"{len(succeeded)} approved, {len(rejected)} rejected")
            update_stage(inv, "verification", "completed", "Simulated verification checks passed (simulation only)")
            rc = inv.root_cause or {}
            top = (rc.get("hypotheses") or [{}])[0]
            inc.root_cause = top.get("cause") or rc.get("summary")
            inc.root_cause_category = rc.get("category") or top.get("category")
            inc.resolution = "Simulated remediation (demo): " + "; ".join(
                f"{a.action_title} [{a.id}, approved by {a.approver}]" for a in succeeded)
            set_status(db, inc, "Resolved", "ai-agent", "approved remediation simulated successfully")
            inv.status = "completed"
            inv.completed_at = utcnow()
        else:
            verification = {"status": "not_resolved",
                            "message": "All proposed actions were rejected, so nothing was executed. The incident stays open "
                                       "for manual investigation."}
            update_stage(inv, "approval", "completed", f"All {len(rejected)} action(s) rejected")
            update_stage(inv, "verification", "skipped", "Nothing executed.")
            set_status(db, inc, "Investigating", "ai-agent", "all recommended actions rejected")
            inv.status = "rejected"
            inv.completed_at = utcnow()
        inv.verification = verification
        db.commit()
        return {"verification": verification, "route": "decision_processed"}
    finally:
        db.close()


# ------------------------------------------------------------------- Q&A branch
def answer_question(state: AgentState) -> dict:
    text = state.get("user_message", "")
    intent = state.get("intent")
    if intent == "chitchat":
        reply, upd = _llm_text(state, prompts.CHITCHAT_SYSTEM, (state.get("history") or [])[-4:] + [{"role": "user", "content": text}])
        if reply is None:
            reply = ("I'm the AI Incident Resolution Agent. Describe a production incident (application, error messages, "
                     "symptoms, when it started) and I'll investigate it against the runbooks and historical incidents.")
        return _merge(upd, {"answer": {"content": reply, "sources": [], "records": []}, "route": "answered"})

    # Incident records referenced explicitly (prevents invented answers about unknown incidents)
    records: list[str] = []
    ids = [i for i in extract_identifiers(text) if i.startswith("INC-")]
    db = SessionLocal()
    try:
        for iid in ids:
            inc = db.get(Incident, iid)
            if inc is None:
                records.append(f"Incident {iid}: NOT FOUND in the incident database.")
            else:
                records.append(f"Incident {inc.id} record: title={inc.title}; status={inc.status}; severity={inc.severity}; "
                               f"application={inc.application}; root cause={inc.root_cause or 'not determined yet'}; "
                               f"resolution={inc.resolution or 'none yet'}")
        if intent == "follow_up" and state.get("active_investigation_id"):
            inv = db.get(Investigation, state["active_investigation_id"])
            inc = db.get(Incident, inv.incident_id) if inv else None
            if inv and inc:
                approvals = db.execute(select(Approval).where(Approval.investigation_id == inv.id)).scalars().all()
                records.append(
                    f"Current investigation {inv.id} for {inc.id} ({inc.title}); incident status={inc.status}; "
                    f"likely root cause={inv.root_cause.get('summary', 'n/a')}; confidence={inv.confidence}; "
                    f"recommended steps={[r.get('title') for r in inv.recommendations]}; "
                    f"approvals={[(a.id, a.action_title, a.status, a.execution_status) for a in approvals]}")
    finally:
        db.close()

    query = text
    if intent == "follow_up" and state.get("entities"):
        ent = state["entities"]
        query = f"{text}\nContext: {ent.get('application') or ''} {' '.join(ent.get('error_codes') or [])}"
    res = get_retriever().search(query, top_k=5)
    sources = _hits_to_sources(res.hits)
    for i, s in enumerate(sources, start=1):
        s["label"] = f"S{i}"
    label_map = {s["label"]: s for s in sources}

    if not sources and not records:
        content = ("I could not find anything relevant to that in the knowledge base (no document scored above the "
                   f"relevance threshold of {res.threshold:.2f}), so I won't guess. If this is an incident, describe the "
                   "application, the exact error and when it started.")
        return {"answer": {"content": content, "sources": [], "records": []}, "retrieval_mode": res.mode,
                "retrieval_warnings": res.warnings, "route": "answered"}

    record_block = "<records>\n" + "\n".join(records) + "\n</records>\n" if records else ""
    messages = (state.get("history") or [])[-4:] + [{"role": "user", "content":
                f"{record_block}{_format_sources(sources) if sources else '<sources>none</sources>'}\n\nQuestion: {text}"}]
    reply, upd = _llm_text(state, prompts.ANSWER_SYSTEM, messages)
    if reply is None:
        parts = []
        if records:
            parts.append("**Incident records**\n" + "\n".join(f"- {r}" for r in records))
        if sources:
            parts.append("**Most relevant knowledge (extractive, not AI-generated):**\n" + "\n".join(
                f"- [{s['doc_id']}] {s['title']}{' > ' + s['section'] if s.get('section') else ''}: "
                f"{s['text'].split(chr(10), 1)[-1][:300]}" for s in sources[:3]))
        content, cited = "\n\n".join(parts), [s for s in sources[:3]]
        invalid = 0
    else:
        used = set(re.findall(r"\[(S\d+)", reply)) | {x.strip() for grp in re.findall(r"\[((?:S\d+\s*,\s*)+S\d+)\]", reply) for x in grp.split(",")}
        content, invalid = labels_to_doc_ids(reply, label_map)
        cited = [s for s in sources if s["label"] in used]
    return _merge(upd, {"answer": {"content": content, "sources": cited, "records": records, "invalid_citations_removed": invalid,
                                   "retrieved": len(sources)},
                        "retrieval_mode": res.mode, "retrieval_warnings": res.warnings, "route": "answered"})


def request_more_information(state: AgentState) -> dict:
    return {"route": "needs_info"}


# ---------------------------------------------------------------- final response
def generate_final_response(state: AgentState) -> dict:
    from app.agents.response import build_response

    return {"response": build_response(state)}
