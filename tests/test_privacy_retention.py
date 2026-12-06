"""
Tests for Phase 1 Task 2: Chat Data Retention Purge, Admin Delete-All, Chat JSON Export,
Strict Cross-Key Isolation, and Privacy Documentation.
"""
import hashlib
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from app.config.settings import settings
from app.main import app, lifespan
from app.memory import memory_service
from app.tools.workflow_tools import create_task_plan
from app.tools.workspace_tools import get_workspace_dir, set_current_key_hash, write_workspace_file

client = TestClient(app)

ADMIN_KEY = "admin-privacy-secret-key-1234567890"
USER_A_KEY = "user-alpha-privacy-key-1234567890"
USER_B_KEY = "user-beta-privacy-key-1234567890"

HASH_A = hashlib.sha256(USER_A_KEY.encode("utf-8")).hexdigest()
HASH_B = hashlib.sha256(USER_B_KEY.encode("utf-8")).hexdigest()


def test_chat_retention_purge_and_zero_keeps_forever(monkeypatch):
    """Older messages beyond CHAT_RETENTION_DAYS are purged; CHAT_RETENTION_DAYS=0 keeps all."""
    memory_service.save_message("sess-old-001", "user", "old prompt", key_hash=HASH_A)
    memory_service.save_message("sess-new-001", "user", "recent prompt", key_hash=HASH_A)

    # Backdate sess-old-001 to 120 days ago
    with closing(memory_service.get_connection()) as conn:
        conn.execute(
            "UPDATE messages SET created_at = datetime('now', '-120 days') WHERE session_id = ?",
            ("sess-old-001",),
        )
        conn.execute(
            "UPDATE sessions SET created_at = datetime('now', '-120 days') WHERE session_id = ?",
            ("sess-old-001",),
        )
        conn.commit()

    # CHAT_RETENTION_DAYS=0 must keep everything forever
    monkeypatch.setattr(settings, "chat_retention_days", 0)
    res_zero = memory_service.purge_expired_messages()
    assert res_zero == {"messages_deleted": 0, "sessions_deleted": 0}
    assert memory_service.get_history("sess-old-001", key_hash=HASH_A) is not None

    # Startup lifespan with CHAT_RETENTION_DAYS=90 purges old messages/sessions while preserving recent
    monkeypatch.setattr(settings, "chat_retention_days", 90)
    with TestClient(app):
        assert lifespan is not None

    assert memory_service.get_history("sess-old-001", key_hash=HASH_A) is None
    assert not memory_service.session_exists("sess-old-001")
    recent_hist = memory_service.get_history("sess-new-001", key_hash=HASH_A)
    assert recent_hist is not None and len(recent_hist) == 1


def test_admin_export_delete_all_and_cross_key_isolation(monkeypatch):
    """Admin can export JSON & delete ALL data for one key without ever touching another key."""
    monkeypatch.setattr(settings, "env", "development")
    monkeypatch.setattr(settings, "app_api_key", f"{USER_A_KEY},{USER_B_KEY}")
    monkeypatch.setattr(settings, "app_admin_keys", ADMIN_KEY)

    admin_hdr = {"Authorization": f"Bearer {ADMIN_KEY}"}
    hdr_a = {"Authorization": f"Bearer {USER_A_KEY}"}
    hdr_b = {"Authorization": f"Bearer {USER_B_KEY}"}

    # Populate User A data: messages, workspace file, workflow
    memory_service.save_message("sess-a-0001", "user", "Alpha question", key_hash=HASH_A)
    memory_service.save_message("sess-a-0001", "model", "Alpha answer", key_hash=HASH_A)
    set_current_key_hash(HASH_A)
    write_workspace_file("alpha_secret.txt", "only alpha")
    alpha_ws = get_workspace_dir()
    assert (alpha_ws / "alpha_secret.txt").exists()
    wf_a = create_task_plan("Alpha task")

    # Populate User B data: messages, workspace file, workflow
    memory_service.save_message("sess-b-0001", "user", "Beta question", key_hash=HASH_B)
    set_current_key_hash(HASH_B)
    write_workspace_file("beta_secret.txt", "only beta")
    beta_ws = get_workspace_dir()
    assert (beta_ws / "beta_secret.txt").exists()
    wf_b = create_task_plan("Beta task")

    # 1. Non-admin users cannot access admin delete-all or admin export for another key
    assert client.delete(f"/privacy/data?key_hash={HASH_B}", headers=hdr_a).status_code == 403
    assert client.get(f"/privacy/export?key_hash={HASH_B}", headers=hdr_a).status_code == 403

    # 2. User B exporting own chats sees ONLY User B's messages (never User A's)
    own_export = client.get("/privacy/my-chats/export", headers=hdr_b)
    assert own_export.status_code == 200
    own_data = own_export.json()
    assert own_data["total_sessions"] == 1
    assert own_data["sessions"][0]["session_id"] == "sess-b-0001"
    assert "Alpha question" not in own_export.text

    # 3. Admin exports User A's chats via key_hash -> gets User A only
    admin_exp = client.get(f"/privacy/export?key_hash={HASH_A}", headers=admin_hdr)
    assert admin_exp.status_code == 200
    exp_json = admin_exp.json()
    assert exp_json["total_sessions"] == 1
    assert exp_json["total_messages"] == 2
    assert exp_json["sessions"][0]["messages"][0]["text"] == "Alpha question"
    assert "Beta question" not in admin_exp.text

    # 4. Admin deletes ALL data for User A via X-Target-Key header
    del_res = client.delete(
        "/privacy/data",
        headers={**admin_hdr, "X-Target-Key": USER_A_KEY},
    )
    assert del_res.status_code == 200
    del_json = del_res.json()
    assert del_json["sessions_deleted"] == 1
    assert del_json["messages_deleted"] == 2
    assert del_json["workflows_deleted"] >= 1
    assert del_json["workspace_deleted"] is True

    # Confirm User A is completely wiped (DB, workspace, workflows)
    assert memory_service.get_history("sess-a-0001", key_hash=HASH_A) is None
    assert not alpha_ws.exists()
    assert client.get(f"/workflows/tasks/{wf_a.task_id}", headers=hdr_a).status_code == 404

    # Confirm User B is 100% untouched
    assert memory_service.get_history("sess-b-0001", key_hash=HASH_B) is not None
    assert (beta_ws / "beta_secret.txt").exists()
    assert client.get(f"/workflows/tasks/{wf_b.task_id}", headers=hdr_b).status_code == 200


def test_privacy_doc_exists_with_placeholders():
    privacy_path = Path(__file__).resolve().parent.parent / "docs" / "PRIVACY.md"
    assert privacy_path.exists()
    text = privacy_path.read_text(encoding="utf-8")
    assert "[COMPANY_NAME]" in text
    assert "[PRIVACY_CONTACT_EMAIL]" in text
    assert "CHAT_RETENTION_DAYS" in text
    assert "/privacy/data" in text
