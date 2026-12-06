"""
Tests for Phase 2 Task 5: Dynamic Key Management CLI (`app.cli`) & Database Auth Integration.
"""
import hashlib
import logging
from contextlib import closing

from fastapi.testclient import TestClient

from app import cli
from app.config.settings import settings
from app.main import app
from app.memory import memory_service

client = TestClient(app)


def test_cli_keys_create_use_revoke_and_no_plaintext_stored_or_logged(capsys, caplog, monkeypatch):
    """Test creating, listing, using over HTTP, revoking without restart, and verifying plaintext never persists."""
    monkeypatch.setattr(settings, "env", "development")
    monkeypatch.setattr(settings, "app_api_key", "env-base-key-1234567890123456")

    # 1. Create a standard key and an admin key via CLI
    assert cli.main(["keys", "create", "--name", "Customer A"]) == 0
    out_user = capsys.readouterr().out
    raw_user_key = [line.strip() for line in out_user.splitlines() if line.strip().startswith("eai_")][0]

    assert cli.main(["keys", "create", "--name", "Ops Admin", "--admin"]) == 0
    out_admin = capsys.readouterr().out
    raw_admin_key = [line.strip() for line in out_admin.splitlines() if line.strip().startswith("eai_")][0]

    # 2. Verify plaintext keys are NEVER stored in SQLite (only SHA-256 hashes exist)
    with closing(memory_service.get_connection()) as conn:
        rows = conn.execute("SELECT id, name, key_hash, is_admin FROM api_keys ORDER BY id ASC").fetchall()
    assert len(rows) == 2
    assert rows[0]["key_hash"] == hashlib.sha256(raw_user_key.encode("utf-8")).hexdigest()
    assert rows[1]["key_hash"] == hashlib.sha256(raw_admin_key.encode("utf-8")).hexdigest()

    # Check raw DB binary bytes do not contain plaintext key strings anywhere
    db_bytes = Path_read_bytes(memory_service._current_db_path)
    assert raw_user_key.encode("utf-8") not in db_bytes
    assert raw_admin_key.encode("utf-8") not in db_bytes

    # 3. `keys list` never prints plaintext keys
    assert cli.main(["keys", "list"]) == 0
    list_out = capsys.readouterr().out
    assert "Customer A" in list_out
    assert "Ops Admin" in list_out
    assert raw_user_key not in list_out
    assert raw_admin_key not in list_out

    # 4. Both managed DB keys + existing APP_API_KEY work immediately without restart, logging zero secrets
    with caplog.at_level(logging.INFO):
        assert client.get("/tools", headers={"Authorization": "Bearer env-base-key-1234567890123456"}).status_code == 200
        assert client.get("/tools", headers={"Authorization": f"Bearer {raw_user_key}"}).status_code == 200

        st_user = client.get("/auth/status", headers={"Authorization": f"Bearer {raw_user_key}"}).json()
        assert st_user["is_admin"] is False
        assert client.post("/knowledge-base/rebuild", headers={"Authorization": f"Bearer {raw_user_key}"}).status_code == 403

        st_admin = client.get("/auth/status", headers={"Authorization": f"Bearer {raw_admin_key}"}).json()
        assert st_admin["is_admin"] is True

        # Trigger invalid key log too and verify valid keys are never in logs
        client.get("/tools", headers={"Authorization": "Bearer wrong-key-xyz"})

    full_logs = "\n".join(r.getMessage() for r in caplog.records)
    assert raw_user_key not in full_logs
    assert raw_admin_key not in full_logs

    # 5. Revoke Customer A key by ID -> takes effect immediately (401)
    user_id = int(rows[0]["id"])
    assert cli.main(["keys", "revoke", str(user_id)]) == 0
    assert client.get("/tools", headers={"Authorization": f"Bearer {raw_user_key}"}).status_code == 401
    # Admin key remains active
    assert client.get("/tools", headers={"Authorization": f"Bearer {raw_admin_key}"}).status_code == 200
    # Non-existent revoke returns exit 1
    assert cli.main(["keys", "revoke", "99999"]) == 1


def Path_read_bytes(p):
    return memory_service._current_db_path.read_bytes()
