"""Step 7: hybrid retrieval with relevance filtering.

score = alpha * dense_cosine_similarity + (1 - alpha) * normalised_bm25  (+ identifier boost)

* dense similarity comes from ChromaDB (cosine) over Ollama embeddings,
* normalised BM25 (see lexical.py) is in [0, 1] and query-length independent,
* identifier boost (+0.10, capped at 1.0) when an exact identifier from the query such as
  ORA-12170 or INC-0978 appears in the chunk or its metadata.

Chunks below the threshold are dropped, so an unrelated question returns no sources rather
than the "least bad" ones. At most two chunks per document are returned to keep sources
diverse. If the embedding model or ChromaDB is unavailable the retriever degrades to
lexical-only scoring and says so in ``mode``.
"""
from __future__ import annotations

import logging
import math
import re
import threading
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select

from app.config import cfg
from app.database import SessionLocal
from app.models import KnowledgeChunk
from app.rag.embeddings import EmbeddingUnavailableError, get_embedder
from app.rag.lexical import BM25Index
from app.rag.vectorstore import VectorStoreUnavailableError, get_store

logger = logging.getLogger(__name__)

IDENTIFIER_RE = re.compile(
    r"\b(?:ORA|TNS|UCP|RMAN|SAML)-\d{2,5}\b|\bINC-\d{4}\b|\b(?:RB|RES|APP)-\d{3}\b|\bHTTP[- ]?\d{3}\b|"
    r"\bE(?:TIMEDOUT|CONNREFUSED|CONNRESET)\b",
    re.I,
)
IDENTIFIER_BOOST = 0.10
MAX_CHUNKS_PER_DOC = 2


def extract_identifiers(text: str) -> set[str]:
    return {m.group(0).upper().replace(" ", "-") for m in IDENTIFIER_RE.finditer(text)}


@dataclass
class Hit:
    chunk_id: str
    doc_id: str
    title: str
    source_type: str
    section: str | None
    text: str
    score: float
    dense_score: float | None
    lexical_score: float
    above_threshold: bool
    metadata: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "title": self.title,
            "source_type": self.source_type,
            "section": self.section,
            "text": self.text,
            "score": round(self.score, 4),
            "dense_score": None if self.dense_score is None else round(self.dense_score, 4),
            "lexical_score": round(self.lexical_score, 4),
            "above_threshold": self.above_threshold,
            "metadata": self.metadata,
        }


@dataclass
class RetrievalResult:
    query: str
    mode: str
    threshold: float
    hits: list[Hit]
    filtered_out: int = 0
    warnings: list[str] = field(default_factory=list)


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


class KnowledgeRetriever:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._chunks: dict[str, dict[str, Any]] | None = None
        self._bm25: BM25Index | None = None

    def invalidate(self) -> None:
        with self._lock:
            self._chunks = None
            self._bm25 = None

    def _corpus(self) -> tuple[dict[str, dict[str, Any]], BM25Index]:
        with self._lock:
            if self._chunks is None or self._bm25 is None:
                db = SessionLocal()
                try:
                    rows = db.execute(select(KnowledgeChunk)).scalars().all()
                    self._chunks = {r.id: {"text": r.text, "metadata": dict(r.meta)} for r in rows}
                finally:
                    db.close()
                self._bm25 = BM25Index({cid: c["text"] for cid, c in self._chunks.items()})
            return self._chunks, self._bm25

    def dense_status(self) -> tuple[bool, str]:
        """Is dense retrieval usable right now (index built with the configured model)?"""
        store = get_store()
        manifest = store.read_manifest()
        model = cfg("embedding_model")
        if not manifest.get("vector_index_built"):
            return False, manifest.get("reason") or "vector index has not been built"
        if manifest.get("embedding_model") != model:
            return False, (f"vector index was built with '{manifest.get('embedding_model')}' but the configured "
                           f"embedding model is '{model}'; re-index required")
        return True, "ok"

    def search(self, query: str, top_k: int | None = None, source_types: list[str] | None = None,
               exclude_doc_ids: set[str] | None = None, include_below_threshold: bool = False) -> RetrievalResult:
        top_k = top_k or int(cfg("retrieval_top_k"))
        alpha = float(cfg("hybrid_alpha"))
        chunks, bm25 = self._corpus()
        exclude_doc_ids = exclude_doc_ids or set()
        warnings: list[str] = []

        allowed = {
            cid for cid, c in chunks.items()
            if (not source_types or c["metadata"].get("source_type") in source_types)
            and c["metadata"].get("doc_id") not in exclude_doc_ids
        }
        if not allowed:
            return RetrievalResult(query, "empty-index", 0.0, [], 0, ["knowledge base is empty"])

        lexical = bm25.scores(query, candidates=allowed)

        # ---- dense retrieval --------------------------------------------------------
        dense: dict[str, float] = {}
        dense_ok, reason = self.dense_status()
        if dense_ok:
            try:
                embedder = get_embedder()
                qvec = embedder.embed_query(query)
                where = {"source_type": {"$in": source_types}} if source_types else None
                n = min(len(allowed), max(top_k * 6, 30))
                for row in get_store().query(cfg("embedding_model"), qvec, n, where):
                    if row["id"] in allowed:
                        dense[row["id"]] = row["similarity"]
                # dense similarity for strong lexical candidates the ANN query did not return
                missing = [cid for cid, _ in sorted(lexical.items(), key=lambda kv: -kv[1])[: top_k * 3] if cid not in dense]
                for cid, vec in get_store().get_embeddings(cfg("embedding_model"), missing).items():
                    dense[cid] = max(0.0, _cosine(qvec, vec))
            except (EmbeddingUnavailableError, VectorStoreUnavailableError) as exc:
                dense_ok, reason = False, str(exc)
                dense = {}

        if dense_ok:
            mode = f"hybrid (dense {cfg('embedding_model')} + BM25)"
            threshold = float(cfg("relevance_threshold"))
        else:
            mode = "lexical-only (degraded)"
            threshold = float(cfg("lexical_relevance_threshold"))
            warnings.append(f"Dense retrieval unavailable: {reason}. Using BM25 keyword retrieval only.")

        ids_in_query = extract_identifiers(query)
        candidates = set(dense) | set(lexical)
        scored: list[Hit] = []
        for cid in candidates:
            c = chunks[cid]
            md = c["metadata"]
            lex = lexical.get(cid, 0.0)
            d = dense.get(cid) if dense_ok else None
            score = alpha * (d or 0.0) + (1 - alpha) * lex if dense_ok else lex
            if ids_in_query:
                haystack = (c["text"] + " " + md.get("error_codes", "") + " " + md.get("doc_id", "")).upper()
                if any(i in haystack or i.replace("-", " ") in haystack for i in ids_in_query):
                    score = min(1.0, score + IDENTIFIER_BOOST)
            scored.append(Hit(cid, md.get("doc_id", ""), md.get("title", ""), md.get("source_type", ""),
                              md.get("section"), c["text"], score, d, lex, score >= threshold, md))

        scored.sort(key=lambda h: -h.score)
        kept: list[Hit] = []
        per_doc: dict[str, int] = {}
        filtered = 0
        for h in scored:
            if not h.above_threshold:
                filtered += 1
                if not include_below_threshold:
                    continue
            if per_doc.get(h.doc_id, 0) >= MAX_CHUNKS_PER_DOC:
                continue
            per_doc[h.doc_id] = per_doc.get(h.doc_id, 0) + 1
            kept.append(h)
            if len(kept) >= top_k:
                break
        return RetrievalResult(query, mode, threshold, kept, filtered, warnings)


_retriever: KnowledgeRetriever | None = None


def get_retriever() -> KnowledgeRetriever:
    global _retriever
    if _retriever is None:
        _retriever = KnowledgeRetriever()
    return _retriever
