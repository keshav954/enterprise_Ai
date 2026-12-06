"""Automated hot backup script for SQLite memory database and vector store.

Usage:
    python scripts/backup_db.py [--keep 7] [--dest data/backups]
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DEFAULT_DB_PATH = Path(os.getenv("MEMORY_DB_PATH", "") or (DATA_DIR / "memory.db"))
DEFAULT_VECTORS_DIR = DATA_DIR / "vectors"
DEFAULT_BACKUP_DIR = DATA_DIR / "backups"


def backup_sqlite(source_path: Path, dest_dir: Path, timestamp: str) -> Path | None:
    """Create a hot, consistent online snapshot of SQLite database."""
    if not source_path.exists():
        print(f"[SKIP] SQLite database not found at {source_path}")
        return None

    dest_file = dest_dir / f"memory_{timestamp}.db"
    dest_dir.mkdir(parents=True, exist_ok=True)

    print(f"[INFO] Backing up SQLite DB: {source_path} -> {dest_file}")
    source_uri = f"{source_path.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(source_uri, uri=True)) as source_conn:
        with closing(sqlite3.connect(dest_file)) as dest_conn:
            with dest_conn:
                source_conn.backup(dest_conn)
            print(f"[SUCCESS] SQLite backup created ({dest_file.stat().st_size} bytes)")
            return dest_file


def backup_vectors(source_dir: Path, dest_dir: Path, timestamp: str) -> Path | None:
    """Create a snapshot archive of the SQLite vector store."""
    if not source_dir.exists():
        print(f"[SKIP] Vector store directory not found at {source_dir}")
        return None

    dest_dir.mkdir(parents=True, exist_ok=True)
    archive_base = dest_dir / f"vectors_{timestamp}"
    print(f"[INFO] Backing up vector embeddings: {source_dir} -> {archive_base}.zip")
    archive_path = shutil.make_archive(
        base_name=str(archive_base),
        format="zip",
        root_dir=source_dir,
    )
    print(f"[SUCCESS] Vector store backup created ({Path(archive_path).stat().st_size} bytes)")
    return Path(archive_path)


def prune_old_backups(dest_dir: Path, keep_count: int) -> None:
    """Prune older backups keeping only the most recent keep_count items."""
    if keep_count <= 0:
        return

    for pattern in ("memory_*.db", "vectors_*.zip"):
        files = sorted(dest_dir.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
        for old_file in files[keep_count:]:
            try:
                old_file.unlink()
                print(f"[PRUNE] Removed old backup: {old_file.name}")
            except OSError as err:
                print(f"[WARN] Failed to delete {old_file}: {err}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Backup Enterprise AI storage")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH, help="Path to SQLite database")
    parser.add_argument("--vectors-dir", type=Path, default=DEFAULT_VECTORS_DIR, help="Path to vector store directory")
    parser.add_argument("--dest", type=Path, default=DEFAULT_BACKUP_DIR, help="Destination directory for backups")
    parser.add_argument("--keep", type=int, default=7, help="Number of recent backups to keep (default: 7)")
    args = parser.parse_args()

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    args.dest.mkdir(parents=True, exist_ok=True)

    print(f"=== Starting Enterprise AI Employee Backup [{timestamp}] ===")
    backup_sqlite(args.db_path, args.dest, timestamp)
    backup_vectors(args.vectors_dir, args.dest, timestamp)
    prune_old_backups(args.dest, args.keep)
    print("=== Backup completed successfully ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
