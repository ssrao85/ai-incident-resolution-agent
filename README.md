# AI-Powered IT Incident Resolution Agent

An enterprise-style assistant that helps support engineers investigate production incidents.
An engineer describes a problem in a chat window; a LangGraph agent classifies it, registers an
incident, retrieves runbooks and similar historical incidents (hybrid RAG over ChromaDB + BM25),
proposes root-cause hypotheses with citations and an evidence-based confidence score, recommends
troubleshooting and remediation steps, and routes every state-changing action to a human
approver. Approved actions run as a **simulation only** — nothing is ever executed against a real
system.

Everything runs locally: React + Vite, FastAPI, SQLite, ChromaDB and Ollama (`llama3.1:8b` for
generation, `nomic-embed-text` for embeddings). No cloud API keys are needed.

> **All data in `sample_data/` is synthetic** and was written for this demo: incident IDs, hosts,
> subnets, people and metrics are invented.

| AI chat with investigation | Approval Center |
|---|---|
| ![Chat](docs/screenshots/chat.png) | ![Approvals](docs/screenshots/approvals.png) |
| **Dashboard** | **Investigation** |
| ![Dashboard](docs/screenshots/dashboard.png) | ![Investigation](docs/screenshots/investigation.png) |

## Quick start

```bash
# 1. Ollama with the two models (https://ollama.com/download)
ollama pull llama3.1:8b && ollama pull nomic-embed-text
# 2. Run the app (Docker)
docker compose up -d --build
# 3. Open http://localhost:8080   (API docs: http://localhost:8000/docs)
```

Full setup, deployment options (Docker, local development, cloud VM), a verification checklist
and a 5-minute demo script are in **[DEPLOYMENT.md](DEPLOYMENT.md)**. The interview deck is
[`docs/presentation/AI_Incident_Resolution_Agent.pptx`](docs/presentation/AI_Incident_Resolution_Agent.pptx)
(PDF copy: [`AI_Incident_Resolution_Agent.pdf`](docs/presentation/AI_Incident_Resolution_Agent.pdf)).

## Contents

| Path | What it is |
|---|---|
| `backend/app/agents/` | LangGraph state, nodes, prompts, graph wiring, response builder |
| `backend/app/rag/` | Loader, chunker, Ollama embeddings, ChromaDB store, BM25, hybrid retriever, ingestion |
| `backend/app/services/` | Incidents, chat, approvals, safety policy, simulator, confidence, analytics, audit |
| `backend/app/api/` | FastAPI routers (`/api/chat`, `/api/incidents`, `/api/investigations`, `/api/knowledge`, `/api/approvals`, `/api/dashboard`, `/api/analytics`, `/api/evaluation`, `/api/settings`) |
| `backend/scripts/` | `ingest_knowledge.py`, `run_evaluation.py` |
| `backend/tests/` | Unit, API, RAG, graph and failure-scenario tests (fake LLM/embedder, no Ollama needed) |
| `frontend/src/` | React app: Dashboard, AI Chat, Incidents, Investigation, Knowledge Base, Approval Center, Analytics, Settings |
| `sample_data/` | Synthetic runbooks, resolution procedures, application guide, historical/current incidents, evaluation set |
| `docs/` | Architecture, RAG design, API, security, troubleshooting, evaluation report, interview guide |
| `docs/presentation/` | Interview slide deck (PowerPoint, plus a PDF copy) |
| `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf` | Container deployment (see `DEPLOYMENT.md`) |

## Prerequisites

- Python 3.12
- Node.js 20+ (tested with Node 26) and npm
- [Ollama](https://ollama.com) 0.4+ — about 6 GB of disk for the two models, 8 GB+ RAM (16 GB recommended)

## Setup (local development, without Docker)

1. **Install Ollama** (macOS: download the app from ollama.com, or `brew install ollama`; Linux:
   `curl -fsSL https://ollama.com/install.sh | sh`).
2. **Start the Ollama server** (the desktop app starts it automatically):
   ```bash
   ollama serve
   ```
3. **Pull the models**:
   ```bash
   ollama pull llama3.1:8b
   ollama pull nomic-embed-text
   ```
4. **Create the backend virtual environment**:
   ```bash
   cd backend
   python3.12 -m venv .venv
   source .venv/bin/activate
   ```
5. **Install backend dependencies** (versions are pinned; `requirements-lock.txt` pins every transitive package):
   ```bash
   pip install -r requirements.txt
   ```
6. **Configure (optional)** — all settings have working defaults:
   ```bash
   cp .env.example .env
   ```
7. **Build the knowledge index** (optional — the API also seeds the database and indexes
   `sample_data/` on first start):
   ```bash
   python -m scripts.ingest_knowledge
   ```
8. **Start the API**:
   ```bash
   uvicorn app.main:app --port 8000
   ```
   Check `http://localhost:8000/health` (LLM, embeddings and vector index should report available)
   and the interactive API docs at `http://localhost:8000/docs`.
9. **Install frontend dependencies** (new terminal):
   ```bash
   cd frontend
   npm install
   ```
10. **Start the frontend**:
    ```bash
    npm run dev
    ```
    Open the URL Vite prints (normally `http://localhost:5173`; if that port is taken Vite picks
    5174). Vite proxies `/api` and `/health` to port 8000, so no CORS setup is needed.
11. **Run the tests**:
    ```bash
    cd backend && python -m pytest -q          # 65 tests, no Ollama required
    cd frontend && npm test                     # 11 component tests
    ```
12. **Run the evaluation** (needs Ollama):
    ```bash
    cd backend
    python -m scripts.run_evaluation            # retrieval metrics, ~1 minute
    python -m scripts.run_evaluation --agent    # + end-to-end LLM runs, ~15-20 minutes
    ```
    Results appear under **Analytics → RAG evaluation** and in `docs/evaluation_report.md`.

## Choosing the model

The model is configuration, not code. Set `LLM_MODEL` in `backend/.env` or change it on the
**Settings** screen (takes effect on the next message):

| Model | Notes |
|---|---|
| `llama3.1:8b` (default) | ~5 GB, ~60 s per full investigation on an Apple M-series laptop. Good JSON adherence. |
| `qwen2.5:14b` | Stronger reasoning and citation discipline; ~9 GB, needs 16 GB+ RAM, roughly 2× slower. `ollama pull qwen2.5:14b` |
| `qwen2.5:7b`, `mistral-nemo` | Alternatives of similar size to the default. |

If you change `EMBEDDING_MODEL`, re-index (Knowledge Base → Re-index all). Each embedding model
gets its own Chroma collection, so vectors from different models are never mixed.

If Ollama's LLM is unreachable, the agent still answers in **extractive fallback** mode: findings
and steps are copied from retrieved documents and clearly labelled as such (disable with
`ALLOW_EXTRACTIVE_FALLBACK=false`). If embeddings are unreachable, retrieval falls back to BM25.

## End-to-end demo (acceptance flow)

1. Open the app → **AI Chat Assistant** → *New conversation*.
2. Send: *"Our payment application is unable to connect to the Oracle database. Users are
   receiving ORA-12170 connection timeout errors. Please investigate."*
3. Watch the live progress (classification → retrieval → root cause → recommendations → safety).
   The answer shows the new incident (e.g. INC-1006), ranked hypotheses with `[RB-001]`-style
   citations, a confidence score with its breakdown, similar incidents (INC-0978, INC-0970),
   diagnostic steps and any remediation awaiting approval.
4. Follow up with findings: *"I checked: the listener is running and sessions are normal, but
   tnsping from the payment servers in subnet 10.20.4.0/24 times out. There was network
   maintenance last night."* The agent re-investigates the **same** incident; the top hypothesis
   becomes Network / Firewall and it proposes restoring the firewall rule (procedure RES-003,
   High risk). Approvals from the first pass are marked *superseded*.
5. Approve or reject from the chat message or the **Approval Center**. Approval runs the
   simulated procedure and verification ("SIMULATED — not executed") and resolves the incident;
   rejection records the reason and keeps the incident open.
6. Check **Dashboard**, **Incidents** (history timeline), **Investigation** (6-stage timeline,
   evidence, confidence) and **Analytics** (AI acceptance rate, root causes, resolution time).

A guided 10-step version with talking points is in `docs/interview_presentation.md`.

## Documentation

- [DEPLOYMENT.md](DEPLOYMENT.md) — setup, Docker / local / cloud deployment, verification, demo script
- [docs/presentation/AI_Incident_Resolution_Agent.pptx](docs/presentation/AI_Incident_Resolution_Agent.pptx) — 15-minute interview deck
- [docs/architecture.md](docs/architecture.md) — components, LangGraph workflow, data model, request flow
- [docs/rag_design.md](docs/rag_design.md) — chunking, hybrid scoring, thresholds, citations, confidence formula
- [docs/api_documentation.md](docs/api_documentation.md) — every endpoint with examples
- [docs/security.md](docs/security.md) — demo vs. production, RBAC requirements, approval enforcement
- [docs/troubleshooting.md](docs/troubleshooting.md) — common problems and fixes
- [docs/evaluation_report.md](docs/evaluation_report.md) — latest measured results and failure analysis
- [docs/interview_presentation.md](docs/interview_presentation.md) — 15-minute run of show, demo script, challenges, DataRobot vision, Q&A

## Known limitations

- Single-user demo: no authentication; the approver name is chosen on the Settings screen. RBAC
  is a documented production requirement (see `docs/security.md`).
- An 8B local model sometimes ranks a plausible-but-wrong hypothesis first or omits a citation;
  the grounding checks remove invented citations and the confidence score drops, but they do not
  make the model right. The evaluation report lists real failures.
- The knowledge base is small (27 documents). Thresholds were tuned on it; a larger corpus needs
  re-tuning with `run_evaluation.py`.
- Remediation execution is simulated by design.
