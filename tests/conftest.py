"""
Shared pytest fixtures for Enterprise AI Employee tests.
"""
import shutil
from pathlib import Path

import pytest

from app.config.settings import settings
from app.memory import memory_service

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _isolate_test_environment(monkeypatch, tmp_path):
    """
    Redirect all file-based operations, directories, and databases to tmp_path
    so tests never write to real workspace/, knowledge_base/, reports/, or data/.
    """
    # 1. Database isolation
    db_file = tmp_path / "test_memory.db"
    memory_service.set_db_path(db_file)
    monkeypatch.setattr(settings, "memory_db_path", str(db_file))

    # 2. Vector store isolation
    test_vectors = tmp_path / "data" / "vectors"
    test_vectors.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("app.rag.vector_store.VECTOR_STORE_DIR", test_vectors)

    # 3. Workspace isolation
    test_workspace = tmp_path / "workspace"
    test_workspace.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("app.tools.workspace_tools.WORKSPACE_DIR", test_workspace)

    # 4. Reports & charts isolation
    test_reports = tmp_path / "reports"
    test_charts = test_reports / "charts"
    test_charts.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("app.tools.data_tools.REPORTS_DIR", test_reports)
    monkeypatch.setattr("app.tools.data_tools.CHARTS_DIR", test_charts)

    # 5. Knowledge base isolation (empty by default, matching production)
    test_kb = tmp_path / "knowledge_base"
    test_kb.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("app.rag.document_loader.KNOWLEDGE_BASE_DIR", test_kb)
    monkeypatch.setattr("app.rag.rag_service.KNOWLEDGE_BASE_DIR", test_kb)
    monkeypatch.setattr("app.routes.knowledge_base.KNOWLEDGE_BASE_DIR", test_kb)

    # 6. Seed datasets for test workspaces from tests/fixtures
    fixtures_dir = PROJECT_ROOT / "tests" / "fixtures"
    dev_workspace = test_workspace / "dev_default"
    dev_workspace.mkdir(parents=True, exist_ok=True)
    if fixtures_dir.exists():
        for fixture_file in fixtures_dir.glob("*"):
            if fixture_file.is_file():
                shutil.copy2(fixture_file, dev_workspace / fixture_file.name)

    # 7. Defaults for deterministic, offline testing
    monkeypatch.setattr(settings, "env", "development")
    monkeypatch.setattr(settings, "gemini_fake", True)
    monkeypatch.setenv("GEMINI_FAKE", "1")
    monkeypatch.setattr(settings, "seed_sample_data", False)
    monkeypatch.setenv("SEED_SAMPLE_DATA", "0")
    monkeypatch.setattr(settings, "app_api_key", "")
    monkeypatch.delenv("APP_API_KEY", raising=False)
    monkeypatch.setattr(settings, "app_admin_keys", "")
    monkeypatch.delenv("APP_ADMIN_KEYS", raising=False)

    from app.security.guard import current_admin_status, reset_rate_limits, set_current_admin
    from app.tools.workflow_tools import _WORKFLOWS
    from app.tools.workspace_tools import (
        current_key_hash,
        in_agent_execution,
        set_agent_execution,
        set_current_key_hash,
    )

    _WORKFLOWS.clear()
    reset_rate_limits()
    tok_hash = set_current_key_hash("dev_default")
    tok_admin = set_current_admin(True)
    tok_agent = set_agent_execution(False)
    try:
        yield
    finally:
        in_agent_execution.reset(tok_agent)
        current_admin_status.reset(tok_admin)
        current_key_hash.reset(tok_hash)
        _WORKFLOWS.clear()
        reset_rate_limits()


@pytest.fixture
def seed_kb_samples():
    """Copy sample documents from samples/knowledge_base into the isolated test KB."""
    from app.rag import document_loader

    samples_kb = PROJECT_ROOT / "samples" / "knowledge_base"
    target_kb = document_loader.KNOWLEDGE_BASE_DIR
    target_kb.mkdir(parents=True, exist_ok=True)
    if samples_kb.exists():
        for f in samples_kb.glob("*"):
            if f.is_file() and not f.name.startswith("."):
                shutil.copy2(f, target_kb / f.name)
    return target_kb
