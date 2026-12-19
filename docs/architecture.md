# Architecture

## Components

```
┌──────────────────────────── React + Vite (frontend/) ─────────────────────────────┐
│ Dashboard · AI Chat · Incidents · Investigation · Knowledge Base · Approvals ·     │
│ Analytics · Settings          services/api.js (fetch + SSE stream parser)          │
└───────────────────────────────────────┬────────────────────────────────────────────┘
                                        │ /api/*  (Vite dev proxy → :8000)
┌───────────────────────────── FastAPI (backend/app) ────────────────────────────────┐
│ api/        routers + Pydantic validation (schemas.py), 422/500 handlers            │
│ services/   chat_service · incident_service · approval_service · analytics ·        │
│             safety (policy) · simulator · confidence · audit · settings             │
│ agents/     LangGraph StateGraph (graph.py) · nodes.py · prompts.py · response.py   │
│ rag/        loader → chunker → embeddings → vectorstore (Chroma) + lexical (BM25)   │
│             → retriever (hybrid scoring, threshold, per-doc cap)                    │
└───────┬───────────────────────┬──────────────────────────┬─────────────────────────┘
        │                       │                          │
  SQLite app.db           SQLite checkpoints.db      ChromaDB (persistent)      Ollama
  incidents, events,      LangGraph SqliteSaver      one collection per         llama3.1:8b
  conversations,          (thread = conversation)    embedding model            nomic-embed-text
  investigations,
  approvals, audit,
  knowledge docs+chunks,
  settings overrides
```

Design choices:

- **One agent, explicit workflow.** The spec lists many responsibilities (classification,
  retrieval, RCA, recommendation, safety, approval, verification). They are nodes of one LangGraph
  graph with typed state and conditional routing — not separate "agents" pretending to talk to
  each other. Each node is a plain function that can be unit-tested.
- **LLM for judgement, code for control.** The LLM classifies, extracts, reasons about causes and
  drafts steps. Deterministic code decides routing, validates citations, computes confidence,
  applies the safety policy, enforces approval and runs the simulator. A model can never approve
  or execute anything.
- **SQLite as the system of record.** Incidents, investigations and approvals are relational
  rows the UI reads directly. Knowledge chunks are stored in SQLite as well as Chroma, so keyword
  retrieval and source lookup survive a missing or rebuilt vector index.
- **Degrade, don't fail.** Embeddings down → BM25 only. LLM down or timing out → extractive
  fallback (labelled). Each response records `retrieval_mode` and `llm_mode`, shown in the UI.

## LangGraph workflow

```
START ──route_entry──┬─ (approval decision present) ── approved ─→ simulate_remediation ─┐
                     │                               └ rejected ─→ process_rejection ────┤
                     │                                                                   ▼
                     │                                                         verify_resolution
                     └─ classify_incident                                               │
                          │ route_intent                                                │
                          ├─ question / follow_up / chitchat ─→ answer_question ────────┤
                          └─ new_incident / provide_info                                │
                               ▼                                                        │
                          extract_incident_entities                                     │
                               │ route_after_extraction                                 │
                               ├─ needs_info ─→ request_more_information ───────────────┤
                               ▼                                                        │
                          register_incident (create, or update the active incident)     │
                               ▼                                                        │
                          retrieve_knowledge ─→ retrieve_historical_incidents           │
                               │ route_after_retrieval                                  │
                               ├─ no_knowledge ─────────────────────────────────────────┤
                               ▼                                                        │
                          analyze_root_cause (citation validation + confidence)         │
                               │ route_after_rca                                        │
                               ├─ low_confidence ─→ generate_diagnostic_plan ───────────┤
                               ▼                                                        │
                          generate_resolution ─→ safety_review                          │
                               │ route_after_safety                                     │
                               ├─ nothing needs approval ───────────────────────────────┤
                               ▼                                                        │
                          request_human_approval (creates Approval rows; graph ends) ───┤
                                                                                        ▼
                                                                         generate_final_response → END
```

### Nodes

| Node | Responsibility |
|---|---|
| `classify_incident` | LLM intent (new_incident, provide_info, question, follow_up, chitchat) and category / provisional severity. With an active incident, new findings route to re-investigation of that incident. |
| `extract_incident_entities` | LLM extraction of application, environment, error codes, symptoms, hosts. Error codes not present in the user's text are discarded. Asks for missing information at most once. |
| `register_incident` | Creates the incident (or appends "Engineer findings" to the active one), opens an Investigation row, supersedes pending approvals from earlier passes. |
| `retrieve_knowledge` | Hybrid retrieval over runbooks, procedures and guides; labels sources S1…Sn for the prompt. |
| `retrieve_historical_incidents` | Same retriever restricted to historical incidents. |
| `analyze_root_cause` | LLM returns ranked hypotheses with source labels. Code maps labels to documents, removes invented citations, drops hypotheses with no valid evidence, computes the confidence score. |
| `generate_resolution` | Targeted retrieval of procedures for the top hypothesis (named in the prompt), then LLM steps tagged with the hypothesis they address; a remediation whose procedure supports a lower hypothesis is reassigned to it. Commands survive only if they appear verbatim in a cited document; `procedure_id` must be a retrieved procedure. |
| `generate_diagnostic_plan` | Low-confidence path: read-only checks that would discriminate between hypotheses; no remediation. |
| `safety_review` | Deterministic policy per step: blocked (destructive), informational (read-only), requires_approval with Low/Medium/High risk, or conditional (a fix for a lower-ranked hypothesis: shown, not queued). |
| `request_human_approval` | Persists Approval rows (pending) and sets incident status *Awaiting Approval*. The graph run ends here; it does not wait in memory. |
| `simulate_remediation` | Entered when a decision arrives. Re-checks that the approval row is `approved`, then produces a simulated run from the procedure's steps. No commands are executed. |
| `process_rejection` | Records the rejection and reason; marks the action not executed. |
| `verify_resolution` | Simulated verification checks from the procedure's *Verification* section; while any approval is pending, reports what is still awaiting a decision; with at least one simulated success, resolves the incident; if every action was rejected, returns the incident to *Investigating*. |
| `answer_question` | Grounded Q&A over retrieval results and conversation context; INC-ids are looked up in the database (unknown ids are reported as not found). |
| `generate_final_response` | Builds markdown and structured `meta` (sources, hypotheses, confidence, recommendations, approvals, warnings). |

### State and persistence

`AgentState` (TypedDict) carries messages, intent, entities, incident/investigation ids,
retrieval results with source labels, hypotheses, confidence, recommendations, safety results,
approval decision and response fields. Per-turn fields are reset at the start of each message so
stale results never leak into a later turn.

The graph is compiled with a **SqliteSaver checkpointer**; `thread_id` is the conversation id.
Follow-up messages therefore see the earlier conversation and active incident, and an approval
decision made hours later (from the Approval Center) resumes the same thread with `decision` set,
which `route_entry` sends straight to simulation or rejection. A per-thread lock serialises
concurrent turns on one conversation.

Investigation stage status (pending → running → completed / waiting / skipped / failed) is written
to SQLite by each node, so the Investigation screen and SSE progress show real progress.

## Request flows

**Chat message** — `POST /api/chat/stream` → `chat_service.run_turn_events` stores the user
message, invokes the graph with `stream_mode="updates"`, emits one `progress` SSE event per
completed node, then stores and emits the `assistant_message` with its `meta`.

**Approval decision** — `POST /api/approvals/{id}/approve|reject` → `approval_service.decide`
validates state (409 if already decided), records decision, approver and audit entry, commits,
then resumes the conversation's graph thread. The resulting assistant message is appended to the
original conversation.

**Manual incident** — `POST /api/incidents` with `start_investigation=true` creates a
conversation for the incident and runs the same graph, so manual and chat-reported incidents
produce identical investigations.

## Data model (SQLite)

| Table | Key fields |
|---|---|
| `incidents` | id (INC-xxxx), title, description, application, environment, severity, status, category, error_codes, symptoms, assigned_team, root_cause, root_cause_category, reopened_count, source (seed/chat/manual), timestamps |
| `incident_events` | incident_id, event_type, from/to values, actor, note — the history timeline |
| `conversations`, `messages` | chat history; `messages.meta` holds the structured agent output |
| `investigations` | id (INV-xxxx), stages, classification, entities, retrieved docs, historical incidents, root cause, confidence + breakdown, recommendations, safety review, verification, retrieval_mode, llm_mode, error |
| `approvals` | id (APR-xxxx), action, procedure_id, risk_level, evidence, status (pending/approved/rejected/superseded), approver, comment, execution_status, execution_result |
| `knowledge_documents`, `knowledge_chunks` | document metadata and chunk text (BM25 source of truth) |
| `audit_logs` | actor, action, entity, details (redacted) |
| `app_settings` | runtime overrides from the Settings screen |

## Frontend

React 19 with React Router (lazy-loaded routes), Recharts for charts, react-markdown for agent
answers. `useApi` handles loading/error/refresh state; the chat uses a streaming fetch parser for
SSE. Charts follow one palette: severity uses fixed status colours with text labels, single
measures use one blue, every chart has a table view. The left sidebar shows live LLM/RAG status
and the pending-approval count.
