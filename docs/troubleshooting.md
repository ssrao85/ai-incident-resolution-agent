# Troubleshooting

Start with `curl -s localhost:8000/health | python3 -m json.tool` — it reports the database,
Ollama LLM, embedding model and vector index separately. The sidebar in the UI shows the same
status (LLM / RAG mode).

| Symptom | Likely cause | Fix |
|---|---|---|
| `/health` shows `llm_available: false`, detail *connection refused* | Ollama is not running | `ollama serve` (or start the Ollama app). Check `curl localhost:11434/api/tags`. |
| `llm_available: false`, detail *model not found* | Model not pulled, or `LLM_MODEL` misspelled | `ollama pull llama3.1:8b`; check `ollama list` and the Settings screen. |
| Answers start with **"AI model unavailable — extractive mode"** | The LLM failed or timed out; fallback is on | Fix Ollama (above). For slow machines raise `LLM_TIMEOUT_SECONDS`, or use a smaller model. |
| First message takes much longer than later ones | Ollama is loading the model into memory | Normal (10–30 s once). `ollama ps` shows loaded models. |
| Investigations take > 2 minutes | CPU-only inference or memory pressure | Close other heavy apps; use `llama3.1:8b` rather than a 14B model; lower `LLM_NUM_CTX` to 4096. |
| `retrieval mode: lexical` in the UI | Embedding model or Chroma unavailable | `ollama pull nomic-embed-text`, then Knowledge Base → **Re-index all**. |
| `/health` vector index: *"built with 'X' but the configured embedding model is 'Y'; re-index required"*, or *not built*; or results look off after changing chunk size | Index built with other settings | Re-index (UI, `POST /api/knowledge/reindex` or `python -m scripts.ingest_knowledge`). |
| Search returns nothing for a valid query | All chunks below the relevance threshold | Tick "Show results below the relevance threshold" in Knowledge Base to see scores; lower `relevance_threshold` slightly on the Settings screen, then re-run the evaluation. |
| Agent asks for more details instead of investigating | Report lacks application/symptom, or is very short | Answer the question; it asks at most once, then proceeds with what it has. |
| "Approval APR-xxxx is already approved/rejected" (409) | Decided before, possibly in another tab | Refresh the Approval Center. |
| Approval shows **superseded** | The incident was re-investigated with new findings | Decide the newer approval created by the latest investigation. |
| Upload rejected 415 / 413 / 422 | Wrong extension, file over `UPLOAD_MAX_MB`, PDF without text or invalid, binary/non-UTF-8 text, JSON not a list of incident records | Convert to `.md`/`.txt`, or fix the JSON (`incident_id` `INC-NNNN` and `title` are required). |
| Frontend opens on **5174** instead of 5173 | Another program is using 5173 | Use the URL Vite prints; the API proxy works on any port. To pin a port: `npm run dev -- --port 5180`. |
| Frontend shows "Failed to fetch" / network errors | API not running on 8000 | Start `uvicorn app.main:app --port 8000` from `backend/` with the venv active. |
| `ModuleNotFoundError: app` when running scripts | Run from the wrong directory | Run `python -m scripts.<name>` from `backend/`. |
| `sqlite3.OperationalError: database is locked` | Two API processes share one data directory | Run one API process per `DATA_DIR`. The evaluation uses its own `backend/data_eval`. |
| Want a clean demo state | — | Stop the API, delete `backend/data/`, start the API again (it reseeds and re-indexes). |
| Port 8000 in use | Another process | `lsof -i :8000`; or run on another port and update `frontend/vite.config.js` proxy target. |

## Logs

- API: uvicorn console. Every LLM call logs model and duration; fallbacks (`switching to extractive
  fallback: …`), unparsable LLM output, skipped vector indexing and audit events are logged.
  User text is redacted before it is stored or sent anywhere. Per-node timings are shown in the
  chat progress list and on the Investigation screen.
- Ollama: the console running `ollama serve` (macOS app: `~/.ollama/logs/server.log`).
- Audit trail: Settings → Audit log, or `GET /api/audit`.
