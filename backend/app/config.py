"""Application configuration.

Static settings come from environment variables (or backend/.env). A small whitelist of
settings can be changed at runtime from the Settings screen; those overrides are stored in
SQLite (table ``app_settings``) and merged on top of the environment values.
"""
from __future__ import annotations

import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "AI Incident Resolution Agent"
    app_env: str = "development"
    log_level: str = "INFO"

    # Storage
    data_dir: Path = BACKEND_DIR / "data"
    database_url: str = ""  # default derived from data_dir
    chroma_dir: Path | None = None
    checkpoint_db: Path | None = None
    upload_dir: Path | None = None
    sample_data_dir: Path = PROJECT_DIR / "sample_data"
    seed_on_startup: bool = True
    ingest_on_startup: bool = True

    # Ollama / models
    ollama_base_url: str = "http://localhost:11434"
    llm_model: str = "llama3.1:8b"
    embedding_model: str = "nomic-embed-text"
    llm_temperature: float = 0.1
    llm_num_ctx: int = 8192
    llm_timeout_seconds: float = 180.0
    embedding_timeout_seconds: float = 60.0
    # When the LLM is unreachable, fall back to clearly labelled extractive results
    # built from retrieved documents (no generated text). Set false to fail instead.
    allow_extractive_fallback: bool = True

    # RAG
    chunk_size: int = 1000
    chunk_overlap: int = 150
    retrieval_top_k: int = 5
    hybrid_alpha: float = 0.7          # weight of dense similarity in the hybrid score
    relevance_threshold: float = 0.50  # minimum hybrid score to keep a chunk
    lexical_relevance_threshold: float = 0.45  # minimum score when only lexical retrieval is available

    # Agent
    min_confidence_for_remediation: float = 0.40

    # Uploads
    upload_max_mb: int = 5

    # API
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174"

    # Demo identity (no authentication in the demo, see docs/security.md)
    default_approver: str = "demo.approver"

    def model_post_init(self, __context: Any) -> None:  # noqa: D401
        self.data_dir = Path(self.data_dir)
        if not self.database_url:
            self.database_url = f"sqlite:///{(self.data_dir / 'app.db').as_posix()}"
        self.chroma_dir = Path(self.chroma_dir) if self.chroma_dir else self.data_dir / "chroma"
        self.checkpoint_db = Path(self.checkpoint_db) if self.checkpoint_db else self.data_dir / "checkpoints.db"
        self.upload_dir = Path(self.upload_dir) if self.upload_dir else self.data_dir / "uploads"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


# ---------------------------------------------------------------------------
# Runtime-editable settings
# ---------------------------------------------------------------------------
RUNTIME_KEYS: dict[str, type] = {
    "llm_model": str,
    "embedding_model": str,
    "llm_temperature": float,
    "retrieval_top_k": int,
    "relevance_threshold": float,
    "lexical_relevance_threshold": float,
    "hybrid_alpha": float,
    "chunk_size": int,
    "chunk_overlap": int,
    "min_confidence_for_remediation": float,
    "allow_extractive_fallback": bool,
}

_overrides: dict[str, Any] = {}
_lock = threading.Lock()


def cfg(key: str) -> Any:
    """Return the effective value of a setting (runtime override or environment)."""
    with _lock:
        if key in _overrides:
            return _overrides[key]
    return getattr(get_settings(), key)


def set_overrides(values: dict[str, Any]) -> None:
    with _lock:
        _overrides.update(values)


def clear_overrides() -> None:
    with _lock:
        _overrides.clear()


def effective_runtime_settings() -> dict[str, Any]:
    return {k: cfg(k) for k in RUNTIME_KEYS}
