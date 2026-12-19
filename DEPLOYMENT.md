# Setup, Deployment and Demo Guide

**AI-Powered IT Incident Resolution Agent ("IncidentIQ")**, built as the submission for
the DataRobot *Build an AI Agent* interview assignment.

This guide takes a reviewer from a fresh machine to a running application in about 15 minutes,
most of which is the model download. It covers three ways to run it, how to verify it works, a
5-minute demo script, and how to run the tests and the evaluation.

| | |
|---|---|
| **Code** | https://github.com/ssrao85/ai-incident-resolution-agent |
| **Presentation deck** | [`AI_Incident_Resolution_Agent.pptx`](docs/presentation/AI_Incident_Resolution_Agent.pptx) · [PDF copy](docs/presentation/AI_Incident_Resolution_Agent.pdf) |
| **Speaker guide, demo script and Q&A** | [`docs/interview_presentation.md`](docs/interview_presentation.md) |
| **Architecture** | [`docs/architecture.md`](docs/architecture.md) · [`docs/rag_design.md`](docs/rag_design.md) |
| **Measured results** | [`docs/evaluation_report.md`](docs/evaluation_report.md) |

---

## 1. What you are deploying

```
Browser ──► web (React build served by nginx, :8080)
               │  /api/* and /health proxied, server-sent events unbuffered
               ▼
            api (FastAPI + LangGraph agent, :8000)
               ├─ SQLite         incidents, investigations, approvals, audit, agent checkpoints
               ├─ ChromaDB       vector index (embedded, persisted on a volume)
               └─ Ollama         llama3.1:8b (reasoning) + nomic-embed-text (embeddings)
```

- **No cloud API keys and no secrets** are needed. The LLM runs locally through Ollama.
- **All data in `sample_data/` is synthetic.** On first start the API seeds the database and
  indexes the knowledge base automatically: 27 documents, 89 chunks.
- **Remediation is simulated only.** The application has no code path that executes commands.

## 2. Prerequisites

| Requirement | Notes |
|---|---|
| Machine | 16 GB RAM recommended (8 GB minimum). Apple Silicon or a Linux box with a GPU gives ~60 s per investigation; CPU-only works but is slower. |
| Disk | ~6 GB for the two models, ~3 GB for images or dependencies |
| [Ollama](https://ollama.com/download) 0.4+ | Needed by every option. Docker option C can run it in a container instead. |
| Option A | Docker Desktop (macOS/Windows) or Docker Engine + Compose v2 (Linux) |
| Option B | Python 3.12, Node.js 20+ and npm, git |

Get the code:

```bash
git clone https://github.com/ssrao85/ai-incident-resolution-agent.git
cd ai-incident-resolution-agent
```

Install and prepare Ollama (skip if you use option C):

```bash
# macOS: install the app from https://ollama.com/download (it starts the server itself)
# Linux:
curl -fsSL https://ollama.com/install.sh | sh

ollama pull llama3.1:8b        # ~4.9 GB, the reasoning model
ollama pull nomic-embed-text   # ~0.3 GB, the embedding model
ollama list                    # both should be listed
```

---

## 3. Option A: Docker Compose (recommended, one command)

The app runs in containers and uses the Ollama already running on your machine. On a Mac this
keeps GPU acceleration, which Docker containers on macOS cannot use.

```bash
docker compose up -d --build
```

| Open | URL |
|---|---|
| Application | **http://localhost:8080** |
| API docs (Swagger) | http://localhost:8000/docs |
| Health check | http://localhost:8000/health |

The first build takes 3–5 minutes. The first start takes another 30–60 s while the knowledge
base is embedded.

Common commands:

```bash
docker compose ps                     # status
docker compose logs -f api            # agent / API logs
docker compose down                   # stop (data is kept in the agent-data volume)
docker compose down -v                # stop and delete all data (fresh demo next time)
API_PORT=8001 WEB_PORT=8081 docker compose up -d   # if 8000/8080 are already taken
LLM_MODEL=qwen2.5:14b docker compose up -d         # use a different (pulled) model
```

> **Linux host with Ollama installed natively:** Ollama listens only on 127.0.0.1 by default.
> Let containers reach it with `sudo systemctl edit ollama`, add
> `Environment="OLLAMA_HOST=0.0.0.0"`, then `sudo systemctl restart ollama`. Alternatively use option C.

## 4. Option B: Local development (no Docker)

Terminal 1, the backend:

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt      # exact transitive pins: requirements-lock.txt
cp .env.example .env                 # optional; every setting has a working default
uvicorn app.main:app --port 8000
```

Terminal 2, the frontend:

```bash
cd frontend
npm ci
npm run dev                          # http://localhost:5173 (Vite picks 5174 if 5173 is busy)
```

Vite proxies `/api` and `/health` to port 8000, so no CORS setup is needed.

## 5. Option C: Cloud VM, everything in containers

This works on any Linux VM with Docker, for example AWS EC2, GCP Compute Engine or Azure. Use
at least 4 vCPU and 16 GB RAM; a GPU instance such as `g5.xlarge` or an L4 is much faster.

```bash
# on the VM
sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2 git
sudo usermod -aG docker $USER && newgrp docker
git clone https://github.com/ssrao85/ai-incident-resolution-agent.git
cd ai-incident-resolution-agent

# start Ollama, the API and the web front end in containers
OLLAMA_BASE_URL=http://ollama:11434 docker compose --profile ollama up -d --build
docker compose exec ollama ollama pull llama3.1:8b
docker compose exec ollama ollama pull nomic-embed-text
docker compose restart api           # re-checks the models and builds the vector index
```

Open `http://<vm-public-ip>:8080`. Open only port 8080 in the security group or firewall, and
restrict it to your own IP. The demo has no login (see [`docs/security.md`](docs/security.md)).
For GPU instances, install the NVIDIA Container Toolkit and add a `deploy.resources` GPU
reservation to the `ollama` service.

Production hardening that is deliberately out of scope for the demo, and documented in
`docs/security.md`:
- TLS termination and SSO/OIDC in front of nginx
- RBAC for approvers
- Postgres instead of SQLite, and a managed vector store
- Secrets from a vault
- Centralised logs and metrics

## 6. Verify the deployment

```bash
curl -s http://localhost:8000/health | python3 -m json.tool
```

Expect `"status": "ok"`, `"llm_available": true`, `"embedding_available": true` and
`"vector_index": {"usable": true, ...}`, with 27 documents and 89 chunks.

The left sidebar of the UI should show **LLM: Ollama online** and **RAG: hybrid**.

A quick API-level smoke test:

```bash
curl -s -X POST http://localhost:8000/api/knowledge/search \
  -H 'content-type: application/json' \
  -d '{"query":"ORA-12170 timeout after firewall change"}' | python3 -m json.tool | head -20
```

## 7. Five-minute demo script (the acceptance flow)

1. **AI Chat Assistant → New conversation.** Send:
   > Our payment application is unable to connect to the Oracle database. Users are receiving
   > ORA-12170 connection timeout errors. Please investigate.

   Progress streams as each LangGraph node completes (about 60 s on a laptop). The answer shows
   a new incident (INC-1006), ranked root-cause hypotheses with `[RB-001]`-style citations, a
   confidence score with its breakdown, similar past incidents, and diagnostic steps.
2. **Follow up** in the same chat:
   > I checked: the listener is running and sessions are normal, but tnsping from the payment
   > servers in subnet 10.20.4.0/24 times out. There was network maintenance last night.

   The same incident is re-investigated. Network/Firewall becomes the top hypothesis, and
   restoring the firewall rule (procedure RES-003, High risk) is queued for approval. Fixes for
   lower-ranked causes are shown as *conditional*, and the earlier approval is *superseded*.
3. **Approval Center → Approve.** The simulated procedure and its verification checks run, with
   every step marked *SIMULATED — not executed*, and the incident becomes **Resolved**.
4. **Dashboard / Analytics.** The resolved incident, AI acceptance rate and root-cause
   distribution update. **Analytics → RAG evaluation** shows Precision@5, Recall@5 and MRR.
5. *Optional:* **Knowledge Base** → search "sourdough recipe" returns no results. The agent says
   "I don't know" rather than returning the least-bad document.

## 8. Tests and evaluation

```bash
cd backend && source .venv/bin/activate
python -m pytest -q                         # 65 tests; uses a fake LLM, so no Ollama needed
python -m scripts.run_evaluation            # retrieval metrics, ~1 min (needs Ollama embeddings)
python -m scripts.run_evaluation --agent    # + end-to-end LLM investigations, ~15 min

cd ../frontend
npm test                                    # 11 component tests
npm run build                               # production build
```

Latest results (synthetic set of 12 queries plus 3 off-topic and 3 hallucination tests; a sanity
check, not a benchmark):

| Metric | Result |
|---|---|
| Hybrid retrieval | Precision@5 0.81 · Recall@5 0.94 · MRR 0.875 · off-topic rejected 3/3 |
| Embeddings-only retrieval | Precision@5 0.57 · off-topic rejected **0/3** (why hybrid + threshold) |
| Root-cause accuracy (llama3.1:8b, end to end) | 67% → 92% after prompt fix (tuned on the same set, so optimistic) |
| Hallucination tests | 3/3 answered "not found" |
| Invented citations per investigation | 0.0 (code validates every citation) |

## 9. Configuration

All settings live in environment variables, documented in
[`backend/.env.example`](backend/.env.example). The most useful ones:

| Variable | Default | Purpose |
|---|---|---|
| `LLM_MODEL` | `llama3.1:8b` | Any pulled Ollama chat model, e.g. `qwen2.5:14b` |
| `EMBEDDING_MODEL` | `nomic-embed-text` | Re-index after changing it (Knowledge Base → Re-index all) |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | `http://host.docker.internal:11434` in Docker by default |
| `RELEVANCE_THRESHOLD` | `0.50` | Hybrid score below which retrieved chunks are discarded |
| `MIN_CONFIDENCE_FOR_REMEDIATION` | `0.40` | Below this, only diagnostics are proposed |
| `DATA_DIR` | `./data` (`/data` in Docker) | SQLite, ChromaDB, checkpoints, uploads |

## 10. Troubleshooting

| Symptom | Fix |
|---|---|
| `localhost:8000` shows `{"detail":"Not Found"}` | That is the API. Open the UI at :8080 (Docker) or :5173/:5174 (dev). The API also answers `/` with links to the UI and docs. |
| Sidebar shows *LLM offline* or answers say *extractive mode* | Ollama isn't reachable or the model isn't pulled: `ollama list`, then `ollama pull llama3.1:8b`. In Docker on Linux, see the note in option A. |
| First answer is very slow | The model is loading into memory. Send one warm-up message before a demo. |
| Port already in use | Docker: `API_PORT=8001 WEB_PORT=8081 docker compose up -d`. Dev: Vite picks the next free port. |
| Want a clean demo (incident IDs from INC-1006) | Docker: `docker compose down -v && docker compose up -d`. Dev: stop the API, delete `backend/data/`, start it again. |

More: [`docs/troubleshooting.md`](docs/troubleshooting.md).
