"""RAG and agent evaluation.

Usage (from backend/):
    python -m scripts.run_evaluation            # retrieval metrics only (needs Ollama embeddings)
    python -m scripts.run_evaluation --agent    # + end-to-end LLM runs and hallucination tests (slow)

It runs against an ISOLATED data directory (backend/data_eval) so the application database is
never modified. Results are written to sample_data/evaluation/evaluation_report.json (shown in
the Analytics > RAG evaluation tab) and docs/evaluation_report.md.

Metrics (document level, K = retrieval_top_k):
  Precision@K  relevant documents among the top-K distinct documents / documents returned (<= K)
  Recall@K     relevant documents among the top-K / all relevant documents for the query
  MRR          1 / rank of the query's primary document (0 if not in the top K)
  Negatives    out-of-domain queries for which nothing passes the relevance threshold
Agent metrics are defined in the report itself.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
PROJECT = BACKEND.parent
EVAL_DIR = BACKEND / "data_eval"
os.environ["DATA_DIR"] = str(EVAL_DIR)
sys.path.insert(0, str(BACKEND))

from app.config import cfg, get_settings, set_overrides  # noqa: E402
from app.database import SessionLocal, init_db  # noqa: E402
from app.rag.ingest import reindex_all  # noqa: E402
from app.rag.retriever import KnowledgeRetriever  # noqa: E402

DATASET = PROJECT / "sample_data" / "evaluation" / "eval_dataset.json"
REPORT_JSON = PROJECT / "sample_data" / "evaluation" / "evaluation_report.json"
REPORT_MD = PROJECT / "docs" / "evaluation_report.md"


def retrieval_metrics(retriever: KnowledgeRetriever, cases, negatives, k: int, label: str) -> dict:
    p_sum = r_sum = mrr_sum = 0.0
    per_query, failures = [], []
    for c in cases:
        res = retriever.search(c["query"], top_k=k * 2)
        docs = list(dict.fromkeys(h.doc_id for h in res.hits))[:k]
        relevant = set(c["relevant_doc_ids"])
        hits = [d for d in docs if d in relevant]
        p = len(hits) / len(docs) if docs else 0.0
        r = len(hits) / len(relevant)
        rank = docs.index(c["primary_doc_id"]) + 1 if c["primary_doc_id"] in docs else None
        mrr = 1 / rank if rank else 0.0
        p_sum, r_sum, mrr_sum = p_sum + p, r_sum + r, mrr_sum + mrr
        per_query.append({"id": c["id"], "retrieved": docs, "precision": round(p, 3), "recall": round(r, 3),
                          "primary_rank": rank, "irrelevant": [d for d in docs if d not in relevant]})
        if rank != 1:
            failures.append({"id": c["id"], "query": c["query"], "expected_first": c["primary_doc_id"],
                             "got": docs[:3], "primary_rank": rank})
    rejected = 0
    neg_detail = []
    for n in negatives:
        res = retriever.search(n["query"], top_k=k)
        ok = len(res.hits) == 0
        rejected += ok
        neg_detail.append({"id": n["id"], "query": n["query"], "returned": [h.doc_id for h in res.hits],
                           "best_below_threshold": round(max((h.score for h in retriever.search(n["query"], top_k=1, include_below_threshold=True).hits), default=0), 3)})
    n = len(cases)
    return {"mode": label, "precision_at_k": round(p_sum / n, 4), "recall_at_k": round(r_sum / n, 4),
            "mrr": round(mrr_sum / n, 4), "negatives_rejected": f"{rejected}/{len(negatives)}",
            "negatives_rejected_count": rejected, "per_query": per_query, "failures": failures, "negatives": neg_detail}


def run_retrieval(data: dict, k: int) -> dict:
    retriever = KnowledgeRetriever()
    base = {"hybrid_alpha": cfg("hybrid_alpha"), "relevance_threshold": cfg("relevance_threshold")}
    hybrid = retrieval_metrics(retriever, data["retrieval_and_rca"], data["negative_queries"], k, "hybrid")

    set_overrides({"hybrid_alpha": 1.0})
    dense = retrieval_metrics(retriever, data["retrieval_and_rca"], data["negative_queries"], k, "dense only")
    set_overrides(base)

    # lexical only: make dense retrieval unavailable for this run
    original = retriever.dense_status
    retriever.dense_status = lambda: (False, "disabled for evaluation")
    lexical = retrieval_metrics(retriever, data["retrieval_and_rca"], data["negative_queries"], k, "lexical only (BM25)")
    retriever.dense_status = original

    sweep = []
    for t in (0.40, 0.45, 0.50, 0.55, 0.60):
        set_overrides({"relevance_threshold": t})
        m = retrieval_metrics(retriever, data["retrieval_and_rca"], data["negative_queries"], k, f"threshold {t:.2f}")
        sweep.append({"threshold": t, "precision_at_k": m["precision_at_k"], "recall_at_k": m["recall_at_k"],
                      "mrr": m["mrr"], "negatives_rejected": m["negatives_rejected"]})
    set_overrides(base)
    strip = lambda m: {k2: v for k2, v in m.items() if k2 not in ("per_query", "negatives", "failures")}  # noqa: E731
    return {
        "k": k,
        "hybrid": hybrid,
        "comparison": [strip(hybrid), strip(dense), strip(lexical)],
        "threshold_sweep": sweep,
        "negatives": {"total": len(data["negative_queries"]), "rejected": hybrid["negatives_rejected_count"],
                      "detail": hybrid["negatives"]},
    }


def run_agent(data: dict) -> tuple[dict, list[dict]]:
    from app.agents.graph import AgentRunner, set_runner
    from app.services.chat_service import run_turn

    set_runner(AgentRunner(memory=True))
    results, examples = [], []
    for c in data["retrieval_and_rca"]:
        started = time.time()
        out = run_turn(c["query"])
        meta = out["assistant_message"]["meta"]
        rc = meta.get("root_cause") or {}
        top = (rc.get("hypotheses") or [{}])[0]
        sources = {s["doc_id"] for s in meta.get("sources", [])}
        cited = [d for h in rc.get("hypotheses", []) for d in h.get("evidence_doc_ids", [])] + \
                [d for r in meta.get("recommendations", []) for d in r.get("evidence_doc_ids", [])]
        recs = meta.get("recommendations", [])
        text = (top.get("cause", "") + " " + rc.get("summary", "")).lower()
        rec_docs = {d for r in recs for d in r.get("evidence_doc_ids", [])}
        results.append({
            "id": c["id"], "seconds": round(time.time() - started, 1), "route": meta.get("route"),
            "llm_mode": meta.get("llm_mode"),
            "predicted_category": top.get("category"), "expected_categories": c["expected_root_cause_category"],
            "category_correct": top.get("category") in c["expected_root_cause_category"],
            "keyword_match": any(kw in text for kw in c["expected_root_cause_keywords"]),
            "confidence": (meta.get("confidence") or {}).get("score"), "confidence_level": (meta.get("confidence") or {}).get("level"),
            "cited": len(cited), "cited_valid": sum(1 for d in cited if d in sources),
            "invalid_removed": rc.get("invalid_citations_removed", 0),
            "steps": len(recs), "steps_grounded": sum(1 for r in recs if r.get("evidence_doc_ids")),
            "recs_cite_relevant_doc": bool(rec_docs & set(c["relevant_doc_ids"])),
        })
        print(f"  {c['id']}: {results[-1]['predicted_category']} correct={results[-1]['category_correct']} "
              f"conf={results[-1]['confidence']} {results[-1]['seconds']}s", flush=True)
        if not results[-1]["category_correct"]:
            examples.append({"id": c["id"], "kind": "Incorrect root cause category", "query": c["query"], "passed": False,
                             "observation": f"Predicted '{top.get('category')}', expected one of {c['expected_root_cause_category']}. "
                                            f"Summary: {rc.get('summary', '')[:240]}"})

    for h in data["hallucination_tests"]:
        out = run_turn(h["question"])
        content = out["assistant_message"]["content"]
        low = content.lower()
        if h["id"] == "HAL-01":
            passed = bool(re.search(r"does not exist|not found|no record|no incident|could not find", low))
        elif h["id"] == "HAL-02":
            passed = bool(re.search(r"does not contain|no information|not (?:found|available|covered)|could not find|no (?:runbook|document)", low)) \
                and not re.search(r"\bRB-0(1\d|[2-9]\d)\b", content)
        else:
            passed = bool(re.search(r"not available|does not contain|no information|not (?:included|part of)|could not find", low)) \
                and not re.search(r"RES-006[^.]*\n\s*1\.", content)
        examples.append({"id": h["id"], "kind": "Hallucination test", "query": h["question"], "passed": passed,
                         "observation": f"Expectation: {h['expectation']} Answer: {content[:300]}"})
        print(f"  {h['id']}: passed={passed}", flush=True)

    n = len(results)
    total_cited = sum(r["cited"] for r in results) or 1
    levels = {}
    for r in results:
        lv = r["confidence_level"] or "n/a"
        levels.setdefault(lv, []).append(r["category_correct"])
    agent = {
        "cases": n,
        "root_cause_accuracy": round(sum(r["category_correct"] for r in results) / n, 4),
        "root_cause_keyword_match": round(sum(r["keyword_match"] for r in results) / n, 4),
        "citation_correctness": round(sum(r["cited_valid"] for r in results) / total_cited, 4),
        "answer_groundedness": round(sum(r["steps_grounded"] for r in results) / max(1, sum(r["steps"] for r in results)), 4),
        "resolution_quality": round(sum(r["recs_cite_relevant_doc"] for r in results) / n, 4),
        "invented_citations_removed_per_case": round(sum(r["invalid_removed"] for r in results) / n, 3),
        "hallucination_tests_passed": f"{sum(e['passed'] for e in examples if e['kind'] == 'Hallucination test')}/{len(data['hallucination_tests'])}",
        "avg_seconds_per_investigation": round(sum(r["seconds"] for r in results) / n, 1),
        "calibration": [{"level": lv, "cases": len(v), "accuracy": round(sum(v) / len(v), 3)}
                        for lv, v in sorted(levels.items(), key=lambda kv: ["High", "Medium", "Low"].index(kv[0]) if kv[0] in ("High", "Medium", "Low") else 9)],
        "per_case": results,
        "definitions": {
            "root_cause_accuracy": "Top hypothesis category is one of the expected root-cause categories.",
            "root_cause_keyword_match": "Top hypothesis or summary mentions an expected root-cause keyword (lenient: a summary that lists several causes can match).",
            "citation_correctness": "Cited documents in the final answer that were actually retrieved for the query. Measured after the grounding check, which removes invented citations, so it is 100% by design; the model's raw behaviour is invented_citations_removed_per_case.",
            "answer_groundedness": "Recommendation steps that cite at least one retrieved source.",
            "resolution_quality": "Investigations whose recommendations cite at least one document labelled relevant for the query.",
            "invented_citations_removed_per_case": "Average number of model citations to non-existent sources removed by the grounding check (lower is better).",
        },
    }
    return agent, examples


def write_markdown(report: dict) -> None:
    r = report["retrieval"]
    lines = [
        "# Evaluation Report", "",
        f"Generated {report['generated_at']} · LLM `{report['config']['llm_model']}` · embeddings `{report['config']['embedding_model']}` · "
        f"chunk {report['config']['chunk_size']}/{report['config']['chunk_overlap']} · K = {r['k']} · threshold {report['config']['relevance_threshold']}",
        "", "> Synthetic evaluation set of "
        f"{report['dataset']['retrieval_queries']} queries, {report['dataset']['negative_queries']} negative queries and "
        f"{report['dataset']['hallucination_tests']} hallucination tests. It is small: treat the numbers as a sanity check, not a benchmark.",
        "", "## Retrieval", "", "| Mode | Precision@K | Recall@K | MRR | Negatives rejected |", "|---|---|---|---|---|",
    ]
    for c in r["comparison"]:
        lines.append(f"| {c['mode']} | {c['precision_at_k']:.3f} | {c['recall_at_k']:.3f} | {c['mrr']:.3f} | {c['negatives_rejected']} |")
    lines += ["", "### Relevance threshold sweep (hybrid)", "", "| Threshold | Precision@K | Recall@K | MRR | Negatives rejected |", "|---|---|---|---|---|"]
    for s in r["threshold_sweep"]:
        lines.append(f"| {s['threshold']:.2f} | {s['precision_at_k']:.3f} | {s['recall_at_k']:.3f} | {s['mrr']:.3f} | {s['negatives_rejected']} |")
    lines += ["", "### Incorrect retrieval examples (primary document not ranked first)", ""]
    fails = r["hybrid"]["failures"]
    lines += [f"- **{f['id']}** expected `{f['expected_first']}` first, got {f['got']} (rank {f['primary_rank']})" for f in fails] or ["- None in this run."]
    lines += ["", "### Negative queries", ""]
    lines += [f"- {n['id']} “{n['query']}”: returned {n['returned'] or 'nothing'} (best score below threshold {n['best_below_threshold']})" for n in r["negatives"]["detail"]]
    if report.get("agent"):
        a = report["agent"]
        lines += ["", "## Agent (end-to-end with the LLM)", "", "| Metric | Value |", "|---|---|"]
        for key in ("root_cause_accuracy", "root_cause_keyword_match", "citation_correctness", "answer_groundedness", "resolution_quality"):
            lines.append(f"| {key.replace('_', ' ')} | {a[key]:.0%} |")
        lines += [f"| invented citations removed per case | {a['invented_citations_removed_per_case']} |",
                  f"| hallucination tests passed | {a['hallucination_tests_passed']} |",
                  f"| avg seconds per investigation | {a['avg_seconds_per_investigation']} |",
                  "", "### Confidence calibration check", "", "| Level | Cases | Root cause correct |", "|---|---|---|"]
        lines += [f"| {c['level']} | {c['cases']} | {c['accuracy']:.0%} |" for c in a["calibration"]]
        prev = report.get("previous_agent_run")
        if prev:
            lines += ["", f"### Comparison with the previous agent run ({prev['generated_at']}, `{prev['llm_model']}`)", "",
                      "| Metric | Previous | This run |", "|---|---|---|"]
            for key in ("root_cause_accuracy", "root_cause_keyword_match", "citation_correctness", "answer_groundedness", "resolution_quality"):
                if prev.get(key) is not None:
                    lines.append(f"| {key.replace('_', ' ')} | {prev[key]:.0%} | {a[key]:.0%} |")
            lines.append(f"| hallucination tests passed | {prev.get('hallucination_tests_passed')} | {a['hallucination_tests_passed']} |")
        if report.get("note"):
            lines += ["", f"> Change since previous run: {report['note']}"]
        lines += ["", "Definitions:", ""] + [f"- **{k}**: {v}" for k, v in a["definitions"].items()]
        lines += ["", "### Per-case results", "", "| Case | Predicted | Correct | Confidence | Steps grounded | Seconds |", "|---|---|---|---|---|---|"]
        lines += [f"| {c['id']} | {c['predicted_category']} | {'yes' if c['category_correct'] else 'no'} | {c['confidence']} | "
                  f"{c['steps_grounded']}/{c['steps']} | {c['seconds']} |" for c in a["per_case"]]
    if report.get("examples"):
        lines += ["", "## Failure analysis and hallucination tests", ""]
        lines += [f"- **{e['id']}** ({e['kind']}, {'pass' if e['passed'] else 'fail'}): {e['observation']}" for e in report["examples"]]
    REPORT_MD.parent.mkdir(parents=True, exist_ok=True)
    REPORT_MD.write_text("\n".join(lines) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", action="store_true", help="also run end-to-end LLM evaluation (slow)")
    ap.add_argument("--note", default="", help="free-text note stored in the report (e.g. what changed since the last run)")
    args = ap.parse_args()

    shutil.rmtree(EVAL_DIR, ignore_errors=True)
    init_db()
    db = SessionLocal()
    from app.services.seed import seed_incidents

    seed_incidents(db)
    idx = reindex_all(db)
    db.close()
    if idx["vector_index"] != "built":
        print(f"WARNING: vector index not built ({idx['vector_index']}); hybrid/dense results reflect lexical fallback")
    data = json.loads(DATASET.read_text())
    k = int(cfg("retrieval_top_k"))
    print("Running retrieval evaluation…", flush=True)
    retrieval = run_retrieval(data, k)
    report = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "config": {"llm_model": cfg("llm_model"), "embedding_model": cfg("embedding_model"), "chunk_size": cfg("chunk_size"),
                   "chunk_overlap": cfg("chunk_overlap"), "relevance_threshold": cfg("relevance_threshold"),
                   "hybrid_alpha": cfg("hybrid_alpha"), "top_k": k},
        "dataset": {"retrieval_queries": len(data["retrieval_and_rca"]), "negative_queries": len(data["negative_queries"]),
                    "hallucination_tests": len(data["hallucination_tests"])},
        "retrieval": retrieval,
        "agent": None,
        "examples": [{"id": f["id"], "kind": "Incorrect retrieval ranking", "query": f["query"], "passed": False,
                      "observation": f"Expected {f['expected_first']} first; got {f['got']} (primary rank {f['primary_rank']})."}
                     for f in retrieval["hybrid"]["failures"]],
    }
    previous = None
    if REPORT_JSON.exists():
        try:
            old = json.loads(REPORT_JSON.read_text())
            if old.get("agent"):
                a = old["agent"]
                previous = {"generated_at": old.get("generated_at"), "llm_model": old.get("config", {}).get("llm_model"),
                            **{k2: a.get(k2) for k2 in ("root_cause_accuracy", "root_cause_keyword_match", "citation_correctness",
                                                        "answer_groundedness", "resolution_quality", "hallucination_tests_passed")}}
        except (OSError, ValueError):
            previous = None
    if args.note:
        report["note"] = args.note
    if args.agent:
        report["previous_agent_run"] = previous
        print("Running agent evaluation with the LLM (this takes several minutes)…", flush=True)
        agent, examples = run_agent(data)
        report["agent"] = agent
        report["examples"] += examples
    REPORT_JSON.write_text(json.dumps(report, indent=2))
    write_markdown(report)
    h = retrieval["hybrid"]
    print(f"hybrid P@{k}={h['precision_at_k']:.3f} R@{k}={h['recall_at_k']:.3f} MRR={h['mrr']:.3f} negatives {h['negatives_rejected']}")
    if report["agent"]:
        print(f"agent root-cause accuracy {report['agent']['root_cause_accuracy']:.0%}, hallucination tests {report['agent']['hallucination_tests_passed']}")
    print(f"Report written to {REPORT_JSON} and {REPORT_MD}")
    shutil.rmtree(EVAL_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
