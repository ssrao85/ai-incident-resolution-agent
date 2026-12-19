"""Unit tests: security helpers, chunking, BM25, confidence, safety policy, JSON parsing, entity regexes."""
import pytest

from app.agents.nodes import labels_to_doc_ids, regex_error_codes, rule_category, rule_severity
from app.rag.chunker import chunk_document
from app.rag.lexical import BM25Index, tokenize
from app.rag.loader import LoadedDocument, clean_text, parse_front_matter
from app.services.confidence import compute_confidence, level_for
from app.services.llm import LLMOutputError, extract_json
from app.services.safety import assess_step
from app.services.security import redact_sensitive, sanitize_filename


def test_redacts_passwords_and_connect_strings():
    text = "password=Secr3t! and connect scott/tiger@paydb:1521/PAYDB token: abcdefghijklmnop"
    out = redact_sensitive(text)
    assert "Secr3t" not in out and "tiger" not in out and "abcdefghijklmnop" not in out
    assert "[REDACTED]" in out


def test_sanitize_filename_strips_paths():
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("my runbook (v2).md") == "my_runbook_v2_.md"


def test_front_matter_and_cleaning():
    meta, body = parse_front_matter("---\ndoc_id: RB-9\ntitle: X\n---\n# X\n\n> SYNTHETIC DEMONSTRATION DATA. x\n\n\n\nBody")
    assert meta["doc_id"] == "RB-9"
    assert "SYNTHETIC" not in clean_text(body)
    assert "\n\n\n" not in clean_text(body)


def _doc(text, source_type="runbook"):
    return LoadedDocument(doc_id="T-1", title="Test Runbook", text=text, source_type=source_type, file_path="x", filename="x")


def test_chunker_splits_on_headings_and_prefixes_breadcrumb():
    text = "# Test Runbook\n\n## Symptoms\n- slow\n\n## Diagnosis Steps\n1. Check A\n2. Check B\n"
    chunks = chunk_document(_doc(text), 1000, 100)
    sections = [c.metadata["section"] for c in chunks]
    assert sections == ["Symptoms", "Diagnosis Steps"]
    assert chunks[1].text.startswith("Test Runbook > Diagnosis Steps")


def test_chunker_respects_size_and_overlap():
    para = ("Step text sentence number. " * 30).strip()
    text = "# T\n\n## Long\n" + "\n\n".join([para] * 6)
    chunks = chunk_document(_doc(text), 400, 80)
    assert len(chunks) > 3
    assert all(len(c.text.split("\n", 1)[1]) <= 400 for c in chunks)


def test_historical_incident_is_single_chunk():
    chunks = chunk_document(_doc("# INC\n\n## Symptoms\nx\n\n## Root Cause\ny", "historical_incident"), 1000, 100)
    assert len(chunks) == 1


def test_chunker_rejects_bad_overlap():
    with pytest.raises(ValueError):
        chunk_document(_doc("# T\n\nx"), 100, 100)


def test_tokenizer_keeps_error_codes():
    toks = tokenize("Users see ORA-12170 errors")
    assert "ora-12170" in toks and "12170" in toks


def test_bm25_normalized_scores_bounded_and_ranked():
    idx = BM25Index({"a": "ORA-12170 connect timeout listener", "b": "disk space archive logs"})
    s = idx.scores("ORA-12170 timeout")
    assert set(s) == {"a"} and 0 < s["a"] <= 1
    assert idx.scores("sourdough bread recipe") == {}


def test_confidence_rewards_evidence_and_penalises_invented_citations():
    src = [{"doc_id": "RB-001", "source_type": "runbook", "score": 0.8, "text": "ORA-12170"},
           {"doc_id": "INC-0978", "source_type": "historical_incident", "score": 0.75, "text": "ORA-12170"}]
    ent = {"error_codes": ["ORA-12170"], "application": "Payment Processing", "symptoms": ["timeouts"]}
    good = compute_confidence(src, src, ent)
    bad = compute_confidence(src, src, ent, invalid_citations=2)
    none = compute_confidence([], src, {}, no_hypothesis=True)
    assert good["score"] > bad["score"] > none["score"]
    assert good["level"] in ("High", "Medium") and none["score"] <= 0.35
    assert level_for(0.71) == "High" and level_for(0.5) == "Medium" and level_for(0.2) == "Low"


@pytest.mark.parametrize("step,decision", [
    ({"title": "Check listener status", "type": "diagnostic", "details": "verify firewall too"}, "informational"),
    ({"title": "Restart the listener", "type": "diagnostic", "command": "lsnrctl start"}, "requires_approval"),
    ({"title": "Perform rolling restart", "type": "remediation"}, "requires_approval"),
    ({"title": "Monitor database host CPU usage", "type": "remediation"}, "informational"),
    ({"title": "Monitor and restart if needed", "type": "remediation", "command": "systemctl restart app"}, "requires_approval"),
    ({"title": "Drop table SESSIONS", "type": "remediation"}, "blocked"),
    ({"title": "Clean up", "type": "remediation", "command": "rm -rf /u02/arch"}, "blocked"),
])
def test_safety_policy(step, decision):
    assert assess_step(step)["decision"] == decision


def test_safety_firewall_is_high_risk():
    assert assess_step({"title": "Restore firewall rule", "type": "remediation"})["risk_level"] == "High"


def test_extract_json_tolerates_prose_and_fences():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Sure! Here it is: {"a": {"b": 2}} thanks') == {"a": {"b": 2}}
    with pytest.raises(LLMOutputError):
        extract_json("no json here")


def test_error_code_and_rule_helpers():
    codes = regex_error_codes("ORA-12170 and HTTP 504 plus java.lang OutOfMemoryError and ETIMEDOUT")
    assert {"ORA-12170", "HTTP-504", "OutOfMemoryError", "ETIMEDOUT"} <= set(codes)
    assert rule_category("ORA-12170 on database") == "Database"
    assert rule_severity("complete outage for all users")[0] == "Critical"


def test_label_replacement_drops_unknown_labels():
    out, invalid = labels_to_doc_ids("See [S1] and [S9] and [S1, S2]", {"S1": {"doc_id": "RB-001"}, "S2": {"doc_id": "INC-0978"}})
    assert out == "See [RB-001] and  and [RB-001, INC-0978]"
    assert invalid == 1


def test_remediation_linked_to_lower_hypothesis_is_reassigned():
    from app.agents.nodes import _reassign_remediation_hypotheses
    state = {
        "root_cause": {"hypotheses": [
            {"category": "Network / Firewall", "evidence_doc_ids": ["RB-001", "INC-0978"]},
            {"category": "Database Capacity", "evidence_doc_ids": ["RB-001", "RES-001"]},
        ]},
        "knowledge": [{"doc_id": "RES-003", "retrieved_for": "top hypothesis"}, {"doc_id": "RES-001"}],
    }
    steps = [
        {"type": "remediation", "procedure_id": "RES-001", "hypothesis": 1, "title": "Restart the Oracle listener"},
        {"type": "remediation", "procedure_id": "RES-003", "hypothesis": 1, "title": "Restore firewall rule"},
        {"type": "diagnostic", "procedure_id": None, "hypothesis": 1, "title": "Check listener"},
    ]
    _reassign_remediation_hypotheses(steps, state)
    assert [s["hypothesis"] for s in steps] == [2, 1, 1]
    verdict = assess_step(steps[0])
    assert verdict["decision"] == "requires_approval"  # safety_review then downgrades H2 fixes to conditional
