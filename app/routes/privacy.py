"""
Admin & Data Privacy Routes: retention-safe chat JSON export and full per-key data deletion.
"""
import hashlib
import re
from typing import Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.memory import memory_service
from app.security.guard import heavy_rate_limiter, rate_limiter, verify_admin_key, verify_api_key

router = APIRouter(
    prefix="/privacy",
    tags=["Privacy & Data Governance"],
    dependencies=[Depends(verify_api_key)],
)

SHA256_HEX_REGEX = re.compile(r"^[a-fA-F0-9]{64}\Z")


class TargetKeyRequest(BaseModel):
    key_hash: Optional[str] = None
    api_key: Optional[str] = None


def _resolve_target_key_hash(
    request: Request,
    key_hash_param: Optional[str] = None,
    target_key_header: Optional[str] = None,
    body: Optional[TargetKeyRequest] = None,
) -> str:
    """Resolve target key_hash without ever logging raw secret keys."""
    if body and body.api_key and body.api_key.strip():
        return hashlib.sha256(body.api_key.strip().encode("utf-8")).hexdigest()
    if target_key_header and target_key_header.strip():
        return hashlib.sha256(target_key_header.strip().encode("utf-8")).hexdigest()

    candidate_hash = (body.key_hash if body else None) or key_hash_param
    if candidate_hash is not None:
        cleaned = candidate_hash.strip()
        if cleaned == "dev_default" or SHA256_HEX_REGEX.fullmatch(cleaned):
            return cleaned.lower() if cleaned != "dev_default" else cleaned
        raise HTTPException(
            status_code=400,
            detail="Invalid key_hash format. Expected a 64-character SHA-256 hex digest.",
        )

    caller_hash = getattr(request.state, "key_hash", "")
    if not caller_hash:
        raise HTTPException(status_code=400, detail="Missing target key_hash or X-Target-Key.")
    return caller_hash


@router.get("/my-chats/export", dependencies=[Depends(rate_limiter)])
def export_own_chats(request: Request):
    """Export all chat sessions and messages belonging strictly to the authenticated caller."""
    caller_hash = getattr(request.state, "key_hash", "")
    if not caller_hash:
        raise HTTPException(status_code=401, detail="Unauthorized: missing caller scope.")
    payload = memory_service.export_chats_for_key(caller_hash)
    return JSONResponse(
        content=payload,
        headers={
            "Content-Disposition": f'attachment; filename="chat_export_{caller_hash[:16]}.json"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/export", dependencies=[Depends(verify_admin_key), Depends(rate_limiter)])
def admin_export_key_chats(
    request: Request,
    key_hash: Optional[str] = Query(None, description="64-char SHA-256 hash of target API key"),
    target_key: Optional[str] = Header(None, alias="X-Target-Key"),
):
    """
    [Admin Only] Export all chat sessions and messages for one API key as JSON.
    Pass `key_hash` query param or `X-Target-Key` header (defaults to caller's own key).
    """
    resolved_hash = _resolve_target_key_hash(request, key_hash_param=key_hash, target_key_header=target_key)
    payload = memory_service.export_chats_for_key(resolved_hash)
    return JSONResponse(
        content=payload,
        headers={
            "Content-Disposition": f'attachment; filename="chat_export_{resolved_hash[:16]}.json"',
            "Cache-Control": "no-store",
        },
    )


@router.delete("/data", dependencies=[Depends(verify_admin_key), Depends(heavy_rate_limiter)])
def admin_delete_key_data(
    request: Request,
    key_hash: Optional[str] = Query(None, description="64-char SHA-256 hash of target API key"),
    target_key: Optional[str] = Header(None, alias="X-Target-Key"),
    body: Optional[TargetKeyRequest] = Body(default=None),
):
    """
    [Admin Only] Permanently delete ALL stored data for one key:
    sessions, messages, workspace folder, workflows, and generated reports/charts.
    """
    resolved_hash = _resolve_target_key_hash(
        request,
        key_hash_param=key_hash,
        target_key_header=target_key,
        body=body,
    )
    summary = memory_service.delete_all_data_for_key(resolved_hash)
    return {"status": "deleted", **summary}
