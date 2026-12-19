"""API integration tests."""
import pytest

from app.database import SessionLocal
from app.models import Approval, utcnow
from app.services.simulator import ApprovalRequiredError, simulate
from tests.conftest import ORACLE_REPORT


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["database"] is True


def test_seeded_incidents_listed_and_filterable(client):
    r = client.get("/api/incidents", params={"limit": 500})
    ids = {i["id"] for i in r.json()["items"]}
    assert {"INC-1001", "INC-1002", "INC-1003", "INC-1004", "INC-1005", "INC-0978"} <= ids
    crit = client.get("/api/incidents", params={"severity": "Critical"}).json()["items"]
    assert crit and all(i["severity"] == "Critical" for i in crit)
    found = client.get("/api/incidents", params={"q": "listener"}).json()["items"]
    assert any(i["id"] == "INC-0972" for i in found)


def test_create_update_assign_incident(client):
    r = client.post("/api/incidents", json={"title": "Checkout page errors", "description": "HTTP 500 on checkout for some users",
                                            "application": "Customer Portal", "severity": "High"})
    assert r.status_code == 201
    iid = r.json()["id"]
    r = client.put(f"/api/incidents/{iid}", json={"status": "Investigating", "assigned_team": "Application Support", "actor": "alice"})
    body = r.json()
    assert body["status"] == "Investigating" and body["assigned_team"] == "Application Support"
    types = [e["event_type"] for e in body["events"]]
    assert "assignment" in types and "status_change" in types


@pytest.mark.parametrize("payload", [
    {"title": "x", "description": "too short title"},
    {"title": "Valid title", "description": "short"},
    {"title": "Valid title", "description": "long enough description", "severity": "Urgent"},
])
def test_invalid_incident_input_rejected(client, payload):
    r = client.post("/api/incidents", json=payload)
    assert r.status_code == 422 and r.json()["errors"]


def test_missing_resources_return_404(client):
    assert client.get("/api/incidents/INC-9999").status_code == 404
    assert client.get("/api/chat/CONV-NOPE").status_code == 404
    assert client.post("/api/approvals/APR-9999/approve", json={"approver": "x y"}).status_code == 404
    assert client.post("/api/chat", json={"message": "hi", "conversation_id": "CONV-NOPE"}).status_code == 404


def test_chat_endpoint_and_history_retained(client, llm):
    r = client.post("/api/chat", json={"message": ORACLE_REPORT})
    assert r.status_code == 200
    body = r.json()
    conv = body["conversation_id"]
    assert body["incident_id"] and body["investigation_id"]
    client.post("/api/chat", json={"message": "What should I check first?", "conversation_id": conv})
    detail = client.get(f"/api/chat/{conv}").json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]
    assert any(c["id"] == conv for c in client.get("/api/chat/history").json())
    # incident created via chat is visible to the dashboard and incident list
    assert client.get(f"/api/incidents/{body['incident_id']}").json()["source"] == "chat"


def test_chat_stream_emits_progress(client, llm):
    with client.stream("POST", "/api/chat/stream", json={"message": ORACLE_REPORT}) as r:
        text = "".join(r.iter_text())
    assert "event: progress" in text and "event: assistant_message" in text
    assert '"node": "retrieve_knowledge"' in text


def test_clear_conversation(client, llm):
    conv = client.post("/api/chat", json={"message": "hello there"}).json()["conversation_id"]
    r = client.post(f"/api/chat/{conv}/clear")
    assert r.status_code == 200 and r.json()["messages"] == []


def test_blank_chat_message_rejected(client):
    assert client.post("/api/chat", json={"message": "   "}).status_code == 422


def test_approval_cannot_be_decided_twice(client, llm):
    meta = client.post("/api/chat", json={"message": ORACLE_REPORT}).json()["assistant_message"]["meta"]
    apr = meta["approvals"][0]["id"]
    assert client.post(f"/api/approvals/{apr}/approve", json={"approver": "bob.smith"}).status_code == 200
    assert client.post(f"/api/approvals/{apr}/reject", json={"approver": "bob.smith"}).status_code == 409
    pending = client.get("/api/approvals", params={"status": "pending"}).json()
    assert all(a["id"] != apr for a in pending)


def test_simulator_refuses_unapproved_actions(client, llm):
    meta = client.post("/api/chat", json={"message": ORACLE_REPORT}).json()["assistant_message"]["meta"]
    db = SessionLocal()
    try:
        apr = db.get(Approval, meta["approvals"][0]["id"])
        with pytest.raises(ApprovalRequiredError):
            simulate(db, apr)
        assert apr.execution_status == "not_executed"
    finally:
        db.close()


def test_start_investigation_for_existing_incident(client, llm):
    r = client.post("/api/investigations", json={"incident_id": "INC-1001"})
    assert r.status_code == 201
    inv = r.json()
    assert inv["incident_id"] == "INC-1001" and inv["conversation_id"]
    assert client.get(f"/api/investigations/{inv['id']}").json()["stages"][0]["status"] == "completed"
    assert client.post("/api/investigations", json={"incident_id": "bad"}).status_code == 422


def test_knowledge_list_detail_related_incidents(client):
    docs = client.get("/api/knowledge").json()
    assert any(d["id"] == "RB-001" for d in docs)
    d = client.get("/api/knowledge/RB-001").json()
    assert d["chunks"] and any(i["id"] == "INC-0978" for i in d["related_incident_records"])


def test_upload_validation_and_indexing(client):
    bad_ext = client.post("/api/knowledge/upload", files={"file": ("x.exe", b"MZ" * 50, "application/octet-stream")})
    assert bad_ext.status_code == 415
    binary = client.post("/api/knowledge/upload", files={"file": ("x.txt", b"abc\x00def" * 10, "text/plain")})
    assert binary.status_code == 422
    fake_pdf = client.post("/api/knowledge/upload", files={"file": ("x.pdf", b"not a pdf at all, really" * 3, "application/pdf")})
    assert fake_pdf.status_code == 422
    md = b"# Kafka Consumer Lag Runbook\n\n## Symptoms\nConsumer lag grows on topic payments.events.\n\n## Diagnosis Steps\n1. Check consumer group lag with kafka-consumer-groups.\n"
    r = client.post("/api/knowledge/upload", files={"file": ("kafka_lag.md", md, "text/markdown")},
                    data={"title": "Kafka Consumer Lag Runbook", "source_type": "runbook", "category": "messaging"})
    assert r.status_code == 201
    doc_id = r.json()[0]["id"]
    hits = client.post("/api/knowledge/search", json={"query": "kafka consumer lag growing"}).json()["hits"]
    assert hits and hits[0]["doc_id"] == doc_id
    assert client.delete(f"/api/knowledge/{doc_id}").status_code == 204
    assert client.delete("/api/knowledge/RB-001").status_code == 403


def test_uploaded_secrets_are_redacted_before_indexing(client):
    txt = b"Reconnect procedure for the ledger service.\nConnect with sqlplus ledger_app/S3cretPass!@ledgerdb:1521/LEDGER\npassword: hunter22\n"
    r = client.post("/api/knowledge/upload", files={"file": ("ledger.txt", txt, "text/plain")}, data={"source_type": "runbook"})
    assert r.status_code == 201
    detail = client.get(f"/api/knowledge/{r.json()[0]['id']}").json()
    stored = " ".join(c["text"] for c in detail["chunks"])
    assert "S3cretPass" not in stored and "hunter22" not in stored and "[REDACTED]" in stored


def test_dashboard_and_analytics_use_database(client):
    dash = client.get("/api/dashboard").json()
    assert dash["kpis"]["total_incidents"] >= 17
    assert sum(s["count"] for s in dash["by_severity"]) == dash["kpis"]["total_incidents"]
    filtered = client.get("/api/dashboard", params={"severity": "Critical"}).json()
    assert filtered["kpis"]["total_incidents"] == filtered["kpis"]["critical_incidents"]
    an = client.get("/api/analytics").json()
    assert an["volume_over_time"] and an["root_cause_distribution"]
    assert an["reopening_rate"] is not None and 0 <= an["reopening_rate"] <= 1


def test_settings_update_validation(client):
    r = client.put("/api/settings", json={"chunk_size": 300, "chunk_overlap": 400})
    assert r.status_code == 422
    r = client.put("/api/settings", json={"retrieval_top_k": 6})
    assert r.status_code == 200 and r.json()["runtime"]["retrieval_top_k"] == 6
    client.put("/api/settings", json={"retrieval_top_k": 5})


def test_audit_log_records_decisions(client):
    actions = {a["action"] for a in client.get("/api/audit").json()}
    assert "incident.create" in actions
