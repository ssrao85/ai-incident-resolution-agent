"""generate_final_response: turn the structured graph state into the chat message.

The wording here is a deterministic template; the substance (root cause, reasoning,
recommendations) is whatever the LLM produced in earlier nodes, after citation validation,
or the clearly labelled extractive fallback. Nothing in this module invents findings.
"""
from __future__ import annotations

from typing import Any

from app.database import SessionLocal
from app.models import Approval, Incident


def _src_line(s: dict) -> str:
    kind = s["source_type"].replace("_", " ")
    section = f" > {s['section']}" if s.get("section") and s["source_type"] != "historical_incident" else ""
    return f"- **{s['doc_id']}** {s['title']}{section} ({kind}, relevance {s['score']:.2f})"


def _dedupe_sources(sources: list[dict]) -> list[dict]:
    seen, out = set(), []
    for s in sources:
        if s["doc_id"] in seen:
            continue
        seen.add(s["doc_id"])
        out.append(s)
    return out


def _public_source(s: dict) -> dict:
    return {k: s.get(k) for k in ("label", "doc_id", "title", "source_type", "section", "score", "dense_score",
                                  "lexical_score", "chunk_id")} | {"excerpt": s.get("text", "")[:600]}


def build_response(state: dict[str, Any]) -> dict[str, Any]:
    route = state.get("route") or ""
    notes = list(state.get("notes") or [])
    warnings = list(state.get("retrieval_warnings") or [])
    meta: dict[str, Any] = {
        "route": route, "intent": state.get("intent"), "llm_mode": state.get("llm_mode", "ollama"),
        "retrieval_mode": state.get("retrieval_mode"), "notes": notes, "warnings": warnings,
        "incident_id": state.get("active_incident_id"), "investigation_id": state.get("active_investigation_id"),
    }
    lines: list[str] = []
    fallback_banner = state.get("llm_mode") == "extractive_fallback"

    # ---------------------------------------------------------------- answers
    if route == "answered":
        ans = state.get("answer") or {}
        lines.append(ans.get("content", ""))
        meta["type"] = "answer"
        meta["sources"] = [_public_source(s) for s in ans.get("sources", [])]
        if ans.get("invalid_citations_removed"):
            notes.append(f"{ans['invalid_citations_removed']} citation(s) to non-existent sources were removed.")
        return _finish(lines, meta, notes, warnings, fallback_banner)

    # ------------------------------------------------------- need more info
    if route == "needs_info":
        ent = state.get("entities") or {}
        meta["type"] = "clarification"
        meta["missing_info"] = state.get("missing_info") or []
        lines.append("I can investigate this, but I need a few more details first so I don't guess:")
        lines += [f"{i}. What is {m}?" if not m.startswith("when") else f"{i}. {m[0].upper() + m[1:]}?"
                  for i, m in enumerate(state.get("missing_info") or [], start=1)]
        known = [f"{k.replace('_', ' ')}: {v if isinstance(v, str) else ', '.join(v)}" for k, v in ent.items()
                 if v and k in ("application", "error_codes", "symptoms")]
        if known:
            lines.append("\nWhat I have so far: " + "; ".join(known))
        return _finish(lines, meta, notes, warnings, fallback_banner)

    # ------------------------------------------------------ decision results
    if route == "decision_processed":
        rem = state.get("remediation") or {}
        ver = state.get("verification") or {}
        meta["type"] = "remediation_update"
        meta["remediation"] = rem
        meta["verification"] = ver
        if rem.get("decision") == "approved":
            res = rem.get("result", {})
            lines.append(f"**Approval {rem['approval_id']} approved by {rem.get('approver')}**: {rem.get('action')}")
            lines.append(f"\n> {res.get('disclaimer', 'SIMULATION ONLY')}\n")
            lines.append("**Simulated steps** (from " + str(res.get("procedure_source")) + "):")
            lines += [f"{s['step']}. {s['action']} — *{s['result']}*" for s in res.get("steps", [])]
            if res.get("verification_checks"):
                lines.append("\n**Simulated verification checks:**")
                lines += [f"- {c['check']} — *{c['result']}*" for c in res["verification_checks"]]
        else:
            lines.append(f"**Approval {rem.get('approval_id')} rejected by {rem.get('approver')}**: {rem.get('action')}")
            if rem.get("comment"):
                lines.append(f"Reason given: {rem['comment']}")
            lines.append("The action was **not executed**.")
        lines.append(f"\n**Verification:** {ver.get('message', '')}")
        db = SessionLocal()
        try:
            inc = db.get(Incident, state.get("active_incident_id")) if state.get("active_incident_id") else None
            if inc:
                lines.append(f"\nIncident **{inc.id}** status is now **{inc.status}**.")
                meta["incident_status"] = inc.status
        finally:
            db.close()
        if ver.get("status") == "not_resolved":
            rc = state.get("root_cause") or {}
            others = (rc.get("hypotheses") or [])[1:]
            if others:
                lines.append("\nAlternative hypotheses still worth checking:")
                lines += [f"- {h['cause']} [{', '.join(h['evidence_doc_ids'])}]" for h in others]
            lines.append("Tell me what you observe after the diagnostic checks and I'll reassess.")
        return _finish(lines, meta, notes, warnings, fallback_banner)

    # ---------------------------------------------------- investigation report
    meta["type"] = "investigation"
    db = SessionLocal()
    try:
        inc = db.get(Incident, state.get("active_incident_id")) if state.get("active_incident_id") else None
        approvals = [db.get(Approval, a) for a in state.get("approval_ids") or []]
        incident_meta = None
        if inc:
            incident_meta = {"id": inc.id, "title": inc.title, "application": inc.application, "severity": inc.severity,
                             "status": inc.status, "category": inc.category, "error_codes": inc.error_codes,
                             "environment": inc.environment}
        meta["incident"] = incident_meta
        meta["approvals"] = [{"id": a.id, "action_title": a.action_title, "risk_level": a.risk_level, "status": a.status,
                              "procedure_id": a.procedure_id} for a in approvals if a]
    finally:
        db.close()

    cls = state.get("classification") or {}
    ent = state.get("entities") or {}
    if inc:
        lines.append("I investigated this incident. Here is what I found.\n")
        lines.append(f"**Incident ID:** {inc.id}  ")
        lines.append(f"**Application:** {inc.application}  ")
        if ent.get("error_codes"):
            lines.append(f"**Error:** {', '.join(ent['error_codes'])}  ")
        lines.append(f"**Category:** {cls.get('category', inc.category)}  ")
        lines.append(f"**Severity:** {inc.severity} (provisional) — {cls.get('severity_rationale', '')}  ")
        lines.append(f"**Status:** {inc.status}")

    knowledge = state.get("knowledge") or []
    historical = state.get("historical") or []
    meta["sources"] = [_public_source(s) for s in knowledge + historical]

    if route == "no_knowledge":
        lines.append("\n### No relevant knowledge found")
        lines.append("No runbook, procedure or historical incident scored above the relevance threshold for this report. "
                     "I will not guess a root cause without supporting evidence.")
        lines.append("\nTo continue, please share: the exact error text, recent changes, and what monitoring shows. "
                     "The incident has been recorded so the team can pick it up.")
        return _finish(lines, meta, notes, warnings, fallback_banner)

    rc = state.get("root_cause") or {}
    conf = state.get("confidence") or {}
    meta["root_cause"] = rc
    meta["confidence"] = conf
    lines.append("\n### Likely root cause")
    lines.append(rc.get("summary") or "Not determined.")
    if conf:
        lines.append(f"\n**Confidence:** {conf.get('level')} ({conf.get('score', 0):.0%}) — {conf.get('explanation', '')}")
    hyps = rc.get("hypotheses") or []
    if hyps:
        lines.append("\n**Hypotheses (most likely first):**")
        for i, h in enumerate(hyps, start=1):
            lines.append(f"{i}. *{h['category']}* ({h['likelihood']}): {h['cause']} [{', '.join(h['evidence_doc_ids'])}]")
    if rc.get("invalid_citations_removed"):
        notes.append(f"{rc['invalid_citations_removed']} unsupported citation(s) or hypothesis(es) from the model were removed.")

    lines.append("\n### Relevant knowledge")
    lines += [_src_line(s) for s in _dedupe_sources(knowledge)] or ["- No runbooks above the relevance threshold."]
    if historical:
        lines.append("\n**Similar historical incidents:**")
        lines += [_src_line(s) for s in historical]

    recs = state.get("recommendations") or []
    meta["recommendations"] = recs
    if recs:
        lines.append("\n### Recommended actions")
        for r in recs:
            tag = "🔍 diagnostic" if r["type"] == "diagnostic" else "🛠 remediation"
            src = ", ".join(r.get("evidence_doc_ids") or []) or "no knowledge-base source (general practice)"
            lines.append(f"{r['step']}. **{r['title']}** ({tag})  ")
            if r.get("details"):
                lines.append(f"   {r['details']}  ")
            if r.get("command"):
                lines.append(f"   Command (read-only, run by an engineer): `{r['command']}`  ")
            lines.append(f"   *Why:* {r.get('rationale') or 'n/a'}  ")
            lines.append(f"   *Source:* {src}" + (f" · procedure {r['procedure_id']}" if r.get("procedure_id") else ""))
            if r.get("safety", {}).get("decision") == "blocked":
                lines.append("   ⛔ Blocked by safety policy: " + r["safety"]["reason"])
            elif r.get("safety", {}).get("decision") == "conditional":
                lines.append("   ⏸ Conditional: " + r["safety"]["reason"])

    if route == "low_confidence":
        lines.append("\n### Why no remediation yet")
        from app.config import cfg
        lines.append(f"Confidence ({conf.get('score', 0):.0%}) is below the {float(cfg('min_confidence_for_remediation')):.0%} "
                     "threshold required before proposing changes, so I am only recommending diagnostic steps. "
                     "Share the results and I will reassess.")
    if rc.get("information_needed"):
        lines.append("\n### Information that would confirm the root cause")
        lines += [f"- {x}" for x in rc["information_needed"]]

    if meta["approvals"]:
        lines.append("\n### Human approval required")
        lines.append("I will not execute anything. These state-changing actions were sent to the Approval Center "
                     "(approved actions run as a **simulation** only):")
        lines += [f"- **{a['id']}** · {a['action_title']} · risk {a['risk_level']}" for a in meta["approvals"]]
    elif route == "no_remediation":
        lines.append("\nNo state-changing actions were proposed, so no approval is needed. Follow the diagnostic steps above.")

    return _finish(lines, meta, notes, warnings, fallback_banner)


def _finish(lines: list[str], meta: dict, notes: list[str], warnings: list[str], fallback: bool) -> dict[str, Any]:
    meta["notes"] = notes
    meta["warnings"] = warnings
    if fallback:
        lines.insert(0, "> ⚠️ **AI model unavailable — extractive mode.** The content below is copied from the most "
                        "relevant knowledge-base documents; it is not AI-generated analysis.\n")
    return {"content": "\n".join(l for l in lines if l is not None).strip(), "meta": meta}
