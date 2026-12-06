"""
Tests for Phase 1 Task 3: End-to-End Backup -> Wipe -> Restore Proof Test and Script Checks.
"""
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

from app.memory import memory_service
from app.rag import document_loader, vector_store
from app.tools.workflow_tools import approve_task_step, create_task_plan, request_task_approval
from app.tools.workspace_tools import set_current_key_hash

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_backup_wipe_restore_roundtrip(tmp_path, monkeypatch):
    """Create chat, workflow, and vector data -> back up -> wipe -> dry-run -> restore -> verify match."""
    db_path = tmp_path / "live_memory.db"
    vectors_dir = tmp_path / "live_vectors"
    backup_dir = tmp_path / "backups"
    kb_dir = tmp_path / "kb"
    kb_dir.mkdir(parents=True, exist_ok=True)
    (kb_dir / "policy.md").write_text("# Policy\nAll employees get 20 days annual leave.\n", encoding="utf-8")

    # Configure isolated DB, KB, and deterministic mocked vector embeddings
    memory_service.set_db_path(db_path)
    monkeypatch.setattr(document_loader, "KNOWLEDGE_BASE_DIR", kb_dir)
    monkeypatch.setattr(vector_store, "VECTOR_STORE_DIR", vectors_dir)

    class DeterministicModel:
        def encode(self, texts, show_progress_bar=False):
            vecs = []
            for idx, _ in enumerate(texts):
                v = np.zeros(8, dtype=np.float32)
                v[idx % 8] = 1.0
                vecs.append(v)
            return np.asarray(vecs, dtype=np.float32)

    monkeypatch.setattr(vector_store, "get_embedding_model", lambda: DeterministicModel())

    # 1. Create real data across SQLite chat, workflow, and vector store
    key_hash = hashlib.sha256(b"backup-restore-test-key").hexdigest()
    memory_service.save_message("sess-backup-01", "user", "What is our leave policy?", key_hash=key_hash)
    memory_service.save_message("sess-backup-01", "model", "Employees get 20 days annual leave.", key_hash=key_hash)

    set_current_key_hash(key_hash)
    plan = create_task_plan("Delete obsolete draft")
    request_task_approval(plan.task_id, "Delete old_draft.txt")
    approve_task_step(plan.task_id, approved=True)

    build_res = vector_store.build_vector_index()
    assert build_res["status"] == "success"
    orig_vectors = vector_store.vector_store_stats()["total_vectors"]
    assert orig_vectors >= 1

    # 2. Run scripts/backup_db.py
    backup_proc = subprocess.run(
        [
            sys.executable,
            "scripts/backup_db.py",
            "--db-path",
            str(db_path),
            "--vectors-dir",
            str(vectors_dir),
            "--dest",
            str(backup_dir),
        ],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert backup_proc.returncode == 0, f"Backup failed:\n{backup_proc.stdout}\n{backup_proc.stderr}"
    assert list(backup_dir.glob("memory_*.db"))
    assert list(backup_dir.glob("vectors_*.zip"))

    # 3. Wipe all live DB and vector files
    for sidecar in (db_path, Path(f"{db_path}-wal"), Path(f"{db_path}-shm")):
        sidecar.unlink(missing_ok=True)
    if vectors_dir.exists():
        shutil.rmtree(vectors_dir)

    assert not db_path.exists()
    assert not vectors_dir.exists()

    # 4. Run scripts/restore_db.py --dry-run (must succeed and leave wiped target untouched)
    dry_proc = subprocess.run(
        [
            sys.executable,
            "scripts/restore_db.py",
            "--backup-dir",
            str(backup_dir),
            "--db-path",
            str(db_path),
            "--vectors-dir",
            str(vectors_dir),
            "--dry-run",
        ],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert dry_proc.returncode == 0, f"Dry-run failed:\n{dry_proc.stdout}\n{dry_proc.stderr}"
    assert "[DRY-RUN]" in dry_proc.stdout
    assert not db_path.exists()
    assert not vectors_dir.exists()

    # 5. Run real restore and verify every record and vector matches
    restore_proc = subprocess.run(
        [
            sys.executable,
            "scripts/restore_db.py",
            "--backup-dir",
            str(backup_dir),
            "--db-path",
            str(db_path),
            "--vectors-dir",
            str(vectors_dir),
        ],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert restore_proc.returncode == 0, f"Restore failed:\n{restore_proc.stdout}\n{restore_proc.stderr}"

    memory_service.set_db_path(db_path)
    restored_history = memory_service.get_history("sess-backup-01", key_hash=key_hash)
    assert restored_history == [
        {"role": "user", "text": "What is our leave policy?"},
        {"role": "model", "text": "Employees get 20 days annual leave."},
    ]
    restored_workflows = memory_service.load_workflow_records()
    assert plan.task_id in restored_workflows
    assert restored_workflows[plan.task_id]["human_approved"] is True
    assert vector_store.vector_store_stats()["total_vectors"] == orig_vectors
    hits = vector_store.search_vector_store("annual leave policy")
    assert len(hits) >= 1 and "20 days annual leave" in hits[0]["text"]


def test_restore_missing_backups_and_deploy_docs(tmp_path):
    from scripts import restore_db

    assert restore_db.main(["--backup-dir", str(tmp_path / "empty_backups")]) == 1

    deploy_md = (PROJECT_ROOT / "infra" / "DEPLOY.md").read_text(encoding="utf-8")
    assert "Backups and restore" in deploy_md
    assert "scripts/restore_db.py" in deploy_md
    assert "--dry-run" in deploy_md
    assert "docker compose exec" in deploy_md

