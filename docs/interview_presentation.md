# Interview Presentation Guide

Companion to the slide deck `docs/presentation/AI_Incident_Resolution_Agent.pptx`. Structured
around the five topics the assignment asks for, in a 15-minute slot.

## 15-minute run of show

| Time | Slide(s) | Topic (assignment wording) | Key message |
|---|---|---|---|
| 0:00–2:00 | 1–4 | **The Problem** | Incident triage burns the first 30–60 minutes of every outage on searching, not fixing. |
| 2:00–5:00 | 5–10 | **Your Solution** — architecture, tools, why | One LangGraph agent; hybrid RAG; *the LLM proposes, code decides*; human approval. |
| 5:00–11:00 | 11–15 | **Live Demo** | Report → grounded investigation → follow-up → approve → resolved on the dashboard. |
| 11:00–13:00 | 16–17 | **Challenges & Learnings** | Measured, not anecdotal: what failed, what fixed it, what is still open. |
| 13:00–15:00 | 18–21 | **The Vision** — DataRobot customer, scale, productize | Same pattern, deployed and governed on DataRobot, for any "triage-then-act" workflow. |

Start the first chat message **at 4:30, while on the architecture or real-run slide** — an investigation
takes ~60 s on a laptop, so it finishes as you switch to the demo.

Verify the product names on the Vision slides against DataRobot's current documentation the day
before the interview; the platform changes quickly.

## Deck notes

- 21 slides. Every slide fades in, and 19 slides build their content automatically (no clicks needed),
  so the deck also works when reviewers open it without you. Run it in PowerPoint Slide Show
  (Keynote and Google Slides may play them differently or not at all).
- Slide 2 is the one-page summary mapped to the assignment's five topics. Slide 5 explains why this
  is an agent (perceive, remember, use tools, reason, act with approval, self-check). Slide 9 shows
  where the time goes in a real run, measured from stored stage timestamps.
- `AI_Incident_Resolution_Agent.pdf` is a static copy for email (no animations or notes).

## Opening story (slide 1, 30 seconds)

Slide 1 opens with a typical outage, told in the present tense. It is the same incident the demo
replays, and INC-0978 in the demo data is the past ticket the agent finds:

> "It is 2:14 AM. Payments start failing with ORA-12170. The on-call engineer digs through
> runbooks, old tickets and chat while customers wait. The cause, a firewall rule removed in last
> night's change, was already written up in a past ticket. The knowledge existed; finding it was
> the problem. I built an agent that does that first pass of investigation, and this is exactly
> the incident I will demo."

It is presented as a scenario, not as a personal anecdote. If you have a real outage you worked,
tell that instead and keep the last sentence.

## 30-second pitch

"When a production incident hits, support engineers spend the first half hour searching runbooks,
old tickets and chat history. I built a local AI agent that does that first pass: you describe the
problem in chat, and a LangGraph workflow classifies it, opens an incident, retrieves the relevant
runbooks and similar past incidents with hybrid search, proposes ranked root causes with citations
and an evidence-based confidence score, and recommends steps. Anything that changes a system goes
to a human approver and, in this demo, is only simulated. Everything runs locally on Ollama, and I
measured retrieval and agent quality with an evaluation set, including where it fails."

## Architecture in one slide

```
React (chat, dashboards, approvals)
   │  SSE progress
FastAPI ── LangGraph StateGraph (SQLite checkpointer, thread = conversation)
   │          classify → extract → register → retrieve KB → retrieve history
   │          → root cause (citation validation, confidence) → resolution / diagnostics
   │          → safety policy → human approval ⟶ (later) simulate → verify → respond
   ├─ Hybrid RAG: ChromaDB (nomic-embed-text) + BM25, threshold, citations
   ├─ SQLite: incidents, investigations, approvals, audit, chunks
   └─ Ollama: llama3.1:8b (configurable)
```

Key message: **the LLM proposes, code decides.** Routing, citation checks, confidence, safety
classification, approval enforcement and the simulator are deterministic code.

## 6-minute demo path (use this in the interview)

1. **AI Chat → New conversation** (started at 4:30). Paste the ORA-12170 report from README
   step 2. While it runs, narrate the streamed progress events — each is a LangGraph node.
2. **Read the answer** (1 min): incident INC-1006 opened automatically, ranked hypotheses with
   `[RB-001]` / `[INC-0978]` citations, confidence with its breakdown, diagnostics vs. remediation.
3. **Follow-up** (1.5 min): paste the tnsping / network-maintenance findings. Same incident is
   re-investigated; top hypothesis moves to Network/Firewall; the firewall-rule fix is queued
   for approval, other fixes shown as *conditional*; the earlier approval is *superseded*.
4. **Approval Center** (1 min): risk level, evidence, linked procedure. Approve. Simulation log —
   every step *SIMULATED — not executed*, verification checks, incident → Resolved.
5. **Dashboard → Analytics → RAG evaluation** (1 min): resolved count and AI acceptance rate
   moved; show Precision@5 / Recall@5 / MRR and hybrid vs dense vs lexical.
6. If time is left: Knowledge Base search for *"sourdough recipe"* → no results ("it says I
   don't know").

**Backup:** if the model is slow or the laptop misbehaves, step through slides 12–15, which
show the same flow with real screenshots, and keep talking. Never wait in silence.

## Full 10-step demo (≈ 12 minutes, for a longer session)

Before: `ollama serve`, then either `docker compose up -d` (UI on :8080) or API on :8000 + `npm run dev`, fresh `backend/data/` for clean IDs. Send
one warm-up message beforehand so the model is loaded.

1. **Dashboard** — KPIs, severity distribution, status, top root causes. "All computed from SQLite;
   the data is synthetic and labelled as such." Show a filter (severity = Critical).
2. **Knowledge Base** — 27 documents, 89 chunks, hybrid mode. Search
   *"ORA-12170 timeout after firewall change"*: RB-001 and INC-0978 on top with scores. Tick
   *show below threshold* to show what the threshold removes. Then search *"sourdough recipe"*:
   no results. "It says *I don't know* instead of returning the least-bad document."
3. **AI Chat → New conversation** — paste the Oracle ORA-12170 report (README step 2). Narrate
   the live progress events as nodes complete.
4. **Read the answer** — incident INC-1006 created; hypotheses with `[RB-001]`, `[INC-0978]`
   citations; confidence with its breakdown ("computed from evidence, not the model's opinion");
   similar historical incidents; diagnostic steps marked informational; any remediation marked
   *awaiting approval*.
5. **Follow-up with findings** — paste the tnsping / network maintenance message. The agent
   re-investigates the *same* incident; the top hypothesis moves to Network / Firewall and it
   proposes restoring the firewall rule (RES-003, High risk). Point at the context panel: the
   earlier rolling-restart approval is now *superseded*.
6. **Ask a question in context** — *"What did we do last time this happened?"* → it answers from
   INC-0978 with a citation. Optionally *"What about INC-9999?"* → "not found", no invention.
7. **Investigation screen** — 6-stage timeline with timings, hypotheses table with evidence,
   confidence breakdown, safety decisions per step.
8. **Approval Center** — risk level, evidence chips, linked procedure. Reject the low-value action
   with a comment, approve the firewall restoration. Show the simulation log: every step
   *SIMULATED — not executed*, verification checks, incident → Resolved.
9. **Dashboard / Analytics** — incident counted as resolved; AI acceptance rate (1 approved,
   1 rejected); root-cause distribution updated. Switch to **RAG evaluation**: Precision@5,
   Recall@5, MRR, hybrid vs dense vs lexical, failure examples.
10. **Resilience** (optional, 1 minute) — Settings → change `llm_model` to a model that is not
    installed and send a message: the answer is clearly labelled *extractive mode* and still
    cites the runbooks. Switch back.

## Numbers to quote

From `docs/evaluation_report.md` (12 synthetic queries, K = 5 — say it is a sanity check, not a
benchmark):

- Hybrid retrieval: Precision@5 0.81, Recall@5 0.94, MRR 0.875, 3/3 out-of-domain queries rejected.
- Dense only: similar recall, but precision 0.57 and **0/3** negatives rejected → the reason for
  hybrid scoring plus a threshold.
- BM25 only: recall 0.21 — paraphrased symptoms need embeddings.
- Agent, end to end with llama3.1:8b: root-cause category accuracy **67% → 92%** after adding
  category definitions to the prompt. Be upfront that this was tuned on the same 12 queries, so
  92% is optimistic. The remaining miss had the right reasoning but the wrong label.
- Hallucination tests 3/3: unknown incident id, a topic not in the knowledge base, and a procedure
  the runbook says does not exist. All answered "not found" instead of inventing content.
- Calibration is not monotonic on 12 cases (High 4/5 correct, Medium 6/6). Say so: the score
  measures evidence strength, and calibrating it needs real feedback data.
- Latency: ~60 s per full investigation on an M-series laptop with an 8B model (≈5 LLM calls).

## Design decisions worth explaining

- **One LangGraph agent, not a fake multi-agent crew.** The workflow is a fixed process with a
  few decision points; a state graph makes it explicit, testable and resumable. Multiple agents
  chatting would add cost and nondeterminism without adding capability here.
- **Approval as a graph re-entry, not a blocking wait.** `request_human_approval` persists the
  approval and the run ends. The decision (minutes or days later) resumes the same checkpointed
  thread. Nothing sits in memory, and a restart loses nothing.
- **Evidence-based confidence.** LLM self-reported confidence is poorly calibrated. The score
  combines retrieval strength, historical match, number of valid citations and specificity, minus
  penalties for invented citations.
- **Grounding enforced after generation.** Prompts ask for citations, but code verifies them:
  invented labels removed, unsupported hypotheses dropped, commands kept only if verbatim in a
  cited document.
- **Graceful degradation.** Embeddings down → BM25. LLM down → extractive answers, labelled.
- **Local models.** Incident data often contains hostnames and customer impact; keeping inference
  local avoids sending it to a third party. The model is configurable.

## Challenges & learnings (slides 16–17)

| Challenge | What I saw | What fixed it | Learning |
|---|---|---|---|
| Wrong root-cause label | Baseline accuracy 67%; the 8B model used *Database Capacity* as a catch-all | One-line definitions of each category in the prompt → 92% | Small models need the taxonomy spelled out; measure before and after |
| Dense retrieval never says "I don't know" | Embeddings-only accepted 0/3 out-of-domain queries | Hybrid BM25 + embeddings with a relevance threshold → 3/3 rejected | Incident text is identifier-heavy; exact match matters |
| Fixes proposed for the wrong cause | After new findings the model still proposed a listener restart for a firewall hypothesis | Code checks which hypothesis the linked procedure supports; others become *conditional*, never queued | Prompting is not a control; put guarantees in code |
| Confidence never high enough | Model's "evidence insufficient" capped confidence → no remediation ever proposed | Evidence-based score (retrieval, history, valid citations, specificity) | Don't trust LLM self-assessment for decisions |
| Calibration | High 4/5 correct, Medium 6/6 — not monotonic | Reported honestly; production needs feedback data | Twelve cases is a sanity check, not a benchmark |

Three takeaways to say out loud: **(1) the LLM proposes, code decides; (2) evaluate retrieval and
the agent separately; (3) human approval is a design feature, not a limitation.**

## The Vision — a DataRobot customer (slides 18–20)

**The pattern generalises.** This agent is *triage → retrieve evidence → reason with citations →
propose an action → human approves → act → verify*. The same loop fits many DataRobot customer
problems:

| Industry | Workflow | Evidence sources | Action needing approval |
|---|---|---|---|
| Any enterprise IT / SRE | Incident triage (this demo) | Runbooks, past tickets, monitoring | Restart, rollback, config change |
| Insurance | Claims triage | Policy wording, prior claims, fraud signals | Approve / route / request documents |
| Banking | Transaction-alert investigation | KYC data, alert history, procedures | Escalate / close alert |
| Manufacturing | Equipment fault diagnosis | Maintenance manuals, sensor history, work orders | Schedule maintenance, order part |
| Telecom | Network outage triage | Topology, change log, past incidents | Reroute, roll back change |

**How it maps onto DataRobot's agentic platform.** The agent is already built with LangGraph,
one of the frameworks DataRobot's open-source agent templates support, so the code moves over
largely as is:

- **Build:** start from DataRobot's LangGraph agent template; keep the graph, prompts and
  safety policy; swap the local Ollama client for the platform's LLM access (or NVIDIA NIM-served
  models) behind the same interface.
- **Deploy:** the template's one-command deployment packages and deploys the agent and its
  app front end, replacing my Docker Compose file.
- **Govern:** add platform guardrails (PII, toxicity, prompt-injection, NeMo Guardrails) in front
  of the model; my deterministic safety policy and approval gate stay as the action guardrail.
- **Monitor:** stream traces and the metrics this app already computes — AI acceptance rate,
  citation correctness, confidence vs. outcome, latency, cost per investigation — as custom
  metrics, with alerts on drift.
- **Integrate:** expose ITSM and monitoring systems (ServiceNow, PagerDuty, Splunk, Datadog)
  as tools via MCP so the agent reads alerts and writes tickets.

**How a Professional Services engagement would scale it (land → expand):**

1. **Weeks 1–2 — Discovery & data:** pick one service line; export 6–12 months of resolved
   tickets and runbooks; agree success metrics (MTTR, first-touch resolution, acceptance rate).
2. **Weeks 3–6 — Pilot:** read-only agent (diagnostics and recommendations only) for one team;
   build the evaluation set from *their* tickets; weekly accuracy review.
3. **Weeks 7–12 — Production:** SSO + RBAC, approval routing by risk and service owner, ITSM
   write-back, monitoring dashboards; then enable low-risk automated actions with approval.
4. **Expand:** new service lines are new knowledge bases plus a few procedures — the graph,
   guardrails and evaluation harness are reused. Package as a solution accelerator.

**Business value to quote (as hypotheses to validate in the pilot, not claims):** less time
searching per incident, faster MTTR, fewer escalations to senior engineers, knowledge retained
when people leave, and a full audit trail for every AI-suggested change.

**What productizing needs beyond this demo:** multi-tenant knowledge bases with access control,
Postgres + managed vector store, queue-based workers, SSO/RBAC, a feedback loop that recalibrates
confidence, an offline evaluation gate on every prompt/model change, and cost tracking.

## Interviewer Q&A

**Why hybrid retrieval instead of just embeddings?**
Incident text is dominated by exact identifiers — ORA-12170, UCP-29, host names — which
embeddings blur. BM25 matches them exactly; embeddings handle paraphrase. The evaluation shows
dense-only accepts every out-of-domain query while hybrid rejects them all at the same threshold.

**How did you choose the chunk size?**
Header-aware first, so each chunk is one runbook section (symptoms, diagnosis, resolution).
1000 characters keeps most sections whole and fits five chunks plus history in an 8k context.
Each chunk is prefixed with "Title > Section" so it carries its context. Historical incidents
are not split, so a symptom is never separated from its root cause.

**How do you prevent hallucinations?**
Four layers: retrieval threshold (no sources → "not in the knowledge base"), labelled sources
with a citation requirement, post-generation citation validation, and verbatim checks for
commands. Hallucinated error codes in extraction are discarded. It is not perfect: the model can
still choose a wrong hypothesis while citing real documents, and the evaluation report shows
cases where that happens.

**How is the confidence score validated?**
It is a documented heuristic. The evaluation groups cases by confidence level and reports
root-cause accuracy per level, which shows whether High actually means more often right. With 12
queries that is a sanity check; in production I would log engineer feedback and fit the weights
(e.g. logistic regression on accepted vs. rejected root causes).

**What happens if the LLM returns invalid JSON?**
JSON mode in Ollama, a tolerant extractor, one retry, then a typed `LLMOutputError`. The node
falls back to extractive output and the response says so; the investigation records `llm_mode`.

**How do you make sure nothing dangerous is executed?**
There is no execution code. The simulator only formats procedure steps and refuses to run unless
the approval row is `approved`. A deterministic policy blocks destructive commands before they
reach the approval queue. Approvals for outdated investigations are superseded.

**Why not let the LLM decide the risk level?**
Risk classification must be predictable and auditable. Keyword rules plus the procedure's
declared risk (taking the higher of the two) are easy to review and test; an LLM could be
talked down by a crafted document.

**How does conversation memory work?**
LangGraph's SqliteSaver checkpoints state per conversation thread. Follow-ups see the active
incident and prior findings; per-turn fields are reset so old retrieval results don't leak in.

**How would you scale this?**
Postgres instead of SQLite; a managed vector store (pgvector, Qdrant) with metadata filters;
a task queue so investigations run in workers; vLLM or a hosted model behind the same client
interface; a cross-encoder reranker; caching of embeddings. The LangGraph checkpointer has a
Postgres implementation, so the workflow code stays the same.

**How would you evaluate in production?**
Track AI acceptance rate, reopening rate and time-to-resolution (already on the Analytics
screen), sample investigations for human grading, and re-run the offline evaluation on every
prompt or model change as a regression gate.

**What would you improve next?**
A reranker for the historical-incident-outranks-runbook failure; more evaluation data from real
(anonymised) tickets; RBAC and SSO; feedback buttons on each hypothesis feeding calibration;
integration with ITSM (ServiceNow/Jira) and monitoring alerts as incident sources.

**Why llama3.1:8b?**
It runs on a 16 GB laptop at usable speed with reliable JSON output. The code is model-agnostic;
`qwen2.5:14b` gives better reasoning if there is RAM for it. The evaluation script makes model
comparisons measurable instead of anecdotal.

**What was the hardest bug?**
Good examples from this build: confidence was capped at 35% whenever the model said "evidence
insufficient" — which an 8B model says often — so real investigations never proposed remediation.
The fix was to treat self-assessment as a small penalty and rely on measurable evidence. Another:
remediation stayed linked to the first hypothesis's procedure after new findings, so I added
targeted procedure retrieval for the top hypothesis and superseding of stale approvals. Even then
the model sometimes labelled a listener restart as the fix for a firewall hypothesis, right after
the engineer said the listener was fine. Prompting alone didn't stop it, so code now checks which
hypothesis the linked procedure actually supports and shows other fixes as *conditional*, never
queued for approval.

**Why should DataRobot customers trust an agent to touch production?**
They shouldn't, by default — that is the design. Read-only first, approval for every change,
deterministic risk policy, simulated execution until a customer opts in per action type, and an
audit log of who approved what on which evidence. Trust is earned with measured acceptance rates.

**How would you measure ROI for a customer?**
Baseline MTTR and time-to-first-diagnosis from their ITSM data before the pilot; compare for the
pilot team vs. a control team; add acceptance rate and escalation rate. Report cost per
investigation (tokens/GPU) against engineer time saved.

## Limitations to state up front

Synthetic, small corpus; single-user demo without authentication; simulated execution; 8B model
quality limits; thresholds tuned on the same small set used for evaluation.
