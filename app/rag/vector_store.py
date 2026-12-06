"""
Persistent vector store for Enterprise AI Employee.
Uses:
- SQLite (`data/vectors/vectors.sqlite3`) for persistent embedding & metadata storage
- NumPy for fast vectorized cosine similarity search
- SentenceTransformers for local embeddings (lazy-loaded on first query/rebuild)
"""
import logging
import sqlite3
import threading
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from app.config.settings import settings
from app.rag import document_loader
from app.rag.document_loader import build_documents, iter_kb_documents

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
VECTOR_STORE_DIR = PROJECT_ROOT / "data" / "vectors"
LEGACY_CHROMA_DIR = PROJECT_ROOT / "data" / "chroma"
COLLECTION_NAME = "enterprise_ai_knowledge"
EMBEDDING_MODEL = "all-MiniLM-L6-v2"

TOP_K = 5
MAX_DISTANCE = 0.85

_store_lock = threading.RLock()
_model_lock = threading.Lock()


@lru_cache(maxsize=1)
def _load_sentence_transformer():
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(EMBEDDING_MODEL)


def get_embedding_model():
    """Load the embedding model once safely under _model_lock and reuse it."""
    with _model_lock:
        return _load_sentence_transformer()


get_embedding_model.cache_info = _load_sentence_transformer.cache_info
get_embedding_model.cache_clear = _load_sentence_transformer.cache_clear


def _get_db_path() -> Path:
    VECTOR_STORE_DIR.mkdir(parents=True, exist_ok=True)
    return VECTOR_STORE_DIR / "vectors.sqlite3"


def check_vector_store_health() -> bool:
    """Verify vector SQLite store is readable without loading SentenceTransformer weights."""
    db_path = _get_db_path()
    with closing(sqlite3.connect(str(db_path), timeout=2.0)) as conn:
        row = conn.execute("SELECT 1").fetchone()
    return row is not None and int(row[0]) == 1


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_get_db_path()), timeout=5.0)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS embeddings (
                id TEXT PRIMARY KEY,
                document TEXT NOT NULL,
                source TEXT NOT NULL,
                filename TEXT NOT NULL,
                file_type TEXT NOT NULL,
                page INTEGER NOT NULL,
                chunk_id INTEGER NOT NULL,
                embedding BLOB NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS index_metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        return conn
    except Exception:
        conn.close()
        raise


def _get_metadata(conn: sqlite3.Connection) -> Dict[str, str]:
    rows = conn.execute("SELECT key, value FROM index_metadata").fetchall()
    return {str(r[0]): str(r[1]) for r in rows}


def _vector_count() -> int:
    with _store_lock:
        db_path = VECTOR_STORE_DIR / "vectors.sqlite3"
        if not db_path.exists():
            return 0
        conn = _connect()
        try:
            row = conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()
            return int(row[0]) if row else 0
        finally:
            conn.close()


def build_vector_index() -> Dict[str, Any]:
    """
    Build or rebuild the vector index from knowledge-base documents under _store_lock.
    Computes embeddings before clearing old rows so encoding failures do not wipe existing vectors.
    """
    with _store_lock:
        documents = build_documents()
        if not documents:
            conn = _connect()
            try:
                conn.execute("DELETE FROM embeddings")
                conn.execute("DELETE FROM index_metadata")
                conn.commit()
            finally:
                conn.close()
            return {
                "status": "error",
                "message": "Knowledge base is empty.",
                "documents": 0,
                "chunks": 0,
            }

        model = get_embedding_model()
        texts = [document["text"] for document in documents]
        embeddings = np.asarray(
            model.encode(texts, show_progress_bar=False),
            dtype=np.float32,
        )
        embed_dim = int(embeddings.shape[1]) if embeddings.ndim == 2 and len(embeddings) > 0 else 0

        rows = []
        for index, document in enumerate(documents):
            vec_bytes = np.asarray(embeddings[index], dtype=np.float32).tobytes()
            rows.append((
                f"{document['source']}::{index}",
                document["text"],
                str(document.get("source", "")),
                str(document.get("filename", "")),
                str(document.get("file_type", "TEXT")),
                int(document.get("page") or 0),
                int(document.get("chunk_id", index)),
                vec_bytes,
            ))

        conn = _connect()
        try:
            conn.execute("DELETE FROM embeddings")
            conn.executemany(
                """
                INSERT INTO embeddings
                    (id, document, source, filename, file_type, page, chunk_id, embedding)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.execute("DELETE FROM index_metadata")
            conn.executemany(
                "INSERT INTO index_metadata (key, value) VALUES (?, ?)",
                [
                    ("embedding_model", EMBEDDING_MODEL),
                    ("embedding_dim", str(embed_dim)),
                ],
            )
            conn.commit()
        finally:
            conn.close()

    return {
        "status": "success",
        "collection": COLLECTION_NAME,
        "embedding_model": EMBEDDING_MODEL,
        "documents": len(set(doc["source"] for doc in documents)),
        "chunks": len(documents),
        "vector_count": len(documents),
    }


def search_vector_store(
    query: str,
    top_k: int = TOP_K,
    max_distance: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Search the knowledge base using cosine similarity with citations."""
    if not query or not query.strip():
        return []

    cutoff = settings.kb_max_distance if max_distance is None else max_distance
    model = get_embedding_model()
    query_vec = np.asarray(model.encode([query.strip()])[0], dtype=np.float32)
    q_norm = float(np.linalg.norm(query_vec))
    if q_norm > 0.0:
        query_vec = query_vec / q_norm
    expected_dim = int(query_vec.shape[0])

    with _store_lock:
        if _vector_count() == 0:
            build_res = build_vector_index()
            if build_res.get("status") != "success":
                return []

        conn = _connect()
        try:
            meta = _get_metadata(conn)
            stored_model = meta.get("embedding_model")
            stored_dim = meta.get("embedding_dim")
            needs_reindex = (
                (stored_model is not None and stored_model != EMBEDDING_MODEL)
                or (stored_dim is not None and int(stored_dim) != expected_dim)
            )
            if needs_reindex:
                conn.close()
                build_res = build_vector_index()
                if build_res.get("status") != "success":
                    return []
                conn = _connect()

            rows = conn.execute(
                "SELECT document, source, filename, file_type, page, chunk_id, embedding FROM embeddings"
            ).fetchall()
        finally:
            conn.close()

    if not rows:
        return []

    vectors = [np.frombuffer(r[6], dtype=np.float32) for r in rows]
    if any(v.shape[0] != expected_dim for v in vectors):
        with _store_lock:
            build_res = build_vector_index()
            if build_res.get("status") != "success":
                return []
            conn = _connect()
            try:
                rows = conn.execute(
                    "SELECT document, source, filename, file_type, page, chunk_id, embedding FROM embeddings"
                ).fetchall()
            finally:
                conn.close()
        if not rows:
            return []
        vectors = [np.frombuffer(r[6], dtype=np.float32) for r in rows]
        if any(v.shape[0] != expected_dim for v in vectors):
            return []

    matrix = np.vstack(vectors)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms = np.where(norms > 0.0, norms, 1.0)
    normalized = matrix / norms

    similarities = normalized @ query_vec
    distances = 1.0 - similarities
    ranked_indices = np.argsort(distances)[: max(1, top_k)]

    output: List[Dict[str, Any]] = []
    for idx in ranked_indices:
        distance = float(distances[idx])
        if not np.isfinite(distance) or distance > cutoff:
            continue
        doc_text, source, filename, file_type, page, chunk_id, _ = rows[idx]
        output.append({
            "text": doc_text,
            "source": source,
            "filename": filename,
            "file_type": file_type,
            "page": page if page else None,
            "chunk_id": chunk_id,
            "distance": round(distance, 4),
        })

    return output


def vector_store_stats() -> Dict[str, Any]:
    """Return vector database statistics."""
    return {
        "collection_name": COLLECTION_NAME,
        "total_vectors": _vector_count(),
        "embedding_model": EMBEDDING_MODEL,
        "storage_directory": str(VECTOR_STORE_DIR),
    }


def startup_vector_index_check() -> Optional[threading.Thread]:
    """
    Startup self-test: if the knowledge base has documents but the vector index is empty
    (including installs migrating from legacy data/chroma/), rebuild it in the background.
    Logs one clear line and returns the background Thread if started, else None.
    """
    kb_dir = document_loader.KNOWLEDGE_BASE_DIR
    doc_files = iter_kb_documents(kb_dir)
    if not doc_files or _vector_count() > 0:
        return None

    if LEGACY_CHROMA_DIR.exists():
        logger.info(
            "Knowledge base has %d document(s) and vector index is empty "
            "(legacy data/chroma detected; rebuilding index into data/vectors in background).",
            len(doc_files),
            extra={"request_id": "startup"},
        )
    else:
        logger.info(
            "Knowledge base has %d document(s) and vector index is empty; rebuilding index in background.",
            len(doc_files),
            extra={"request_id": "startup"},
        )

    def _rebuild_in_background() -> None:
        try:
            build_vector_index()
        except Exception as exc:
            logger.warning(
                "Background knowledge base rebuild failed: %s",
                exc,
                extra={"request_id": "startup"},
            )

    thread = threading.Thread(
        target=_rebuild_in_background,
        name="kb-background-rebuild",
        daemon=True,
    )
    thread.start()
    return thread
