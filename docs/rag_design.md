# RAG Design

Measured results for every number quoted here are in [evaluation_report.md](evaluation_report.md),
which is produced by `backend/scripts/run_evaluation.py`.

## Corpus

| Source type | Documents | Example |
|---|---|---|
| Runbooks | RB-001 … RB-009 | Oracle connectivity, pool exhaustion, payment API timeout, memory, latency, network, batch, SSO, disk |
| Resolution procedures | RES-001 … RES-005 | Listener restart, rolling restart, firewall rule restoration, batch re-run; each has `risk_level`, *Procedure* and *Verification* sections |
| Application guide | APP-001 | Payment Processing support guide |
| Historical incidents | INC-0970 … INC-0982 (12) | Resolved incidents with root cause and resolution |
| Uploads | user files | `.md`, `.txt`, `.pdf`, `.json` incident records |

Every Markdown document has front matter (`doc_id`, `title`, `source_type`, `category`,
`application`, `error_codes`, `related_incidents`). It becomes chunk metadata used for filtering,
display, "related incidents" links and the identifier boost. Current open incidents (INC-1001…)
live only in the database: they are not resolved, so they are not knowledge.

## Ingestion pipeline

`loader → clean → chunk → store chunks in SQLite → embed → upsert into ChromaDB`

- **Cleaning** normalises whitespace and line endings and strips control characters; PDF text is
  extracted with pypdf; uploads are validated first (see [security.md](security.md)).
- **Chunking** (`rag/chunker.py`):
  1. Split on Markdown headers (`#`, `##`, `###`). Runbooks are written as sections (Symptoms,
     Likely Causes, Diagnosis Steps, Resolution, Escalation), so sections are natural semantic
     units and a retrieved chunk is about one thing.
  2. Sections longer than `CHUNK_SIZE` (default 1000 characters) are split with
     `RecursiveCharacterTextSplitter` on paragraph → line → sentence → word boundaries with
     `CHUNK_OVERLAP` (default 150) so a step is not cut from its context.
  3. Each chunk is prefixed with `Title > Section` before embedding. A chunk reading
     "Restart the listener…" is then embedded together with "Oracle Database Connectivity
     Troubleshooting Runbook > Resolution", which improves both dense and keyword matching and
     tells the LLM where the text came from.
  4. **Historical incidents are one chunk each** (title, symptoms, error codes, root cause,
     resolution). They are short, and splitting would separate a symptom from its root cause.

  Why 1000/150: most runbook sections are 300–900 characters, so a section usually stays whole;
  `nomic-embed-text` handles this length well; 5 chunks × 1000 characters plus historical incidents
  fits the 8k context of `llama3.1:8b` with room for instructions. Both values are runtime
  settings; changing them requires a re-index.
- **Embeddings**: `nomic-embed-text` via Ollama, with the task prefixes the model was trained with
  (`search_document:` for chunks, `search_query:` for queries).
- **Storage**: chunks are stored in SQLite (source of truth, BM25, source display) and ChromaDB
  (cosine HNSW). There is one Chroma collection per embedding model plus a `manifest.json` that
  records model and chunk settings, so the system can tell when the index is stale.

## Retrieval

```
score = α · dense_cosine + (1 − α) · BM25_normalised  (+ 0.10 if an exact identifier matches)
```

- **Dense**: top candidates from Chroma by cosine similarity.
- **BM25** over the same chunks (SQLite) with an identifier-aware tokenizer (`ORA-12170` is kept
  whole and also split into `ora` / `12170`). Scores are divided by the query's theoretical
  maximum BM25 score, so the normalised value is in [0, 1] and does not depend on query length;
  min-max normalisation per query would make the best match score 1.0 even for nonsense queries.
- **α = 0.7**: dense similarity handles paraphrase ("can't reach the database" ≈ "connection
  timeout"); BM25 rewards exact error codes and host names, which embeddings blur.
- **Identifier boost**: +0.10 when an exact identifier from the query (ORA-/TNS-/UCP-codes,
  INC-/RB-/RES-/APP- ids, HTTP codes) appears in the chunk or its metadata.
- **Relevance threshold 0.50**: chunks below it are dropped, so an unrelated question gets *no*
  sources instead of the least-bad ones. Lexical-only mode uses 0.45 because its score scale is
  different.
- **Diversity**: at most 2 chunks per document, then top-K (default 5) for knowledge and up to 3
  historical incidents.
- **Targeted procedure retrieval**: before generating remediation, the agent searches resolution
  procedures with the top hypothesis text, so the linked procedure matches the cause actually
  chosen rather than the original symptom.
- **Degraded mode**: if Ollama embeddings or Chroma are unavailable, the retriever scores with BM25
  only and reports `retrieval_mode = lexical`; the UI shows this.

### Tuning evidence

The threshold sweep in the evaluation report shows the trade-off on the synthetic set: 0.40 lets
an out-of-domain query through; 0.50 rejects all negatives and raises precision substantially
while keeping recall above 0.9; higher values cut recall. Dense-only retrieval has similar recall
but accepts every negative query (cosine similarity between unrelated texts is rarely low enough),
which is the main reason for the hybrid score.

## Grounding and citations

1. Retrieved chunks are given to the LLM as labelled sources `[S1] … [Sn]` with title, section and
   type. Prompts require every claim to cite labels and say "insufficient evidence" otherwise.
2. After generation, code maps labels back to document ids. **Labels that were not in the context
   are removed and counted as invented citations**; a hypothesis left with no valid source is
   dropped.
3. A recommended command is kept only if it appears verbatim in the full text of a cited
   document; a `procedure_id` must be a procedure that was actually retrieved.
4. The response lists every source with title, section, type and relevance score; the UI renders
   them as source cards that open the document.
5. For a question with no relevant sources, the agent says the knowledge base does not cover it
   instead of answering from model memory; INC-ids are checked against the database.

## Confidence score

The score is computed from the evidence, not taken from the model (LLMs are poorly calibrated
about themselves):

| Component | Weight | Definition |
|---|---|---|
| R — retrieval strength | 0.35 | best relevance score among cited runbooks / guides / procedures (0.5 × best retrieved score if none cited) |
| H — historical match | 0.25 | best relevance score among cited historical incidents (0 if none) |
| C — citation support | 0.25 | min(distinct valid cited sources, 3) / 3 |
| E — specificity | 0.15 | 0.5 if a reported error code occurs in a cited source (0.25 if reported but not found) + 0.25 known application + 0.25 symptoms given |

`score = 0.35R + 0.25H + 0.25C + 0.15E − penalty`, where the penalty is 0.10 per invented citation
(maximum 0.30), plus 0.10 if the model itself says the evidence is insufficient. If no hypothesis
is supported by a source, the score is capped at 0.35.

Levels: **High ≥ 0.70**, **Medium ≥ 0.45**, Low otherwise. Below 0.40
(`MIN_CONFIDENCE_FOR_REMEDIATION`) the agent proposes only diagnostic steps.

The weights are a documented heuristic, not a learned model. The evaluation script reports
root-cause accuracy per confidence level as a calibration check; with 12 synthetic queries that is
a sanity check, not statistical calibration. The UI always shows the breakdown next to the score.

## Known failure modes

- **Historical incident outranks the runbook** (EVAL-02, -04, -05): a resolved incident with the
  same symptoms scores higher than the runbook for its category. Both are relevant, so recall is
  unaffected, but MRR drops. Possible fixes: a source-type prior, or a cross-encoder reranker.
- **Generic chunks score well**: sections such as *Scope* match many queries. Precision rather
  than recall suffers.
- **LLM picks a plausible but wrong hypothesis** while citing real sources: citation validation
  cannot catch this; confidence may still be Medium. The follow-up flow (engineer findings →
  re-investigation) is the mitigation, and the evaluation report lists such cases.
