"""RAG retrieval tests (real ChromaDB + SQLite, fake embedder)."""
from app.rag.embeddings import set_embedder
from app.rag.retriever import get_retriever
from app.rag.vectorstore import ChromaStore, VectorStoreUnavailableError, get_store, set_store
from tests.conftest import ORACLE_REPORT, FakeEmbedder


def test_index_built_from_sample_data(client):
    status = client.get("/api/settings").json()["status"]
    assert status["knowledge"]["documents"] >= 27
    assert status["vector_index"]["usable"] is True


def test_oracle_query_retrieves_runbook_and_historical_incident(client):
    res = get_retriever().search(ORACLE_REPORT, top_k=8)
    ids = [h.doc_id for h in res.hits]
    assert res.mode.startswith("hybrid")
    assert "RB-001" in ids and "INC-0978" in ids
    assert all(h.score >= res.threshold for h in res.hits)


def test_identifier_boost_prefers_exact_error_code(client):
    res = get_retriever().search("ORA-01555 snapshot too old", top_k=3)
    assert res.hits[0].doc_id in ("INC-0974", "RB-007", "RES-005")


def test_irrelevant_query_returns_nothing(client):
    res = get_retriever().search("What is a good recipe for sourdough bread?")
    assert res.hits == []
    assert res.filtered_out >= 0


def test_source_type_filter(client):
    res = get_retriever().search(ORACLE_REPORT, source_types=["historical_incident"])
    assert res.hits and all(h.source_type == "historical_incident" for h in res.hits)


def test_lexical_fallback_when_embeddings_unavailable(client, fake_embedder):
    set_embedder(FakeEmbedder(fail=True))
    try:
        res = get_retriever().search(ORACLE_REPORT)
        assert res.mode.startswith("lexical-only")
        assert res.warnings and "Dense retrieval unavailable" in res.warnings[0]
        assert any(h.doc_id == "RB-001" for h in res.hits)
    finally:
        set_embedder(fake_embedder)


def test_lexical_fallback_when_chroma_unavailable(client):
    original = get_store()

    class BrokenStore(ChromaStore):
        def query(self, *a, **k):
            raise VectorStoreUnavailableError("ChromaDB unavailable (simulated)")

    broken = BrokenStore(original.path)
    set_store(broken)
    try:
        res = get_retriever().search(ORACLE_REPORT)
        assert res.mode.startswith("lexical-only")
        assert "ChromaDB unavailable" in res.warnings[0]
        assert res.hits
    finally:
        set_store(original)


def test_search_endpoint(client):
    r = client.post("/api/knowledge/search", json={"query": "listener not running ORA-12541"})
    assert r.status_code == 200
    body = r.json()
    assert body["hits"] and body["hits"][0]["doc_id"] in ("INC-0972", "RB-001", "RES-001")
    assert client.post("/api/knowledge/search", json={"query": "x"}).status_code == 422


def test_restart_upgrades_lexical_only_index_once_embeddings_are_available(client, fake_embedder):
    """First start without the embedding model -> lexical only; a restart after the pull -> hybrid."""
    from app.database import SessionLocal
    from app.rag.ingest import ensure_index, reindex_all

    db = SessionLocal()
    try:
        set_embedder(FakeEmbedder(fail=True))
        reindex_all(db)
        assert get_store().read_manifest()["vector_index_built"] is False
        assert ensure_index(db) is None  # still unavailable: keep the lexical index, no rebuild

        set_embedder(fake_embedder)
        result = ensure_index(db)
        assert result is not None
        assert get_store().read_manifest()["vector_index_built"] is True
        assert ensure_index(db) is None  # already built for this model: nothing to do
        assert get_retriever().search(ORACLE_REPORT).mode.startswith("hybrid")
    finally:
        set_embedder(fake_embedder)
        db.close()
