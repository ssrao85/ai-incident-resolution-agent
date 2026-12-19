"""LangGraph state for the incident agent.

One graph thread exists per chat conversation (thread_id = conversation id). The state is
checkpointed in SQLite by langgraph-checkpoint-sqlite, so a conversation can be resumed
later with its active incident, extracted entities and pending clarification intact.
Fields marked "per turn" are reset at the start of each invocation.
"""
from __future__ import annotations

from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    # ---- persisted across turns
    conversation_id: str
    active_incident_id: str | None
    active_investigation_id: str | None
    awaiting_info: bool              # last turn asked the user for missing details
    pending_description: str         # incident text accumulated while awaiting info
    entities: dict[str, Any]

    # ---- per turn: input
    user_message: str
    history: list[dict[str, str]]    # recent messages for context (from SQLite)
    existing_incident_id: str | None # set when investigating an existing incident (manual or re-investigation)
    findings_base: str               # incident text that new engineer findings are appended to
    decision: dict[str, Any] | None  # set when resuming after an approval decision

    # ---- per turn: results
    intent: str
    classification: dict[str, Any]
    missing_info: list[str]
    knowledge: list[dict[str, Any]]
    historical: list[dict[str, Any]]
    retrieval_mode: str
    retrieval_warnings: list[str]
    root_cause: dict[str, Any]
    confidence: dict[str, Any]
    recommendations: list[dict[str, Any]]
    safety: dict[str, Any]
    approval_ids: list[str]
    remediation: dict[str, Any]
    verification: dict[str, Any]
    answer: dict[str, Any]
    route: str
    llm_mode: str                    # "ollama" | "extractive_fallback"
    notes: list[str]
    response: dict[str, Any]


PER_TURN_RESET: dict[str, Any] = {
    "existing_incident_id": None,
    "findings_base": "",
    "decision": None,
    "intent": "",
    "classification": {},
    "missing_info": [],
    "knowledge": [],
    "historical": [],
    "retrieval_mode": "",
    "retrieval_warnings": [],
    "root_cause": {},
    "confidence": {},
    "recommendations": [],
    "safety": {},
    "approval_ids": [],
    "remediation": {},
    "verification": {},
    "answer": {},
    "route": "",
    "llm_mode": "ollama",
    "notes": [],
    "response": {},
}
