# API Documentation

Base URL `http://localhost:8000`. Interactive OpenAPI docs: `/docs` (Swagger) and `/redoc`.
All bodies are JSON unless noted. Validation errors return **422** with
`{"detail": "...", "errors": [...]}`; unexpected errors return **500** with a generic message (details
go to the server log, never to the client). There is no authentication in the demo — see
[security.md](security.md).

## System

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Database, Ollama LLM, embedding model and vector index status |
| GET | `/api/dashboard` | KPIs, severity/status distributions, top root causes, recent incidents and investigations. Filters: `date_from`, `date_to` (ISO datetime), `severity`, `application`, `status` |
| GET | `/api/analytics` | Volume over time, severity, recurring issues, root causes, resolution time, success / reopening / AI acceptance rates |
| GET | `/api/evaluation` | Latest `evaluation_report.json` (404 if the evaluation has not been run) |
| GET | `/api/settings` | Effective configuration and system status |
| PUT | `/api/settings` | Update runtime settings: `llm_model`, `embedding_model`, `llm_temperature`, `retrieval_top_k`, `relevance_threshold`, `lexical_relevance_threshold`, `hybrid_alpha`, `chunk_size`, `chunk_overlap`, `min_confidence_for_remediation` (range-validated, persisted in SQLite) |
| GET | `/api/audit?limit=100` | Audit log, newest first |

## Chat

### POST `/api/chat/stream` — used by the UI

Request:
```json
{ "message": "Payment app gets ORA-12170 timeouts connecting to Oracle", "conversation_id": null }
```
`message` 1–8000 characters, not blank. Omit `conversation_id` to start a conversation.

Response: `text/event-stream`:
```
event: conversation
data: {"conversation_id": "CONV-F12F17D67F", "title": "Payment app gets ORA-12170…"}

event: user_message
data: {"id": 1, "role": "user", "content": "…", "created_at": "…"}

event: progress
data: {"node": "retrieve_knowledge", "label": "Knowledge retrieval", "elapsed": 3.1, "llm_mode": "ollama"}

event: assistant_message
data: {"id": 2, "role": "assistant", "content": "<markdown>", "meta": { … }}
```
On failure an `event: error` with `{"detail": "…"}` is sent.

### POST `/api/chat`

Same request; waits and returns `{"conversation_id", "user_message", "assistant_message", "incident_id", "investigation_id"}`.

`assistant_message.meta` fields:

| Field | Meaning |
|---|---|
| `type` | `investigation`, `answer`, `clarification`, `remediation_update`, `error` |
| `route` | internal route taken (e.g. `awaiting_approval`, `low_confidence`, `no_knowledge`, `needs_info`) |
| `incident_id`, `investigation_id` | records created or updated |
| `sources[]` | `doc_id`, `title`, `section`, `source_type`, `score`, `label` |
| `root_cause` | `summary`, `hypotheses[]` (`cause`, `category`, `likelihood`, `evidence_doc_ids`, `reasoning`), `invalid_citations_removed` |
| `confidence` | `score`, `level`, `components`, `explanation` |
| `recommendations[]` | `title`, `details`, `type` (diagnostic/remediation), `command`, `procedure_id`, `evidence_doc_ids`, `safety` |
| `approvals[]` | approval ids created for this turn |
| `llm_mode`, `retrieval_mode` | `ollama` / `extractive_fallback`; `hybrid` / `lexical` |
| `warnings[]`, `notes[]` | grounding and safety notices |

### Conversations

| Method | Path | Description |
|---|---|---|
| GET | `/api/chat/history` | Conversations, newest first (`id`, `title`, `updated_at`, `message_count`, `incident_id`) |
| GET | `/api/chat/{conversation_id}` | Conversation with all messages |
| POST | `/api/chat/{conversation_id}/clear` | Delete messages and reset agent memory; incidents are kept |
| DELETE | `/api/chat/{conversation_id}` | Delete the conversation (204) |

## Incidents

| Method | Path | Description |
|---|---|---|
| POST | `/api/incidents` | Create (201). Body below. `start_investigation: true` runs the agent immediately |
| GET | `/api/incidents` | Search/filter: `q`, `severity`, `status`, `application`, `date_from`, `date_to`, `limit` (≤500), `offset`. Returns `{items, total}` |
| GET | `/api/incidents/{id}` | Detail with `events` (history), `investigations`, `approvals` |
| PUT | `/api/incidents/{id}` | Update any of `title`, `description`, `application`, `environment`, `severity`, `status`, `category`, `assigned_team`, `root_cause`, `root_cause_category`. Status changes are recorded in history; reopening increments `reopened_count` |

Create body:
```json
{
  "title": "Checkout latency above 5 seconds",
  "description": "p95 latency rose from 400 ms to 5 s after the 14:00 deployment.",
  "application": "Customer Portal",
  "environment": "Production",
  "severity": "High",
  "category": "Application",
  "assigned_team": "Web Platform",
  "error_codes": ["HTTP-504"],
  "symptoms": ["slow checkout"],
  "start_investigation": false
}
```
Severity: `Critical | High | Medium | Low`. Status: `Open | Investigating | Awaiting Approval |
Resolved | Closed`.

## Investigations

| Method | Path | Description |
|---|---|---|
| POST | `/api/investigations` | `{"incident_id": "INC-1001"}` — run the agent on an existing incident (201) |
| GET | `/api/investigations` | List (id, incident, status, confidence, llm mode, retrieval mode, timestamps) |
| GET | `/api/investigations/{id}` | Full record: 6 stages with status and timings, classification, entities, retrieved docs, historical incidents, root cause, confidence breakdown, recommendations, safety review, verification |

## Knowledge base

| Method | Path | Description |
|---|---|---|
| GET | `/api/knowledge` | Documents with type, application, chunk count, status |
| GET | `/api/knowledge/source-types` | Distinct source types |
| POST | `/api/knowledge/search` | `{"query", "top_k"?, "source_types"?, "include_below_threshold"?}` → hits with `score`, `dense_score`, `lexical_score`, `above_threshold`, `section`, `text`, plus `mode`, `threshold`, `filtered_out` |
| POST | `/api/knowledge/reindex` | Rebuild chunks and vectors for all documents → `{documents, chunks, vector_index, embedding_model, duration_seconds, errors}` |
| POST | `/api/knowledge/upload` | `multipart/form-data`: `file` (required), `title`, `source_type`, `category`, `application`. Allowed: `.md`, `.txt`, `.pdf`, `.json` up to `UPLOAD_MAX_MB`. Returns the created documents (201). Errors: 415 wrong type, 413 too large, 422 invalid content (bad PDF, binary data, non-UTF-8, malformed JSON records) |
| GET | `/api/knowledge/{doc_id}` | Metadata, chunks, related incidents |
| DELETE | `/api/knowledge/{doc_id}` | Delete an uploaded document (204). Sample documents return 403 |

Example:
```bash
curl -s localhost:8000/api/knowledge/search -H 'content-type: application/json' \
  -d '{"query": "ORA-12170 timeout after firewall change", "top_k": 3}'
curl -s localhost:8000/api/knowledge/upload -F file=@runbook.md -F source_type=runbook
```

## Approvals

| Method | Path | Description |
|---|---|---|
| GET | `/api/approvals` | Filters: `status` (`pending`, `approved`, `rejected`, `superseded`), `incident_id` |
| GET | `/api/approvals/{id}` | One approval with evidence, risk, execution result |
| POST | `/api/approvals/{id}/approve` | `{"approver": "jane.doe", "comment": "CHG-1234"}` → records the decision, runs the **simulated** remediation and verification, returns `{approval, incident, assistant_message}` |
| POST | `/api/approvals/{id}/reject` | Same body; records the reason, nothing is executed |

Deciding an approval that is not pending returns **409**; an unknown id returns **404**.
`approver` is 2–120 characters.
