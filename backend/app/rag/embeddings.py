"""Step 5: embeddings with Ollama (nomic-embed-text by default).

nomic-embed-text is trained with task prefixes; documents are embedded with
``search_document:`` and queries with ``search_query:``. Using the prefixes measurably
improves retrieval for this model, so they are applied whenever the model name contains
"nomic".
"""
from __future__ import annotations

import logging

import httpx

from app.config import cfg, get_settings

logger = logging.getLogger(__name__)


class EmbeddingUnavailableError(RuntimeError):
    pass


class OllamaEmbedder:
    def __init__(self, model: str | None = None) -> None:
        self.model = model or cfg("embedding_model")
        self._nomic = "nomic" in self.model.lower()

    def _client(self):
        from langchain_ollama import OllamaEmbeddings

        s = get_settings()
        return OllamaEmbeddings(model=self.model, base_url=s.ollama_base_url,
                                client_kwargs={"timeout": s.embedding_timeout_seconds})

    def check(self) -> tuple[bool, str]:
        base = get_settings().ollama_base_url.rstrip("/")
        try:
            resp = httpx.get(f"{base}/api/tags", timeout=3.0)
            resp.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            return False, f"Ollama not reachable at {base} ({type(exc).__name__})"
        names = {m.get("name", "") for m in resp.json().get("models", [])}
        if self.model not in names and f"{self.model}:latest" not in names:
            return False, f"Embedding model '{self.model}' is not pulled (run: ollama pull {self.model})"
        return True, "ok"

    def embed_documents(self, texts: list[str], batch_size: int = 32) -> list[list[float]]:
        ok, reason = self.check()
        if not ok:
            raise EmbeddingUnavailableError(reason)
        prefixed = [f"search_document: {t}" if self._nomic else t for t in texts]
        client = self._client()
        vectors: list[list[float]] = []
        try:
            for i in range(0, len(prefixed), batch_size):
                vectors.extend(client.embed_documents(prefixed[i : i + batch_size]))
        except Exception as exc:  # noqa: BLE001
            raise EmbeddingUnavailableError(f"Embedding failed: {type(exc).__name__}: {str(exc)[:200]}") from exc
        return vectors

    def embed_query(self, text: str) -> list[float]:
        ok, reason = self.check()
        if not ok:
            raise EmbeddingUnavailableError(reason)
        try:
            return self._client().embed_query(f"search_query: {text}" if self._nomic else text)
        except Exception as exc:  # noqa: BLE001
            raise EmbeddingUnavailableError(f"Embedding failed: {type(exc).__name__}: {str(exc)[:200]}") from exc


_embedder_override = None


def get_embedder() -> OllamaEmbedder:
    if _embedder_override is not None:
        return _embedder_override
    return OllamaEmbedder()


def set_embedder(embedder) -> None:
    """Tests can inject a deterministic embedder."""
    global _embedder_override
    _embedder_override = embedder
