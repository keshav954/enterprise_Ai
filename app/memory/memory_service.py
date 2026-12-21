import hashlib
import json
import logging
import os
import secrets
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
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

        conn.execute("""
            CREATE TABLE IF NOT EXISTS api_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                key_hash TEXT UNIQUE NOT NULL,
                is_admin INTEGER NOT NULL DEFAULT 0,
                daily_request_limit INTEGER,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                revoked_at DATETIME
            );
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_api_keys_hash ON api_keys(key_hash);
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS daily_usage (
                usage_date TEXT NOT NULL,
                key_hash TEXT NOT NULL,
                key_id TEXT NOT NULL DEFAULT '',
                key_name TEXT NOT NULL DEFAULT '',
                request_count INTEGER NOT NULL DEFAULT 0,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (usage_date, key_hash)
            );
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS app_users (
                key_hash TEXT PRIMARY KEY,
                key_id TEXT NOT NULL DEFAULT '',
                key_name TEXT NOT NULL DEFAULT '',
                is_admin INTEGER NOT NULL DEFAULT 0,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                total_requests INTEGER NOT NULL DEFAULT 0,
                last_endpoint TEXT NOT NULL DEFAULT '',
                last_action_summary TEXT NOT NULL DEFAULT ''
            );
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_activity (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recorded_at TEXT NOT NULL,
                key_hash TEXT NOT NULL,
                key_id TEXT NOT NULL DEFAULT '',
                key_name TEXT NOT NULL DEFAULT '',
                method TEXT NOT NULL DEFAULT '',
                endpoint TEXT NOT NULL DEFAULT '',
                data_summary TEXT NOT NULL DEFAULT ''
            );
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_user_activity_key_hash ON user_activity(key_hash);
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                tenant_hash TEXT UNIQUE NOT NULL,
                is_admin INTEGER NOT NULL DEFAULT 0,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                last_login_at DATETIME
            );
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_user_accounts_email ON user_accounts(email);
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                token_hash TEXT UNIQUE NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                expires_at TEXT NOT NULL,
                revoked_at DATETIME,
                FOREIGN KEY (user_id) REFERENCES user_accounts(id) ON DELETE CASCADE
            );
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_user_sessions_token_hash ON user_sessions(token_hash);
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
                payload = excluded.payload,
                updated_at = CURRENT_TIMESTAMP
            """,
            (task_id, key_hash, payload),
        )
        conn.commit()


def load_workflow_records() -> Dict[str, Dict[str, Any]]:
    """Load all persisted workflow records in deterministic creation order."""
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT task_id, payload FROM workflows ORDER BY rowid ASC"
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


def purge_expired_messages(retention_days: Optional[int] = None) -> Dict[str, int]:
    """
    Purge chat messages older than retention_days (and orphaned empty sessions).
    If retention_days <= 0, keeps all data forever and deletes nothing.
    """
    days = settings.chat_retention_days if retention_days is None else int(retention_days)
    if days <= 0:
        return {"messages_deleted": 0, "sessions_deleted": 0}

    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    with closing(get_connection()) as conn:
        cur_msg = conn.execute("DELETE FROM messages WHERE created_at < ?", (cutoff,))
        messages_deleted = max(0, cur_msg.rowcount)
        cur_sess = conn.execute(
            """
            DELETE FROM sessions
            WHERE created_at < ?
              AND NOT EXISTS (
                  SELECT 1 FROM messages m WHERE m.session_id = sessions.session_id
              )
            """,
            (cutoff,),
        )
        sessions_deleted = max(0, cur_sess.rowcount)
        conn.commit()

    return {"messages_deleted": messages_deleted, "sessions_deleted": sessions_deleted}


def export_chats_for_key(key_hash: str) -> Dict[str, Any]:
    """Export all sessions and chat messages belonging strictly to key_hash."""
    clean_hash = str(key_hash or "").strip()
    if not clean_hash:
        raise ValueError("key_hash must be non-empty.")

    with closing(get_connection()) as conn:
        sess_rows = conn.execute(
            "SELECT session_id, created_at FROM sessions WHERE key_hash = ? ORDER BY created_at ASC, rowid ASC",
            (clean_hash,),
        ).fetchall()

        exported_sessions: List[Dict[str, Any]] = []
        total_messages = 0
        for s_row in sess_rows:
            sid = s_row["session_id"]
            msg_rows = conn.execute(
                "SELECT role, text, created_at FROM messages WHERE session_id = ? AND key_hash = ? ORDER BY id ASC",
                (sid, clean_hash),
            ).fetchall()
            msgs = [
                {
                    "role": m["role"],
                    "text": m["text"],
                    "created_at": m["created_at"],
                }
                for m in msg_rows
            ]
            total_messages += len(msgs)
            exported_sessions.append(
                {
                    "session_id": sid,
                    "created_at": s_row["created_at"],
                    "messages": msgs,
                }
            )

    return {
        "key_hash_prefix": clean_hash[:16],
        "total_sessions": len(exported_sessions),
        "total_messages": total_messages,
        "sessions": exported_sessions,
    }


def delete_all_data_for_key(key_hash: str) -> Dict[str, Any]:
    """
    Delete all data belonging strictly to key_hash across SQLite (sessions, messages, workflows)
    and tenant-scoped filesystem directories (workspace, reports, charts).
    Never deletes another key_hash's data.
    """
    clean_hash = str(key_hash or "").strip()
    if not clean_hash:
        raise ValueError("key_hash must be non-empty.")

    with closing(get_connection()) as conn:
        sess_rows = conn.execute(
            "SELECT session_id FROM sessions WHERE key_hash = ?",
            (clean_hash,),
        ).fetchall()
        session_ids = [r["session_id"] for r in sess_rows]

        cur_msg = conn.execute("DELETE FROM messages WHERE key_hash = ?", (clean_hash,))
        cur_sess = conn.execute("DELETE FROM sessions WHERE key_hash = ?", (clean_hash,))
        cur_wf = conn.execute("DELETE FROM workflows WHERE key_hash = ?", (clean_hash,))
        conn.execute("DELETE FROM user_activity WHERE key_hash = ?", (clean_hash,))
        conn.execute("DELETE FROM app_users WHERE key_hash = ?", (clean_hash,))
        conn.execute(
            "DELETE FROM user_sessions WHERE user_id IN (SELECT id FROM user_accounts WHERE tenant_hash = ?)",
            (clean_hash,),
        )
        conn.execute("DELETE FROM user_accounts WHERE tenant_hash = ?", (clean_hash,))
        conn.commit()
        messages_deleted = max(0, cur_msg.rowcount)
        sessions_deleted = max(0, cur_sess.rowcount)
        workflows_deleted = max(0, cur_wf.rowcount)

    # Evict in-memory caches scoped to this caller
    try:
        from app.services import gemini_service

        with gemini_service._sessions_lock:
            for sid in list(gemini_service.sessions.keys()):
                if sid in session_ids or gemini_service.session_owners.get(sid) == clean_hash:
                    gemini_service.sessions.pop(sid, None)
                    gemini_service.session_owners.pop(sid, None)
    except Exception:
        pass

    try:
        from app.tools import workflow_tools

        with workflow_tools._workflows_lock:
            for tid in [k for k, v in workflow_tools._WORKFLOWS.items() if v.get("key_hash") == clean_hash]:
                workflow_tools._WORKFLOWS.pop(tid, None)
    except Exception:
        pass

    # Delete isolated tenant directories safely
    from app.tools import data_tools, workspace_tools

    tenant_id = workspace_tools.sanitize_tenant_id(clean_hash)
    ws_root = workspace_tools.WORKSPACE_DIR.resolve()
    tenant_ws = (workspace_tools.WORKSPACE_DIR / tenant_id).resolve()
    workspace_deleted = False
    if tenant_ws != ws_root and tenant_ws.is_relative_to(ws_root) and tenant_ws.exists():
        shutil.rmtree(tenant_ws, ignore_errors=False)
        workspace_deleted = True

    rep_root = data_tools.REPORTS_DIR.resolve()
    tenant_rep = (data_tools.REPORTS_DIR / tenant_id).resolve()
    reports_deleted = False
    if tenant_rep != rep_root and tenant_rep.is_relative_to(rep_root) and tenant_rep.exists():
        shutil.rmtree(tenant_rep, ignore_errors=False)
        reports_deleted = True

    charts_root = data_tools.CHARTS_DIR.resolve()
    tenant_charts = (data_tools.CHARTS_DIR / tenant_id).resolve()
    charts_deleted = False
    if tenant_charts != charts_root and tenant_charts.is_relative_to(charts_root) and tenant_charts.exists():
        shutil.rmtree(tenant_charts, ignore_errors=False)
        charts_deleted = True

    try:
        from app.services.user_excel_service import sync_users_excel

        sync_users_excel()
    except Exception:
        pass

    return {
        "key_hash_prefix": clean_hash[:16],
        "messages_deleted": messages_deleted,
        "sessions_deleted": sessions_deleted,
        "workflows_deleted": workflows_deleted,
        "workspace_deleted": workspace_deleted,
        "reports_deleted": reports_deleted,
        "charts_deleted": charts_deleted,
    }


def create_api_key_record(
    name: str,
    is_admin: bool = False,
    daily_request_limit: Optional[int] = None,
) -> Dict[str, Any]:
    """Create a new dynamic API key in SQLite, storing only its SHA-256 hash and returning the raw secret once."""
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("Key name must not be empty.")
    raw_key = f"eai_{secrets.token_urlsafe(32)}"
    key_hash = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    with closing(get_connection()) as conn:
        cur = conn.execute(
            """
            INSERT INTO api_keys (name, key_hash, is_admin, daily_request_limit)
            VALUES (?, ?, ?, ?)
            """,
            (clean_name, key_hash, 1 if is_admin else 0, daily_request_limit),
        )
        key_id = int(cur.lastrowid)
        conn.commit()
    return {
        "id": key_id,
        "name": clean_name,
        "key_hash": key_hash,
        "is_admin": bool(is_admin),
        "daily_request_limit": daily_request_limit,
        "api_key": raw_key,
    }


def list_api_key_records() -> List[Dict[str, Any]]:
    """Return metadata for all SQLite-managed API keys without ever exposing raw keys."""
    with closing(get_connection()) as conn:
        rows = conn.execute(
            """
            SELECT id, name, key_hash, is_admin, daily_request_limit, created_at, revoked_at
            FROM api_keys
            ORDER BY id ASC
            """
        ).fetchall()
    return [
        {
            "id": int(r["id"]),
            "name": r["name"],
            "key_hash_prefix": str(r["key_hash"])[:12],
            "key_hash": r["key_hash"],
            "is_admin": bool(r["is_admin"]),
            "daily_request_limit": r["daily_request_limit"],
            "created_at": r["created_at"],
            "revoked_at": r["revoked_at"],
            "active": r["revoked_at"] is None,
        }
        for r in rows
    ]


def revoke_api_key_record(key_id: int) -> Optional[Dict[str, Any]]:
    """Revoke a managed API key by ID so future requests are immediately rejected."""
    with closing(get_connection()) as conn:
        row = conn.execute(
            "SELECT id, name, revoked_at FROM api_keys WHERE id = ?",
            (int(key_id),),
        ).fetchone()
        if row is None:
            return None
        already_revoked = row["revoked_at"] is not None
        if not already_revoked:
            conn.execute(
                "UPDATE api_keys SET revoked_at = CURRENT_TIMESTAMP WHERE id = ?",
                (int(key_id),),
            )
            conn.commit()
        return {
            "id": int(row["id"]),
            "name": row["name"],
            "already_revoked": already_revoked,
            "revoked": True,
        }


def get_active_api_key_by_hash(key_hash: str) -> Optional[Dict[str, Any]]:
    """Look up an active (non-revoked) managed key by its SHA-256 hash."""
    clean_hash = str(key_hash or "").strip().lower()
    if not clean_hash:
        return None
    with closing(get_connection()) as conn:
        row = conn.execute(
            """
            SELECT id, name, key_hash, is_admin, daily_request_limit, created_at
            FROM api_keys
            WHERE key_hash = ? AND revoked_at IS NULL
            """,
            (clean_hash,),
        ).fetchone()
    if row is None:
        return None
    return {
        "id": int(row["id"]),
        "name": row["name"],
        "key_hash": row["key_hash"],
        "is_admin": bool(row["is_admin"]),
        "daily_request_limit": row["daily_request_limit"],
        "created_at": row["created_at"],
    }


def has_active_db_keys() -> bool:
    """Return True if at least one active managed key exists in SQLite."""
    with closing(get_connection()) as conn:
        row = conn.execute("SELECT 1 FROM api_keys WHERE revoked_at IS NULL LIMIT 1").fetchone()
    return row is not None


_PBKDF2_ITERATIONS = 310_000
_USER_SESSION_TTL_DAYS = 30


def hash_password(password: str) -> str:
    """Hash a plaintext password using PBKDF2-HMAC-SHA256 with a random 16-byte salt."""
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2-HMAC-SHA256 hash in constant time."""
    try:
        scheme, iter_str, salt_hex, digest_hex = str(encoded_hash or "").split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        if iterations < 100_000:
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except Exception:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", str(password or "").encode("utf-8"), salt, iterations)
    return secrets.compare_digest(candidate, expected)


def _issue_user_session(conn: sqlite3.Connection, user_id: int) -> str:
    """Create and persist a hashed portal session token for user_id, returning the raw token once."""
    raw_token = f"eai_usr_{secrets.token_urlsafe(32)}"
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    expires_at = (datetime.now(timezone.utc) + timedelta(days=_USER_SESSION_TTL_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """
        INSERT INTO user_sessions (user_id, token_hash, expires_at)
        VALUES (?, ?, ?)
        """,
        (int(user_id), token_hash, expires_at),
    )
    return raw_token


def create_user_account(full_name: str, email: str, password: str) -> Dict[str, Any]:
    """Create a portal user account and initial session token, returning user profile + access_token."""
    clean_name = " ".join(str(full_name or "").split())
    clean_email = str(email or "").strip().lower()
    if len(clean_name) < 2:
        raise ValueError("Full name must be at least 2 characters.")
    if not clean_email or "@" not in clean_email:
        raise ValueError("A valid email address is required.")
    if len(str(password or "")) < 8:
        raise ValueError("Password must be at least 8 characters long.")

    password_hash = hash_password(password)
    tenant_hash = secrets.token_hex(32)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    with closing(get_connection()) as conn:
        existing = conn.execute(
            "SELECT id FROM user_accounts WHERE email = ?",
            (clean_email,),
        ).fetchone()
        if existing is not None:
            raise ValueError("email_exists")
        try:
            cur = conn.execute(
                """
                INSERT INTO user_accounts (full_name, email, password_hash, tenant_hash, is_admin, last_login_at)
                VALUES (?, ?, ?, ?, 0, ?)
                """,
                (clean_name, clean_email, password_hash, tenant_hash, now_iso),
            )
            user_id = int(cur.lastrowid)
            access_token = _issue_user_session(conn, user_id)
            conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ValueError("email_exists") from exc

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": {
            "id": user_id,
            "full_name": clean_name,
            "email": clean_email,
            "is_admin": False,
            "tenant_hash": tenant_hash,
        },
    }


def authenticate_user_account(email: str, password: str) -> Optional[Dict[str, Any]]:
    """Verify email/password and issue a fresh portal session token sharing the user's persistent tenant_hash."""
    clean_email = str(email or "").strip().lower()
    if not clean_email or not password:
        return None

    with closing(get_connection()) as conn:
        row = conn.execute(
            """
            SELECT id, full_name, email, password_hash, tenant_hash, is_admin
            FROM user_accounts
            WHERE email = ?
            """,
            (clean_email,),
        ).fetchone()
        if row is None or not verify_password(password, row["password_hash"]):
            return None

        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "UPDATE user_accounts SET last_login_at = ? WHERE id = ?",
            (now_iso, int(row["id"])),
        )
        access_token = _issue_user_session(conn, int(row["id"]))
        conn.commit()

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": {
            "id": int(row["id"]),
            "full_name": row["full_name"],
            "email": row["email"],
            "is_admin": bool(row["is_admin"]),
            "tenant_hash": row["tenant_hash"],
        },
    }


def get_active_user_session_by_hash(token_hash: str) -> Optional[Dict[str, Any]]:
    """Look up an active, non-expired portal user session by SHA-256 token hash."""
    clean_hash = str(token_hash or "").strip().lower()
    if not clean_hash:
        return None
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with closing(get_connection()) as conn:
        row = conn.execute(
            """
            SELECT
                s.id AS session_id,
                u.id AS user_id,
                u.full_name,
                u.email,
                u.tenant_hash,
                u.is_admin,
                s.expires_at
            FROM user_sessions s
            JOIN user_accounts u ON u.id = s.user_id
            WHERE s.token_hash = ?
              AND s.revoked_at IS NULL
              AND s.expires_at > ?
            """,
            (clean_hash, now_iso),
        ).fetchone()
    if row is None:
        return None
    return {
        "session_id": int(row["session_id"]),
        "user_id": int(row["user_id"]),
        "full_name": row["full_name"],
        "email": row["email"],
        "tenant_hash": row["tenant_hash"],
        "is_admin": bool(row["is_admin"]),
        "expires_at": row["expires_at"],
    }


def revoke_user_session_by_hash(token_hash: str) -> bool:
    """Revoke an active portal session token cleanly on Sign Out."""
    clean_hash = str(token_hash or "").strip().lower()
    if not clean_hash:
        return False
    with closing(get_connection()) as conn:
        cur = conn.execute(
            """
            UPDATE user_sessions
            SET revoked_at = CURRENT_TIMESTAMP
            WHERE token_hash = ? AND revoked_at IS NULL
            """,
            (clean_hash,),
        )
        conn.commit()
        return cur.rowcount > 0


def check_db_health() -> bool:
    """Verify SQLite memory database connectivity with a lightweight SELECT 1 probe."""
    with closing(get_connection()) as conn:
        row = conn.execute("SELECT 1").fetchone()
    return row is not None and int(row[0]) == 1


def _utc_today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def consume_daily_request_quota(
    key_hash: str,
    daily_limit: int,
    key_id: str = "",
    key_name: str = "",
    usage_date: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Atomically increment today's (UTC) request count for key_hash and enforce daily_limit (> 0).
    Returns {"allowed": bool, "date": str, "used": int, "limit": int, "remaining": Optional[int]}.
    """
    clean_hash = str(key_hash or "").strip() or "unknown"
    today = usage_date or _utc_today()
    limit = max(0, int(daily_limit))

    with closing(get_connection()) as conn:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                """
                INSERT OR IGNORE INTO daily_usage (usage_date, key_hash, key_id, key_name, request_count)
                VALUES (?, ?, ?, ?, 0)
                """,
                (today, clean_hash, str(key_id or ""), str(key_name or "")),
            )
            row = conn.execute(
                "SELECT request_count FROM daily_usage WHERE usage_date = ? AND key_hash = ?",
                (today, clean_hash),
            ).fetchone()
            current_used = int(row["request_count"]) if row is not None else 0

            if limit > 0 and current_used >= limit:
                conn.execute("COMMIT")
                return {
                    "allowed": False,
                    "date": today,
                    "used": current_used,
                    "limit": limit,
                    "remaining": 0,
                }

            new_used = current_used + 1
            conn.execute(
                """
                UPDATE daily_usage
                SET request_count = ?,
                    key_id = CASE WHEN ? != '' THEN ? ELSE key_id END,
                    key_name = CASE WHEN ? != '' THEN ? ELSE key_name END,
                    updated_at = CURRENT_TIMESTAMP
                WHERE usage_date = ? AND key_hash = ?
                """,
                (
                    new_used,
                    str(key_id or ""),
                    str(key_id or ""),
                    str(key_name or ""),
                    str(key_name or ""),
                    today,
                    clean_hash,
                ),
            )
            conn.execute("COMMIT")
            return {
                "allowed": True,
                "date": today,
                "used": new_used,
                "limit": limit,
                "remaining": (max(0, limit - new_used) if limit > 0 else None),
            }
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise


def get_daily_usage_for_key(
    key_hash: str,
    daily_limit: int,
    usage_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Read today's (UTC) request count for one key_hash without incrementing it."""
    clean_hash = str(key_hash or "").strip() or "unknown"
    today = usage_date or _utc_today()
    limit = max(0, int(daily_limit))

    with closing(get_connection()) as conn:
        row = conn.execute(
            "SELECT request_count FROM daily_usage WHERE usage_date = ? AND key_hash = ?",
            (today, clean_hash),
        ).fetchone()
    used = int(row["request_count"]) if row is not None else 0
    return {
        "date": today,
        "used": used,
        "daily_limit": limit,
        "remaining": (max(0, limit - used) if limit > 0 else None),
        "unlimited": limit == 0,
    }


def list_daily_usage_all(default_limit: int, usage_date: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return today's usage across all active/seen keys for admin visibility (no raw keys ever)."""
    today = usage_date or _utc_today()
    base_limit = max(0, int(default_limit))

    with closing(get_connection()) as conn:
        usage_rows = conn.execute(
            """
            SELECT key_hash, key_id, key_name, request_count, updated_at
            FROM daily_usage
            WHERE usage_date = ?
            ORDER BY request_count DESC, key_hash ASC
            """,
            (today,),
        ).fetchall()
        db_keys = conn.execute(
            """
            SELECT id, name, key_hash, is_admin, daily_request_limit, revoked_at
            FROM api_keys
            ORDER BY id ASC
            """
        ).fetchall()

    db_by_hash = {r["key_hash"]: r for r in db_keys}
    entries: Dict[str, Dict[str, Any]] = {}

    for row in usage_rows:
        kh = row["key_hash"]
        db_row = db_by_hash.get(kh)
        eff_limit = (
            max(0, int(db_row["daily_request_limit"]))
            if db_row is not None and db_row["daily_request_limit"] is not None
            else base_limit
        )
        used = int(row["request_count"])
        entries[kh] = {
            "date": today,
            "key_id": f"db:{db_row['id']}" if db_row is not None else (row["key_id"] or f"env:{kh[:8]}"),
            "key_name": db_row["name"] if db_row is not None else (row["key_name"] or "env"),
            "key_hash_prefix": kh[:12],
            "used": used,
            "daily_limit": eff_limit,
            "remaining": (max(0, eff_limit - used) if eff_limit > 0 else None),
            "unlimited": eff_limit == 0,
            "active": (db_row["revoked_at"] is None) if db_row is not None else True,
            "is_admin": bool(db_row["is_admin"]) if db_row is not None else False,
        }

    for db_row in db_keys:
        kh = db_row["key_hash"]
        if kh in entries:
            continue
        eff_limit = (
            max(0, int(db_row["daily_request_limit"]))
            if db_row["daily_request_limit"] is not None
            else base_limit
        )
        entries[kh] = {
            "date": today,
            "key_id": f"db:{db_row['id']}",
            "key_name": db_row["name"],
            "key_hash_prefix": kh[:12],
            "used": 0,
            "daily_limit": eff_limit,
            "remaining": (eff_limit if eff_limit > 0 else None),
            "unlimited": eff_limit == 0,
            "active": db_row["revoked_at"] is None,
            "is_admin": bool(db_row["is_admin"]),
        }

    return list(entries.values())


def record_app_user_activity(
    key_hash: str,
    key_id: str,
    key_name: str,
    is_admin: bool,
    method: str,
    endpoint: str,
    data_summary: str = "",
    skip_request_increment: bool = False,
) -> Dict[str, Any]:
    """
    Record a user's first seen timestamp, cumulative request count, and recent data/activity.
    Never stores raw secret API keys.
    """
    clean_hash = str(key_hash or "").strip() or "unknown"
    clean_id = str(key_id or "").strip() or clean_hash[:12]
    clean_name = str(key_name or "").strip() or "user"
    clean_method = str(method or "GET").upper()[:16]
    clean_endpoint = str(endpoint or "/").strip()[:160]
    clean_summary = " ".join(str(data_summary or "").split())[:300]
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    with closing(get_connection()) as conn:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            existing = conn.execute(
                "SELECT key_hash FROM app_users WHERE key_hash = ?",
                (clean_hash,),
            ).fetchone()
            is_new = existing is None
            inc = 0 if skip_request_increment else 1

            if is_new:
                first_summary = clean_summary or f"First use via {clean_method} {clean_endpoint}"
                conn.execute(
                    """
                    INSERT INTO app_users (
                        key_hash, key_id, key_name, is_admin, first_seen_at, last_seen_at,
                        total_requests, last_endpoint, last_action_summary
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        clean_hash,
                        clean_id,
                        clean_name,
                        1 if is_admin else 0,
                        now_utc,
                        now_utc,
                        max(1, inc),
                        clean_endpoint,
                        first_summary,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE app_users
                    SET key_id = COALESCE(NULLIF(?, ''), key_id),
                        key_name = COALESCE(NULLIF(?, ''), key_name),
                        is_admin = ?,
                        last_seen_at = ?,
                        total_requests = total_requests + ?,
                        last_endpoint = ?,
                        last_action_summary = CASE WHEN ? != '' THEN ? ELSE last_action_summary END
                    WHERE key_hash = ?
                    """,
                    (
                        clean_id,
                        clean_name,
                        1 if is_admin else 0,
                        now_utc,
                        inc,
                        clean_endpoint,
                        clean_summary,
                        clean_summary,
                        clean_hash,
                    ),
                )

            activity_text = clean_summary or (f"New user onboarded via {clean_method} {clean_endpoint}" if is_new else "")
            if activity_text:
                conn.execute(
                    """
                    INSERT INTO user_activity (
                        recorded_at, key_hash, key_id, key_name, method, endpoint, data_summary
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (now_utc, clean_hash, clean_id, clean_name, clean_method, clean_endpoint, activity_text),
                )
                conn.execute(
                    """
                    DELETE FROM user_activity
                    WHERE id NOT IN (SELECT id FROM user_activity ORDER BY id DESC LIMIT 2000)
                    """
                )

            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise

    return {"is_new_user": is_new, "recorded": True}


def get_user_excel_snapshot() -> Dict[str, Any]:
    """Return aggregated per-user rows and recent activity log entries for Excel export."""
    from app.tools.workspace_tools import WORKSPACE_DIR, get_directory_usage, sanitize_tenant_id

    with closing(get_connection()) as conn:
        user_rows = conn.execute(
            """
            SELECT u.key_hash, u.key_id, u.key_name, u.is_admin, u.first_seen_at, u.last_seen_at,
                   u.total_requests, u.last_endpoint, u.last_action_summary,
                   (SELECT COUNT(*) FROM sessions s WHERE s.key_hash = u.key_hash) AS total_sessions,
                   (SELECT COUNT(*) FROM messages m WHERE m.key_hash = u.key_hash) AS total_messages
            FROM app_users u
            ORDER BY u.first_seen_at ASC, u.rowid ASC
            """
        ).fetchall()

        activity_rows = conn.execute(
            """
            SELECT recorded_at, key_hash, key_id, key_name, method, endpoint, data_summary
            FROM user_activity
            ORDER BY id DESC
            LIMIT 2000
            """
        ).fetchall()

    users: List[Dict[str, Any]] = []
    for idx, r in enumerate(user_rows, start=1):
        kh = r["key_hash"]
        tenant_folder = sanitize_tenant_id(kh)
        ws_dir = WORKSPACE_DIR / tenant_folder
        ws_files, ws_bytes = get_directory_usage(ws_dir)
        users.append(
            {
                "user_num": idx,
                "key_id": r["key_id"],
                "key_name": r["key_name"],
                "key_hash_prefix": kh[:16],
                "role": "admin" if r["is_admin"] else "user",
                "first_seen_at": r["first_seen_at"],
                "last_seen_at": r["last_seen_at"],
                "total_requests": int(r["total_requests"]),
                "total_sessions": int(r["total_sessions"]),
                "total_messages": int(r["total_messages"]),
                "workspace_files": int(ws_files),
                "workspace_kb": round(ws_bytes / 1024.0, 2),
                "workspace_folder": f"workspace/{tenant_folder}",
                "last_endpoint": r["last_endpoint"],
                "last_action_summary": r["last_action_summary"],
            }
        )

    activities = [
        {
            "recorded_at": r["recorded_at"],
            "key_id": r["key_id"],
            "key_name": r["key_name"],
            "key_hash_prefix": r["key_hash"][:16],
            "method": r["method"],
            "endpoint": r["endpoint"],
            "data_summary": r["data_summary"],
        }
        for r in activity_rows
    ]
    return {"users": users, "activities": activities}
