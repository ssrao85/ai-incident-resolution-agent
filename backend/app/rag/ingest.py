"""Ingestion pipeline: load -> clean -> chunk -> embed -> store (SQLite chunks + ChromaDB vectors).

Chunks are always written to SQLite (used for BM25 and document details). Vectors are written
to ChromaDB only when the embedding model is reachable; otherwise the manifest records why the
vector index is missing and retrieval runs in lexical-only mode until a re-index succeeds.
"""
from __future__ import annotations

import hashlib
import logging
import time
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import cfg, get_settings
from app.models import KnowledgeChunk, KnowledgeDocument, utcnow
from app.rag.chunker import Chunk, chunk_document
from app.rag.embeddings import EmbeddingUnavailableError, get_embedder
from app.rag.loader import LoadedDocument, discover_sample_documents, load_uploaded_file
from app.rag.retriever import get_retriever
from app.rag.vectorstore import VectorStoreUnavailableError, get_store

logger = logging.getLogger(__name__)


def _upsert_document_row(db: Session, doc: LoadedDocument, chunk_count: int, status: str, error: str | None) -> None:
    row = db.get(KnowledgeDocument, doc.doc_id)
    if row is None:
        row = KnowledgeDocument(id=doc.doc_id)
        db.add(row)
    row.title = doc.title
    row.filename = doc.filename
    row.file_path = doc.file_path
    row.source_type = doc.source_type
    row.category = doc.category
    row.application = doc.application
    row.incident_id = doc.incident_id
    row.related_incidents = doc.related_incidents
    row.error_codes = doc.error_codes
    row.content_hash = hashlib.sha256(doc.text.encode()).hexdigest()
    row.size_bytes = len(doc.text.encode())
    row.chunk_count = chunk_count
    row.status = status
    row.origin = doc.origin
    row.is_synthetic = doc.is_synthetic
    row.error = error
    row.indexed_at = utcnow() if status == "indexed" else row.indexed_at


def _store_chunks(db: Session, chunks: list[Chunk]) -> None:
    for c in chunks:
        db.add(KnowledgeChunk(id=c.chunk_id, doc_id=c.doc_id, chunk_index=c.index, text=c.text, meta=c.metadata))


def _embed_and_store(chunks: list[Chunk]) -> tuple[bool, str]:
    if not chunks:
        return True, "ok"
    model = cfg("embedding_model")
    try:
        vectors = get_embedder().embed_documents([c.text for c in chunks])
        get_store().upsert(model, [c.chunk_id for c in chunks], vectors, [c.text for c in chunks],
                           [c.metadata for c in chunks])
        return True, "ok"
    except (EmbeddingUnavailableError, VectorStoreUnavailableError) as exc:
        logger.warning("vector indexing skipped: %s", exc)
        return False, str(exc)


def collect_documents(db: Session) -> tuple[list[LoadedDocument], list[str]]:
    settings = get_settings()
    errors: list[str] = []
    docs = discover_sample_documents(settings.sample_data_dir)
    uploads = db.execute(select(KnowledgeDocument).where(KnowledgeDocument.origin == "upload")).scalars().all()
    seen_paths: set[str] = set()
    for row in uploads:
        path = Path(row.file_path)
        if row.file_path in seen_paths:
            continue
        seen_paths.add(row.file_path)
        if not path.exists():
            errors.append(f"{row.id}: uploaded file missing ({path.name})")
            continue
        try:
            docs.extend(load_uploaded_file(path, row.id, {"title": row.title, "source_type": row.source_type,
                                                         "category": row.category, "application": row.application}))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{row.id}: {exc}")
    return docs, errors


def reindex_all(db: Session) -> dict:
    """Rebuild the whole knowledge index from sample data and uploaded files."""
    started = time.monotonic()
    chunk_size, overlap = int(cfg("chunk_size")), int(cfg("chunk_overlap"))
    docs, errors = collect_documents(db)
    model = cfg("embedding_model")
    store = get_store()

    db.execute(delete(KnowledgeChunk))
    all_chunks: list[Chunk] = []
    per_doc: dict[str, list[Chunk]] = {}
    for doc in docs:
        try:
            chunks = chunk_document(doc, chunk_size, overlap)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{doc.doc_id}: chunking failed: {exc}")
            _upsert_document_row(db, doc, 0, "failed", str(exc))
            continue
        per_doc[doc.doc_id] = chunks
        all_chunks.extend(chunks)
        _upsert_document_row(db, doc, len(chunks), "indexed", None)
        db.flush()
        _store_chunks(db, chunks)
    db.flush()

    vector_ok, reason = False, ""
    try:
        store.reset(model)
        vector_ok, reason = _embed_and_store(all_chunks)
    except VectorStoreUnavailableError as exc:
        vector_ok, reason = False, str(exc)

    if not vector_ok:
        for doc_id in per_doc:
            row = db.get(KnowledgeDocument, doc_id)
            if row is not None:
                row.error = f"lexical only: {reason}"
    db.commit()

    try:
        store.write_manifest(vector_index_built=vector_ok, embedding_model=model if vector_ok else None,
                             reason=None if vector_ok else reason, chunks=len(all_chunks), documents=len(per_doc),
                             chunk_size=chunk_size, chunk_overlap=overlap)
    except OSError as exc:
        errors.append(f"manifest write failed: {exc}")
    get_retriever().invalidate()
    duration = round(time.monotonic() - started, 2)
    logger.info("reindex documents=%d chunks=%d vector=%s duration=%.1fs", len(per_doc), len(all_chunks), vector_ok, duration)
    return {
        "documents": len(per_doc),
        "chunks": len(all_chunks),
        "vector_index": "built" if vector_ok else f"not built: {reason}",
        "embedding_model": model if vector_ok else None,
        "duration_seconds": duration,
        "errors": errors,
    }


def index_uploaded(db: Session, docs: list[LoadedDocument]) -> dict:
    """Index newly uploaded documents incrementally."""
    chunk_size, overlap = int(cfg("chunk_size")), int(cfg("chunk_overlap"))
    retriever = get_retriever()
    dense_ok, _ = retriever.dense_status()
    model = cfg("embedding_model")
    total = 0
    messages = []
    for doc in docs:
        chunks = chunk_document(doc, chunk_size, overlap)
        db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.doc_id == doc.doc_id))
        _upsert_document_row(db, doc, len(chunks), "indexed", None)
        db.flush()
        _store_chunks(db, chunks)
        if dense_ok:
            get_store().delete_document(model, doc.doc_id)
            ok, reason = _embed_and_store(chunks)
            if not ok:
                db.get(KnowledgeDocument, doc.doc_id).error = f"lexical only: {reason}"
                messages.append(reason)
        else:
            db.get(KnowledgeDocument, doc.doc_id).error = "lexical only: vector index not built (run re-index)"
        total += len(chunks)
    db.commit()
    retriever.invalidate()
    return {"documents": len(docs), "chunks": total, "warnings": messages}


def ensure_index(db: Session) -> dict | None:
    """Build the index on first start, or if chunks are missing.

    Also rebuilds when an earlier start could only build the lexical index (the embedding model
    was not reachable or not pulled yet) and embeddings are available now, so a restart after
    ``ollama pull nomic-embed-text`` upgrades retrieval to hybrid without a manual re-index.
    """
    has_chunks = db.execute(select(KnowledgeChunk.id).limit(1)).first() is not None
    if not has_chunks:
        return reindex_all(db)
    try:
        manifest = get_store().read_manifest()
    except Exception:  # noqa: BLE001 - a missing or unreadable manifest is handled like "not built"
        manifest = {}
    if manifest.get("vector_index_built") and manifest.get("embedding_model") == cfg("embedding_model"):
        return None
    embedder = get_embedder()
    check = getattr(embedder, "check", None)
    ok = check()[0] if callable(check) else True
    if not ok:
        return None
    logger.info("vector index missing or built for another model; embeddings now available, rebuilding")
    return reindex_all(db)
