"""
REST API Routes for Knowledge Base (RAG) Management.
"""
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool

from app.rag.document_loader import (
    KNOWLEDGE_BASE_DIR,
    SUPPORTED_EXTENSIONS,
    extract_csv_text,
    extract_docx_text,
    extract_pdf_pages,
)
from app.rag.rag_service import knowledge_base_stats, rebuild_knowledge_base
from app.rag.vector_store import _store_lock
from app.security.guard import heavy_rate_limiter, is_admin_request, rate_limiter, set_current_admin, verify_admin_key
from app.tools.workspace_tools import set_current_key_hash

router = APIRouter(prefix="/knowledge-base", tags=["Knowledge Base"])

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
UPLOAD_CHUNK_BYTES = 64 * 1024


@router.get("/stats", dependencies=[Depends(rate_limiter)])
def get_stats():
    """
    Get current knowledge base statistics (document count, chunk count, source files).
    """
    return knowledge_base_stats()


@router.get("/documents", dependencies=[Depends(rate_limiter)])
def list_documents():
    """
    List all documents currently stored in the knowledge base (including subdirectories).
    """
    KNOWLEDGE_BASE_DIR.mkdir(parents=True, exist_ok=True)
    docs = []
    for file_path in sorted(KNOWLEDGE_BASE_DIR.rglob("*")):
        if file_path.is_file() and file_path.suffix.lower() in SUPPORTED_EXTENSIONS:
            stat = file_path.stat()
            rel_name = str(file_path.relative_to(KNOWLEDGE_BASE_DIR)).replace("\\", "/")
            docs.append({
                "filename": rel_name,
                "size_bytes": stat.st_size,
                "last_modified": stat.st_mtime,
            })
    return {"total": len(docs), "documents": docs}


@router.post("/rebuild", dependencies=[Depends(verify_admin_key), Depends(heavy_rate_limiter)])
def trigger_rebuild(request: Request = None):
    """
    Rebuild the semantic vector index from all files in knowledge_base/.
    Admin-only operation with heavy rate limiting.
    """
    if request:
        key_hash = getattr(request.state, "key_hash", None)
        if key_hash:
            set_current_key_hash(key_hash)
        set_current_admin(is_admin_request(request))
    result = rebuild_knowledge_base()
    return {"message": result, "stats": knowledge_base_stats()}


@router.post("/upload", dependencies=[Depends(verify_admin_key), Depends(heavy_rate_limiter)])
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    overwrite: bool = Query(False, description="Set to true to overwrite existing file"),
):
    """
    Upload a new document (.md, .txt, .pdf, .docx, .csv) to the knowledge base and trigger index rebuild.
    Admin-only operation with heavy rate limiting. Returns 409 Conflict if duplicate unless overwrite=true is provided.
    """
    key_hash = getattr(request.state, "key_hash", None)
    if key_hash:
        set_current_key_hash(key_hash)
    set_current_admin(is_admin_request(request))
    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename must not be empty.")

    file_path = Path(file.filename)
    suffix = file_path.suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{suffix}'. Supported types: {', '.join(sorted(SUPPORTED_EXTENSIONS))}",
        )

    safe_filename = file_path.name
    target_path = KNOWLEDGE_BASE_DIR / safe_filename

    if target_path.exists() and not overwrite:
        raise HTTPException(
            status_code=409,
            detail=f"Conflict: Document '{safe_filename}' already exists. Pass overwrite=true to overwrite.",
        )

    KNOWLEDGE_BASE_DIR.mkdir(parents=True, exist_ok=True)

    chunks: list[bytes] = []
    total_read = 0
    while True:
        chunk = await file.read(UPLOAD_CHUNK_BYTES)
        if not chunk:
            break
        total_read += len(chunk)
        if total_read > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds maximum allowed size of {MAX_UPLOAD_BYTES // (1024 * 1024)}MB.",
            )
        chunks.append(chunk)

    content = b"".join(chunks)

    def _has_extractable_content(path: Path) -> bool:
        ext = path.suffix.lower()
        if ext == ".pdf":
            return bool(extract_pdf_pages(path))
        if ext == ".docx":
            return bool(extract_docx_text(path).strip())
        if ext == ".csv":
            csv_txt = extract_csv_text(path)
            return bool(csv_txt.strip()) and not csv_txt.startswith("Error reading CSV:")
        return bool(path.read_text(encoding="utf-8", errors="replace").strip())

    def _persist_and_rebuild() -> tuple[str, dict]:
        set_current_admin(True)
        with _store_lock:
            if target_path.exists() and not overwrite:
                raise HTTPException(
                    status_code=409,
                    detail=f"Conflict: Document '{safe_filename}' already exists. Pass overwrite=true to overwrite.",
                )
            previous_bytes = target_path.read_bytes() if target_path.exists() else None
            target_path.write_bytes(content)
            if not _has_extractable_content(target_path):
                if previous_bytes is not None:
                    target_path.write_bytes(previous_bytes)
                else:
                    target_path.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=400,
                    detail=f"Uploaded document '{safe_filename}' contains no extractable text.",
                )
            rebuild_res = rebuild_knowledge_base()
            if rebuild_res.startswith("Rebuild failed:"):
                if previous_bytes is not None:
                    target_path.write_bytes(previous_bytes)
                else:
                    target_path.unlink(missing_ok=True)
                raise HTTPException(status_code=400, detail=rebuild_res)
            return rebuild_res, knowledge_base_stats()

    rebuild_res, stats = await run_in_threadpool(_persist_and_rebuild)

    return {
        "status": "success",
        "message": f"Successfully uploaded '{safe_filename}'. {rebuild_res}",
        "stats": stats,
    }

