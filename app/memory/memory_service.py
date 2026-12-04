import json
import logging
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config.settings import settings

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
LEGACY_DB_PATH = Path(__file__).resolve().parent / "memory.db"


def _resolve_default_db_path() -> Path:
    env_path = os.getenv("MEMORY_DB_PATH", "").strip() or settings.memory_db_path
    if env_path:
        p = Path(env_path)
        return p if p.is_absolute() else (PROJECT_ROOT / p)
    return PROJECT_ROOT / "data" / "memory.db"


_current_db_path: Path = _resolve_default_db_path()


def set_db_path(db_path: Path):
    """
    Sets a custom database path (useful for testing).
    """
    global _current_db_path
    _current_db_path = Path(db_path)
    init_db()


def migrate_legacy_db_if_needed(target_path: Path):
    """
    One-time migration: moves old app/memory/memory.db to target_path (default data/memory.db)
    if the legacy file exists and the target file does not yet exist.
    """
    try:
        if LEGACY_DB_PATH.exists() and target_path.resolve() != LEGACY_DB_PATH.resolve():
            if not target_path.exists():
                target_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(LEGACY_DB_PATH), str(target_path))
    except Exception:
        pass


def _configure_journal_mode(conn: sqlite3.Connection) -> None:
    """Configure WAL journal mode once at DB initialization (with DELETE fallback)."""
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
    except sqlite3.OperationalError:
        # Fallback for Docker volume mounts or network filesystems where WAL shared memory
        # primitives (-shm / lock files) fail with disk I/O error.
        try:
            conn.execute("PRAGMA journal_mode=DELETE;")
        except Exception:
            pass


def get_connection() -> sqlite3.Connection:
    """
    Returns a new SQLite connection with busy timeout configured.
    Callers must close connections (e.g. via contextlib.closing).
    """
    try:
        _current_db_path.parent.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    conn = sqlite3.connect(str(_current_db_path), timeout=5.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def init_db():
    """
    Initializes sessions, messages, and workflows tables with caller key_hash indexing.
    Performs one-time migration from legacy path if needed.
    """
    migrate_legacy_db_if_needed(_current_db_path)

    with closing(get_connection()) as conn:
        _configure_journal_mode(conn)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                key_hash TEXT NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_sessions_key_hash ON sessions(key_hash);
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                text TEXT NOT NULL,
                key_hash TEXT NOT NULL DEFAULT '',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_messages_session_id ON messages(session_id);
        """)

        # Migration check: ensure key_hash column exists on messages if table was created earlier
        cur = conn.execute("PRAGMA table_info(messages)")
        cols = [row["name"] if isinstance(row, sqlite3.Row) else row[1] for row in cur.fetchall()]
        if "key_hash" not in cols:
            conn.execute("ALTER TABLE messages ADD COLUMN key_hash TEXT NOT NULL DEFAULT ''")

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_messages_key_hash ON messages(key_hash);
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS workflows (
                task_id TEXT PRIMARY KEY,
                key_hash TEXT NOT NULL,
                payload TEXT NOT NULL,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_workflows_key_hash ON workflows(key_hash);
        """)

        conn.commit()


# Initialize database on module load
try:
    init_db()
except Exception as e:
    logger.warning("Initial database setup deferred: %s", e)


def save_message(session_id: str, role: str, text: str, key_hash: str = ""):
    """
    Saves a message turn to SQLite persistent history with fail-closed caller scoping.
    """
    if not key_hash or not str(key_hash).strip():
        raise ValueError("key_hash must be non-empty.")

    with closing(get_connection()) as conn:
        # Check or register session ownership atomically against concurrent inserts
        cursor = conn.execute("SELECT key_hash FROM sessions WHERE session_id = ?", (session_id,))
        row = cursor.fetchone()
        if row is None:
            try:
                conn.execute(
                    "INSERT INTO sessions (session_id, key_hash) VALUES (?, ?)",
                    (session_id, key_hash),
                )
            except sqlite3.IntegrityError:
                row = conn.execute(
                    "SELECT key_hash FROM sessions WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
                if row is not None and row["key_hash"] != key_hash:
                    raise PermissionError("Cross-session access denied.")
        elif row["key_hash"] != key_hash:
            raise PermissionError("Cross-session access denied.")

        conn.execute(
            "INSERT INTO messages (session_id, role, text, key_hash) VALUES (?, ?, ?, ?)",
            (session_id, role, text, key_hash),
        )
        conn.commit()


def session_exists(session_id: str) -> bool:
    """
    Checks if a session_id exists in the sessions table.
    """
    with closing(get_connection()) as conn:
        cursor = conn.execute("SELECT 1 FROM sessions WHERE session_id = ?", (session_id,))
        return cursor.fetchone() is not None


def get_history(session_id: str, key_hash: str = "") -> Optional[List[Dict[str, Any]]]:
    """
    Retrieves history for a given session. Fails closed when key_hash is empty or mismatched.
    """
    if not key_hash or not str(key_hash).strip():
        return None

    with closing(get_connection()) as conn:
        cursor = conn.execute("SELECT key_hash FROM sessions WHERE session_id = ?", (session_id,))
        row = cursor.fetchone()
        if row is None or row["key_hash"] != key_hash:
            return None

        cursor = conn.execute(
            "SELECT role, text FROM messages WHERE session_id = ? ORDER BY id ASC",
            (session_id,)
        )
        rows = cursor.fetchall()
        return [{"role": r["role"], "text": r["text"]} for r in rows]


def clear_history(session_id: str, key_hash: str = "") -> bool:
    """
    Clears history for a session. Fails closed when key_hash is empty or mismatched.
    """
    if not key_hash or not str(key_hash).strip():
        return False

    with closing(get_connection()) as conn:
        cursor = conn.execute("SELECT key_hash FROM sessions WHERE session_id = ?", (session_id,))
        row = cursor.fetchone()
        if row is None or row["key_hash"] != key_hash:
            return False

        conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
        conn.commit()
        return True


def get_stored_sessions(key_hash: str = "") -> List[str]:
    """
    Returns distinct session IDs stored in SQLite, scoped strictly to caller's non-empty key_hash.
    """
    if not key_hash or not str(key_hash).strip():
        return []

    with closing(get_connection()) as conn:
        cursor = conn.execute(
            "SELECT session_id FROM sessions WHERE key_hash = ? ORDER BY created_at DESC",
            (key_hash,)
        )
        rows = cursor.fetchall()
        return [row["session_id"] for row in rows]


def save_workflow_record(record: Dict[str, Any]) -> None:
    """Persist or update a workflow record in SQLite."""
    task_id = str(record.get("task_id", "")).strip()
    key_hash = str(record.get("key_hash", "")).strip()
    if not task_id or not key_hash:
        return
    payload = json.dumps(record)
    with closing(get_connection()) as conn:
        conn.execute(
            """
            INSERT INTO workflows (task_id, key_hash, payload, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(task_id) DO UPDATE SET
                key_hash = excluded.key_hash,
                payload = excluded.payload,
                updated_at = CURRENT_TIMESTAMP
            """,
            (task_id, key_hash, payload),
        )
        conn.commit()


def load_workflow_records() -> Dict[str, Dict[str, Any]]:
    """Load all persisted workflow records in chronological creation/update order."""
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT task_id, payload FROM workflows ORDER BY updated_at ASC, rowid ASC"
        ).fetchall()
    loaded: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        try:
            loaded[row["task_id"]] = json.loads(row["payload"])
        except Exception:
            continue
    return loaded


def delete_all_workflows() -> None:
    """Delete all persisted workflows (used cleanly by tests)."""
    with closing(get_connection()) as conn:
        conn.execute("DELETE FROM workflows")
        conn.commit()
