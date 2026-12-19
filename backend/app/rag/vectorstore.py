"""Step 6: ChromaDB vector storage.

We pass our own embeddings (from Ollama), so Chroma is used purely as a persistent
cosine-similarity index with metadata filtering. One collection exists per embedding model
so vectors from different models are never mixed. A small manifest records which model
built the current index.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)


class VectorStoreUnavailableError(RuntimeError):
    pass


def collection_name(model: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", model).strip("_").lower()
    return f"kb_{slug}"[:60]


class ChromaStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path or get_settings().chroma_dir)
        self._client = None
        self._lock = threading.Lock()

    @property
    def manifest_path(self) -> Path:
        return self.path / "manifest.json"

    def client(self):
        if self._client is None:
            try:
                import chromadb
                from chromadb.config import Settings as ChromaSettings

                self.path.mkdir(parents=True, exist_ok=True)
                self._client = chromadb.PersistentClient(
                    path=str(self.path), settings=ChromaSettings(anonymized_telemetry=False, allow_reset=True)
                )
            except Exception as exc:  # noqa: BLE001
                raise VectorStoreUnavailableError(f"ChromaDB unavailable: {type(exc).__name__}: {exc}") from exc
        return self._client

    def _collection(self, model: str, create: bool = True):
        try:
            if create:
                return self.client().get_or_create_collection(
                    name=collection_name(model), metadata={"hnsw:space": "cosine"}, embedding_function=None
                )
            return self.client().get_collection(name=collection_name(model), embedding_function=None)
        except VectorStoreUnavailableError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise VectorStoreUnavailableError(f"ChromaDB collection error: {type(exc).__name__}: {exc}") from exc

    # ------------------------------------------------------------- writes
    def reset(self, model: str) -> None:
        with self._lock:
            try:
                self.client().delete_collection(collection_name(model))
            except VectorStoreUnavailableError:
                raise
            except Exception:  # noqa: BLE001 - collection did not exist
                pass
            self._collection(model)

    def upsert(self, model: str, ids: list[str], embeddings: list[list[float]], documents: list[str],
               metadatas: list[dict[str, Any]]) -> None:
        if not ids:
            return
        clean_meta = [{k: (v if isinstance(v, (str, int, float, bool)) else str(v)) for k, v in m.items()} for m in metadatas]
        with self._lock:
            col = self._collection(model)
            for i in range(0, len(ids), 200):
                col.upsert(ids=ids[i:i + 200], embeddings=embeddings[i:i + 200], documents=documents[i:i + 200],
                           metadatas=clean_meta[i:i + 200])

    def delete_document(self, model: str, doc_id: str) -> None:
        with self._lock:
            try:
                self._collection(model, create=False).delete(where={"doc_id": doc_id})
            except VectorStoreUnavailableError:
                pass

    # -------------------------------------------------------------- reads
    def query(self, model: str, embedding: list[float], n: int, where: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        col = self._collection(model, create=False)
        try:
            res = col.query(query_embeddings=[embedding], n_results=max(1, n), where=where or None,
                            include=["distances", "documents", "metadatas"])
        except Exception as exc:  # noqa: BLE001
            raise VectorStoreUnavailableError(f"ChromaDB query failed: {type(exc).__name__}: {exc}") from exc
        out = []
        for cid, dist, doc, meta in zip(res["ids"][0], res["distances"][0], res["documents"][0], res["metadatas"][0]):
            # cosine distance in [0, 2] -> similarity in [0, 1]
            out.append({"id": cid, "similarity": max(0.0, min(1.0, 1.0 - float(dist))), "text": doc, "metadata": meta})
        return out

    def get_embeddings(self, model: str, ids: list[str]) -> dict[str, list[float]]:
        if not ids:
            return {}
        col = self._collection(model, create=False)
        res = col.get(ids=ids, include=["embeddings"])
        return {cid: list(vec) for cid, vec in zip(res["ids"], res["embeddings"])}

    def count(self, model: str) -> int:
        try:
            return self._collection(model, create=False).count()
        except VectorStoreUnavailableError:
            return 0

    # ----------------------------------------------------------- manifest
    def read_manifest(self) -> dict[str, Any]:
        try:
            return json.loads(self.manifest_path.read_text())
        except Exception:  # noqa: BLE001
            return {}

    def write_manifest(self, **values: Any) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        data = {**values, "built_at": datetime.now(timezone.utc).isoformat()}
        self.manifest_path.write_text(json.dumps(data, indent=2))

    def clear_manifest(self) -> None:
        if self.manifest_path.exists():
            self.manifest_path.unlink()


_store: ChromaStore | None = None


def get_store() -> ChromaStore:
    global _store
    if _store is None:
        _store = ChromaStore()
    return _store


def set_store(store: ChromaStore | None) -> None:
    global _store
    _store = store
