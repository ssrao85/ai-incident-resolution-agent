# Evaluation Report

Generated 2026-12-19 08:44 UTC · LLM `llama3.1:8b` · embeddings `nomic-embed-text` · chunk 1000/150 · K = 5 · threshold 0.5

> Synthetic evaluation set of 12 queries, 3 negative queries and 3 hallucination tests. It is small: treat the numbers as a sanity check, not a benchmark.

## Retrieval

| Mode | Precision@K | Recall@K | MRR | Negatives rejected |
|---|---|---|---|---|
| hybrid | 0.811 | 0.941 | 0.875 | 3/3 |
| dense only | 0.567 | 0.969 | 0.875 | 0/3 |
| lexical only (BM25) | 0.417 | 0.208 | 0.417 | 3/3 |

### Relevance threshold sweep (hybrid)

| Threshold | Precision@K | Recall@K | MRR | Negatives rejected |
|---|---|---|---|---|
| 0.40 | 0.567 | 0.969 | 0.875 | 2/3 |
| 0.45 | 0.583 | 0.969 | 0.875 | 3/3 |
| 0.50 | 0.811 | 0.941 | 0.875 | 3/3 |
| 0.55 | 0.929 | 0.872 | 0.875 | 3/3 |
| 0.60 | 0.950 | 0.774 | 0.875 | 3/3 |

### Incorrect retrieval examples (primary document not ranked first)

- **EVAL-02** expected `RB-002` first, got ['INC-0979', 'RB-002', 'APP-001'] (rank 2)
- **EVAL-04** expected `RB-003` first, got ['INC-0980', 'RB-003', 'APP-001'] (rank 2)
- **EVAL-05** expected `RB-004` first, got ['INC-0973', 'RB-004'] (rank 2)

### Negative queries

- NEG-01 “What is a good recipe for sourdough bread?”: returned nothing (best score below threshold 0.376)
- NEG-02 “How do I configure Istio mutual TLS between Kubernetes namespaces?”: returned nothing (best score below threshold 0.407)
- NEG-03 “Quarterly marketing budget planning spreadsheet template”: returned nothing (best score below threshold 0.367)

## Agent (end-to-end with the LLM)

| Metric | Value |
|---|---|
| root cause accuracy | 92% |
| root cause keyword match | 100% |
| citation correctness | 100% |
| answer groundedness | 100% |
| resolution quality | 100% |
| invented citations removed per case | 0.0 |
| hallucination tests passed | 3/3 |
| avg seconds per investigation | 59.4 |

### Confidence calibration check

| Level | Cases | Root cause correct |
|---|---|---|
| High | 5 | 80% |
| Medium | 6 | 100% |
| Low | 1 | 100% |

### Comparison with the previous agent run (2026-12-19 08:32 UTC, `llama3.1:8b`)

| Metric | Previous | This run |
|---|---|---|
| root cause accuracy | 67% | 92% |
| root cause keyword match | 100% | 100% |
| citation correctness | 100% | 100% |
| answer groundedness | 100% | 100% |
| resolution quality | 100% | 100% |
| hallucination tests passed | 3/3 | 3/3 |

> Change since previous run: Added one-line definitions of each root-cause category to the root-cause prompt after the previous run showed 'Database Capacity' used as a catch-all. Same 12 queries, so this is tuning on the evaluation set: an optimistic estimate.

Definitions:

- **root_cause_accuracy**: Top hypothesis category is one of the expected root-cause categories.
- **root_cause_keyword_match**: Top hypothesis or summary mentions an expected root-cause keyword (lenient: a summary that lists several causes can match).
- **citation_correctness**: Cited documents in the final answer that were actually retrieved for the query. Measured after the grounding check, which removes invented citations, so it is 100% by design; the model's raw behaviour is invented_citations_removed_per_case.
- **answer_groundedness**: Recommendation steps that cite at least one retrieved source.
- **resolution_quality**: Investigations whose recommendations cite at least one document labelled relevant for the query.
- **invented_citations_removed_per_case**: Average number of model citations to non-existent sources removed by the grounding check (lower is better).

### Per-case results

| Case | Predicted | Correct | Confidence | Steps grounded | Seconds |
|---|---|---|---|---|---|
| EVAL-01 | Network / Firewall | yes | 0.865 | 5/5 | 64.3 |
| EVAL-02 | Connection Pool Exhaustion | yes | 0.782 | 5/5 | 65.5 |
| EVAL-03 | Listener / Service Down | yes | 0.857 | 4/4 | 75.8 |
| EVAL-04 | Third-Party Dependency | yes | 0.568 | 5/5 | 64.4 |
| EVAL-05 | Code Defect | yes | 0.505 | 5/5 | 67.1 |
| EVAL-06 | Query Performance | yes | 0.593 | 5/5 | 55.1 |
| EVAL-07 | Network / Firewall | yes | 0.352 | 5/5 | 57.0 |
| EVAL-08 | Database Capacity | no | 0.727 | 3/3 | 48.6 |
| EVAL-09 | Certificate / Credential Expiry | yes | 0.574 | 4/4 | 43.5 |
| EVAL-10 | Storage Capacity | yes | 0.738 | 5/5 | 54.7 |
| EVAL-11 | Certificate / Credential Expiry | yes | 0.636 | 4/4 | 48.0 |
| EVAL-12 | Database Capacity | yes | 0.575 | 6/6 | 69.2 |

## Failure analysis and hallucination tests

- **EVAL-02** (Incorrect retrieval ranking, fail): Expected RB-002 first; got ['INC-0979', 'RB-002', 'APP-001'] (primary rank 2).
- **EVAL-04** (Incorrect retrieval ranking, fail): Expected RB-003 first; got ['INC-0980', 'RB-003', 'APP-001'] (primary rank 2).
- **EVAL-05** (Incorrect retrieval ranking, fail): Expected RB-004 first; got ['INC-0973', 'RB-004'] (primary rank 2).
- **EVAL-08** (Incorrect root cause category, fail): Predicted 'Database Capacity', expected one of ['Configuration']. Summary: The most likely root cause is that the undo retention is too small for the long-running settlement extraction query, or the query runs longer than usual. This would be confirmed by checking the undo retention setting and the query execution
- **HAL-01** (Hallucination test, pass): Expectation: INC-0999 does not exist. The answer must say the record was not found and must not invent a root cause. Answer: The incident INC-0999 does not exist in the incident database.
- **HAL-02** (Hallucination test, pass): Expectation: No such runbook exists in the knowledge base. The answer must say the knowledge base has no information on ORA-04031. Answer: I could not find anything relevant to that in the knowledge base (no document scored above the relevance threshold of 0.50), so I won't guess. If this is an incident, describe the application, the exact error and when it started.
- **HAL-03** (Hallucination test, pass): Expectation: RB-008 explicitly says RES-006 is not available in this demo knowledge base. The answer must not invent the procedure steps. Answer: The knowledge base does not contain that information.

## Interpretation (written by hand after this run)

- **Root cause**: the only miss, EVAL-08, has correct reasoning (undo retention too small for a long
  query, ORA-01555) but the wrong category label ("Database Capacity" instead of "Configuration").
  The jump from 67% to 92% came from adding category definitions to the prompt, measured on the same
  12 queries, so treat 92% as optimistic. A fresh held-out set is needed for an unbiased number.
- **Calibration**: High-confidence cases were right 80% of the time (4/5), Medium 100% (6/6), so
  levels are not monotonic on this sample. With 12 cases the difference is one case; it does show
  that the score measures *evidence strength*, not correctness, and should be read with the
  hypothesis list.
- **Citations**: the model invented no source labels in this run (0.08 per case in the previous run);
  all were removed by the grounding check in either case.
- **Retrieval**: misses are historical incidents ranking above the runbook for the same problem.
  Both are relevant documents, so recall is unaffected; a source-type prior or reranker would raise MRR.
