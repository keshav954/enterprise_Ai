"""
Tests for Knowledge Base REST API endpoints.
"""
import io

from fastapi.testclient import TestClient

from app.main import app
from app.rag import document_loader

client = TestClient(app)


def test_empty_knowledge_base_by_default():
    res_stats = client.get("/knowledge-base/stats")
    assert res_stats.status_code == 200
    stats = res_stats.json()
    assert stats["documents"] == 0
    assert stats["chunks"] == 0
    assert stats["sources"] == []

    res_docs = client.get("/knowledge-base/documents")
    assert res_docs.status_code == 200
    docs = res_docs.json()
    assert docs["total"] == 0
    assert docs["documents"] == []


def test_seed_sample_data_copies_samples(tmp_path, monkeypatch):
    from app.config.settings import settings
    from app.rag.rag_service import seed_sample_data
    from tests.conftest import PROJECT_ROOT

    kb_dir = tmp_path / "seeded_kb"
    ws_dir = tmp_path / "seeded_ws"

    # Disabled by default
    monkeypatch.setattr(settings, "seed_sample_data", False)
    monkeypatch.setenv("SEED_SAMPLE_DATA", "0")
    res_off = seed_sample_data(samples_dir=PROJECT_ROOT / "samples", kb_dir=kb_dir, workspace_dir=ws_dir)
    assert res_off["seeded"] is False
    assert not kb_dir.exists()

    # Enabled via SEED_SAMPLE_DATA=1
    monkeypatch.setenv("SEED_SAMPLE_DATA", "1")
    res_on = seed_sample_data(samples_dir=PROJECT_ROOT / "samples", kb_dir=kb_dir, workspace_dir=ws_dir)
    assert res_on["seeded"] is True
    assert res_on["knowledge_base_copied"] >= 5
    assert res_on["workspace_copied"] >= 1
    assert (kb_dir / "company_handbook.md").exists()
    assert (ws_dir / "operations_tasks.csv").exists()


def test_get_knowledge_base_stats(seed_kb_samples):
    res = client.get("/knowledge-base/stats")
    assert res.status_code == 200
    data = res.json()
    assert "documents" in data
    assert "chunks" in data
    assert "sources" in data
    assert data["documents"] >= 1


def test_list_knowledge_base_documents(seed_kb_samples):
    res = client.get("/knowledge-base/documents")
    assert res.status_code == 200
    data = res.json()
    assert "total" in data
    assert "documents" in data
    assert data["total"] >= 1
    filenames = [d["filename"] for d in data["documents"]]
    assert "company_handbook.md" in filenames


def test_upload_document_invalid_extension():
    fake_file = io.BytesIO(b"binary executable payload")
    res = client.post(
        "/knowledge-base/upload",
        files={"file": ("malicious.exe", fake_file, "application/octet-stream")},
    )
    assert res.status_code == 400
    assert "Unsupported file type" in res.json()["detail"]


def test_upload_document_valid(monkeypatch):
    from unittest.mock import MagicMock

    import numpy as np

    mock_model = MagicMock()
    mock_model.encode.side_effect = lambda texts, **kw: np.ones((len(texts), 384), dtype=np.float32)
    monkeypatch.setattr("app.rag.vector_store.get_embedding_model", lambda: mock_model)

    test_filename = "test_policy_doc.md"
    test_file_path = document_loader.KNOWLEDGE_BASE_DIR / test_filename
    if test_file_path.exists():
        test_file_path.unlink()

    content = b"# Remote Work Policy\nEmployees may work remotely with manager approval.\n"
    file_obj = io.BytesIO(content)

    try:
        res = client.post(
            "/knowledge-base/upload",
            files={"file": (test_filename, file_obj, "text/markdown")},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "success"
        assert test_filename in data["message"]
        assert test_file_path.exists()
    finally:
        if test_file_path.exists():
            test_file_path.unlink()

