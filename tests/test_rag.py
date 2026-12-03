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
    assert stats["chunks"] >= 1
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
