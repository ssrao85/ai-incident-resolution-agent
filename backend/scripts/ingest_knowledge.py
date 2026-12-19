"""Rebuild the knowledge index from sample_data/ (and previously uploaded files).

Usage (from backend/):  python -m scripts.ingest_knowledge
Same operation as POST /api/knowledge/reindex or "Re-index all" in the Knowledge Base screen.
Requires Ollama with the embedding model for the vector index; without it, chunks are still
stored in SQLite and lexical (BM25) retrieval keeps working.
"""
from __future__ import annotations

import json

from app.database import SessionLocal, init_db
from app.rag.ingest import reindex_all
from app.services.seed import seed_incidents


def main() -> None:
    init_db()
    db = SessionLocal()
    try:
        seed_incidents(db)
        result = reindex_all(db)
    finally:
        db.close()
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
