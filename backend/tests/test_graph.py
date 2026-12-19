"""LangGraph workflow tests: routing, grounding checks, persistence and failure handling."""
from app.agents.graph import build_graph
from app.config import set_overrides
from app.database import SessionLocal
from app.models import Approval, Incident, Investigation
from app.services.chat_service import run_turn
from tests.conftest import ORACLE_REPORT


def _meta(result):
    return result["assistant_message"]["meta"]


def test_graph_compiles_with_expected_nodes():
    g = build_graph().get_graph()
    names = set(g.nodes)
    for n in ["classify_incident", "extract_incident_entities", "retrieve_knowledge", "retrieve_historical_incidents",
              "analyze_root_cause", "generate_resolution", "safety_review", "request_human_approval",
              "simulate_remediation", "verify_resolution", "generate_final_response"]:
        assert n in names


def test_oracle_timeout_full_investigation(client, llm):
    result = run_turn(ORACLE_REPORT)
    meta = _meta(result)
    assert meta["type"] == "investigation"
    nodes = [p["node"] for p in result["progress"]]
    assert nodes[:6] == ["classify_incident", "extract_incident_entities", "register_incident", "retrieve_knowledge",
                         "retrieve_historical_incidents", "analyze_root_cause"]
    assert "request_human_approval" in nodes and nodes[-1] == "generate_final_response"
    # incident created with extracted entities
    inc = meta["incident"]
    assert inc["application"] == "Payment Processing" and "ORA-12170" in inc["error_codes"]
    assert inc["status"] == "Awaiting Approval"
    # grounded: root cause cites retrieved documents only
    source_ids = {s["doc_id"] for s in meta["sources"]}
    assert "RB-001" in source_ids
    for h in meta["root_cause"]["hypotheses"]:
        assert set(h["evidence_doc_ids"]) <= source_ids
    # confidence is computed, with an explanation
    assert 0 < meta["confidence"]["score"] <= 1 and meta["confidence"]["components"]
    # safety: invented command removed, destructive step blocked, remediation needs approval
    recs = {r["title"]: r for r in meta["recommendations"]}
    assert recs["Check database listener status"]["command"] == "lsnrctl status"
    assert recs["Verify network connectivity"]["command"] is None  # "rm -rf /" is not quoted in any source
    assert recs["Drop table SESSIONS to clear state"]["safety"]["decision"] == "blocked"
    assert len(meta["approvals"]) == 1 and meta["approvals"][0]["procedure_id"].startswith("RES-")
    conditional = [r for r in meta["recommendations"] if r["safety"]["decision"] == "conditional"]
    assert [r["title"] for r in conditional] == ["Increase database host CPU capacity"]
    assert "Conditional" in result["assistant_message"]["content"]
    assert "[S42]" not in result["assistant_message"]["content"]  # invalid label from summary dropped


def test_investigation_stages_persisted(client, llm):
    meta = _meta(run_turn(ORACLE_REPORT))
    db = SessionLocal()
    try:
        inv = db.get(Investigation, meta["investigation_id"])
        stages = {s["key"]: s["status"] for s in inv.stages}
        assert stages["classification"] == "completed" and stages["retrieval"] == "completed"
        assert stages["root_cause"] == "completed" and stages["approval"] == "waiting"
        assert inv.retrieved_docs and inv.confidence is not None
    finally:
        db.close()


def test_hallucinated_citations_are_removed_and_penalised(client, llm):
    llm.hallucinate = True
    meta = _meta(run_turn(ORACLE_REPORT))
    assert all(h["cause"] != "Invented cause" for h in meta["root_cause"]["hypotheses"])
    assert meta["root_cause"]["invalid_citations_removed"] >= 1
    assert meta["confidence"]["penalty"] > 0
    assert "ORA-99999" not in meta["incident"]["error_codes"]  # code not present in the report is rejected


def test_vague_report_asks_for_more_information_then_continues(client, llm):
    first = run_turn("Something is failing and users are unhappy")
    assert _meta(first)["type"] == "clarification"
    conv = first["conversation"]["conversation_id"]
    second = run_turn("It is the payment application, users get ORA-12170 timeouts since this morning", conv)
    assert _meta(second)["type"] == "investigation"
    assert _meta(second)["incident"]["application"] == "Payment Processing"


def test_no_relevant_knowledge_route(client, llm):
    result = run_turn("Our quantum flux capacitor telemetry emits zxqv-7781 failures on the warp core, unable to engage")
    meta = _meta(result)
    assert meta["route"] in ("no_knowledge", "low_confidence")
    assert not meta.get("approvals")


def test_low_confidence_gives_diagnostics_only(client, llm):
    llm.insufficient = True
    meta = _meta(run_turn(ORACLE_REPORT))
    assert meta["route"] == "low_confidence"
    assert all(r["type"] == "diagnostic" for r in meta["recommendations"])
    assert not meta.get("approvals")


def test_follow_up_uses_persisted_conversation_state(client, llm):
    first = run_turn(ORACLE_REPORT)
    conv = first["conversation"]["conversation_id"]
    follow = run_turn("What should I check first?", conv)
    meta = _meta(follow)
    assert meta["type"] == "answer" and meta["intent"] == "follow_up"
    assert meta["incident_id"] == _meta(first)["incident_id"]
    assert "[S77]" not in follow["assistant_message"]["content"]  # invalid citation stripped


def test_unknown_incident_question_is_not_fabricated(client, llm):
    meta_content = run_turn("What was the root cause of incident INC-0999?")["assistant_message"]["content"]
    assert "does not exist" in meta_content


def test_ollama_unavailable_uses_labelled_extractive_fallback(client, llm):
    llm.mode = "down"
    result = run_turn(ORACLE_REPORT)
    meta = _meta(result)
    assert meta["llm_mode"] == "extractive_fallback"
    assert "extractive mode" in result["assistant_message"]["content"]
    assert meta["root_cause"]["hypotheses"] and meta["root_cause"]["method"] == "extractive"
    assert meta["recommendations"]


def test_llm_timeout_uses_fallback(client, llm):
    llm.mode = "timeout"
    meta = _meta(run_turn(ORACLE_REPORT))
    assert meta["llm_mode"] == "extractive_fallback"
    assert any("timed out" in n for n in meta["notes"])


def test_fallback_disabled_reports_error_and_marks_investigation_failed(client, llm):
    llm.mode = "down"
    set_overrides({"allow_extractive_fallback": False})
    result = run_turn(ORACLE_REPORT)
    assert result["assistant_message"]["meta"]["type"] == "error"
    assert "unavailable" in result["assistant_message"]["content"]


def test_rejection_does_not_execute_and_approval_simulates(client, llm):
    meta = _meta(run_turn(ORACLE_REPORT))
    apr_id = meta["approvals"][0]["id"]
    r = client.post(f"/api/approvals/{apr_id}/reject", json={"approver": "ops.lead", "comment": "not now"})
    assert r.status_code == 200
    body = r.json()
    assert body["approval"]["status"] == "rejected" and body["approval"]["execution_status"] == "not_executed"
    assert body["incident"]["status"] == "Investigating"
    assert "not executed" in body["assistant_message"]["content"]

    meta2 = _meta(run_turn(ORACLE_REPORT))
    apr2 = meta2["approvals"][0]["id"]
    r = client.post(f"/api/approvals/{apr2}/approve", json={"approver": "ops.lead"})
    body = r.json()
    assert body["approval"]["execution_status"] == "simulated_success"
    assert body["approval"]["execution_result"]["mode"] == "SIMULATION"
    assert body["incident"]["status"] == "Resolved"
    db = SessionLocal()
    try:
        inc = db.get(Incident, body["incident"]["id"])
        assert inc.root_cause and inc.resolution.startswith("Simulated remediation")
        assert db.get(Approval, apr2).approver == "ops.lead"
    finally:
        db.close()


def test_new_findings_reinvestigate_same_incident(client, llm):
    first = run_turn(ORACLE_REPORT)
    conv = first["conversation"]["conversation_id"]
    inc_id = _meta(first)["incident_id"]
    second = run_turn("Findings: the listener is running but tnsping from the new subnet hangs; firewall change last night", conv)
    meta = _meta(second)
    assert meta["type"] == "investigation"
    assert meta["incident_id"] == inc_id                      # same incident, no duplicate
    assert meta["investigation_id"] != _meta(first)["investigation_id"]  # new investigation
    db = SessionLocal()
    try:
        assert "Engineer findings" in db.get(Incident, inc_id).description
        first_apr = db.get(Approval, _meta(first)["approvals"][0]["id"])
        assert first_apr.status == "superseded" and first_apr.execution_status == "not_executed"
    finally:
        db.close()
