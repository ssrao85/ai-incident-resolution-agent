"""Evidence-based confidence score for a root-cause hypothesis.

The score is NOT the LLM's self-reported confidence (LLMs are poorly calibrated about
themselves). It is computed from measurable properties of the evidence behind the top
hypothesis:

    R  retrieval strength   max relevance score of cited runbook/guide/procedure chunks
                            (if nothing of that type is cited: 0.5 x best retrieved score)
    H  historical match     max relevance score of cited historical incidents (0 if none)
    C  citation support     min(distinct valid sources cited, 3) / 3
    E  specificity          0.50 if an extracted error code occurs in a cited source
                            (0.25 if an error code was reported but not found in sources)
                            + 0.25 if the application is known + 0.25 if symptoms were given

    score = 0.35 R + 0.25 H + 0.25 C + 0.15 E  - penalty

    penalty = 0.10 per citation the model invented (source label not in the context), max 0.30,
              + 0.10 if the model itself reports the evidence as insufficient.
    If there is no supported hypothesis at all, the score is capped at 0.35.

    The model's own "evidence sufficient" flag is only a small penalty, not a cap: LLM
    self-assessment is not reliable enough to override the measurable evidence.

Levels: High >= 0.70, Medium >= 0.45, otherwise Low. Remediation approvals are only proposed
when score >= MIN_CONFIDENCE_FOR_REMEDIATION (default 0.40).

The weights are a documented heuristic. scripts/run_evaluation.py --agent reports how often the
predicted root-cause category is correct per confidence level so the calibration can be
checked and the weights adjusted; with a 12-query synthetic set it is a sanity check, not a
statistical calibration.
"""
from __future__ import annotations

from typing import Any

WEIGHTS = {"retrieval": 0.35, "historical": 0.25, "citations": 0.25, "specificity": 0.15}


def level_for(score: float) -> str:
    if score >= 0.70:
        return "High"
    if score >= 0.45:
        return "Medium"
    return "Low"


def compute_confidence(
    cited_sources: list[dict[str, Any]],
    all_sources: list[dict[str, Any]],
    entities: dict[str, Any],
    invalid_citations: int = 0,
    model_says_insufficient: bool = False,
    no_hypothesis: bool = False,
) -> dict[str, Any]:
    knowledge = [s for s in cited_sources if s.get("source_type") != "historical_incident"]
    historical = [s for s in cited_sources if s.get("source_type") == "historical_incident"]

    if knowledge:
        r = max(s.get("score", 0.0) for s in knowledge)
    else:
        best = max((s.get("score", 0.0) for s in all_sources if s.get("source_type") != "historical_incident"), default=0.0)
        r = 0.5 * best
    h = max((s.get("score", 0.0) for s in historical), default=0.0)
    distinct = {s.get("doc_id") for s in cited_sources}
    c = min(len(distinct), 3) / 3

    codes = [str(x).upper() for x in entities.get("error_codes") or []]
    e = 0.0
    if codes:
        text = " ".join((s.get("text", "") + " " + str(s.get("metadata", {}).get("error_codes", ""))).upper() for s in cited_sources)
        e += 0.5 if any(code in text for code in codes) else 0.25
    if entities.get("application") and str(entities.get("application")).lower() not in ("unknown", "none", ""):
        e += 0.25
    if entities.get("symptoms"):
        e += 0.25

    raw = WEIGHTS["retrieval"] * r + WEIGHTS["historical"] * h + WEIGHTS["citations"] * c + WEIGHTS["specificity"] * e
    penalty = min(0.30, 0.10 * invalid_citations) + (0.10 if model_says_insufficient else 0.0)
    score = max(0.0, min(1.0, raw - penalty))
    capped = False
    if no_hypothesis and score > 0.35:
        score, capped = 0.35, True

    lvl = level_for(score)
    explanation = (
        f"Retrieval strength {r:.2f}, historical match {h:.2f}, "
        f"{len(distinct)} distinct cited source(s), specificity {e:.2f}"
        + (f", minus {min(0.30, 0.10 * invalid_citations):.2f} for {invalid_citations} invented citation(s)" if invalid_citations else "")
        + (", minus 0.10 because the model reported the evidence as insufficient" if model_says_insufficient else "")
        + ("; capped at 0.35 because no hypothesis is supported by a source" if capped else "")
        + "."
    )
    return {
        "score": round(score, 3),
        "level": lvl,
        "components": {"retrieval": round(r, 3), "historical": round(h, 3), "citations": round(c, 3),
                       "specificity": round(e, 3)},
        "weights": WEIGHTS,
        "penalty": round(penalty, 3),
        "capped_no_supported_hypothesis": capped,
        "model_reported_insufficient": model_says_insufficient,
        "explanation": explanation,
        "method": "evidence-weighted heuristic (see app/services/confidence.py and docs/rag_design.md)",
    }
