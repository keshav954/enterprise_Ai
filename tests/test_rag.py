"""
Tests for RAG pipeline (document loader, vector store queries, and stats).
Fast unit tests use a mocked embedding model. Real model tests are marked @pytest.mark.slow.
"""
from typing import List

import numpy as np
import pytest

import app.rag.vector_store as vector_store
from app.rag.document_loader import build_documents, split_text
from app.rag.rag_service import compare_documents, knowledge_base_stats, search_knowledge_base


class MockEmbeddingModel:
    """Fast deterministic embedding double for CI (distinguishes off-topic queries)."""
    def encode(self, texts: List[str], show_progress_bar: bool = False):
        vecs = []
        for text in texts:
            vec = np.zeros(384, dtype=np.float32)
            lower = text.lower()
            if "france" in lower or "capital" in lower or "chocolate cake" in lower:
                vec[1] = 1.0
            else:
                vec[0] = 1.0
            vecs.append(vec)
        return np.vstack(vecs)


def test_split_text_empty():
    assert split_text("") == []
    assert split_text("   ") == []


def test_split_text_short():
    sample = "Enterprise AI Corp was founded in 2024."
    chunks = split_text(sample)
    assert len(chunks) == 1
    assert chunks[0] == sample


def test_split_text_overlapping():
    text = "word " * 400  # 2000 chars
    chunks = split_text(text)
    assert len(chunks) > 1
    for c in chunks:
        assert len(c) <= 1200


def test_build_documents_and_stats(seed_kb_samples):
    docs = build_documents()
    assert isinstance(docs, list)
    assert len(docs) > 0
    first = docs[0]
    assert "source" in first
    assert "chunk_id" in first
    assert "text" in first

    stats = knowledge_base_stats()
    assert stats["documents"] >= 1
    assert stats["chunks"] == 0
    assert stats["index_status"] == "empty_or_building"
    assert any("company_handbook.md" in src for src in stats["sources"])


def test_search_knowledge_base_empty_query():
    res = search_knowledge_base("")
    assert "Please provide a search query" in res


def test_compare_documents(seed_kb_samples):
    res = compare_documents("company_handbook.md", "product_restocking_guide.md")
    assert "Document Comparison" in res
    assert "company_handbook.md" in res
    assert "product_restocking_guide.md" in res


def test_vector_store_with_mock_embedding(monkeypatch, tmp_path, seed_kb_samples):
    """
    RAG indexing and semantic search executes in milliseconds using mock embedding model.
    """
    mock_model = MockEmbeddingModel()
    monkeypatch.setattr(vector_store, "get_embedding_model", lambda: mock_model)

    # Use temporary vector store directory
    test_vectors = tmp_path / "vectors"
    monkeypatch.setattr(vector_store, "VECTOR_STORE_DIR", test_vectors)

    build_res = vector_store.build_vector_index()
    assert build_res["status"] == "success"
    assert build_res["chunks"] > 0
    assert build_res["vector_count"] > 0

    results = vector_store.search_vector_store("company vacation leave policy", top_k=2)
    assert isinstance(results, list)
    assert len(results) > 0
    assert "source" in results[0]
    assert "text" in results[0]


def test_relevance_cutoff_filters_irrelevant_queries(monkeypatch, tmp_path, seed_kb_samples):
    """Relevant queries return matches; irrelevant queries exceed KB_MAX_DISTANCE and return no results."""
    from app.config.settings import settings

    assert settings.kb_max_distance == 0.85
    mock_model = MockEmbeddingModel()
    monkeypatch.setattr(vector_store, "get_embedding_model", lambda: mock_model)
    monkeypatch.setattr(vector_store, "VECTOR_STORE_DIR", tmp_path / "vectors")

    vector_store.build_vector_index()

    rel_results = vector_store.search_vector_store("company leave policy", top_k=3)
    assert len(rel_results) > 0

    irrel_results = vector_store.search_vector_store("What is the capital of France?", top_k=3)
    assert irrel_results == []

    reply = search_knowledge_base("What is the capital of France?")
    assert "No relevant information found" in reply


@pytest.mark.slow
def test_real_embedding_model_search(monkeypatch, tmp_path, seed_kb_samples):
    """
    Integration test using the real SentenceTransformer model (marked slow).
    Verifies real semantic distances pass relevant queries and reject off-topic queries.
    """
    monkeypatch.setattr(vector_store, "VECTOR_STORE_DIR", tmp_path / "vectors_real")
    model = vector_store.get_embedding_model()
    embeddings = model.encode(["test text"], show_progress_bar=False)
    assert len(embeddings) == 1
    assert len(embeddings[0]) == 384

    vector_store.build_vector_index()
    rel = vector_store.search_vector_store("How do we handle product restocking and reorder thresholds?", top_k=3)
    assert len(rel) > 0

    irrel = vector_store.search_vector_store("What is the capital of France?", top_k=3)
    assert irrel == []
    reply = search_knowledge_base("What is the capital of France?")
    assert "No relevant information found" in reply


def test_startup_background_rebuild_and_legacy_chroma_migration(monkeypatch, tmp_path, caplog, seed_kb_samples):
    """
    Old install with data/chroma/ and KB documents but no data/vectors/ triggers a
    single clear log line and rebuilds data/vectors/vectors.sqlite3 in the background.
    """
    import logging
    import time

    mock_model = MockEmbeddingModel()
    monkeypatch.setattr(vector_store, "get_embedding_model", lambda: mock_model)

    legacy_chroma = tmp_path / "old_install" / "data" / "chroma"
    legacy_chroma.mkdir(parents=True, exist_ok=True)
    (legacy_chroma / "chroma.sqlite3").write_text("legacy", encoding="utf-8")

    new_vectors = tmp_path / "old_install" / "data" / "vectors"
    assert not new_vectors.exists()

    monkeypatch.setattr(vector_store, "LEGACY_CHROMA_DIR", legacy_chroma)
    monkeypatch.setattr(vector_store, "VECTOR_STORE_DIR", new_vectors)

    with caplog.at_level(logging.INFO):
        thread = vector_store.startup_vector_index_check()

    assert thread is not None
    thread.join(timeout=5)

    assert (new_vectors / "vectors.sqlite3").exists()
    assert vector_store.vector_store_stats()["total_vectors"] > 0

    rebuild_logs = [r.message for r in caplog.records if "rebuilding index in background" in r.message or "migrating" in r.message or "data/chroma" in r.message]
    assert len(rebuild_logs) == 1

    # Retrieval works immediately on the migrated vector index
    results = vector_store.search_vector_store("company leave policy", top_k=2)
    assert len(results) > 0

    # Calling again when index is already populated must be a no-op
    caplog.clear()
    second_thread = vector_store.startup_vector_index_check()
    assert second_thread is None
    assert not any("rebuilding" in r.message for r in caplog.records)
    time.sleep(0.01)


def test_startup_check_noop_when_kb_empty(monkeypatch, tmp_path):
    """When the knowledge base is empty, startup self-test does not build a vector DB."""
    empty_vectors = tmp_path / "empty_vectors"
    monkeypatch.setattr(vector_store, "VECTOR_STORE_DIR", empty_vectors)
    assert vector_store.startup_vector_index_check() is None
    assert not (empty_vectors / "vectors.sqlite3").exists()
