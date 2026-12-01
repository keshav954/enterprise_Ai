"""
Persistent vector store for Enterprise AI Employee.
Uses:
- ChromaDB for persistent vector storage
- SentenceTransformers for local embeddings
- Rich source & citation metadata
Note: chromadb and sentence_transformers are imported lazily inside functions
so that importing app.main remains lightweight and fast.
"""
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List

from app.rag.document_loader import build_documents

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CHROMA_DIR = PROJECT_ROOT / "data" / "chroma"
COLLECTION_NAME = "enterprise_ai_knowledge"
EMBEDDING_MODEL = "all-MiniLM-L6-v2"

TOP_K = 5
MAX_DISTANCE = 1.7


@lru_cache(maxsize=1)
def get_embedding_model():
    """Load the embedding model once and reuse it (lazy load)."""
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(EMBEDDING_MODEL)


@lru_cache(maxsize=1)
def get_chroma_client():
    """Create a persistent ChromaDB client (lazy load)."""
    import chromadb
    CHROMA_DIR.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(CHROMA_DIR))


def get_collection():
    """Get or create the knowledge-base collection."""
    client = get_chroma_client()
    return client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"description": "Enterprise AI Employee knowledge base"},
    )


def build_vector_index() -> Dict[str, Any]:
    """
    Build or rebuild the vector index from knowledge-base documents.
    """
    documents = build_documents()
    if not documents:
        client = get_chroma_client()
        try:
            client.delete_collection(COLLECTION_NAME)
        except Exception:
            pass
        return {
            "status": "error",
            "message": "Knowledge base is empty.",
            "documents": 0,
            "chunks": 0,
        }

    model = get_embedding_model()
    client = get_chroma_client()

    try:
        client.delete_collection(COLLECTION_NAME)
    except Exception:
        pass

    collection = client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"description": "Enterprise AI Employee knowledge base"},
    )

    texts = [document["text"] for document in documents]

    embeddings = model.encode(texts, show_progress_bar=False).tolist()

    ids = []
    metadatas = []

    for index, document in enumerate(documents):
        ids.append(f"{document['source']}::{index}")
        metadatas.append({
            "source": str(document.get("source", "")),
            "filename": str(document.get("filename", "")),
            "file_type": str(document.get("file_type", "TEXT")),
            "page": int(document.get("page") or 0),
            "chunk_id": int(document.get("chunk_id", index)),
        })

    collection.add(
        ids=ids,
        documents=texts,
        embeddings=embeddings,
        metadatas=metadatas,
    )

    return {
        "status": "success",
        "collection": COLLECTION_NAME,
        "embedding_model": EMBEDDING_MODEL,
        "documents": len(set(doc["source"] for doc in documents)),
        "chunks": len(documents),
        "vector_count": collection.count(),
    }


def search_vector_store(query: str, top_k: int = TOP_K) -> List[Dict[str, Any]]:
    """Search the knowledge base using semantic similarity with citations."""
    if not query or not query.strip():
        return []

    collection = get_collection()

    if collection.count() == 0:
        build_vector_index()
        collection = get_collection()
        if collection.count() == 0:
            return []

    model = get_embedding_model()
    query_embedding = model.encode([query.strip()]).tolist()

    results = collection.query(
        query_embeddings=query_embedding,
        n_results=top_k,
    )

    documents = results.get("documents", [[]])[0]
    metadatas = results.get("metadatas", [[]])[0]
    distances = results.get("distances", [[]])[0]

    output = []
    for document, metadata, distance in zip(documents, metadatas, distances):
        if distance > MAX_DISTANCE:
            continue
        output.append({
            "text": document,
            "source": metadata.get("source"),
            "filename": metadata.get("filename"),
            "file_type": metadata.get("file_type"),
            "page": metadata.get("page") if metadata.get("page") else None,
            "chunk_id": metadata.get("chunk_id"),
            "distance": round(float(distance), 4),
        })

    return output


def vector_store_stats() -> Dict[str, Any]:
    """Return vector database statistics."""
    collection = get_collection()
    return {
        "collection_name": COLLECTION_NAME,
        "total_vectors": collection.count(),
        "embedding_model": EMBEDDING_MODEL,
        "storage_directory": str(CHROMA_DIR),
    }
