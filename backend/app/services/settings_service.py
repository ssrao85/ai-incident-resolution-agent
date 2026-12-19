"""Runtime settings persistence and system status reporting."""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import RUNTIME_KEYS, effective_runtime_settings, get_settings, set_overrides
from app.models import AppSetting, KnowledgeChunk, KnowledgeDocument
from app.rag.embeddings import get_embedder
from app.rag.retriever import get_retriever
from app.rag.vectorstore import get_store
from app.services.llm import get_llm_client


def load_overrides(db: Session) -> None:
    values: dict[str, Any] = {}
    for row in db.execute(select(AppSetting)).scalars().all():
        if row.key in RUNTIME_KEYS:
            values[row.key] = RUNTIME_KEYS[row.key](json.loads(row.value))
    set_overrides(values)


def save_overrides(db: Session, values: dict[str, Any]) -> dict[str, Any]:
    clean = {k: RUNTIME_KEYS[k](v) for k, v in values.items() if k in RUNTIME_KEYS and v is not None}
    if "chunk_size" in clean or "chunk_overlap" in clean:
        size = clean.get("chunk_size", effective_runtime_settings()["chunk_size"])
        overlap = clean.get("chunk_overlap", effective_runtime_settings()["chunk_overlap"])
        if overlap >= size:
            raise ValueError("chunk_overlap must be smaller than chunk_size")
    for k, v in clean.items():
        row = db.get(AppSetting, k)
        if row is None:
            db.add(AppSetting(key=k, value=json.dumps(v)))
        else:
            row.value = json.dumps(v)
    db.commit()
    set_overrides(clean)
    client = get_llm_client()
    if hasattr(client, "invalidate"):
        client.invalidate()
    get_retriever().invalidate()
    return effective_runtime_settings()


def system_status(db: Session) -> dict[str, Any]:
    s = get_settings()
    llm_ok, llm_reason = get_llm_client().available()
    emb_ok, emb_reason = get_embedder().check()
    dense_ok, dense_reason = get_retriever().dense_status()
    manifest = get_store().read_manifest()
    return {
        "ollama": {"base_url": s.ollama_base_url, "llm_available": llm_ok, "llm_detail": llm_reason,
                   "embedding_available": emb_ok, "embedding_detail": emb_reason},
        "vector_index": {"usable": dense_ok, "detail": dense_reason, "manifest": manifest},
        "knowledge": {"documents": db.execute(select(func.count()).select_from(KnowledgeDocument)).scalar_one(),
                      "chunks": db.execute(select(func.count()).select_from(KnowledgeChunk)).scalar_one()},
        "mode": {"llm": "ollama" if llm_ok else ("extractive_fallback" if effective_runtime_settings()["allow_extractive_fallback"] else "unavailable"),
                 "retrieval": "hybrid" if dense_ok else "lexical-only"},
        "environment": s.app_env,
    }
