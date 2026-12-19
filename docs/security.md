# Security

This is a **local demo**. It implements the safety controls that matter for an AI agent touching
production operations (human approval, no execution, grounding, input validation, redaction) and
documents what a production deployment must add.

## Controls implemented

### Human approval and no execution

- The agent **never executes commands**. There is no code path that runs a shell command, SSH
  session, SQL statement or API call against any system. "Execution" is a simulator that formats
  the steps of the linked resolution procedure and marks each one `SIMULATED — not executed`.
- Every recommended step passes a **deterministic safety policy** (`services/safety.py`), not an
  LLM judgement:
  - *blocked*: destructive patterns (`rm -rf`, `DROP TABLE/DATABASE/…`, `TRUNCATE`, `DELETE FROM`,
    `shutdown abort`, `mkfs`, `kill -9`, disabling the firewall, any-any rules, `chmod 777`, manual
    archive-log deletion). Blocked steps are never offered
    for approval.
  - *informational*: read-only diagnostics (check, verify, query, monitor, …) for an engineer
    to run themselves.
  - *requires_approval*: state-changing actions, with risk Low / Medium / High from keyword rules
    (firewall, routing, failover, DNS → High; restart, resize, config, re-run → Medium) and never
    lower than the linked procedure's declared risk.
  - *conditional*: a state-changing fix for a hypothesis that is **not** the most likely one. It is
    shown to the engineer but never queued for approval. The model's own claim about which
    hypothesis a step addresses is not trusted: if the linked procedure is evidence for a lower-ranked
    hypothesis and was neither cited by nor retrieved for the top one, the step is reassigned.
- Approval is enforced **twice**: the API only accepts a decision for a `pending` approval (409
  otherwise), and the simulator itself raises `ApprovalRequiredError` unless the stored status is
  `approved`. Re-investigating an incident marks older pending approvals `superseded`, so an
  outdated action cannot be approved.
- Every decision records approver, timestamp and comment and is written to the audit log.

### Grounding (limits hallucination impact)

- Answers are built from retrieved sources with labelled citations; citations to sources that were
  not retrieved are removed and penalise confidence; unsupported hypotheses are dropped.
- Commands are kept only if they occur verbatim in a cited document, so the model cannot invent a
  command and present it as a runbook step.
- Error codes the model "extracts" that are not in the user's text are discarded.

### Input validation

- All request bodies are Pydantic models with length limits, enums and patterns (e.g. incident
  ids `^INC-\d{4,}$`); query parameters are bounded (`limit ≤ 500`).
- Uploads (`/api/knowledge/upload`): extension allow-list (`.md .txt .pdf .json`), size limit
  (`UPLOAD_MAX_MB`, default 5), PDF magic-byte check, NUL-byte rejection for text, strict UTF-8,
  JSON schema check for incident records, sanitised file names (no path components), stored under
  the data directory with a generated name. Sample documents cannot be deleted.
- The React UI renders model output with react-markdown without raw HTML, so model output cannot
  inject script.

### Sensitive data

- `redact_sensitive` removes passwords/tokens/API keys (`key: value` forms), bearer tokens,
  `user/password@host` connect strings, credentials in URLs, AWS access key ids and private-key
  blocks. It runs on chat messages, incident fields and engineer findings **before** they are
  stored, logged or sent to the LLM, and on every document during ingestion (uploads included).
- The LLM runs locally in Ollama; no incident data leaves the machine.
- Error responses never include stack traces; details go to the server log.
- Secrets and configuration come from environment variables / `backend/.env` (git-ignored).
  The demo needs no secrets; `.env.example` contains none.

## Not production-ready: required before real use

| Area | Requirement |
|---|---|
| Authentication | SSO (OIDC/SAML) in front of UI and API; the demo approver name on the Settings screen is a convenience, not an identity. |
| Authorisation (RBAC) | Roles such as *viewer*, *engineer* (chat, create incidents), *approver* (decide approvals, scoped by application/risk), *knowledge admin* (upload, re-index, delete), *admin* (settings). High-risk approvals should require a second approver and a change ticket id. An approver must not approve their own request. |
| Audit | Ship audit events to an append-only store (SIEM); include authenticated identity, source IP and request id. |
| Execution | If real automation is ever added: run it in a separate service with its own credentials, per-action allow-lists, change-window checks and dry-run, triggered only by a signed approval event. The LLM must never hold credentials. |
| Data protection | Proper DLP / secret scanning instead of regexes; encryption at rest for the database and vector store; retention policy for chat history. |
| Prompt injection | Uploaded documents are untrusted. Current mitigations: grounding checks and the fact that the model cannot act. Add document provenance/approval for knowledge uploads and output filtering. |
| Transport & hardening | TLS, restricted CORS origins, rate limiting, request size limits at the proxy, dependency scanning, container image with a non-root user. |
| Model governance | Version and evaluate prompts and models (`run_evaluation.py --agent`) before changing them in production; monitor acceptance and reopening rates. |
