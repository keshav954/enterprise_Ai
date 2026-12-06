"""Restore SQLite memory database and vector store from snapshots created by backup_db.py.

Usage:
    python scripts/restore_db.py [--backup-dir data/backups] [--dry-run]
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DEFAULT_DB_PATH = Path(os.getenv("MEMORY_DB_PATH", "") or (DATA_DIR / "memory.db"))
DEFAULT_VECTORS_DIR = DATA_DIR / "vectors"
DEFAULT_BACKUP_DIR = DATA_DIR / "backups"


def _pick_latest_file(directory: Path, pattern: str) -> Optional[Path]:
    """Return the newest file matching pattern in directory by mtime then name."""
    if not directory.exists():
        return None
    matches = sorted(
        (p for p in directory.glob(pattern) if p.is_file()),
        key=lambda p: (p.stat().st_mtime, p.name),
        reverse=True,
    )
    return matches[0] if matches else None


def _validate_sqlite_backup(db_backup: Path) -> None:
    """Verify SQLite backup exists and passes PRAGMA integrity_check."""
    if not db_backup.exists() or not db_backup.is_file():
        raise FileNotFoundError(f"SQLite backup file not found: {db_backup}")
    uri = f"{db_backup.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        row = conn.execute("PRAGMA integrity_check;").fetchone()
    if not row or str(row[0]).lower() != "ok":
        raise RuntimeError(f"SQLite backup failed integrity check: {row}")


def _validate_vectors_archive(zip_backup: Path, target_dir: Path) -> None:
    """Verify zip archive exists, passes CRC check, and contains no Zip Slip traversal."""
    if not zip_backup.exists() or not zip_backup.is_file():
        raise FileNotFoundError(f"Vector backup archive not found: {zip_backup}")
    resolved_target = target_dir.resolve()
    with zipfile.ZipFile(zip_backup, "r") as zf:
        bad_member = zf.testzip()
        if bad_member is not None:
            raise RuntimeError(f"Corrupted file inside vector archive: {bad_member}")
        for info in zf.infolist():
            dest_member = (resolved_target / info.filename).resolve()
            if dest_member != resolved_target and not dest_member.is_relative_to(resolved_target):
                raise RuntimeError(f"Unsafe path in vector archive rejected: {info.filename}")


def restore_sqlite(db_backup: Path, target_db: Path, dry_run: bool = False) -> None:
    """Validate and restore SQLite database using online sqlite3 backup + atomic replace."""
    _validate_sqlite_backup(db_backup)
    if dry_run:
        print(f"[DRY-RUN] Verified SQLite backup {db_backup} -> would restore to {target_db}")
        return

    target_db.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".restore_", suffix=".db", dir=str(target_db.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        src_uri = f"{db_backup.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(src_uri, uri=True)) as src_conn:
            with closing(sqlite3.connect(str(tmp_path))) as dst_conn:
                with dst_conn:
                    src_conn.backup(dst_conn)
        for sidecar in (Path(f"{target_db}-wal"), Path(f"{target_db}-shm")):
            sidecar.unlink(missing_ok=True)
        os.replace(tmp_path, target_db)
        print(f"[SUCCESS] Restored SQLite DB from {db_backup} -> {target_db}")
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def restore_vectors(zip_backup: Path, target_dir: Path, dry_run: bool = False) -> None:
    """Validate and restore vector store directory cleanly from zip archive."""
    _validate_vectors_archive(zip_backup, target_dir)
    if dry_run:
        print(f"[DRY-RUN] Verified vector archive {zip_backup} -> would restore into {target_dir}")
        return

    target_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_dir = Path(tempfile.mkdtemp(prefix=".restore_vectors_", dir=str(target_dir.parent)))
    try:
        with zipfile.ZipFile(zip_backup, "r") as zf:
            zf.extractall(staging_dir)
        if target_dir.exists():
            shutil.rmtree(target_dir)
        os.replace(staging_dir, target_dir)
        print(f"[SUCCESS] Restored vector store from {zip_backup} -> {target_dir}")
    except Exception:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        raise


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Restore Enterprise AI database and vectors from backup")
    parser.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR, help="Directory holding backup snapshots")
    parser.add_argument("--db-backup", type=Path, default=None, help="Explicit memory_*.db backup file path")
    parser.add_argument("--vectors-backup", type=Path, default=None, help="Explicit vectors_*.zip backup file path")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH, help="Target SQLite DB path")
    parser.add_argument("--vectors-dir", type=Path, default=DEFAULT_VECTORS_DIR, help="Target vector store directory")
    parser.add_argument("--dry-run", action="store_true", help="Verify backups and print actions without writing changes")
    args = parser.parse_args(argv)

    db_src = args.db_backup or _pick_latest_file(args.backup_dir, "memory_*.db")
    vec_src = args.vectors_backup or _pick_latest_file(args.backup_dir, "vectors_*.zip")

    if db_src is None and vec_src is None:
        print(f"[ERROR] No backup files found in {args.backup_dir}", file=sys.stderr)
        return 1

    try:
        if db_src is not None:
            restore_sqlite(db_src, args.db_path, dry_run=args.dry_run)
        else:
            print("[WARN] No memory_*.db backup found to restore.")

        if vec_src is not None:
            restore_vectors(vec_src, args.vectors_dir, dry_run=args.dry_run)
        else:
            print("[WARN] No vectors_*.zip archive found to restore.")
    except Exception as exc:
        print(f"[ERROR] Restore failed: {exc}", file=sys.stderr)
        return 1

    mode_label = "Dry-run verification" if args.dry_run else "Restore"
    print(f"=== {mode_label} completed successfully ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
