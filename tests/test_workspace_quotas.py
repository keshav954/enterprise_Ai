"""
Regression tests for Task 2 per-key workspace quotas:
- WORKSPACE_MAX_FILES (default 200)
- WORKSPACE_MAX_TOTAL_MB (default 100)
- Refusals on write, append, copy, replace, and knowledge-base upload
- Strict isolation so one key's quota usage never blocks another key
"""
from fastapi.testclient import TestClient

from app.config.settings import settings
from app.main import app
from app.routes import knowledge_base as kb_routes
from app.security.guard import reset_rate_limits
from app.tools.code_tools import replace_text_in_file
from app.tools.workspace_tools import (
    append_workspace_file,
    copy_workspace_item,
    set_current_key_hash,
    write_workspace_file,
)


def test_workspace_file_count_quota_and_key_isolation(monkeypatch, tmp_path):
    ws_root = tmp_path / "ws_quota_files"
    monkeypatch.setattr("app.tools.workspace_tools.WORKSPACE_DIR", ws_root)
    monkeypatch.setattr(settings, "workspace_max_files", 2)
    monkeypatch.setattr(settings, "workspace_max_total_mb", 100)

    # Key A uses all 2 allowed file slots
    set_current_key_hash("quota_user_a_hash")
    assert "Successfully wrote" in write_workspace_file("f1.txt", "first")
    assert "Successfully wrote" in write_workspace_file("f2.txt", "second")

    # Overwriting existing file stays within file count quota
    assert "Successfully wrote" in write_workspace_file("f1.txt", "first-updated")

    # Creating a 3rd file via write, append, or copy is refused clearly
    res_write = write_workspace_file("f3.txt", "third")
    assert "Quota Exceeded" in res_write
    res_append = append_workspace_file("f3_new.txt", "new")
    assert "Quota Exceeded" in res_append
    res_copy = copy_workspace_item("f1.txt", "f1_copy.txt")
    assert "Quota Exceeded" in res_copy

    # Key B is completely unaffected by Key A reaching its limit
    set_current_key_hash("quota_user_b_hash")
    assert "Successfully wrote" in write_workspace_file("b1.txt", "hello from B")
    assert "Successfully wrote" in write_workspace_file("b2.txt", "second from B")


def test_workspace_total_mb_quota_and_upload_limit(monkeypatch, tmp_path):
    ws_root = tmp_path / "ws_quota_mb"
    monkeypatch.setattr("app.tools.workspace_tools.WORKSPACE_DIR", ws_root)
    monkeypatch.setattr(settings, "workspace_max_files", 200)
    monkeypatch.setattr(settings, "workspace_max_total_mb", 1)

    set_current_key_hash("quota_mb_user_a")
    chunk_600kb = "a" * (600 * 1024)
    assert "Successfully wrote" in write_workspace_file("big1.txt", chunk_600kb)

    # Second 600 KB file would bring total to ~1.17 MB > 1 MB quota
    res_write_2 = write_workspace_file("big2.txt", chunk_600kb)
    assert "Quota Exceeded" in res_write_2
    assert "storage limit" in res_write_2.lower()

    res_copy = copy_workspace_item("big1.txt", "big1_copy.txt")
    assert "Quota Exceeded" in res_copy

    # Growing an existing file past 1 MB total via replace_text_in_file is refused
    assert "Successfully wrote" in write_workspace_file("small.txt", "MARKER")
    res_replace = replace_text_in_file("small.txt", "MARKER", "x" * (500 * 1024))
    assert "Quota Exceeded" in res_replace

    # Different key still has full 1 MB budget
    set_current_key_hash("quota_mb_user_b")
    assert "Successfully wrote" in write_workspace_file("b_big1.txt", chunk_600kb)

    # Knowledge-base upload also enforces file-count / storage quota
    reset_rate_limits()
    kb_dir = tmp_path / "kb_quota"
    kb_dir.mkdir(parents=True, exist_ok=True)
    (kb_dir / "existing1.md").write_text("existing doc", encoding="utf-8")
    monkeypatch.setattr(kb_routes, "KNOWLEDGE_BASE_DIR", kb_dir)
    monkeypatch.setattr(settings, "workspace_max_files", 1)
    monkeypatch.setattr(settings, "app_api_key", "")
    monkeypatch.setattr(settings, "app_admin_keys", "")

    client = TestClient(app)
    res_upload = client.post(
        "/knowledge-base/upload",
        files={"file": ("overflow.txt", b"extra content", "text/plain")},
    )
    assert res_upload.status_code == 413
    assert "Quota Exceeded" in res_upload.json()["detail"]
