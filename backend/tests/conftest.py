"""Test fixtures.

Tests never need Ollama: a deterministic FakeLLM and a hashing FakeEmbedder are injected.
They exercise the real LangGraph workflow, ChromaDB, SQLite and FastAPI layers. Each test
session uses a throw-away data directory.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import shutil
import tempfile
from pathlib import Path

import pytest

TMP = Path(tempfile.mkdtemp(prefix="incident-agent-tests-"))
os.environ["DATA_DIR"] = str(TMP)
os.environ["SEED_ON_STARTUP"] = "true"
os.environ["INGEST_ON_STARTUP"] = "true"

from app.config import clear_overrides, set_overrides  # noqa: E402
from app.services.llm import LLMTimeoutError, LLMUnavailableError, set_llm_client  # noqa: E402


class FakeEmbedder:
    """Bag-of-words feature hashing; similar texts get similar vectors."""

    model = "fake-embed"

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    def check(self):
        return (False, "fake embedder disabled") if self.fail else (True, "ok")

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * 256
        for tok in re.findall(r"[a-z0-9]+", text.lower()):
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
            v[h % 256] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed_documents(self, texts, batch_size=32):
        from app.rag.embeddings import EmbeddingUnavailableError

        if self.fail:
            raise EmbeddingUnavailableError("fake embedder disabled")
        return [self._vec(t) for t in texts]

    def embed_query(self, text):
        from app.rag.embeddings import EmbeddingUnavailableError

        if self.fail:
            raise EmbeddingUnavailableError("fake embedder disabled")
        return self._vec(text)


class FakeLLM:
    """Deterministic stand-in for llama3.1. Answers depend on which prompt it receives and
    only cite source labels that are present in the prompt (or deliberately invalid ones
    when ``hallucinate`` is set, to test citation validation)."""

    name = "fake"

    def __init__(self, mode: str = "ok", hallucinate: bool = False, insufficient: bool = False) -> None:
        self.mode = mode
        self.hallucinate = hallucinate
        self.insufficient = insufficient
        self.calls: list[str] = []

    def available(self):
        return (self.mode != "down", "ok" if self.mode != "down" else "fake down")

    def _check(self):
        if self.mode == "down":
            raise LLMUnavailableError("fake LLM down")
        if self.mode == "timeout":
            raise LLMTimeoutError("fake LLM timed out")

    def complete_json(self, system: str, user: str):
        self._check()
        labels = re.findall(r"^\[(S\d+)\] \((\w+)\) (\S+)", user, re.M)
        if "triage step" in system:
            self.calls.append("classify")
            report = user.split("<user_report>")[-1]
            waiting = "waiting for missing incident details: True" in user
            if waiting or ("Incident currently being discussed: INC" in user and "findings:" in report.lower()):
                intent = "provide_info"
            elif re.search(r"error|fail|timeout|unable|slow|down|ORA-|high memory", report, re.I) and "?" not in report:
                intent = "new_incident"
            elif "Incident currently being discussed: INC" in user:
                intent = "follow_up"
            elif "?" in report:
                intent = "general_question"
            else:
                intent = "chitchat"
            return {"intent": intent, "category": "Database" if "ORA" in report else "Application",
                    "severity": "High", "severity_rationale": "Payment failures affect revenue.", "reasoning": "test"}
        if "extract structured facts" in system:
            self.calls.append("extract")
            report = user.split("<user_report>")[-1]
            app = "Payment Processing" if "payment" in report.lower() else ("Warp Core Telemetry" if "warp" in report.lower() else None)
            codes = re.findall(r"ORA-\d{5}", report)
            symptoms = ["connection timeout errors"] if "timeout" in report.lower() else []
            return {"title": "Payment DB connection timeouts" if app else "Reported problem", "application": app,
                    "environment": "Production", "database": "Oracle" if codes else None, "error_codes": codes + (["ORA-99999"] if self.hallucinate else []),
                    "symptoms": symptoms, "affected_components": [], "user_impact": None, "start_time": None}
        if "root cause analysis" in system:
            self.calls.append("rca")
            if self.insufficient or not labels:
                return {"hypotheses": [], "summary": "", "evidence_sufficient": False, "information_needed": ["listener status"]}
            first = labels[0][0]
            hist = next((l for l, t, _ in labels if t == "historical_incident"), first)
            hyps = [{"cause": f"Network firewall change blocking port 1521 [{hist}]", "category": "Network / Firewall",
                     "likelihood": "high", "reasoning": f"Matches [{first}] and [{hist}]", "evidence": [first, hist]}]
            if self.hallucinate:
                hyps.append({"cause": "Invented cause", "category": "Code Defect", "likelihood": "medium",
                             "reasoning": "made up", "evidence": ["S99"]})
            return {"hypotheses": hyps, "summary": f"Most likely a firewall change [{first}] [S42].",
                    "evidence_sufficient": True, "information_needed": ["Result of tnsping from app servers"]}
        if "troubleshooting and remediation plan" in system:
            self.calls.append("resolution")
            first = next((l for l, t, d in labels if d == "RB-001"), labels[0][0] if labels else "S1")
            proc = next((l for l, t, d in labels if t == "resolution_procedure"), None)
            steps = [{"title": "Check database listener status", "details": "Run lsnrctl status", "type": "diagnostic",
                      "rationale": f"Runbook step [{first}]", "evidence": [first], "command": "lsnrctl status", "procedure_id": None},
                     {"title": "Verify network connectivity", "details": "tnsping", "type": "diagnostic",
                      "rationale": "Rules out firewall", "evidence": [first], "command": "rm -rf /", "procedure_id": None}]
            if proc and "ONLY diagnostic" not in user:
                pid = next(d for l, t, d in labels if l == proc)
                steps.append({"title": "Perform rolling restart to release connections", "details": "Per procedure",
                              "type": "remediation", "rationale": "Releases leaked connections", "evidence": [proc],
                              "command": None, "procedure_id": pid, "hypothesis": 1})
                # a fix for a less likely hypothesis: must be shown as conditional, never queued for approval
                steps.append({"title": "Increase database host CPU capacity", "details": "Add CPU", "type": "remediation",
                              "rationale": "If the host is saturated", "evidence": [first], "command": None,
                              "procedure_id": None, "hypothesis": "H2"})
                steps.append({"title": "Drop table SESSIONS to clear state", "details": "drop table sessions", "type": "remediation",
                              "rationale": "bad idea", "evidence": [proc], "command": None, "procedure_id": None})
            return {"steps": steps}
        raise AssertionError("unexpected JSON prompt")

    def complete_text(self, system, messages):
        self._check()
        self.calls.append("text")
        last = messages[-1]["content"]
        if "NOT FOUND" in last:
            return "INC-0999 does not exist in the incident database."
        labels = re.findall(r"^\[(S\d+)\]", last, re.M)
        if labels:
            return f"According to the runbook, check the listener first [{labels[0]}]. Also see [S77]."
        return "The knowledge base does not contain that information."


@pytest.fixture(scope="session")
def fake_embedder():
    from app.rag.embeddings import set_embedder

    emb = FakeEmbedder()
    set_embedder(emb)
    return emb


@pytest.fixture(scope="session")
def client(fake_embedder):
    from fastapi.testclient import TestClient

    from app.agents.graph import AgentRunner, set_runner
    from app.main import app

    set_llm_client(FakeLLM())
    set_runner(AgentRunner(memory=True))
    set_overrides({"relevance_threshold": 0.30, "lexical_relevance_threshold": 0.25, "embedding_model": "fake-embed"})
    with TestClient(app) as c:
        yield c
    shutil.rmtree(TMP, ignore_errors=True)


@pytest.fixture()
def llm(client):
    """Fresh FakeLLM per test; restored afterwards."""
    fake = FakeLLM()
    set_llm_client(fake)
    yield fake
    set_llm_client(FakeLLM())
    set_overrides({"allow_extractive_fallback": True})


ORACLE_REPORT = ("Our payment application is unable to connect to the Oracle database. Users are receiving ORA-12170 "
                 "connection timeout errors since 09:00. Please investigate.")
