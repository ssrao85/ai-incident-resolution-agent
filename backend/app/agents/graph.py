"""LangGraph workflow definition.

                              ┌──────────── decision (approve) ──► simulate_remediation ─┐
 START ─► route_entry ────────┼──────────── decision (reject) ───► process_rejection ────┼─► verify_resolution ─► generate_final_response ─► END
                              └─► classify_incident
                                    ├─ question / follow-up / chitchat ─► answer_question ─► generate_final_response
                                    └─ new incident / provide info ─► extract_incident_entities
                                          ├─ missing info ─► request_more_information ─► generate_final_response
                                          └─► register_incident ─► retrieve_knowledge ─► retrieve_historical_incidents
                                                ├─ nothing relevant ─► generate_final_response
                                                └─► analyze_root_cause
                                                      ├─ low confidence ─► generate_diagnostic_plan ─► generate_final_response
                                                      └─► generate_resolution ─► safety_review
                                                            ├─ no state-changing steps ─► generate_final_response
                                                            └─► request_human_approval ─► generate_final_response

The human approval happens asynchronously in the Approval Center. Each decision re-enters the
same conversation thread with ``decision`` set, which routes straight to the remediation branch.
State is checkpointed per conversation (thread_id) in SQLite.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Callable, Iterator
from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agents import nodes
from app.agents.state import PER_TURN_RESET, AgentState
from app.config import get_settings

logger = logging.getLogger(__name__)

NODE_LABELS = {
    "classify_incident": "Classifying the request",
    "extract_incident_entities": "Extracting application, errors and symptoms",
    "request_more_information": "Identifying missing information",
    "register_incident": "Registering the incident",
    "retrieve_knowledge": "Searching runbooks and procedures",
    "retrieve_historical_incidents": "Searching historical incidents",
    "analyze_root_cause": "Analyzing likely root cause",
    "generate_resolution": "Generating resolution steps",
    "generate_diagnostic_plan": "Generating diagnostic plan",
    "safety_review": "Running safety review",
    "request_human_approval": "Requesting human approval",
    "simulate_remediation": "Simulating approved remediation",
    "process_rejection": "Recording rejection",
    "verify_resolution": "Verifying resolution",
    "answer_question": "Answering from the knowledge base",
    "generate_final_response": "Writing the response",
}


# ------------------------------------------------------------------ routers
def route_entry(state: AgentState) -> str:
    decision = state.get("decision")
    if decision:
        return "simulate_remediation" if decision.get("decision") == "approved" else "process_rejection"
    return "classify_incident"


def route_intent(state: AgentState) -> str:
    return "extract_incident_entities" if state.get("intent") in ("new_incident", "provide_info") else "answer_question"


def route_after_extraction(state: AgentState) -> str:
    return "request_more_information" if state.get("route") == "needs_info" else "register_incident"


def route_after_retrieval(state: AgentState) -> str:
    return "generate_final_response" if state.get("route") == "no_knowledge" else "analyze_root_cause"


def route_after_rca(state: AgentState) -> str:
    return "generate_diagnostic_plan" if state.get("route") == "low_confidence" else "generate_resolution"


def route_after_safety(state: AgentState) -> str:
    return "request_human_approval" if state.get("safety", {}).get("requires_approval") else "generate_final_response"


def build_graph(checkpointer=None):
    g = StateGraph(AgentState)
    for name in NODE_LABELS:
        g.add_node(name, getattr(nodes, name))

    g.add_conditional_edges(START, route_entry, ["simulate_remediation", "process_rejection", "classify_incident"])
    g.add_conditional_edges("classify_incident", route_intent, ["extract_incident_entities", "answer_question"])
    g.add_conditional_edges("extract_incident_entities", route_after_extraction,
                            ["request_more_information", "register_incident"])
    g.add_edge("request_more_information", "generate_final_response")
    g.add_edge("register_incident", "retrieve_knowledge")
    g.add_edge("retrieve_knowledge", "retrieve_historical_incidents")
    g.add_conditional_edges("retrieve_historical_incidents", route_after_retrieval,
                            ["generate_final_response", "analyze_root_cause"])
    g.add_conditional_edges("analyze_root_cause", route_after_rca, ["generate_diagnostic_plan", "generate_resolution"])
    g.add_edge("generate_diagnostic_plan", "generate_final_response")
    g.add_edge("generate_resolution", "safety_review")
    g.add_conditional_edges("safety_review", route_after_safety, ["request_human_approval", "generate_final_response"])
    g.add_edge("request_human_approval", "generate_final_response")
    g.add_edge("simulate_remediation", "verify_resolution")
    g.add_edge("process_rejection", "verify_resolution")
    g.add_edge("verify_resolution", "generate_final_response")
    g.add_edge("answer_question", "generate_final_response")
    g.add_edge("generate_final_response", END)
    return g.compile(checkpointer=checkpointer)


# ------------------------------------------------------------------ runtime
class AgentRunner:
    """Owns the compiled graph and its SQLite checkpointer; serialises runs per conversation."""

    def __init__(self, checkpoint_path: str | None = None, memory: bool = False) -> None:
        if memory:
            from langgraph.checkpoint.memory import InMemorySaver

            self.checkpointer = InMemorySaver()
        else:
            from langgraph.checkpoint.sqlite import SqliteSaver

            path = checkpoint_path or str(get_settings().checkpoint_db)
            self._conn = sqlite3.connect(path, check_same_thread=False)
            self.checkpointer = SqliteSaver(self._conn)
        self.graph = build_graph(self.checkpointer)
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _lock(self, thread_id: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(thread_id, threading.Lock())

    def stream(self, thread_id: str, inputs: dict[str, Any]) -> Iterator[tuple[str, dict]]:
        """Run one turn, yielding (node_name, update) after each node completes."""
        config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 40}
        payload = {**PER_TURN_RESET, **inputs, "conversation_id": thread_id}
        with self._lock(thread_id):
            for chunk in self.graph.stream(payload, config=config, stream_mode="updates"):
                for node, update in chunk.items():
                    yield node, update or {}

    def run(self, thread_id: str, inputs: dict[str, Any], on_progress: Callable[[str, dict], None] | None = None) -> dict:
        for node, update in self.stream(thread_id, inputs):
            if on_progress:
                on_progress(node, update)
        return self.state(thread_id)

    def state(self, thread_id: str) -> dict:
        snap = self.graph.get_state({"configurable": {"thread_id": thread_id}})
        return dict(snap.values) if snap else {}

    def reset_thread(self, thread_id: str) -> None:
        try:
            self.checkpointer.delete_thread(thread_id)
        except Exception:  # noqa: BLE001
            logger.warning("could not delete checkpoint thread %s", thread_id)


_runner: AgentRunner | None = None


def get_runner() -> AgentRunner:
    global _runner
    if _runner is None:
        _runner = AgentRunner()
    return _runner


def set_runner(runner: AgentRunner | None) -> None:
    global _runner
    _runner = runner
