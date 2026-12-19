"""Deterministic safety policy applied to AI recommendations (the safety_review node).

The LLM never decides whether something is safe to run. These rules do:
* Diagnostic (read-only) steps are informational. The system never executes them; an
  engineer runs them.
* Remediation steps are never executed automatically. Each one becomes an approval
  request with a risk level and goes to the Approval Center.
* Destructive operations are blocked outright and cannot be approved in this tool. They
  must go through formal change management.
"""
from __future__ import annotations

import re
from typing import Any

BLOCKED_PATTERNS = [
    r"\bdrop\s+(table|database|tablespace|user|index)\b", r"\btruncate\b", r"\brm\s+-rf?\b", r"\bdelete\s+from\b",
    r"\bshutdown\s+abort\b", r"\bmkfs\b", r"\bformat\s+(disk|drive|volume)\b", r"\bkill\s+-9\b",
    r"\bdisable\s+(the\s+)?firewall\b", r"\bany[- ]any\b", r"\bchmod\s+777\b", r"\bdelete\s+archive\s*logs?\s+manually\b",
]
HIGH_RISK = [r"firewall", r"security group", r"routing", r"route", r"failover", r"switchover", r"restart (the )?database",
             r"bounce (the )?database", r"instance restart", r"\bdns\b", r"certificate", r"network change"]
MEDIUM_RISK = [r"restart", r"bounce", r"recycle", r"rolling", r"kill session", r"increase", r"resize", r"pool size",
               r"parameter", r"config", r"undo_retention", r"scale", r"capacity", r"add (cpu|memory|disk|nodes?)", r"re-?run", r"rerun", r"lsnrctl (start|stop)"]
READ_ONLY_HINTS = [r"^check\b", r"^review\b", r"^verify\b", r"^confirm\b", r"^query\b", r"^inspect\b", r"^monitor\b",
                   r"^compare\b", r"^collect\b", r"^capture\b", r"^identify\b", r"^analy[sz]e\b", r"^test\b", r"^read\b"]


def _matches(patterns: list[str], text: str) -> bool:
    return any(re.search(p, text, re.I) for p in patterns)


def assess_step(step: dict[str, Any], procedure_risk: str | None = None) -> dict[str, Any]:
    text = f"{step.get('title', '')} {step.get('details', '')} {step.get('command', '')}"
    title = str(step.get("title", "")).strip()
    if _matches(BLOCKED_PATTERNS, text):
        return {"decision": "blocked", "risk_level": "Critical",
                "reason": "Destructive operation. Blocked by policy; requires formal change management."}
    kind = step.get("type", "diagnostic")
    action_text = f"{title} {step.get('command') or ''}"
    if kind == "remediation" and _matches(READ_ONLY_HINTS, title) and not re.search(
            r"lsnrctl (start|stop)|alter system|restart|kill|systemctl|iptables|firewall-cmd", str(step.get("command") or ""), re.I):
        # The model sometimes labels "Monitor X" as remediation; observing changes nothing.
        return {"decision": "informational", "risk_level": "Low",
                "reason": "Read-only action (observation only). Not executed by the system."}
    if kind != "remediation":
        # A step labelled diagnostic is reclassified as remediation only if the ACTION itself
        # (title or command) changes state, e.g. "Restart the listener". Mentions of
        # "firewall" etc. in the explanatory details do not count.
        state_changing = re.search(r"^(restart|bounce|recycle|kill|increase|resize|change|modify|update|apply|"
                                   r"restore|enable|disable|re-?run|rerun|start|stop|scale|rotate|roll ?back|failover|"
                                   r"open|add|remove)\b", title, re.I) or re.search(r"lsnrctl (start|stop)|alter system",
                                                                                     action_text, re.I)
        if not state_changing or _matches(READ_ONLY_HINTS, title):
            return {"decision": "informational", "risk_level": "Low",
                    "reason": "Read-only diagnostic for an engineer to perform. Not executed by the system."}
        text = action_text
    if _matches(HIGH_RISK, text):
        risk = "High"
    elif _matches(MEDIUM_RISK, text):
        risk = "Medium"
    else:
        risk = "Low"
    order = {"Low": 0, "Medium": 1, "High": 2}
    if procedure_risk in order and order[procedure_risk] > order[risk]:
        risk = procedure_risk
    return {"decision": "requires_approval", "risk_level": risk,
            "reason": "Changes system state. Needs human approval and runs only as a simulation in this demo."}
