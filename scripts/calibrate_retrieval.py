#!/usr/bin/env python3
"""
Calibrate RAG retrieval cosine distance cutoff against samples/knowledge_base.
Embeds the sample knowledge base into a temporary vector store and prints the
top cosine distances for both relevant and clearly irrelevant questions.

Usage:
    python scripts/calibrate_retrieval.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

RELEVANT_QUERIES = [
    "What is the company annual leave and vacation policy?",
    "How do we handle product restocking and reorder thresholds?",
    "What is the customer support SLA and refund policy?",
    "What are the steps in the operations SOP for delayed tasks?",
]

IRRELEVANT_QUERIES = [
    "What is the capital of France?",
    "How do I bake a chocolate sourdough cake?",
    "Who won the 1998 FIFA World Cup?",
]


def main() -> int:
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))

    from app.config.settings import settings
    from app.rag import document_loader, vector_store

    samples_kb = PROJECT_ROOT / "samples" / "knowledge_base"
    if not samples_kb.exists():
        print(f"[ERROR] Sample knowledge base not found at {samples_kb}", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        orig_kb = document_loader.KNOWLEDGE_BASE_DIR
        orig_vec = vector_store.VECTOR_STORE_DIR
        try:
            document_loader.KNOWLEDGE_BASE_DIR = samples_kb
            vector_store.VECTOR_STORE_DIR = tmp_dir / "vectors"

            build_res = vector_store.build_vector_index()
            print(
                f"Indexed {build_res.get('documents', 0)} docs / {build_res.get('chunks', 0)} chunks "
                f"(cutoff KB_MAX_DISTANCE={settings.kb_max_distance})"
            )

            print("\n--- Relevant Queries ---")
            for q in RELEVANT_QUERIES:
                matches = vector_store.search_vector_store(q, top_k=3, max_distance=2.0)
                best = matches[0]["distance"] if matches else None
                kept = [m for m in matches if m["distance"] <= settings.kb_max_distance]
                top_src = matches[0]["filename"] if matches else "none"
                print(f"  Q: {q}\n     best_dist={best} | kept={len(kept)}/{len(matches)} | top={top_src}")

            print("\n--- Irrelevant Queries ---")
            for q in IRRELEVANT_QUERIES:
                matches = vector_store.search_vector_store(q, top_k=3, max_distance=2.0)
                best = matches[0]["distance"] if matches else None
                kept = [m for m in matches if m["distance"] <= settings.kb_max_distance]
                top_src = matches[0]["filename"] if matches else "none"
                print(f"  Q: {q}\n     best_dist={best} | kept={len(kept)}/{len(matches)} | top={top_src}")
        finally:
            document_loader.KNOWLEDGE_BASE_DIR = orig_kb
            vector_store.VECTOR_STORE_DIR = orig_vec

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
