import os
import sqlite3
import tempfile
from pathlib import Path

from app.memory import memory_service


def test_memory_crud_operations():
    # Use temporary DB file
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        db_file = Path(tmp.name)

    try:
        memory_service.set_db_path(db_file)
        session_id = "test-session-123"
        key_hash = "unit_test_key_hash"

        # Empty key_hash must fail closed
        assert memory_service.get_history(session_id) is None
        assert memory_service.get_stored_sessions() == []
        assert memory_service.clear_history(session_id) is False

        # Initially empty for valid key_hash
        assert memory_service.get_history(session_id, key_hash=key_hash) is None

        # Save messages
        memory_service.save_message(session_id, "user", "Hello AI", key_hash=key_hash)
        memory_service.save_message(session_id, "model", "Hello human!", key_hash=key_hash)

        # Retrieve history
        history = memory_service.get_history(session_id, key_hash=key_hash)
        assert len(history) == 2
        assert history[0]["role"] == "user"
        assert history[0]["text"] == "Hello AI"
        assert history[1]["role"] == "model"

        # Check stored sessions
        stored = memory_service.get_stored_sessions(key_hash=key_hash)
        assert session_id in stored

        # Clear history
        assert memory_service.clear_history(session_id, key_hash=key_hash) is True
        assert memory_service.get_history(session_id, key_hash=key_hash) is None
    finally:
        if db_file.exists():
            try:
                os.remove(db_file)
            except OSError:
                pass


def test_memory_persistence():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        db_file = Path(tmp.name)

    try:
        memory_service.set_db_path(db_file)
        session_id = "test-persist-999"
        key_hash = "unit_test_persist_hash"

        memory_service.save_message(session_id, "user", "Persistent message", key_hash=key_hash)

        # Simulate fresh re-initialization with same DB file
        memory_service.set_db_path(db_file)
        history = memory_service.get_history(session_id, key_hash=key_hash)

        assert len(history) == 1
        assert history[0]["text"] == "Persistent message"
    finally:
        if db_file.exists():
            try:
                os.remove(db_file)
            except OSError:
                pass


def test_wal_fallback_to_delete_on_operational_error(monkeypatch, tmp_path):
    """
    When PRAGMA journal_mode=WAL raises sqlite3.OperationalError (e.g. disk I/O error on Docker mounts),
    get_connection must gracefully catch the error and fall back to standard rollback journal mode.
    """
    test_db = tmp_path / "fallback_fresh_test.db"
    original_connect = sqlite3.connect

    class ConnectionWrapper:
        def __init__(self, conn):
            self._conn = conn

        def execute(self, sql, *args, **kwargs):
            if isinstance(sql, str) and "journal_mode=WAL" in sql:
                raise sqlite3.OperationalError("disk I/O error")
            return self._conn.execute(sql, *args, **kwargs)

        def __getattr__(self, name):
            return getattr(self._conn, name)

        def __setattr__(self, name, value):
            if name == "_conn":
                super().__setattr__(name, value)
            else:
                setattr(self._conn, name, value)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            return self._conn.__exit__(exc_type, exc_val, exc_tb)

    def mock_connect(*args, **kwargs):
        real_conn = original_connect(*args, **kwargs)
        return ConnectionWrapper(real_conn)

    monkeypatch.setattr(memory_service.sqlite3, "connect", mock_connect)
    memory_service.set_db_path(test_db)

    conn = memory_service.get_connection()
    try:
        # Verify fallback journal mode is set without crashing
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert mode.upper() in ("DELETE", "TRUNCATE", "PERSIST", "MEMORY")

        # Verify tables and queries can still be executed
        conn.execute("CREATE TABLE IF NOT EXISTS fallback_check (id INT);")
        conn.execute("INSERT INTO fallback_check VALUES (42);")
        res = conn.execute("SELECT id FROM fallback_check;").fetchone()
        assert res[0] == 42
    finally:
        conn.close()
