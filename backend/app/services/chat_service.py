"""Chat orchestration: persists messages, runs the agent graph, streams progress events."""
from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from typing import Any

from sqlalchemy import select

from app.agents.graph import NODE_LABELS, get_runner
from app.agents.nodes import AgentConfigurationError
from app.database import SessionLocal
from app.models import Conversation, Incident, Investigation, Message, utcnow
from app.services.ids import new_conversation_id
from app.services.security import redact_sensitive

logger = logging.getLogger(__name__)
HISTORY_MESSAGES = 8


class ConversationNotFound(LookupError):
    pass


def _ensure_conversation(db, conversation_id: str | None, title_hint: str) -> Conversation:
    if conversation_id:
        conv = db.get(Conversation, conversation_id)
        if conv is None:
            raise ConversationNotFound(conversation_id)
        return conv
    conv = Conversation(id=new_conversation_id(), title=(title_hint[:60] + ("…" if len(title_hint) > 60 else "")) or "New conversation")
    db.add(conv)
    db.flush()
    return conv


def _history(db, conversation_id: str, before_id: int) -> list[dict[str, str]]:
    rows = db.execute(select(Message).where(Message.conversation_id == conversation_id, Message.id < before_id)
                      .order_by(Message.id.desc()).limit(HISTORY_MESSAGES)).scalars().all()
    return [{"role": m.role, "content": m.content} for m in reversed(rows)]


def message_dict(m: Message) -> dict[str, Any]:
    return {"id": m.id, "conversation_id": m.conversation_id, "role": m.role, "content": m.content, "meta": m.meta or {},
            "created_at": m.created_at.isoformat()}


def _save_assistant(conversation_id: str, content: str, meta: dict) -> Message:
    db = SessionLocal()
    try:
        msg = Message(conversation_id=conversation_id, role="assistant", content=content, meta=meta)
        db.add(msg)
        conv = db.get(Conversation, conversation_id)
        if conv is not None:
            conv.updated_at = utcnow()
            if meta.get("incident_id"):
                conv.incident_id = meta["incident_id"]
        db.commit()
        db.refresh(msg)
        return msg
    finally:
        db.close()


def _mark_investigation_failed(investigation_id: str | None, error: str) -> None:
    if not investigation_id:
        return
    db = SessionLocal()
    try:
        inv = db.get(Investigation, investigation_id)
        if inv is not None and inv.status == "running":
            inv.status = "failed"
            inv.error = error[:1000]
            stages = [dict(s) for s in inv.stages]
            for s in stages:
                if s["status"] == "running":
                    s["status"] = "failed"
                    s["detail"] = error[:300]
            inv.stages = stages
            db.commit()
    finally:
        db.close()


def run_turn_events(message: str, conversation_id: str | None = None, existing_incident_id: str | None = None,
                    auto: bool = False) -> Iterator[dict[str, Any]]:
    """Generator of events: conversation, user_message, progress (per node), assistant_message | error."""
    clean = redact_sensitive(message)
    db = SessionLocal()
    try:
        conv = _ensure_conversation(db, conversation_id, clean)
        user_msg = Message(conversation_id=conv.id, role="user", content=clean, meta={"auto": auto} if auto else {})
        db.add(user_msg)
        conv.updated_at = utcnow()
        db.commit()
        db.refresh(user_msg)
        history = _history(db, conv.id, user_msg.id)
        conv_id = conv.id
        yield {"event": "conversation", "data": {"conversation_id": conv_id, "title": conv.title}}
        yield {"event": "user_message", "data": message_dict(user_msg)}
    finally:
        db.close()

    runner = get_runner()
    inputs: dict[str, Any] = {"user_message": clean, "history": history}
    if existing_incident_id:
        inputs["existing_incident_id"] = existing_incident_id
    started = time.monotonic()
    last_state: dict[str, Any] = {}
    try:
        for node, update in runner.stream(conv_id, inputs):
            last_state.update(update)
            yield {"event": "progress", "data": {
                "node": node, "label": NODE_LABELS.get(node, node), "status": "completed",
                "elapsed": round(time.monotonic() - started, 1), "llm_mode": last_state.get("llm_mode"),
                "incident_id": last_state.get("active_incident_id"), "investigation_id": last_state.get("active_investigation_id"),
            }}
        state = runner.state(conv_id)
        response = state.get("response") or {"content": "No response was produced.", "meta": {}}
        meta = {**response.get("meta", {}), "duration_seconds": round(time.monotonic() - started, 1)}
        msg = _save_assistant(conv_id, response["content"], meta)
        yield {"event": "assistant_message", "data": message_dict(msg)}
    except AgentConfigurationError as exc:
        logger.error("agent configuration error: %s", exc)
        _mark_investigation_failed(last_state.get("active_investigation_id"), str(exc))
        msg = _save_assistant(conv_id, f"⚠️ {exc}\n\nStart Ollama (`ollama serve`) and make sure the model is pulled, "
                                       "or enable the extractive fallback in Settings.", {"type": "error"})
        yield {"event": "assistant_message", "data": message_dict(msg)}
    except Exception as exc:  # noqa: BLE001
        logger.exception("agent run failed")
        _mark_investigation_failed(last_state.get("active_investigation_id"), f"{type(exc).__name__}: {exc}")
        msg = _save_assistant(conv_id, f"⚠️ The investigation failed with an internal error ({type(exc).__name__}). "
                                       "The error was logged; please retry.", {"type": "error"})
        yield {"event": "assistant_message", "data": message_dict(msg)}


def run_turn(message: str, conversation_id: str | None = None, existing_incident_id: str | None = None,
             auto: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {"progress": []}
    for ev in run_turn_events(message, conversation_id, existing_incident_id, auto):
        if ev["event"] == "progress":
            result["progress"].append(ev["data"])
        else:
            result[ev["event"]] = ev["data"]
    return result


def investigation_prompt(inc: Incident) -> str:
    parts = [f"Investigate incident {inc.id}: {inc.title}.", inc.description]
    if inc.application:
        parts.append(f"Application: {inc.application}.")
    if inc.error_codes:
        parts.append("Error codes: " + ", ".join(inc.error_codes) + ".")
    if inc.symptoms:
        parts.append("Symptoms: " + "; ".join(inc.symptoms) + ".")
    return " ".join(parts)


def start_investigation(incident_id: str) -> dict[str, Any]:
    """Investigate an incident created outside chat; creates a conversation the user can continue."""
    db = SessionLocal()
    try:
        inc = db.get(Incident, incident_id)
        if inc is None:
            raise LookupError(incident_id)
        conv = Conversation(id=new_conversation_id(), title=f"{inc.id}: {inc.title}"[:200], incident_id=inc.id)
        db.add(conv)
        db.commit()
        prompt, conv_id = investigation_prompt(inc), conv.id
    finally:
        db.close()
    return run_turn(prompt, conv_id, existing_incident_id=incident_id, auto=True)


def resume_after_decision(conversation_id: str, approval_id: str, decision: str) -> Message:
    runner = get_runner()
    state = runner.run(conversation_id, {"decision": {"approval_id": approval_id, "decision": decision},
                                         "user_message": "", "history": []})
    response = state.get("response") or {"content": "Decision recorded.", "meta": {}}
    return _save_assistant(conversation_id, response["content"], {**response.get("meta", {}), "approval_id": approval_id})
